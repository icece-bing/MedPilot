"""双通道医学资料入库、隔离、审核与可检索性规则。"""

from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import os
from pathlib import Path
import uuid
from urllib.parse import urlparse

from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
)
from app.infrastructure.document_parser import media_type_for, parse_document, safe_original_filename
from app.models import DocumentChunk, IngestionJob, MedicalDocument
from app.repositories.medical import MedicalRepository
from app.repositories.users import UserRepository
from app.services.document_chunking import DocumentChunker


class IngestionService:
    def __init__(
        self,
        repository: MedicalRepository,
        users: UserRepository,
        upload_dir: str,
        max_bytes: int,
        chunk_size: int,
        chunk_overlap: int,
    ) -> None:
        self.repository = repository
        self.users = users
        self.upload_root = Path(upload_dir).resolve()
        self.max_bytes = max_bytes
        self.chunker = DocumentChunker(chunk_size, chunk_overlap)

    def ingest(
        self,
        user_id: uuid.UUID,
        filename: str,
        content: bytes,
        *,
        title: str,
        scope: str = "private",
        source_name: str | None = None,
        source_url: str | None = None,
        document_date: date | None = None,
        version: str | None = None,
    ) -> MedicalDocument:
        user = self._active_user(user_id)
        if scope not in {"private", "authoritative"}:
            raise ValueError("资料通道必须是private或authoritative")
        if scope == "authoritative" and not self._is_admin(user):
            raise AuthorizationError("只有管理员可以提交公共权威资料")
        if scope == "authoritative" and not (source_name and source_name.strip()):
            raise ValueError("公共权威资料必须填写来源机构或作者")
        if not isinstance(content, bytes) or not content:
            raise ValueError("上传文件不能为空")
        if len(content) > self.max_bytes:
            raise ValueError(f"文件不能超过{self.max_bytes // (1024 * 1024)}MB")

        original_name = safe_original_filename(filename)
        media_type = media_type_for(original_name)
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("资料标题不能为空")
        if len(clean_title) > 255:
            raise ValueError("资料标题不能超过255个字符")
        self._validate_source_url(source_url)

        digest = hashlib.sha256(content).hexdigest()
        namespace = str(user_id) if scope == "private" else "global"
        dedup_key = f"{scope}:{namespace}:{digest}"
        if self.repository.find_duplicate(dedup_key):
            raise ConflictError("相同内容的资料已经入库，无需重复上传")

        document_id = uuid.uuid4()
        suffix = Path(original_name).suffix.lower()
        relative_path = (
            Path(scope) / str(user_id) / f"{document_id}{suffix}"
            if scope == "private"
            else Path(scope) / f"{document_id}{suffix}"
        )
        absolute_path = (self.upload_root / relative_path).resolve()
        if self.upload_root not in absolute_path.parents:
            raise ValueError("生成的存储路径无效")

        document = MedicalDocument(
            id=document_id,
            uploaded_by_user_id=user_id,
            owner_user_id=user_id if scope == "private" else None,
            scope=scope,
            trust_level="user_provided" if scope == "private" else "unverified",
            review_status="not_required" if scope == "private" else "pending",
            title=clean_title,
            original_filename=original_name,
            media_type=media_type,
            storage_path=relative_path.as_posix(),
            sha256=digest,
            dedup_key=dedup_key,
            source_name=self._clean_optional(source_name, 255),
            source_url=self._clean_optional(source_url, 1000),
            document_date=document_date,
            version=self._clean_optional(version, 64),
        )
        self.repository.add_document(document)
        job = self.repository.add_job(
            IngestionJob(document_id=document.id, status="running", parser_name="pending")
        )

        try:
            self._atomic_write(absolute_path, content)
            parsed = parse_document(original_name, content)
            drafts = self.chunker.split(parsed)
            if not drafts:
                raise ValueError("文件没有生成可检索文本块")
            chunks = [
                DocumentChunk(
                    document_id=document.id,
                    chunk_index=index,
                    page_start=item.page_start,
                    page_end=item.page_end,
                    section_title=item.section_title,
                    content=item.content,
                    character_count=len(item.content),
                    metadata_json=item.metadata,
                )
                for index, item in enumerate(drafts)
            ]
            self.repository.add_chunks(chunks)
            document.ingestion_status = "ready"
            document.page_count = parsed.page_count
            document.chunk_count = len(chunks)
            document.character_count = parsed.character_count
            document.error_message = None
            job.status = "succeeded"
            job.parser_name = parsed.parser_name
            job.statistics = {
                "page_count": parsed.page_count,
                "chunk_count": len(chunks),
                "character_count": parsed.character_count,
            }
            job.finished_at = datetime.now(timezone.utc)
        except Exception as exc:
            absolute_path.unlink(missing_ok=True)
            message = str(exc)[:1000] or type(exc).__name__
            document.ingestion_status = "failed"
            document.error_message = message
            job.status = "failed"
            job.error_message = message
            job.finished_at = datetime.now(timezone.utc)
        self.repository.flush()
        return document

    def list_visible(self, user_id: uuid.UUID) -> list[MedicalDocument]:
        user = self._active_user(user_id)
        return self.repository.list_visible(user_id, self._is_admin(user))

    def list_retrievable(self, user_id: uuid.UUID) -> list[MedicalDocument]:
        self._active_user(user_id)
        return self.repository.list_retrievable(user_id)

    def preview_chunks(
        self, user_id: uuid.UUID, document_id: uuid.UUID, limit: int = 3
    ) -> list[DocumentChunk]:
        user = self._active_user(user_id)
        document = self.repository.get_document(document_id)
        if document is None:
            raise NotFoundError("资料不存在")
        can_access_private = document.scope == "private" and document.owner_user_id == user_id
        can_access_authoritative = document.scope == "authoritative" and (
            self._is_admin(user) or document.review_status == "approved"
        )
        if not (can_access_private or can_access_authoritative):
            raise NotFoundError("资料不存在或无权访问")
        return self.repository.list_chunks(document_id, max(1, min(limit, 20)))

    def review(
        self, admin_user_id: uuid.UUID, document_id: uuid.UUID, decision: str
    ) -> MedicalDocument:
        user = self._active_user(admin_user_id)
        if not self._is_admin(user):
            raise AuthorizationError("只有管理员可以审核公共医学资料")
        if decision not in {"approved", "rejected"}:
            raise ValueError("审核结果必须是approved或rejected")
        document = self.repository.get_document(document_id)
        if document is None or document.scope != "authoritative":
            raise NotFoundError("待审核公共资料不存在")
        if document.ingestion_status != "ready":
            raise ConflictError("只有解析成功的资料可以审核")
        if document.review_status != "pending":
            raise ConflictError("该资料已经完成审核")
        document.review_status = decision
        document.trust_level = "verified_authoritative" if decision == "approved" else "unverified"
        document.reviewed_by_user_id = admin_user_id
        document.reviewed_at = datetime.now(timezone.utc)
        self.repository.flush()
        return document

    def _active_user(self, user_id: uuid.UUID):
        user = self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("用户不存在或已停用")
        return user

    @staticmethod
    def _is_admin(user) -> bool:
        return any(role.code == "admin" for role in user.roles)

    @staticmethod
    def _clean_optional(value: str | None, maximum: int) -> str | None:
        cleaned = value.strip() if value else ""
        return cleaned[:maximum] or None

    @staticmethod
    def _validate_source_url(value: str | None) -> None:
        if not value or not value.strip():
            return
        parsed = urlparse(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("来源链接必须是有效的HTTP或HTTPS地址")

    @staticmethod
    def _atomic_write(path: Path, content: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        try:
            with temporary.open("wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

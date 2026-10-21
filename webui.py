"""Streamlit 表示层。

页面只负责收集输入、维护临时 UI 状态和展示结果；完整问答链路由
``app.services.chat_service.ChatService`` 统一编排。
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict
from datetime import date
from typing import Dict, Tuple

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import ApplicationError
from app.database_services import database_services
from app.dependencies import get_chat_service
from app.infrastructure.ner_loader import NerResources, load_ner_resources
from app.infrastructure.ollama_client import OllamaClient
from app.repositories.knowledge_graph import Neo4jKnowledgeGraphRepository
from app.schemas.chat import ChatRequest, HistoryMessage
from app.services.health_profile_service import HealthProfileInput
from app.services.entity_service import EntityService
from app.services.intent_service import IntentService
from app.services.medical_analysis_service import (
    RECORD_SUMMARY,
    REPORT_INTERPRETATION,
    AnalysisRequest,
)
from app.services.medication_service import MedicationRuleInput
from app.services.prompt_service import PromptService
from app.services.retrieval_service import RetrievalService
from app.ui import (
    apply_theme,
    render_brand,
    render_chat_welcome,
    render_page_header,
    render_user_card,
)
from config import settings
from kg_client import KGClient, build_attribute_prompt, build_relation_prompt
from logging_setup import setup_logging

setup_logging()
logger = logging.getLogger(__name__)


@st.cache_resource
def load_model(cache_model: str):
    """兼容旧调用方的 NER 资源加载接口。新代码使用 ``load_ner_resources``。"""

    resources = load_ner_resources(cache_model)
    return (
        None,
        None,
        resources.tokenizer,
        resources.model,
        resources.idx2tag,
        resources.rule,
        resources.tfidf_alignment,
        resources.device,
    )


def Intent_Recognition(query: str, choice: str) -> str:
    """兼容旧调用方；委托给分层后的 ``IntentService``。"""

    return IntentService(OllamaClient()).recognize(query, choice).raw_output


def add_shuxing_prompt(entity, shuxing, client):
    """兼容旧调用方的疾病属性查询。"""

    kg = client if isinstance(client, KGClient) else KGClient(client)
    return build_attribute_prompt(entity, shuxing, kg.get_disease_attribute(entity, shuxing))


def add_lianxi_prompt(entity, lianxi, target, client):
    """兼容旧调用方的疾病关系查询。"""

    kg = client if isinstance(client, KGClient) else KGClient(client)
    return build_relation_prompt(entity, lianxi, kg.get_related_entities(entity, lianxi, target))


def generate_prompt(
    response: str,
    query: str,
    client,
    bert_model,
    bert_tokenizer,
    rule,
    tfidf_r,
    device,
    idx2tag,
) -> Tuple[str, str, Dict[str, str]]:
    """兼容旧调用方；复用新的实体、检索和 Prompt 服务。"""

    resources = NerResources(bert_tokenizer, bert_model, idx2tag, rule, tfidf_r, device)
    repository = client if isinstance(client, KGClient) else Neo4jKnowledgeGraphRepository(client)
    entities = EntityService(resources).extract(query)
    retrieval = RetrievalService(repository).retrieve(response, entities)
    prompt, _ = PromptService().build(query, retrieval)
    return prompt, "、".join(retrieval.intents), retrieval.entities


def ans_stream(prompt):
    """已弃用的历史接口。"""

    raise NotImplementedError("ans_stream 已弃用，请使用 ChatService.stream_answer")


def _message_to_ui(message) -> dict:
    """把数据库消息转换为现有Streamlit展示结构。"""

    item = {"role": message.role, "content": message.content}
    if message.role == "assistant":
        metadata = message.metadata_json or {}
        intents = metadata.get("intents", [])
        item.update(
            {
                "yitu": "、".join(intents) if isinstance(intents, list) else str(intents),
                "prompt": metadata.get("knowledge_text", ""),
                "ent": str(metadata.get("entities", {})),
                "trace_id": message.trace_id,
                "timings": metadata.get("timings", {}),
                "resolved_query": metadata.get("resolved_query", ""),
                "history_message_count": metadata.get("history_message_count", 0),
                "retrieval_status": metadata.get("retrieval_status", {}),
                "selected_tools": metadata.get("selected_tools", []),
                "tool_calls": metadata.get("tool_calls", []),
                "workflow_path": metadata.get("workflow_path", []),
                "citations": metadata.get("citations", []),
                "citation_audit": metadata.get("citation_audit", {}),
            }
        )
    return item


def _render_citations(citations: list[dict], fallback_text: str = "") -> None:
    """以来源卡片展示可追溯证据，同时兼容旧历史消息。"""

    if not citations:
        if fallback_text:
            st.write(fallback_text)
        return
    for item in citations:
        metadata = item.get("metadata") or {}
        citation_id = item.get("citation_id") or "来源"
        title = metadata.get("title") or item.get("source_type") or "医学知识库"
        page = f" · 第{metadata['page']}页" if metadata.get("page") else ""
        source_name = metadata.get("source_name")
        version = metadata.get("version")
        trust = metadata.get("trust_level")
        channels = "/".join(metadata.get("retrieval_channels") or [item.get("source_type", "unknown")])
        rerank_score = metadata.get("rerank_score")
        with st.container(border=True):
            st.markdown(f"**[{citation_id}] {title}{page}**")
            details = [f"通道：{channels}"]
            if item.get("source_id"):
                details.append(f"证据记录：{item['source_id']}")
            if source_name:
                details.append(f"来源：{source_name}")
            if version:
                details.append(f"版本：{version}")
            if trust:
                details.append(f"可信等级：{trust}")
            if isinstance(rerank_score, (int, float)):
                details.append(f"Rerank：{rerank_score:.4f}")
            st.caption(" · ".join(details))
            st.write(item.get("content", ""))
            if metadata.get("source_url"):
                st.markdown(f"[查看原始来源]({metadata['source_url']})")


def _render_citation_warning(audit: dict | None) -> None:
    """当回答缺少引用或引用了不存在的证据时，向所有用户明确提示。"""

    if not audit or audit.get("valid", True):
        return
    reasons: list[str] = []
    if audit.get("missing_required_citation"):
        reasons.append("模型没有在回答正文中写入已检索证据的编号（例如[S1]）")
    invalid_ids = audit.get("invalid_ids") or []
    if invalid_ids:
        reasons.append(f"回答引用了不存在的编号：{', '.join(invalid_ids)}")
    st.warning(
        "来源标注不完整："
        + "；".join(reasons)
        + "。这表示答案尚未和具体来源完成绑定，请展开“回答依据与来源”核对后再使用。"
    )


def _load_conversation_state(user_id: str) -> None:
    """首次进入或用户切换时，从PostgreSQL恢复自己的对话。"""

    if (
        st.session_state.get("conversation_owner") == user_id
        and "conversation_ids" in st.session_state
        and "messages" in st.session_state
    ):
        return

    parsed_user_id = uuid.UUID(user_id)
    with database_services() as services:
        conversations = list(services.conversations.list_for_user(parsed_user_id))
        if not conversations:
            conversations = [services.conversations.create(parsed_user_id, "对话窗口 1")]
        histories = [
            [_message_to_ui(message) for message in services.conversations.history(parsed_user_id, item.id)]
            for item in conversations
        ]

    st.session_state.conversation_owner = user_id
    st.session_state.conversation_ids = [str(item.id) for item in conversations]
    st.session_state.conversation_titles = [
        item.title or f"对话窗口 {index + 1}" for index, item in enumerate(conversations)
    ]
    st.session_state.messages = histories
    st.session_state.conversation_selector = st.session_state.conversation_ids[0]


def _cancel_conversation_delete() -> None:
    st.session_state.pop("confirm_delete_conversation_id", None)


def _delete_conversation_callback(user_id: str, conversation_id: str) -> None:
    """永久删除数据库会话及当前页面缓存；回调在组件渲染前更新选择器。"""

    ids = list(st.session_state.get("conversation_ids", []))
    if conversation_id not in ids:
        st.session_state.conversation_delete_error = "待删除的对话已不存在，请刷新页面。"
        return
    delete_index = ids.index(conversation_id)
    replacement = None
    try:
        with database_services() as services:
            services.conversations.delete(uuid.UUID(user_id), uuid.UUID(conversation_id))
            if len(ids) == 1:
                replacement = services.conversations.create(uuid.UUID(user_id), "对话窗口 1")
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        logger.exception(
            "删除会话失败 user_id=%s conversation_id=%s",
            user_id,
            conversation_id,
        )
        st.session_state.conversation_delete_error = f"删除对话失败：{exc}"
        return

    st.session_state.conversation_ids.pop(delete_index)
    st.session_state.conversation_titles.pop(delete_index)
    st.session_state.messages.pop(delete_index)
    if replacement is not None:
        st.session_state.conversation_ids.append(str(replacement.id))
        st.session_state.conversation_titles.append(replacement.title or "对话窗口 1")
        st.session_state.messages.append([])
    next_index = min(delete_index, len(st.session_state.conversation_ids) - 1)
    st.session_state.conversation_selector = st.session_state.conversation_ids[next_index]
    st.session_state.pop("confirm_delete_conversation_id", None)
    st.session_state.conversation_delete_notice = "对话及其全部多轮记忆已永久删除。"


def _split_health_items(value: str) -> tuple[str, ...]:
    """把逗号或换行输入转换为健康档案列表。"""

    return tuple(
        item.strip()
        for line in value.replace("，", ",").splitlines()
        for item in line.split(",")
        if item.strip()
    )


def _render_health_profile(user_id: str) -> None:
    render_page_header("heart-pulse", "个人健康档案", "维护仅属于当前账号的健康信息与个性化授权")
    st.info("健康档案仅属于当前账号。只有勾选个性化授权后，后续问答模块才可使用这些信息。")
    parsed_user_id = uuid.UUID(user_id)
    try:
        with database_services() as services:
            profile = services.health_profiles.get(parsed_user_id)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"健康档案加载失败：{exc}")
        return

    sex_codes = {"未填写": None, "女": "female", "男": "male", "其他": "other", "未知": "unknown"}
    current_sex = next(
        (label for label, code in sex_codes.items() if profile and code == profile.sex),
        "未填写",
    )
    with st.form("health_profile_form"):
        col1, col2 = st.columns(2)
        with col1:
            birth_text = st.text_input(
                "出生日期（YYYY-MM-DD，可选）",
                value=profile.birth_date.isoformat() if profile and profile.birth_date else "",
            )
            sex = st.selectbox(
                "性别（可选）",
                list(sex_codes),
                index=list(sex_codes).index(current_sex),
            )
            blood_type = st.text_input("血型（可选）", value=profile.blood_type or "" if profile else "")
        with col2:
            height = st.number_input(
                "身高（厘米，0表示未填写）",
                min_value=0.0,
                max_value=250.0,
                value=float(profile.height_cm or 0) if profile else 0.0,
                step=0.1,
            )
            weight = st.number_input(
                "体重（千克，0表示未填写）",
                min_value=0.0,
                max_value=500.0,
                value=float(profile.weight_kg or 0) if profile else 0.0,
                step=0.1,
            )
        allergies = st.text_area(
            "过敏史（逗号或换行分隔）",
            value="\n".join(profile.allergies) if profile else "",
        )
        conditions = st.text_area(
            "慢性病（逗号或换行分隔）",
            value="\n".join(profile.chronic_conditions) if profile else "",
        )
        medications = st.text_area(
            "当前用药（逗号或换行分隔）",
            value="\n".join(profile.current_medications) if profile else "",
        )
        notes = st.text_area("补充说明", value=profile.notes or "" if profile else "")
        consent = st.checkbox(
            "允许问答模块使用这份档案进行个性化回答",
            value=profile.consent_to_personalization if profile else False,
        )
        submitted = st.form_submit_button("保存健康档案")

    if not submitted:
        return
    try:
        birth_date = date.fromisoformat(birth_text.strip()) if birth_text.strip() else None
        with database_services() as services:
            services.health_profiles.upsert(
                parsed_user_id,
                HealthProfileInput(
                    birth_date=birth_date,
                    sex=sex_codes[sex],
                    blood_type=blood_type or None,
                    height_cm=height or None,
                    weight_kg=weight or None,
                    allergies=_split_health_items(allergies),
                    chronic_conditions=_split_health_items(conditions),
                    current_medications=_split_health_items(medications),
                    notes=notes or None,
                    consent_to_personalization=consent,
                ),
            )
        st.success("健康档案已保存。")
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"健康档案保存失败：{exc}")


def _render_document_management(user_id: str, is_admin: bool) -> None:
    render_page_header("medical-book", "医学资料管理", "管理私人资料与经过审核的公共医学资料")
    st.info(
        "私人资料仅当前账号可见，并标记为“用户提供”；公共医学资料只能由管理员提交，审核通过后才可供所有用户检索。"
    )
    parsed_user_id = uuid.UUID(user_id)
    scope_labels = {"private": "私人资料", "authoritative": "公共权威资料（需审核）"}
    scope_codes = {label: code for code, label in scope_labels.items()}
    scope_options = (
        [scope_labels["private"], scope_labels["authoritative"]]
        if is_admin
        else [scope_labels["private"]]
    )

    with st.form("medical_document_upload", clear_on_submit=True):
        uploaded = st.file_uploader("选择 PDF、TXT 或 Markdown 文件", type=["pdf", "txt", "md"])
        title = st.text_input("资料标题")
        scope_label = st.selectbox("入库通道", scope_options)
        source_name = st.text_input("来源机构或作者（私人资料可选，公共资料必填）")
        source_url = st.text_input("来源链接（可选，需以 http:// 或 https:// 开头）")
        version = st.text_input("版本（可选）")
        document_date_text = st.text_input("资料日期（YYYY-MM-DD，可选）")
        submitted = st.form_submit_button("解析并入库")

    if submitted:
        if uploaded is None:
            st.error("请先选择文件。")
        else:
            try:
                document_date = (
                    date.fromisoformat(document_date_text.strip())
                    if document_date_text.strip()
                    else None
                )
                with database_services() as services:
                    document = services.ingestion.ingest(
                        parsed_user_id,
                        uploaded.name,
                        uploaded.getvalue(),
                        title=title,
                        scope=scope_codes[scope_label],
                        source_name=source_name,
                        source_url=source_url,
                        document_date=document_date,
                        version=version,
                    )
                if document.ingestion_status == "ready":
                    message = f"入库成功：生成 {document.chunk_count} 个文本块。"
                    if document.review_status == "pending":
                        message += " 当前等待管理员审核，尚不可参与检索。"
                    st.success(message)
                else:
                    st.error(f"文件已记录，但解析失败：{document.error_message}")
            except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                st.error(f"资料入库失败：{exc}")

    try:
        with database_services() as services:
            documents = services.ingestion.list_visible(parsed_user_id)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"资料列表加载失败：{exc}")
        return

    st.subheader("已入库资料")
    if not documents:
        st.caption("当前没有可见资料。")
        return
    status_labels = {"processing": "处理中", "ready": "解析成功", "failed": "解析失败"}
    review_labels = {
        "not_required": "无需公共审核",
        "pending": "待审核",
        "approved": "已审核通过",
        "rejected": "已驳回",
        "superseded": "已被新版替代",
    }
    trust_labels = {
        "user_provided": "用户提供",
        "unverified": "未验证",
        "verified_authoritative": "已验证权威来源",
    }
    for document in documents:
        with st.container(border=True):
            st.markdown(f"**{document.title}**")
            st.caption(
                f"{scope_labels[document.scope]} · {status_labels[document.ingestion_status]} · "
                f"{review_labels[document.review_status]} · {trust_labels[document.trust_level]}"
            )
            st.write(
                f"文件：{document.original_filename}　文本块：{document.chunk_count}　字符：{document.character_count}"
            )
            if document.source_name or document.version:
                st.write(f"来源：{document.source_name or '未填写'}　版本：{document.version or '未填写'}")
            if document.ingestion_status == "failed" and document.error_message:
                st.error(document.error_message)
            if st.button("预览文本块", key=f"preview_{document.id}"):
                try:
                    with database_services() as services:
                        chunks = services.ingestion.preview_chunks(parsed_user_id, document.id, limit=3)
                    for chunk in chunks:
                        location = f"第{chunk.page_start}页" if chunk.page_start else (chunk.section_title or "文本")
                        st.markdown(
                            f"**{location} · chunk {chunk.chunk_index} · 向量状态 {chunk.embedding_status}**"
                        )
                        st.text(chunk.content[:1000])
                except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                    st.error(f"预览失败：{exc}")
            if is_admin and document.scope == "authoritative" and document.review_status == "pending":
                approve, reject = st.columns(2)
                if approve.button("审核通过", key=f"approve_{document.id}"):
                    try:
                        with database_services() as services:
                            services.ingestion.review(parsed_user_id, document.id, "approved")
                        st.rerun()
                    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                        st.error(f"审核失败：{exc}")
                if reject.button("驳回", key=f"reject_{document.id}"):
                    try:
                        with database_services() as services:
                            services.ingestion.review(parsed_user_id, document.id, "rejected")
                        st.rerun()
                    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                        st.error(f"审核失败：{exc}")


def _render_analysis_form(
    user_id: uuid.UUID,
    *,
    analysis_type: str,
    title_label: str,
    source_label: str,
    button_label: str,
    models: list[str],
) -> None:
    """渲染一种分析表单；文件仅解析文本，不进入公共知识库。"""

    default_model = (
        settings.OLLAMA_QWEN_MODEL if settings.OLLAMA_QWEN_MODEL in models else models[0]
    )
    form_key = f"medical_analysis_{analysis_type}"
    with st.form(form_key):
        title = st.text_input(title_label, key=f"{form_key}_title")
        model = st.selectbox(
            "分析模型",
            models,
            index=models.index(default_model),
            key=f"{form_key}_model",
        )
        source_text = st.text_area(
            source_label,
            height=260,
            placeholder="请删除姓名、身份证号、电话等不必要的身份信息后再提交。",
            key=f"{form_key}_text",
        )
        uploaded = st.file_uploader(
            "或上传 PDF、TXT、Markdown（与粘贴文本二选一）",
            type=["pdf", "txt", "md"],
            key=f"{form_key}_file",
        )
        submitted = st.form_submit_button(button_label, use_container_width=True)

    if not submitted:
        return
    try:
        with database_services() as services:
            analysis = services.medical_analyses.analyze(
                user_id,
                AnalysisRequest(
                    analysis_type=analysis_type,
                    title=title,
                    model=model,
                    source_text=source_text,
                    source_filename=uploaded.name if uploaded else None,
                    source_content=uploaded.getvalue() if uploaded else None,
                ),
            )
        st.session_state.latest_medical_analysis_id = str(analysis.id)
        st.success("处理完成，结果已保存到当前账号的历史记录。")
        st.markdown(analysis.result_markdown)
        st.download_button(
            "下载 Markdown 结果",
            analysis.result_markdown,
            file_name=f"{analysis.title}.md",
            mime="text/markdown",
            key=f"download_new_{analysis.id}",
        )
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        logger.exception("医学文档分析失败 user_id=%s type=%s", user_id, analysis_type)
        st.error(f"处理失败：{exc}")


def _render_analysis_history(user_id: uuid.UUID) -> None:
    try:
        with database_services() as services:
            analyses = services.medical_analyses.list_for_user(user_id)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"历史记录加载失败：{exc}")
        return

    if not analyses:
        st.caption("当前账号还没有病历整理或报告解读记录。")
        return

    type_labels = {RECORD_SUMMARY: "病历整理", REPORT_INTERPRETATION: "报告解读"}
    for analysis in analyses:
        with st.expander(
            f"{type_labels.get(analysis.analysis_type, analysis.analysis_type)} · {analysis.title} · "
            f"{analysis.created_at:%Y-%m-%d %H:%M}"
        ):
            if analysis.source_filename:
                st.caption(f"来源文件：{analysis.source_filename} · 模型：{analysis.model_name}")
            else:
                st.caption(f"来源：粘贴文本 · 模型：{analysis.model_name}")
            st.markdown(analysis.result_markdown)
            download_col, delete_col = st.columns([3, 1])
            with download_col:
                st.download_button(
                    "下载 Markdown",
                    analysis.result_markdown,
                    file_name=f"{analysis.title}.md",
                    mime="text/markdown",
                    key=f"download_analysis_{analysis.id}",
                )
            with delete_col:
                if st.button("删除记录", key=f"delete_analysis_{analysis.id}"):
                    st.session_state.confirm_delete_analysis_id = str(analysis.id)
                    st.rerun()
            if st.session_state.get("confirm_delete_analysis_id") == str(analysis.id):
                st.warning("将永久删除本次原始文本和分析结果，无法恢复。")
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    if st.button("确认永久删除", key=f"confirm_analysis_{analysis.id}"):
                        try:
                            with database_services() as services:
                                services.medical_analyses.delete(user_id, analysis.id)
                            st.session_state.pop("confirm_delete_analysis_id", None)
                            st.session_state.pop("latest_medical_analysis_id", None)
                            st.rerun()
                        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                            st.error(f"删除失败：{exc}")
                with cancel_col:
                    if st.button("取消", key=f"cancel_analysis_{analysis.id}"):
                        st.session_state.pop("confirm_delete_analysis_id", None)
                        st.rerun()


def _render_medical_analysis(user_id: str) -> None:
    render_page_header("clinical-note", "病历整理与报告解读", "整理就诊记录并通俗解释检查报告")
    st.info(
        "资料和结果只保存在当前账号下。系统负责提取、重组和通俗解释，不作诊断；"
        "扫描版 PDF 暂不支持 OCR。"
    )
    try:
        models = OllamaClient().list_models()
    except ApplicationError as exc:
        st.error(str(exc))
        return
    if not models:
        st.warning("Ollama 中没有可用模型，请先下载并启动模型。")
        return

    record_tab, report_tab, history_tab = st.tabs(["病历整理", "报告解读", "历史结果"])
    parsed_user_id = uuid.UUID(user_id)
    with record_tab:
        st.caption("把零散就诊记录整理为主诉、病史、用药、检查和时间线，不新增诊断。")
        _render_analysis_form(
            parsed_user_id,
            analysis_type=RECORD_SUMMARY,
            title_label="病历标题",
            source_label="粘贴原始病历文本",
            button_label="开始整理病历",
            models=models,
        )
    with report_tab:
        st.caption("提取报告中的数值、单位、参考范围和异常标记，并生成通俗说明。")
        _render_analysis_form(
            parsed_user_id,
            analysis_type=REPORT_INTERPRETATION,
            title_label="报告标题",
            source_label="粘贴检查或检验报告文本",
            button_label="开始解读报告",
            models=models,
        )
    with history_tab:
        _render_analysis_history(parsed_user_id)


def _render_medication_check_result(check) -> None:
    """展示一次确定性检查的输入快照与规则命中结果。"""

    st.subheader("结构化用药清单")
    medication_rows = []
    for item in check.medications_snapshot:
        dose = " ".join(filter(None, [item.get("dose_value"), item.get("dose_unit")]))
        medication_rows.append(
            {
                "药品": item.get("drug_name") or "未提供",
                "剂量": dose or "未提供",
                "频次": item.get("frequency") or "未提供",
                "途径": item.get("route") or "未提供",
                "备注": item.get("notes") or "",
            }
        )
    st.dataframe(medication_rows, use_container_width=True, hide_index=True)
    profile = check.profile_snapshot or {}
    if profile.get("used_for_check"):
        st.caption("本次检查已使用你授权的过敏史和慢性病信息。")
    else:
        st.warning("本次未使用健康档案：" + profile.get("reason", "未授权"))

    st.subheader("规则检查结果")
    st.caption(f"本次参与匹配的启用规则：{profile.get('active_rule_count', 0)} 条")
    if not check.findings:
        st.info("当前已配置规则没有命中。规则库可能未覆盖全部风险，这不代表这些药物一定可以安全合用。")
        return
    severity_labels = {
        "critical": "严重提醒",
        "high": "高风险提醒",
        "warning": "注意",
        "info": "信息待补充",
    }
    for finding in check.findings:
        severity = finding.get("severity", "info")
        heading = f"{severity_labels.get(severity, severity)}：{finding.get('title', '检查结果')}"
        if severity in {"critical", "high"}:
            st.error(heading)
        elif severity == "warning":
            st.warning(heading)
        else:
            st.info(heading)
        with st.container(border=True):
            st.write(finding.get("description", ""))
            st.write("建议：", finding.get("guidance", "请咨询医生或药师。"))
            if finding.get("matched_items"):
                st.caption("匹配项：" + "、".join(finding["matched_items"]))
            st.caption(
                "规则来源："
                + (finding.get("source_title") or "未提供")
                + (f" · 版本 {finding['source_version']}" if finding.get("source_version") else "")
            )
            if finding.get("source_url"):
                st.markdown(f"[查看规则原始来源]({finding['source_url']})")
    st.warning("检查结果用于发现需要核对的问题。不要仅根据本页面自行开始、停止或调整药物。")


def _render_medication_history(user_id: uuid.UUID) -> None:
    try:
        with database_services() as services:
            checks = services.medications.list_checks(user_id)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"用药检查历史加载失败：{exc}")
        return
    if not checks:
        st.caption("当前账号还没有用药检查记录。")
        return
    for check in checks:
        with st.expander(f"{check.created_at:%Y-%m-%d %H:%M} · {len(check.medications_snapshot)} 种药品"):
            _render_medication_check_result(check)
            if st.button("删除本次检查记录", key=f"delete_med_check_{check.id}"):
                st.session_state.confirm_delete_medication_check_id = str(check.id)
                st.rerun()
            if st.session_state.get("confirm_delete_medication_check_id") == str(check.id):
                st.warning("将永久删除本次输入和检查快照，当前用药清单不会被删除。")
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    if st.button("确认删除", key=f"confirm_med_check_{check.id}"):
                        try:
                            with database_services() as services:
                                services.medications.delete_check(user_id, check.id)
                            st.session_state.pop("confirm_delete_medication_check_id", None)
                            st.rerun()
                        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                            st.error(f"删除失败：{exc}")
                with cancel_col:
                    if st.button("取消", key=f"cancel_med_check_{check.id}"):
                        st.session_state.pop("confirm_delete_medication_check_id", None)
                        st.rerun()


def _render_medication_rule_admin(user_id: uuid.UUID) -> None:
    st.caption("临床规则只有在填写来源后才能启用；停用规则会保留既往检查快照。")
    type_labels = {
        "药物相互作用": "interaction",
        "疾病相关禁忌/注意": "contraindication",
        "过敏关联": "allergy",
    }
    severity_labels = {
        "一般信息": "info",
        "注意": "warning",
        "高风险": "high",
        "严重提醒": "critical",
    }
    with st.form("medication_rule_form", clear_on_submit=True):
        rule_type_label = st.selectbox("规则类型", list(type_labels))
        severity_label = st.selectbox("风险等级", list(severity_labels))
        medication_a = st.text_input("药品A（必填）")
        medication_a_aliases = st.text_input("药品A别名（逗号分隔）")
        medication_b = st.text_input("药品B（相互作用规则必填）")
        medication_b_aliases = st.text_input("药品B别名（逗号分隔）")
        condition_name = st.text_input("疾病或过敏项（禁忌/过敏规则必填）")
        condition_aliases = st.text_input("疾病或过敏项别名（逗号分隔）")
        title = st.text_input("规则标题")
        description = st.text_area("命中后的说明")
        guidance = st.text_area("处理建议")
        source_title = st.text_input("权威来源标题")
        source_url = st.text_input("来源链接（HTTP/HTTPS）")
        source_version = st.text_input("来源版本或发布日期（可选）")
        submitted = st.form_submit_button("保存并启用规则", use_container_width=True)
    if submitted:
        try:
            with database_services() as services:
                services.medications.create_rule(
                    user_id,
                    MedicationRuleInput(
                        rule_type=type_labels[rule_type_label],
                        medication_a=medication_a,
                        medication_b=medication_b or None,
                        condition_name=condition_name or None,
                        severity=severity_labels[severity_label],
                        title=title,
                        description=description,
                        guidance=guidance,
                        source_title=source_title,
                        source_url=source_url,
                        source_version=source_version or None,
                        medication_a_aliases=_split_health_items(medication_a_aliases),
                        medication_b_aliases=_split_health_items(medication_b_aliases),
                        condition_aliases=_split_health_items(condition_aliases),
                    ),
                )
            st.success("规则已保存并启用。")
            st.rerun()
        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
            st.error(f"规则保存失败：{exc}")

    try:
        with database_services() as services:
            rules = services.medications.list_rules(user_id, include_inactive=True)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"规则列表加载失败：{exc}")
        return
    st.subheader("规则库")
    if not rules:
        st.caption("尚未录入临床规则。系统仍会执行重复用药和信息完整性检查。")
        return
    for rule in rules:
        with st.container(border=True):
            st.write(f"{rule.title}　状态：{'启用' if rule.status == 'active' else '停用'}")
            st.caption(
                f"类型：{rule.rule_type} · 等级：{rule.severity} · "
                f"来源：{rule.source_title} {rule.source_version or ''}"
            )
            st.write(rule.description)
            st.markdown(f"[查看来源]({rule.source_url})")
            if rule.status == "active" and st.button("停用规则", key=f"disable_rule_{rule.id}"):
                try:
                    with database_services() as services:
                        services.medications.deactivate_rule(user_id, rule.id)
                    st.rerun()
                except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                    st.error(f"停用失败：{exc}")


def _render_medication_workspace(user_id: str, is_admin: bool) -> None:
    render_page_header("pill", "用药信息与规则检查", "保存用药清单并执行可追溯规则检查")
    st.info(
        "大模型只负责从自然语言中提取药品、剂量和频次；风险结论来自可追溯的确定性规则。"
        "系统不能证明用药安全，也不能替代医生或药师。"
    )
    try:
        models = OllamaClient().list_models()
    except ApplicationError as exc:
        st.error(str(exc))
        return
    if not models:
        st.warning("Ollama 中没有可用模型，请先下载并启动模型。")
        return
    parsed_user_id = uuid.UUID(user_id)
    tabs = ["保存并检查", "检查历史"] + (["规则管理"] if is_admin else [])
    rendered_tabs = st.tabs(tabs)
    with rendered_tabs[0]:
        st.caption("请按药盒或处方填写药名、单次剂量、频次和给药途径。")
        with st.form("medication_check_form"):
            default_model = (
                settings.OLLAMA_QWEN_MODEL
                if settings.OLLAMA_QWEN_MODEL in models
                else models[0]
            )
            model = st.selectbox("信息提取模型", models, index=models.index(default_model))
            medication_text = st.text_area(
                "当前正在使用的药物",
                height=220,
                placeholder="例如：药品名称、每次剂量、每天几次、口服/外用等。",
            )
            submitted = st.form_submit_button("保存清单并执行规则检查", use_container_width=True)
        if submitted:
            try:
                with database_services() as services:
                    check = services.medications.save_and_check(
                        parsed_user_id, medication_text, model
                    )
                st.success("当前用药清单已保存，规则检查完成。")
                _render_medication_check_result(check)
            except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                logger.exception("用药规则检查失败 user_id=%s", user_id)
                st.error(f"检查失败：{exc}")
    with rendered_tabs[1]:
        _render_medication_history(parsed_user_id)
    if is_admin:
        with rendered_tabs[2]:
            _render_medication_rule_admin(parsed_user_id)


def _memory_category_label(category: str) -> str:
    return {
        "health_fact": "健康事实",
        "preference": "交互偏好",
        "personal_context": "个人背景",
        "other": "其他",
        "conversation_summary": "对话摘要",
    }.get(category, category)


def _render_memory_records(user_id: uuid.UUID, memory_type: str) -> None:
    try:
        with database_services() as services:
            records = services.memories.list_for_user(user_id, memory_type)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"记忆列表加载失败：{exc}")
        return
    if not records:
        st.caption("当前没有此类记忆。")
        return
    for record in records:
        confirmation = "待确认" if record.confirmation_status == "pending" else "已确认"
        status = "启用" if record.status == "active" else "已停用"
        with st.container(border=True):
            st.write(record.content)
            st.caption(
                f"{_memory_category_label(record.category)} · {confirmation} · {status} · "
                f"向量状态：{record.vector_status} · {record.created_at:%Y-%m-%d %H:%M}"
            )
            action_columns = st.columns(3)
            if record.confirmation_status == "pending":
                with action_columns[0]:
                    if st.button("确认保存", key=f"confirm_memory_{record.id}"):
                        try:
                            with database_services() as services:
                                services.memories.confirm(user_id, record.id)
                            st.rerun()
                        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                            st.error(f"确认失败：{exc}")
            elif record.status == "active":
                with action_columns[0]:
                    if st.button("停用召回", key=f"disable_memory_{record.id}"):
                        try:
                            with database_services() as services:
                                services.memories.disable(user_id, record.id)
                            st.rerun()
                        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                            st.error(f"停用失败：{exc}")
            with action_columns[1]:
                if st.button("删除记忆", key=f"request_delete_memory_{record.id}"):
                    st.session_state.confirm_delete_memory_id = str(record.id)
                    st.rerun()
            if st.session_state.get("confirm_delete_memory_id") == str(record.id):
                st.warning("将永久删除这条记忆及其向量索引。")
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    if st.button("确认永久删除", key=f"delete_memory_{record.id}"):
                        try:
                            with database_services() as services:
                                services.memories.delete(user_id, record.id)
                            st.session_state.pop("confirm_delete_memory_id", None)
                            st.rerun()
                        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                            st.error(f"删除失败：{exc}")
                with cancel_col:
                    if st.button("取消", key=f"cancel_delete_memory_{record.id}"):
                        st.session_state.pop("confirm_delete_memory_id", None)
                        st.rerun()


def _memory_conversation_options(user_id: uuid.UUID):
    with database_services() as services:
        conversations = list(services.conversations.list_for_user(user_id, limit=100))
    return conversations


def _render_memory_workspace(user_id: str) -> None:
    render_page_header("brain", "长期记忆", "查看、确认和管理语义记忆与情景记忆")
    st.info(
        "语义记忆保存用户确认的长期事实或偏好；情景记忆保存一次对话的客观摘要。"
        "两类记忆均只属于当前账号，可停用或删除，也不能作为权威医学证据。"
    )
    parsed_user_id = uuid.UUID(user_id)
    try:
        conversations = _memory_conversation_options(parsed_user_id)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        st.error(f"会话列表加载失败：{exc}")
        return
    try:
        models = OllamaClient().list_models()
    except ApplicationError:
        models = []
    default_model = (
        settings.OLLAMA_QWEN_MODEL
        if settings.OLLAMA_QWEN_MODEL in models
        else models[0]
        if models
        else None
    )
    conversation_by_id = {str(item.id): item for item in conversations}
    semantic_tab, episodic_tab, recall_tab = st.tabs(["语义记忆", "情景记忆", "召回测试"])

    with semantic_tab:
        st.subheader("手动添加已确认事实")
        category_labels = {
            "健康事实": "health_fact",
            "交互偏好": "preference",
            "个人背景": "personal_context",
            "其他": "other",
        }
        with st.form("manual_semantic_memory", clear_on_submit=True):
            category_label = st.selectbox("分类", list(category_labels))
            content = st.text_area(
                "记忆内容",
                placeholder="例如：我偏好简洁、分点的回答。请只填写希望系统长期记住的信息。",
            )
            confirmed = st.checkbox("我确认保存这条长期记忆", value=False)
            submitted = st.form_submit_button("保存语义记忆", use_container_width=True)
        if submitted:
            if not confirmed:
                st.error("请先确认保存这条长期记忆。")
            else:
                try:
                    with database_services() as services:
                        services.memories.add_semantic(
                            parsed_user_id, content, category_labels[category_label]
                        )
                    st.success("语义记忆已保存。")
                    st.rerun()
                except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                    st.error(f"保存失败：{exc}")

        st.subheader("从对话提取候选")
        st.caption("只读取用户消息。提取结果处于待确认状态，确认前不会参与问答召回。")
        if not conversations:
            st.caption("当前没有可用对话。")
        elif not models:
            st.warning("Ollama不可用，暂时只能手动添加语义记忆。")
        else:
            selected_id = st.selectbox(
                "选择对话",
                list(conversation_by_id),
                format_func=lambda item: conversation_by_id[item].title or item,
                key="semantic_memory_conversation",
            )
            semantic_model = st.selectbox(
                "候选提取模型", models, index=models.index(default_model), key="semantic_memory_model"
            )
            if st.button("提取待确认记忆", use_container_width=True):
                try:
                    with database_services() as services:
                        candidates = services.memories.extract_semantic_candidates(
                            parsed_user_id, uuid.UUID(selected_id), semantic_model
                        )
                    if candidates:
                        st.success(f"生成 {len(candidates)} 条候选，请在下方逐条确认。")
                        st.rerun()
                    else:
                        st.info("该对话没有提取到适合作为长期记忆的稳定事实。")
                except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                    st.error(f"候选提取失败：{exc}")
        st.subheader("语义记忆列表")
        _render_memory_records(parsed_user_id, "semantic")

    with episodic_tab:
        st.caption("用户主动选择对话后才会生成摘要，不会自动记录所有会话。")
        if not conversations:
            st.caption("当前没有可用对话。")
        elif not models:
            st.warning("Ollama不可用，暂时不能生成情景摘要。")
        else:
            episode_conversation_id = st.selectbox(
                "选择要记住的对话",
                list(conversation_by_id),
                format_func=lambda item: conversation_by_id[item].title or item,
                key="episode_memory_conversation",
            )
            episode_model = st.selectbox(
                "摘要模型", models, index=models.index(default_model), key="episode_memory_model"
            )
            if st.button("生成并保存情景记忆", use_container_width=True):
                try:
                    with database_services() as services:
                        services.memories.create_episode(
                            parsed_user_id, uuid.UUID(episode_conversation_id), episode_model
                        )
                    st.success("情景记忆已生成。")
                    st.rerun()
                except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                    st.error(f"情景记忆生成失败：{exc}")
        st.subheader("情景记忆列表")
        _render_memory_records(parsed_user_id, "episodic")

    with recall_tab:
        if settings.MEMORY_VECTOR_ENABLED:
            if st.button("重建我的记忆向量索引", use_container_width=True):
                try:
                    with database_services() as services:
                        result = services.memories.reindex_user(parsed_user_id)
                    st.success(
                        f"向量重建完成：选择 {result.selected}，成功 {result.indexed}，失败 {result.failed}。"
                    )
                except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                    st.error(f"向量重建失败：{exc}")
        query = st.text_input("输入一句问题，查看长期记忆召回结果", key="memory_recall_query")
        if st.button("测试召回", use_container_width=True):
            try:
                with database_services() as services:
                    recalled = services.memories.recall(parsed_user_id, query)
                if not recalled:
                    st.info("没有召回相关记忆。")
                for item in recalled:
                    with st.container(border=True):
                        st.write(item.content)
                        st.caption(
                            f"{item.memory_type} · {_memory_category_label(item.category)} · "
                            f"通道：{item.retrieval_channel} · 分数：{item.score:.4f}"
                        )
            except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                st.error(f"召回失败：{exc}")


def _render_sidebar_account(is_admin: bool, username: str) -> None:
    """在侧栏展示当前账号并提供退出入口。"""

    with st.sidebar:
        st.divider()
        render_user_card(username, is_admin)
        if st.button("退出登录", key="logout", use_container_width=True):
            st.session_state.clear()
            st.rerun()


def main(is_admin: bool, usname: str, user_id: str) -> None:
    """Streamlit 主界面入口；业务执行统一委托给 ``ChatService``。"""

    apply_theme()
    page_labels = {
        "智能问答": "新建会话",
        "病历与报告": "病历整理",
        "用药检查": "用药指导",
        "个人健康档案": "个人健康档案",
        "长期记忆": "长期记忆",
        "医学资料管理": "医学资料管理",
    }
    with st.sidebar:
        render_brand()
        st.markdown('<div class="med-nav-caption">工作区</div>', unsafe_allow_html=True)
        page = st.radio(
            "工作区",
            list(page_labels),
            format_func=page_labels.get,
            key="workspace_page",
            label_visibility="collapsed",
        )

    if page == "个人健康档案":
        _render_sidebar_account(is_admin, usname)
        _render_health_profile(user_id)
        return
    if page == "病历与报告":
        _render_sidebar_account(is_admin, usname)
        _render_medical_analysis(user_id)
        return
    if page == "用药检查":
        _render_sidebar_account(is_admin, usname)
        _render_medication_workspace(user_id, is_admin)
        return
    if page == "长期记忆":
        _render_sidebar_account(is_admin, usname)
        _render_memory_workspace(user_id)
        return
    if page == "医学资料管理":
        _render_sidebar_account(is_admin, usname)
        _render_document_management(user_id, is_admin)
        return

    render_page_header("stethoscope", "个人医疗助理", "结合可信知识、个人档案与长期记忆提供健康信息服务")

    try:
        chat_service = get_chat_service()
    except ApplicationError as exc:
        st.error(str(exc))
        st.stop()

    try:
        _load_conversation_state(user_id)
    except (ApplicationError, SQLAlchemyError, ValueError) as exc:
        logger.exception("加载用户会话失败 user_id=%s", user_id)
        st.error(f"无法加载当前用户的对话：{exc}")
        st.stop()

    with st.sidebar:
        st.markdown('<div class="med-nav-caption">对话</div>', unsafe_allow_html=True)
        if st.button("＋ 新建对话", type="primary", use_container_width=True):
            try:
                with database_services() as services:
                    conversation = services.conversations.create(
                        uuid.UUID(user_id),
                        f"对话窗口 {len(st.session_state.conversation_ids) + 1}",
                    )
                conversation_id = str(conversation.id)
                st.session_state.conversation_ids.append(conversation_id)
                st.session_state.conversation_titles.append(conversation.title)
                st.session_state.messages.append([])
                st.session_state.conversation_selector = conversation_id
                st.rerun()
            except (ApplicationError, SQLAlchemyError, ValueError) as exc:
                st.error(f"新建对话失败：{exc}")

        title_by_id = dict(
            zip(st.session_state.conversation_ids, st.session_state.conversation_titles)
        )
        selected_conversation_id = st.selectbox(
            "历史记录",
            st.session_state.conversation_ids,
            format_func=lambda item: title_by_id[item],
            key="conversation_selector",
        )
        active_window_index = st.session_state.conversation_ids.index(selected_conversation_id)

        if notice := st.session_state.pop("conversation_delete_notice", None):
            st.success(notice)
        if error := st.session_state.pop("conversation_delete_error", None):
            st.error(error)

        if st.button(
            "清空当前对话",
            key=f"request_delete_{selected_conversation_id}",
            use_container_width=True,
        ):
            st.session_state.confirm_delete_conversation_id = selected_conversation_id
            st.rerun()

        if st.session_state.get("confirm_delete_conversation_id") == selected_conversation_id:
            st.warning("将永久删除该对话及全部消息，无法恢复。")
            confirm_col, cancel_col = st.columns(2)
            with confirm_col:
                st.button(
                    "确认删除",
                    key=f"confirm_delete_{selected_conversation_id}",
                    on_click=_delete_conversation_callback,
                    args=(user_id, selected_conversation_id),
                    use_container_width=True,
                )
            with cancel_col:
                st.button(
                    "取消",
                    key=f"cancel_delete_{selected_conversation_id}",
                    on_click=_cancel_conversation_delete,
                    use_container_width=True,
                )

        with st.expander("模型与调试设置", expanded=False):
            try:
                available_models = chat_service.list_models()
            except ApplicationError as exc:
                st.error(str(exc))
                st.stop()
            if not available_models:
                st.warning("Ollama 中没有已下载的模型，请先运行 ollama pull 下载模型。")
                st.stop()

            preferred_model = settings.OLLAMA_QWEN_MODEL
            choice = st.selectbox(
                label="大语言模型",
                options=available_models,
                index=available_models.index(preferred_model) if preferred_model in available_models else 0,
            )

            show_ent = show_int = show_prompt = show_context = False
            if is_admin:
                show_ent = st.checkbox("实体识别结果")
                show_int = st.checkbox("意图识别结果")
                show_prompt = st.checkbox("检索过程")
                show_context = st.checkbox("多轮上下文")
                st.markdown("[打开 Neo4j 知识图谱](http://127.0.0.1:7474/)")
        st.caption("AI 生成内容可能存在误差，请结合医生意见判断。")

    _render_sidebar_account(is_admin, usname)

    current_messages = st.session_state.messages[active_window_index]
    if not current_messages:
        render_chat_welcome(usname)
    for message in current_messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant":
                _render_citation_warning(message.get("citation_audit"))
                if message.get("citations") or message.get("prompt"):
                    with st.expander("回答依据与来源"):
                        _render_citations(message.get("citations", []), message.get("prompt", ""))
                if show_ent:
                    with st.expander("实体识别结果"):
                        st.write(message.get("ent", ""))
                if show_int:
                    with st.expander("意图识别结果"):
                        st.write(message.get("yitu", ""))
                if show_prompt:
                    with st.expander("检索调试信息"):
                        st.write("Agent工作流：", message.get("workflow_path", []))
                        st.write("选择工具：", message.get("selected_tools", []))
                        st.write("工具调用：", message.get("tool_calls", []))
                        st.write("检索通道状态：", message.get("retrieval_status", {}))
                        st.write("引用校验：", message.get("citation_audit", {}))
                if show_context:
                    with st.expander("多轮上下文结果"):
                        st.write(f"独立问题：{message.get('resolved_query') or '本轮问题无需改写'}")
                        st.write(f"使用历史消息：{message.get('history_message_count', 0)} 条")

    if query := st.chat_input(
        "请描述您的医疗问题（Shift+Enter 换行）",
        key=f"chat_input_{active_window_index}",
    ):
        try:
            with database_services() as services:
                stored_history = services.conversations.history(
                    uuid.UUID(user_id),
                    uuid.UUID(selected_conversation_id),
                    limit=settings.HISTORY_MAX_MESSAGES,
                )
                history = tuple(
                    HistoryMessage(role=item.role, content=item.content)
                    for item in stored_history
                    if item.role in {"user", "assistant"}
                )
                services.conversations.append_message(
                    uuid.UUID(user_id),
                    uuid.UUID(selected_conversation_id),
                    "user",
                    query,
                    model_name=choice,
                )
        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
            st.error(f"消息保存失败，未开始问答：{exc}")
            return
        current_messages.append({"role": "user", "content": query})
        with st.chat_message("user"):
            st.markdown(query)

        response_placeholder = st.empty()
        response_placeholder.text("正在进行意图识别和知识检索...")

        try:
            prepared = chat_service.prepare(
                ChatRequest(
                    query=query,
                    model=choice,
                    user_id=user_id,
                    session_id=selected_conversation_id,
                    history=history,
                )
            )
            response_placeholder.empty()
            answer_start = time.perf_counter()
            answer_parts: list[str] = []
            for chunk in chat_service.stream_answer(prepared):
                answer_parts.append(chunk)
                response_placeholder.markdown("".join(answer_parts))
            response = chat_service.response_from_stream(
                prepared,
                "".join(answer_parts),
                time.perf_counter() - answer_start,
            )
        except (ApplicationError, ValueError) as exc:
            response_placeholder.empty()
            st.error(str(exc))
            return

        response_placeholder.empty()
        intent_text = "、".join(response.intents)
        knowledge_text = PromptService.display_text(response.evidence)
        citation_items = [asdict(item) for item in response.evidence if item.citation_id]
        citation_audit = asdict(response.citation_audit)
        tool_calls = [asdict(item) for item in response.tool_calls]
        with st.chat_message("assistant"):
            st.markdown(response.answer)
            _render_citation_warning(citation_audit)
            if citation_items or knowledge_text:
                with st.expander("回答依据与来源"):
                    _render_citations(citation_items, knowledge_text)
            if show_ent:
                with st.expander("实体识别结果"):
                    st.write(str(response.entities))
            if show_int:
                with st.expander("意图识别结果"):
                    st.write(intent_text)
            if show_prompt:
                with st.expander("检索调试信息"):
                    st.write("Agent工作流：", response.workflow_path)
                    st.write("选择工具：", response.selected_tools)
                    st.write("工具调用：", tool_calls)
                    st.write("检索通道状态：", response.retrieval_status)
                    st.write("引用校验：", citation_audit)
            if show_context:
                with st.expander("多轮上下文结果"):
                    st.write(f"独立问题：{response.resolved_query}")
                    st.write(f"使用历史消息：{response.history_message_count} 条")

        current_messages.append(
            {
                "role": "assistant",
                "content": response.answer,
                "yitu": intent_text,
                "prompt": knowledge_text,
                "ent": str(response.entities),
                "trace_id": response.trace_id,
                "timings": response.timings.__dict__,
                "resolved_query": response.resolved_query,
                "history_message_count": response.history_message_count,
                "retrieval_status": response.retrieval_status,
                "selected_tools": list(response.selected_tools),
                "tool_calls": tool_calls,
                "workflow_path": list(response.workflow_path),
                "citations": citation_items,
                "citation_audit": citation_audit,
            }
        )

        try:
            with database_services() as services:
                services.conversations.append_message(
                    uuid.UUID(user_id),
                    uuid.UUID(selected_conversation_id),
                    "assistant",
                    response.answer,
                    model_name=choice,
                    trace_id=response.trace_id,
                    metadata={
                        "intents": list(response.intents),
                        "entities": response.entities,
                        "knowledge_text": knowledge_text,
                        "timings": response.timings.__dict__,
                        "resolved_query": response.resolved_query,
                        "history_message_count": response.history_message_count,
                        "retrieval_status": response.retrieval_status,
                        "selected_tools": list(response.selected_tools),
                        "tool_calls": tool_calls,
                        "workflow_path": list(response.workflow_path),
                        "citations": citation_items,
                        "citation_audit": citation_audit,
                    },
                )
        except (ApplicationError, SQLAlchemyError, ValueError) as exc:
            logger.exception(
                "保存助手回答失败 user_id=%s conversation_id=%s",
                user_id,
                selected_conversation_id,
            )
            st.warning(f"回答已经生成，但未能保存到历史记录：{exc}")

    st.session_state.messages[active_window_index] = current_messages

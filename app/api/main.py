"""HTTP API 入口。

运行：``uvicorn app.api.main:app --host 127.0.0.1 --port 8000``
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.exceptions import ApplicationError
from app.dependencies import get_container
from app.schemas.chat import ChatRequest, HistoryMessage
from config import settings

app = FastAPI(title="医疗智能问答后端", version="2.0.0")


class HistoryMessageBody(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class ChatRequestBody(BaseModel):
    query: str = Field(min_length=1)
    model: str = Field(default=settings.OLLAMA_QWEN_MODEL, min_length=1)
    user_id: str = Field(default="anonymous", min_length=1)
    session_id: str = Field(default="default", min_length=1)
    history: list[HistoryMessageBody] = Field(default_factory=list)

    def to_domain(self) -> ChatRequest:
        return ChatRequest(
            query=self.query,
            model=self.model,
            # HTTP接口尚未接入Bearer令牌，不能信任调用方自报的user_id。
            # 匿名请求只允许检索审核通过的公共资料；Streamlit登录链路会传入可信user_id。
            user_id="anonymous",
            session_id=self.session_id,
            history=tuple(HistoryMessage(role=item.role, content=item.content) for item in self.history),
        )


def _service():
    try:
        return get_container().chat_service
    except ApplicationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _public_response(response) -> dict:
    """过滤仅供内部调试/评测使用的原始意图文本和完整 Prompt。"""

    payload = response.to_dict()
    payload.pop("raw_intent", None)
    payload.pop("prompt", None)
    return payload


@app.get("/health")
def health() -> dict:
    try:
        return get_container().health(settings.OLLAMA_QWEN_MODEL)
    except ApplicationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/chat")
def chat(body: ChatRequestBody) -> dict:
    try:
        return _public_response(_service().chat(body.to_domain()))
    except ApplicationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/chat/stream")
def stream_chat(body: ChatRequestBody) -> StreamingResponse:
    service = _service()
    try:
        prepared = service.prepare(body.to_domain())
    except ApplicationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    def events():
        metadata = {
            "event": "metadata",
            "data": {
                "trace_id": prepared.trace_id,
                "intents": prepared.intents,
                "entities": prepared.entities,
                "evidence": [asdict(item) for item in prepared.evidence],
                "selected_tools": prepared.selected_tools,
                "tool_calls": [asdict(item) for item in prepared.tool_calls],
                "workflow_path": prepared.workflow_path,
            },
        }
        yield f"data: {json.dumps(metadata, ensure_ascii=False)}\n\n"
        answer_parts: list[str] = []
        start = time.perf_counter()
        try:
            for chunk in service.stream_answer(prepared):
                answer_parts.append(chunk)
                payload = {"event": "delta", "data": chunk}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            response = service.response_from_stream(
                prepared,
                "".join(answer_parts),
                time.perf_counter() - start,
            )
            done = {"event": "done", "data": _public_response(response)}
            yield f"data: {json.dumps(done, ensure_ascii=False)}\n\n"
        except ApplicationError as exc:
            error = {"event": "error", "data": {"message": str(exc), "trace_id": prepared.trace_id}}
            yield f"data: {json.dumps(error, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")

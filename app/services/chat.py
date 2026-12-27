from __future__ import annotations#启用 postponed annotations，减少类型注解运行时解析问题。

import json#导入 `json`，用于拼 SSE data。
import logging#导入 `logging`，用于记录工具派发失败。

from sqlalchemy.orm import Session#导入数据库 Session 类型。
#导入 harness、配置、用户实体、DTO 和 AI 客户端。
from app.agents.harness import MindBridgeAgentHarness
from app.core.config import Settings
from app.models.entities import UserAccount
from app.schemas.dtos import ChatRequest, ChatStreamEvent
from app.services.ai import AiClient


logger = logging.getLogger(__name__)#创建当前模块 logger。


class ChatService:
    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings
        self.ai = AiClient(settings)
        # harness 负责业务编排；ChatService 只关心 SSE 流式输出和最终落库。
        self.agent_harness = MindBridgeAgentHarness(db, settings)
#定义异步生成器 `stream_chat`。
    async def stream_chat(self, user: UserAccount, request: ChatRequest):
        # 先完整跑一轮 Agent，拿到最终 prompt、报告和工具计划，再开始向前端流式输出。
        outcome = self.agent_harness.run(user, request)#调用 harness，得到 session、prompt、报告、工具计划等结果。
        #先发送 `meta` SSE，告诉前端本轮 sessionId。
        yield sse("meta", ChatStreamEvent(type="meta", sessionId=outcome.session.public_id).model_dump(by_alias=True))
        assistant = []#创建列表，用来收集模型生成的 token。
        async for token in self.ai.stream(outcome.response_messages):#调用 AI 流式接口，逐段接收 token。
            assistant.append(token)
            yield sse("token", ChatStreamEvent(type="token", sessionId=outcome.session.public_id, content=token).model_dump())
        if assistant:
            # 只在模型确实产生内容后保存助手消息，避免空回复污染会话历史。
            self.agent_harness.save_assistant_message(user, outcome.session, "".join(assistant))
        try:
            # 工具派发放在回复之后，失败只记日志，不阻塞学生端看到支持性回应。
            await self.agent_harness.dispatch_tools(outcome.tool_plan)
        except Exception as exc:
            logger.warning(
                "Post-response tool dispatch failed for session=%s report_id=%s: %s",
                outcome.session.public_id,
                outcome.report_id,
                exc,
                exc_info=True,
            )
        yield sse("done", ChatStreamEvent(type="done", sessionId=outcome.session.public_id).model_dump())


def sse(event: str, data: dict) -> str:
    # 标准 SSE 文本格式：event 行声明类型，data 行携带 JSON。
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"

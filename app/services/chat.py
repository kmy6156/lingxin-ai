from __future__ import annotations#启用 postponed annotations，减少类型注解运行时解析问题。

import json#导入 `json`，用于拼 SSE data。
import logging#导入 `logging`，用于记录工具派发失败。

from sqlalchemy.orm import Session#导入数据库 Session 类型。
#导入 harness、配置、用户实体、DTO 和 AI 客户端。
from app.agents.harness import MindBridgeAgentHarness  # 逐行注释：从 app.agents.harness 导入当前文件需要的对象。
from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.models.entities import UserAccount  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。
from app.schemas.dtos import ChatRequest, ChatStreamEvent  # 逐行注释：从 app.schemas.dtos 导入当前文件需要的对象。
from app.services.ai import AiClient  # 逐行注释：从 app.services.ai 导入当前文件需要的对象。


logger = logging.getLogger(__name__)#创建当前模块 logger。


class ChatService:  # 逐行注释：定义 ChatService 类。
    def __init__(self, db: Session, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。
        self.ai = AiClient(settings)  # 逐行注释：设置或更新 ai 的值。
        # harness 负责业务编排；ChatService 只关心 SSE 流式输出和最终落库。
        self.agent_harness = MindBridgeAgentHarness(db, settings)  # 逐行注释：设置或更新 agent_harness 的值。
#定义异步生成器 `stream_chat`。
    async def stream_chat(self, user: UserAccount, request: ChatRequest):  # 逐行注释：定义异步函数 stream_chat。
        # 先完整跑一轮 Agent，拿到最终 prompt、报告和工具计划，再开始向前端流式输出。
        outcome = self.agent_harness.run(user, request)#调用 harness，得到 session、prompt、报告、工具计划等结果。
        #先发送 `meta` SSE，告诉前端本轮 sessionId。
        yield sse("meta", ChatStreamEvent(type="meta", sessionId=outcome.session.public_id).model_dump(by_alias=True))  # 逐行注释：向调用方产出一段结果。
        assistant = []#创建列表，用来收集模型生成的 token。
        async for token in self.ai.stream(outcome.response_messages):#调用 AI 流式接口，逐段接收 token。
            assistant.append(token)  # 逐行注释：调用 append 完成当前操作。
            yield sse("token", ChatStreamEvent(type="token", sessionId=outcome.session.public_id, content=token).model_dump())  # 逐行注释：向调用方产出一段结果。
        if assistant:  # 逐行注释：满足条件时进入该分支。
            # 只在模型确实产生内容后保存助手消息，避免空回复污染会话历史。
            self.agent_harness.save_assistant_message(user, outcome.session, "".join(assistant))  # 逐行注释：调用当前对象的方法完成处理。
        try:  # 逐行注释：开始捕获可能出现的异常。
            # 工具派发放在回复之后，失败只记日志，不阻塞学生端看到支持性回应。
            await self.agent_harness.dispatch_tools(outcome.tool_plan)  # 逐行注释：等待异步操作完成。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            logger.warning(  # 逐行注释：记录当前运行状态或异常信息。
                "Post-response tool dispatch failed for session=%s report_id=%s: %s",  # 逐行注释：设置或更新 "Post 的值。
                outcome.session.public_id,  # 逐行注释：提供当前集合或参数中的一个元素。
                outcome.report_id,  # 逐行注释：提供当前集合或参数中的一个元素。
                exc,  # 逐行注释：提供当前集合或参数中的一个元素。
                exc_info=True,  # 逐行注释：设置或更新 exc_info 的值。
            )  # 逐行注释：结束当前多行表达式。
        yield sse("done", ChatStreamEvent(type="done", sessionId=outcome.session.public_id).model_dump())  # 逐行注释：向调用方产出一段结果。


def sse(event: str, data: dict) -> str:  # 逐行注释：定义函数 sse。
    # 标准 SSE 文本格式：event 行声明类型，data 行携带 JSON。
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"  # 逐行注释：返回当前计算结果。

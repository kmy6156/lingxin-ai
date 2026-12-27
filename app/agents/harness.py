from __future__ import annotations  #启用延迟注解。

import uuid#导入 `uuid`，用于创建公开 session id。
from dataclasses import dataclass#导入 `dataclass`，用于定义轻量结果对象。

from sqlalchemy.orm import Session#导入数据库 Session 类型。
#导入 runtime 工厂、AgentStep、枚举、ORM 实体、DTO、评估结果、检索结果、MCP client、Redis 记忆、
# 隐私脱敏、工具队列和 trace 服务。

from app.agents.factory import create_agent_runtime
from app.agents.runtime import AgentStep
from app.core.config import Settings
from app.core.enums import IntentType, MessageRole
from app.models.entities import ChatMessage, ChatSession, PsychologicalReport, UserAccount
from app.schemas.dtos import AiMessage, ChatRequest
from app.services import trace
from app.services.assessment import PsychologyAssessment
from app.services.knowledge import SearchResult
from app.services.mcp_client import MindBridgeMcpToolClient
from app.services.memory import RedisShortTermMemoryStore
from app.services.privacy import PrivacySanitizer
from app.services.tool_queue import ToolQueueService
from app.services.trace import AgentTraceService

#定义工具计划类。
@dataclass
class AgentToolPlan:
    # Agent 运行结束后产生的后台工具计划；真正执行发生在回复完成之后。
    report_id: int | None
    risk_level: str | None

    @property
    def requires_tools(self) -> bool:
        return self.report_id is not None

#声明 harness 返回对象。
@dataclass
class AgentHarnessOutcome:
    session: ChatSession                      #保存当前会话。  
    original_input: str#保存用户原始输入。
    model_input: str#保存脱敏后的模型输入。
    intent: IntentType#保存分类后的意图。
    risk_level: str | None#保存报告风险等级。
    assessment: PsychologyAssessment | None#保存心理评估结果。
    response_messages: list[AiMessage]#保存最终要传给模型的 messages。
    agent_steps: list[AgentStep]#保存 Agent 执行步骤。
    retrieved_knowledge: list[SearchResult]#保存 RAG 检索结果。
    report_id: int | None#保存报告 id。
    tool_plan: AgentToolPlan#保存工具计划。
    trace_id: int | None#保存 trace id。


class MindBridgeAgentHarness:
    """Runtime harness for one 聆心AI agent turn.

    The harness owns business orchestration around the agent runtime. HTTP/SSE
    code can stay thin while this class manages input preparation, persistence,
    risk report creation, tool planning, and trace data.
    """

    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings
        self.privacy = PrivacySanitizer()#创建隐私脱敏器。
        self.memory = RedisShortTermMemoryStore(settings)#创建 Redis 短期记忆存储。

    def run(self, user: UserAccount, request: ChatRequest) -> AgentHarnessOutcome:
        # 单轮入口：脱敏输入、解析会话、运行 Agent、保存用户消息、生成报告和 trace。
        original_input = request.message.strip()#去掉用户输入首尾空白，得到原文。
        model_input = self.privacy.sanitize(original_input)#对原文做手机号、邮箱、身份证等脱敏，得到模型输入。
        session = self._resolve_session(user, request.sessionId, original_input)#解析或创建会话。
        agent_run = create_agent_runtime(self.db, self.settings).run(user, session, original_input, model_input)#创建 runtime 并运行多 Agent。
        # 用户原文完整落 MySQL；模型侧使用脱敏后的 model_input。
        self.save_message(user, session, MessageRole.USER, original_input)

        report = self._create_report(user, session, original_input, agent_run)
        risk_level = report.risk_level if report is not None else None
        trace = AgentTraceService(self.db).save_run(#保存 Agent trace，包括原文、脱敏文本、记忆摘要、Agent 结果和 report id。
            user=user,
            session=session,
            original_input=original_input,
            sanitized_input=model_input,
            memory_brief=agent_run.memory_brief,
            agent_run=agent_run,
            report_id=report.id if report is not None else None,
        )
        tool_plan = AgentToolPlan(report_id=report.id if report is not None else None, risk_level=risk_level)
        return AgentHarnessOutcome(#把本轮所有关键结果包装成 `AgentHarnessOutcome` 返回给 `ChatService`。
            session=session,
            original_input=original_input,
            model_input=model_input,
            intent=agent_run.intent,
            risk_level=risk_level,
            assessment=agent_run.assessment,
            response_messages=agent_run.response_messages,
            agent_steps=agent_run.steps,
            retrieved_knowledge=agent_run.retrieved_knowledge,
            report_id=report.id if report is not None else None,
            tool_plan=tool_plan,
            trace_id=trace.id,
        )

    def save_assistant_message(self, user: UserAccount, session: ChatSession, content: str) -> None:
        self.save_message(user, session, MessageRole.ASSISTANT, content)

    #派发工具。无报告返回空；启用队列则入队；关闭队列则通过 MCP 同步执行。
    async def dispatch_tools(self, tool_plan: AgentToolPlan) -> list[str]:
        # 默认走异步队列；关闭队列时才同步调用 MCP 工具链。
        if tool_plan.report_id is None:
            return []
        if self.settings.tool_queue_enabled:
            ToolQueueService(self.db, self.settings).enqueue_report(tool_plan.report_id, tool_plan.risk_level)
            return ["queued"]
        return await MindBridgeMcpToolClient(self.settings).handle_report(tool_plan.report_id, tool_plan.risk_level)

    #保存一条消息到 MySQL，刷新会话更新时间，提交事务，再追加 Redis 记忆。
    def save_message(self, user: UserAccount, session: ChatSession, role: MessageRole, content: str) -> None:
        # MySQL 保存完整消息，Redis 保存脱敏短期记忆。
        self.db.add(ChatMessage(user_id=user.id, session_id=session.id, role=role.value, content=content))
        session.touch()
        self.db.add(session)
        self.db.commit()
        self.memory.append(session.public_id, role.value, content)

    #解析会话。传了 sessionId 就校验属于当前用户；没传就创建新会话。
    def _resolve_session(self, user: UserAccount, public_id: str | None, text: str) -> ChatSession:
        # 前端传 sessionId 时续聊；不传则创建一个新的公开会话 id。
        if public_id:
            session = self.db.query(ChatSession).filter(ChatSession.public_id == public_id, ChatSession.user_id == user.id).first()
            if session is None:
                raise ValueError("Session not found")
            return session
        session = ChatSession(public_id=uuid.uuid4().hex, user_id=user.id, title=text[:36])
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return session

    def _create_report(self, user: UserAccount, session: ChatSession, text: str, agent_run) -> PsychologicalReport | None:
        # 普通聊天不生成心理报告，只有咨询/风险链路会进入后台评估记录。
        if not agent_run.requires_report or agent_run.assessment is None:
            return None
        report = PsychologicalReport(
            user_id=user.id,
            session_id=session.id,
            content=text,
            intent=agent_run.intent.value,
            emotion=agent_run.assessment.emotion.value,
            emotion_score=agent_run.assessment.emotion_score,
            risk_level=agent_run.assessment.risk.value,
            confidence=agent_run.assessment.confidence,
            summary=agent_run.assessment.summary,
        )
        self.db.add(report)
        self.db.commit()
        self.db.refresh(report)
        return report

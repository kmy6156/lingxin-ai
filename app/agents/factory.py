from __future__ import annotations

from importlib.util import find_spec

from sqlalchemy.orm import Session

from app.agents.runtime import AgentRuntimeService
from app.core.config import Settings


def create_agent_runtime(db: Session, settings: Settings) -> AgentRuntimeService:
    # 优先使用 LangGraph；未安装或未配置时自动回退到自研 bounded runtime。
    if wants_langgraph(settings) and langgraph_available():
        from app.agents.langgraph_runtime import LangGraphAgentRuntimeService

        return LangGraphAgentRuntimeService(db, settings)
    return AgentRuntimeService(db, settings)


def agent_framework_status(settings: Settings) -> dict:
    # 状态页需要同时展示用户请求的框架、实际生效的框架和是否发生降级。
    requested = settings.agent_framework.lower()
    available = langgraph_available()
    active = "langgraph" if requested == "langgraph" and available else "custom"
    return {
        "requested": requested,
        "active": active,
        "langgraphAvailable": available,
        "fallback": active != requested,
    }


def wants_langgraph(settings: Settings) -> bool:
    return settings.agent_framework.lower() == "langgraph"


def langgraph_available() -> bool:
    # 只检查包是否可 import，不在这里真正构建图。
    return find_spec("langgraph") is not None

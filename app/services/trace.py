
from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
from dataclasses import asdict, is_dataclass  # 逐行注释：从 dataclasses 导入当前文件需要的对象。
from enum import Enum  # 逐行注释：从 enum 导入当前文件需要的对象。
from typing import Any  # 逐行注释：从 typing 导入当前文件需要的对象。

from sqlalchemy.orm import Session  # 逐行注释：从 sqlalchemy.orm 导入当前文件需要的对象。

from app.agents.runtime import AgentRunResult  # 逐行注释：从 app.agents.runtime 导入当前文件需要的对象。
from app.models.entities import AgentRunTrace, ChatSession, UserAccount  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。


class AgentTraceService:  # 逐行注释：定义 AgentTraceService 类。
    def __init__(self, db: Session):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。

    def save_run(  # 逐行注释：定义函数 save_run。
        self,  # 逐行注释：提供当前集合或参数中的一个元素。
        user: UserAccount,  # 逐行注释：提供当前集合或参数中的一个元素。
        session: ChatSession,  # 逐行注释：提供当前集合或参数中的一个元素。
        original_input: str,  # 逐行注释：提供当前集合或参数中的一个元素。
        sanitized_input: str,  # 逐行注释：提供当前集合或参数中的一个元素。
        memory_brief: str,  # 逐行注释：提供当前集合或参数中的一个元素。
        agent_run: AgentRunResult,  # 逐行注释：提供当前集合或参数中的一个元素。
        report_id: int | None,  # 逐行注释：提供当前集合或参数中的一个元素。
    ) -> AgentRunTrace:  # 逐行注释：开始一个新的代码块。
        # 每轮请求保存一次 trace，串起意图、风险、检索结果、prompt 消息和评估结果。
        trace = AgentRunTrace(  # 逐行注释：设置或更新 trace 的值。
            user_id=user.id,  # 逐行注释：设置或更新 user_id 的值。
            session_id=session.id,  # 逐行注释：设置或更新 session_id 的值。
            report_id=report_id,  # 逐行注释：设置或更新 report_id 的值。
            intent=agent_run.intent.value,  # 逐行注释：设置或更新 intent 的值。
            risk_level=agent_run.risk_level.value,  # 逐行注释：设置或更新 risk_level 的值。
            original_input=original_input,  # 逐行注释：设置或更新 original_input 的值。
            sanitized_input=sanitized_input,  # 逐行注释：设置或更新 sanitized_input 的值。
            memory_brief=memory_brief,  # 逐行注释：设置或更新 memory_brief 的值。
            agent_steps_json=_json(agent_run.steps),  # 逐行注释：设置或更新 agent_steps_json 的值。
            retrieved_knowledge_json=_json(agent_run.retrieved_knowledge),  # 逐行注释：设置或更新 retrieved_knowledge_json 的值。
            response_messages_json=_json(agent_run.response_messages),  # 逐行注释：设置或更新 response_messages_json 的值。
            assessment_json=_json(agent_run.assessment or {}),  # 逐行注释：设置或更新 assessment_json 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.db.add(trace)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        self.db.refresh(trace)  # 逐行注释：调用当前对象的方法完成处理。
        return trace  # 逐行注释：返回当前计算结果。


def _json(value: Any) -> str:  # 逐行注释：定义函数 _json。
    # ORM、dataclass、Pydantic、Enum 混合对象统一转成 JSON 字符串。
    return json.dumps(_to_jsonable(value), ensure_ascii=False, default=str)  # 逐行注释：返回当前计算结果。


def _to_jsonable(value: Any) -> Any:  # 逐行注释：定义函数 _to_jsonable。
    # 递归转换，保证 trace 字段不会因为自定义类型而序列化失败。
    if isinstance(value, Enum):  # 逐行注释：满足条件时进入该分支。
        return value.value  # 逐行注释：返回当前计算结果。
    if is_dataclass(value):  # 逐行注释：满足条件时进入该分支。
        return _to_jsonable(asdict(value))  # 逐行注释：返回当前计算结果。
    if hasattr(value, "model_dump"):  # 逐行注释：满足条件时进入该分支。
        return _to_jsonable(value.model_dump())  # 逐行注释：返回当前计算结果。
    if isinstance(value, list):  # 逐行注释：满足条件时进入该分支。
        return [_to_jsonable(item) for item in value]  # 逐行注释：返回当前计算结果。
    if isinstance(value, tuple):  # 逐行注释：满足条件时进入该分支。
        return [_to_jsonable(item) for item in value]  # 逐行注释：返回当前计算结果。
    if isinstance(value, dict):  # 逐行注释：满足条件时进入该分支。
        return {str(key): _to_jsonable(item) for key, item in value.items()}  # 逐行注释：返回当前计算结果。
    return value  # 逐行注释：返回当前计算结果。

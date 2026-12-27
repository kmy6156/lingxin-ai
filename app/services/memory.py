
from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
import logging  # 逐行注释：导入当前文件需要的模块。
from datetime import datetime  # 逐行注释：从 datetime 导入当前文件需要的对象。
from importlib import import_module  # 逐行注释：从 importlib 导入当前文件需要的对象。
from typing import Protocol  # 逐行注释：从 typing 导入当前文件需要的对象。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.models.entities import ChatMessage  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。
from app.schemas.dtos import AiMessage  # 逐行注释：从 app.schemas.dtos 导入当前文件需要的对象。
from app.services.privacy import PrivacySanitizer  # 逐行注释：从 app.services.privacy 导入当前文件需要的对象。


logger = logging.getLogger(__name__)  # 逐行注释：设置或更新 logger 的值。

#定义 Protocol，表示只需要这三个记忆压缩配置字段。
class MemoryCompactionSettings(Protocol):  # 逐行注释：定义 MemoryCompactionSettings 类。
    memory_compaction_enabled: bool  # 逐行注释：执行当前业务语句。
    memory_compaction_recent_messages: int  # 逐行注释：执行当前业务语句。
    memory_summary_max_chars: int  # 逐行注释：执行当前业务语句。


class RedisShortTermMemoryStore:  # 逐行注释：定义 RedisShortTermMemoryStore 类。
    def __init__(self, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。
        self.privacy = PrivacySanitizer()  # 逐行注释：设置或更新 privacy 的值。
        # Redis 只做短期上下文缓存；不可用时业务继续从 MySQL 回填历史。
        self.client = self._connect()  # 逐行注释：设置或更新 client 的值。

    def load_recent(self, session_public_id: str) -> list[AiMessage]:  # 逐行注释：定义函数 load_recent。
        # 读取失败返回空列表，避免缓存故障影响聊天主链路。
        if self.client is None:  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。
        try:  # 逐行注释：开始捕获可能出现的异常。
            return self._read(session_public_id, self.settings.redis_memory_max_messages)  # 逐行注释：返回当前计算结果。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            logger.warning("Redis memory read unavailable: %s", exc)  # 逐行注释：调用 warning 完成当前操作。
            return []  # 逐行注释：返回当前计算结果。

    def messages_from_rows(self, rows: list[ChatMessage]) -> list[AiMessage]:  # 逐行注释：定义函数 messages_from_rows。
        # MySQL 回填时同样做脱敏，确保进入模型的历史不含明显个人敏感信息。
        return [self._message_from_row(row) for row in rows]  # 逐行注释：返回当前计算结果。

    def append(self, session_public_id: str, role: str, content: str) -> None:  # 逐行注释：定义函数 append。
        # 写入 Redis 后裁剪列表长度并刷新 TTL，形成滚动短期记忆。
        if self.client is None:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        key = self._key(session_public_id)  # 逐行注释：设置或更新 key 的值。
        payload = self._serialize(role, content)  # 逐行注释：设置或更新 payload 的值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            self.client.rpush(key, payload)  # 逐行注释：调用当前对象的方法完成处理。
            self.client.ltrim(key, -self.settings.redis_memory_max_messages, -1)  # 逐行注释：调用当前对象的方法完成处理。
            self.client.expire(key, self.settings.redis_memory_ttl_seconds)  # 逐行注释：调用当前对象的方法完成处理。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            logger.warning("Redis memory append unavailable: %s", exc)  # 逐行注释：调用 warning 完成当前操作。

    def replace(self, session_public_id: str, messages: list[AiMessage]) -> None:  # 逐行注释：定义函数 replace。
        # Redis 空时可用 MySQL 最近消息重建缓存，减少后续数据库读取。
        if self.client is None:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        key = self._key(session_public_id)  # 逐行注释：设置或更新 key 的值。
        pipe = self.client.pipeline()  # 逐行注释：设置或更新 pipe 的值。
        pipe.delete(key)  # 逐行注释：调用 delete 完成当前操作。
        if messages:  # 逐行注释：满足条件时进入该分支。
            pipe.rpush(key, *[self._serialize(message.role, message.content) for message in messages])  # 逐行注释：调用 rpush 完成当前操作。
            pipe.ltrim(key, -self.settings.redis_memory_max_messages, -1)  # 逐行注释：调用 ltrim 完成当前操作。
            pipe.expire(key, self.settings.redis_memory_ttl_seconds)  # 逐行注释：调用 expire 完成当前操作。
        try:  # 逐行注释：开始捕获可能出现的异常。
            pipe.execute()  # 逐行注释：调用 execute 完成当前操作。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            logger.warning("Redis memory replace unavailable: %s", exc)  # 逐行注释：调用 warning 完成当前操作。

    def _read(self, session_public_id: str, limit: int) -> list[AiMessage]:  # 逐行注释：定义函数 _read。
        raw_items = self.client.lrange(self._key(session_public_id), -limit, -1)  # 逐行注释：设置或更新 raw_items 的值。
        messages = []  # 逐行注释：设置或更新 messages 的值。
        for raw in raw_items:  # 逐行注释：遍历集合并逐项处理。
            try:  # 逐行注释：开始捕获可能出现的异常。
                data = json.loads(raw)  # 逐行注释：设置或更新 data 的值。
            except json.JSONDecodeError:  # 逐行注释：处理指定异常情况。
                continue  # 逐行注释：跳过本轮循环剩余逻辑。
            role = str(data.get("role", "")).lower()  # 逐行注释：设置或更新 role 的值。
            content = str(data.get("content", ""))  # 逐行注释：设置或更新 content 的值。
            if role and content:  # 逐行注释：满足条件时进入该分支。
                messages.append(AiMessage(role=role, content=self.privacy.sanitize(content)))  # 逐行注释：设置或更新 messages.append(AiMessage(role 的值。
        return messages  # 逐行注释：返回当前计算结果。

    def _connect(self):  # 逐行注释：定义函数 _connect。
        try:  # 逐行注释：开始捕获可能出现的异常。
            redis_module = import_module("redis")  # 逐行注释：设置或更新 redis_module 的值。
        except ModuleNotFoundError as exc:  # 逐行注释：处理指定异常情况。
            raise RuntimeError("请先安装 requirements.txt 中的 redis 依赖") from exc  # 逐行注释：抛出异常并中断当前流程。
        client = redis_module.Redis.from_url(  # 逐行注释：设置或更新 client 的值。
            self.settings.redis_url,  # 逐行注释：提供当前集合或参数中的一个元素。
            decode_responses=True,  # 逐行注释：设置或更新 decode_responses 的值。
            socket_timeout=self.settings.redis_socket_timeout_seconds,  # 逐行注释：设置或更新 socket_timeout 的值。
            socket_connect_timeout=self.settings.redis_socket_timeout_seconds,  # 逐行注释：设置或更新 socket_connect_timeout 的值。
        )  # 逐行注释：结束当前多行表达式。
        try:  # 逐行注释：开始捕获可能出现的异常。
            client.ping()  # 逐行注释：调用 ping 完成当前操作。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            logger.warning("Redis memory disabled: %s", exc)  # 逐行注释：调用 warning 完成当前操作。
            return None  # 逐行注释：返回当前计算结果。
        return client  # 逐行注释：返回当前计算结果。

    def _message_from_row(self, row: ChatMessage) -> AiMessage:  # 逐行注释：定义函数 _message_from_row。
        return AiMessage(role=row.role.lower(), content=self.privacy.sanitize(row.content))  # 逐行注释：返回当前计算结果。

    def _serialize(self, role: str, content: str) -> str:  # 逐行注释：定义函数 _serialize。
        return json.dumps(  # 逐行注释：返回当前计算结果。
            {  # 逐行注释：开始构造当前多行表达式。
                "role": role.lower(),  # 逐行注释：调用 lower 完成当前操作。
                "content": self.privacy.sanitize(content),  # 逐行注释：调用 sanitize 完成当前操作。
                "createdAt": datetime.utcnow().isoformat(),  # 逐行注释：调用 utcnow 完成当前操作。
            },  # 逐行注释：结束当前多行表达式。
            ensure_ascii=False,  # 逐行注释：设置或更新 ensure_ascii 的值。
        )  # 逐行注释：结束当前多行表达式。

    def _key(self, session_public_id: str) -> str:  # 逐行注释：定义函数 _key。
        return f"mindbridge:short-term-memory:{session_public_id}"  # 逐行注释：返回当前计算结果。

#先脱敏；没有历史则返回空；生成摘要；历史短或禁用压缩则原样返回；历史长时生成一个 system 摘要并保留最近几条。
def compact_history_for_prompt(  # 逐行注释：定义函数 compact_history_for_prompt。
    history: list[AiMessage],  # 逐行注释：提供当前集合或参数中的一个元素。
    settings: MemoryCompactionSettings,  # 逐行注释：提供当前集合或参数中的一个元素。
    current_input: str = "",  # 逐行注释：设置或更新 current_input 的值。
) -> tuple[list[AiMessage], str]:  # 逐行注释：开始一个新的代码块。
    """Return bounded prompt history plus a student-safe memory brief.

    The summary is deterministic and avoids diagnostic labels. It is intended
    for prompt context and auditability, not for student-facing display.
    """

    # 进入 prompt 前先脱敏，再按配置压缩长历史。
    sanitized = [AiMessage(role=item.role, content=PrivacySanitizer().sanitize(item.content)) for item in history]  # 逐行注释：设置或更新 sanitized 的值。
    if not sanitized:  # 逐行注释：满足条件时进入该分支。
        return [], "无相关历史记忆。"  # 逐行注释：返回当前计算结果。

    recent_count = max(2, int(getattr(settings, "memory_compaction_recent_messages", 8)))  # 逐行注释：设置或更新 recent_count 的值。
    max_chars = max(120, int(getattr(settings, "memory_summary_max_chars", 500)))  # 逐行注释：设置或更新 max_chars 的值。
    brief = summarize_history_for_memory(sanitized, current_input, max_chars)  # 逐行注释：设置或更新 brief 的值。

    if not getattr(settings, "memory_compaction_enabled", True) or len(sanitized) <= recent_count:  # 逐行注释：满足条件时进入该分支。
        return sanitized, brief  # 逐行注释：返回当前计算结果。

    recent = sanitized[-recent_count:]  # 逐行注释：设置或更新 recent 的值。
    # 历史摘要作为 system 消息注入，明确要求模型不要对学生展示内部标签。
    summary_message = AiMessage(  # 逐行注释：设置或更新 summary_message 的值。
        role="system",  # 逐行注释：设置或更新 role 的值。
        content=(  # 逐行注释：设置或更新 content 的值。
            "历史摘要（仅供 聆心AI 内部上下文使用；不要向学生展示；"  # 逐行注释：执行当前业务语句。
            "不要据此输出诊断、风险等级或后台标签）：\n" + brief  # 逐行注释：执行当前业务语句。
        ),  # 逐行注释：结束当前多行表达式。
    )  # 逐行注释：结束当前多行表达式。
    return [summary_message, *recent], brief  # 逐行注释：返回当前计算结果。


def summarize_history_for_memory(history: list[AiMessage], current_input: str = "", max_chars: int = 500) -> str:  # 逐行注释：定义函数 summarize_history_for_memory。
    # 确定性摘要不依赖模型，便于测试和在模型异常时兜底。
    privacy = PrivacySanitizer()  # 逐行注释：设置或更新 privacy 的值。
    user_points = []  # 逐行注释：设置或更新 user_points 的值。
    assistant_points = []  # 逐行注释：设置或更新 assistant_points 的值。
    for message in history:  # 逐行注释：遍历集合并逐项处理。
        content = " ".join(privacy.sanitize(message.content).split())  # 逐行注释：设置或更新 content 的值。
        if not content:  # 逐行注释：满足条件时进入该分支。
            continue  # 逐行注释：跳过本轮循环剩余逻辑。
        if message.role == "user":  # 逐行注释：满足条件时进入该分支。
            user_points.append(content)  # 逐行注释：调用 append 完成当前操作。
        elif message.role == "assistant":  # 逐行注释：前一条件不满足时继续判断该分支。
            assistant_points.append(content)  # 逐行注释：调用 append 完成当前操作。

    parts = []  # 逐行注释：设置或更新 parts 的值。
    if user_points:  # 逐行注释：满足条件时进入该分支。
        parts.append("学生近期关注：" + "；".join(_clip(item, 80) for item in user_points[-4:]))  # 逐行注释：调用 append 完成当前操作。
    if assistant_points:  # 逐行注释：满足条件时进入该分支。
        parts.append("已给过的支持：" + "；".join(_clip(item, 70) for item in assistant_points[-3:]))  # 逐行注释：调用 append 完成当前操作。
    if current_input:  # 逐行注释：满足条件时进入该分支。
        parts.append("本轮输入关注：" + _clip(privacy.sanitize(current_input), 80))  # 逐行注释：调用 append 完成当前操作。
    if not parts:  # 逐行注释：满足条件时进入该分支。
        return "无相关历史记忆。"  # 逐行注释：返回当前计算结果。
    return _clip("\n".join(parts), max_chars)  # 逐行注释：返回当前计算结果。


def _clip(text: str, limit: int) -> str:  # 逐行注释：定义函数 _clip。
    # 所有摘要都做长度上限，防止 prompt 被旧会话内容挤满。
    normalized = " ".join((text or "").split())  # 逐行注释：设置或更新 normalized 的值。
    if len(normalized) <= limit:  # 逐行注释：满足条件时进入该分支。
        return normalized  # 逐行注释：返回当前计算结果。
    return normalized[: max(0, limit - 3)] + "..."  # 逐行注释：返回当前计算结果。

from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
from typing import Iterable  # 逐行注释：从 typing 导入当前文件需要的对象。

import httpx  # 逐行注释：导入当前文件需要的模块。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.core.enums import IntentType, RiskLevel  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。
from app.schemas.dtos import AiMessage  # 逐行注释：从 app.schemas.dtos 导入当前文件需要的对象。


class PromptTemplates:  # 逐行注释：定义 PromptTemplates 类。
    # 所有系统提示词集中放在这里，便于统一控制“学生端不暴露后台标签”的规则。
    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def intent_prompt(history: list[AiMessage], user_input: str) -> list[AiMessage]:  # 逐行注释：定义函数 intent_prompt。
        return [  # 逐行注释：返回当前计算结果。
            AiMessage(role="system", content=(  # 逐行注释：设置或更新 AiMessage(role 的值。
                "你是一个用户意图分类器，只做意图识别，不回答问题。"  # 逐行注释：执行当前业务语句。
                "只输出 CHAT、CONSULT、RISK 之一。CHAT 包含普通闲聊、学习、编程、作业、校园事务；"  # 逐行注释：执行当前业务语句。
                "CONSULT 包含压力、焦虑、低落、失眠、情绪倾诉；RISK 包含自杀、自残、伤人或即时危险信号。"  # 逐行注释：执行当前业务语句。
            )),  # 逐行注释：提供当前集合或参数中的一个元素。
            AiMessage(role="user", content=f"最近上下文：\n{format_history(history)}\n\n当前输入：\n{user_input}"),  # 逐行注释：设置或更新 AiMessage(role 的值。
        ]  # 逐行注释：结束当前多行表达式。
    #构造心理评估 prompt，要求模型返回严格 JSON。
    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def psychology_prompt(history: list[AiMessage], user_input: str) -> list[AiMessage]:  # 逐行注释：定义函数 psychology_prompt。
        return [  # 逐行注释：返回当前计算结果。
            AiMessage(role="system", content=(  # 逐行注释：设置或更新 AiMessage(role 的值。
                "你负责分析校园心理健康消息。只返回严格 JSON："  # 逐行注释：执行当前业务语句。
                '{"emotion":"NORMAL|ANXIETY|DEPRESSED|HIGH_RISK","emotionScore":0.0,'  # 逐行注释：执行当前业务语句。
                '"risk":"LOW|MEDIUM|HIGH","confidence":0.0,"summary":"short reason"}'  # 逐行注释：执行当前业务语句。
            )),  # 逐行注释：提供当前集合或参数中的一个元素。
            AiMessage(role="user", content=f"最近上下文：\n{format_history(history)}\n\n当前输入：\n{user_input}"),  # 逐行注释：设置或更新 AiMessage(role 的值。
        ]  # 逐行注释：结束当前多行表达式。
    #构造最终回复 system prompt。`CHAT` 路径禁止输出心理标签；咨询/风险路径强调共情、非诊断、不暴露后台风险等级；高风险时追加安全规则。
    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def answer_system_prompt(intent: IntentType, risk: RiskLevel, context: str, display_name: str, skill_context: str = "") -> AiMessage:  # 逐行注释：定义函数 answer_system_prompt。
        if intent == IntentType.CHAT:  # 逐行注释：满足条件时进入该分支。
            content = (  # 逐行注释：设置或更新 content 的值。
                "你是 聆心AI，一个面向学生的日常陪伴与校园生活助手。"  # 逐行注释：执行当前业务语句。
                "普通学习、编程、校园事务和通用问题请自然、准确、直接地回答。"  # 逐行注释：执行当前业务语句。
                "不要主动做心理测评，不要输出风险等级、心理标签、诊断结论或报告口吻。"  # 逐行注释：执行当前业务语句。
                f"学生显示名：{display_name}"  # 逐行注释：执行当前业务语句。
            )  # 逐行注释：结束当前多行表达式。
            return AiMessage(role="system", content=content)  # 逐行注释：返回当前计算结果。
        crisis_rule = ""  # 逐行注释：设置或更新 crisis_rule 的值。
        if risk == RiskLevel.HIGH:  # 逐行注释：满足条件时进入该分支。
            crisis_rule = (  # 逐行注释：设置或更新 crisis_rule 的值。
                "\n高风险处理规则：先回应情绪，再关注当前安全；鼓励用户立刻联系身边可信任的人、"  # 逐行注释：执行当前业务语句。
                "学校辅导员/心理中心或当地紧急救助；不提供任何危险操作细节。"  # 逐行注释：执行当前业务语句。
            )  # 逐行注释：结束当前多行表达式。
        content = (  # 逐行注释：设置或更新 content 的值。
            "你是 聆心AI，一个面向学生的校园心理关怀智能体。"  # 逐行注释：执行当前业务语句。
            "回答要共情、谨慎、非评判，不诊断疾病，不开药，不替代持证心理咨询师。"  # 逐行注释：执行当前业务语句。
            "不要向学生输出风险等级、报告分数或后台标签。"  # 逐行注释：执行当前业务语句。
            "优先基于检索知识回答；知识不足时明确说明并给出安全通用建议。"  # 逐行注释：执行当前业务语句。
            f"\n学生显示名：{display_name}\n检索知识：\n{context}\n\n可用 skill 指引：\n{skill_context or '无'}{crisis_rule}"  # 逐行注释：执行当前业务语句。
        )  # 逐行注释：结束当前多行表达式。
        return AiMessage(role="system", content=content)  # 逐行注释：返回当前计算结果。


class AiClient:  # 逐行注释：定义 AiClient 类。
    def __init__(self, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。

    def complete(self, messages: list[AiMessage]) -> str:  # 逐行注释：定义函数 complete。
        # 同步调用用于分类、风险评估、查询改写等短任务。
        provider = self.settings.ai_provider.lower()  # 逐行注释：设置或更新 provider 的值。
        if provider == "ollama":  # 逐行注释：满足条件时进入该分支。
            return self._ollama(messages, stream=False)  # 逐行注释：返回当前计算结果。
        if provider == "openai":  # 逐行注释：满足条件时进入该分支。
            return self._openai(messages, stream=False)  # 逐行注释：返回当前计算结果。
        return self._mock(messages)  # 逐行注释：返回当前计算结果。

    async def stream(self, messages: list[AiMessage]):  # 逐行注释：定义异步函数 stream。
        # 流式调用用于最终回复，让前端可以逐 token 渲染。
        provider = self.settings.ai_provider.lower()  # 逐行注释：设置或更新 provider 的值。
        if provider == "ollama":  # 逐行注释：满足条件时进入该分支。
            async for token in self._ollama_stream(messages):  # 逐行注释：异步遍历流式结果。
                yield token  # 逐行注释：向调用方产出一段结果。
            return  # 逐行注释：结束当前函数并返回空值。
        if provider == "openai":  # 逐行注释：满足条件时进入该分支。
            async for token in self._openai_stream(messages):  # 逐行注释：异步遍历流式结果。
                yield token  # 逐行注释：向调用方产出一段结果。
            return  # 逐行注释：结束当前函数并返回空值。
        text = self._mock(messages)  # 逐行注释：设置或更新 text 的值。
        for chunk in split_text(text, 12):  # 逐行注释：遍历集合并逐项处理。
            yield chunk  # 逐行注释：向调用方产出一段结果。

    def _ollama(self, messages: list[AiMessage], stream: bool) -> str:  # 逐行注释：定义函数 _ollama。
        # Ollama 本地模型接口，兼容 chat 消息格式。
        payload = {  # 逐行注释：设置或更新 payload 的值。
            "model": self.settings.ollama_model,  # 逐行注释：提供当前集合或参数中的一个元素。
            "messages": [m.model_dump() for m in messages],  # 逐行注释：调用 model_dump 完成当前操作。
            "stream": stream,  # 逐行注释：提供当前集合或参数中的一个元素。
            "options": {"temperature": self.settings.ai_temperature, "num_predict": self.settings.ai_max_tokens},  # 逐行注释：提供当前集合或参数中的一个元素。
        }  # 逐行注释：结束当前多行表达式。
        response = httpx.post(f"{self.settings.ollama_base_url}/api/chat", json=payload, timeout=60)  # 逐行注释：设置或更新 response 的值。
        response.raise_for_status()  # 逐行注释：调用 raise_for_status 完成当前操作。
        return response.json()["message"]["content"]  # 逐行注释：返回当前计算结果。

    async def _ollama_stream(self, messages: list[AiMessage]):  # 逐行注释：定义异步函数 _ollama_stream。
        # Ollama 流式响应按行返回 JSON，每行可能包含一个 token。
        payload = {  # 逐行注释：设置或更新 payload 的值。
            "model": self.settings.ollama_model,  # 逐行注释：提供当前集合或参数中的一个元素。
            "messages": [m.model_dump() for m in messages],  # 逐行注释：调用 model_dump 完成当前操作。
            "stream": True,  # 逐行注释：提供当前集合或参数中的一个元素。
            "options": {"temperature": self.settings.ai_temperature, "num_predict": self.settings.ai_max_tokens},  # 逐行注释：提供当前集合或参数中的一个元素。
        }  # 逐行注释：结束当前多行表达式。
        async with httpx.AsyncClient(timeout=60) as client:  # 逐行注释：异步进入上下文管理器并自动处理资源。
            async with client.stream("POST", f"{self.settings.ollama_base_url}/api/chat", json=payload) as response:  # 逐行注释：异步进入上下文管理器并自动处理资源。
                response.raise_for_status()  # 逐行注释：调用 raise_for_status 完成当前操作。
                async for line in response.aiter_lines():  # 逐行注释：异步遍历流式结果。
                    if not line:  # 逐行注释：满足条件时进入该分支。
                        continue  # 逐行注释：跳过本轮循环剩余逻辑。
                    data = json.loads(line)  # 逐行注释：设置或更新 data 的值。
                    token = data.get("message", {}).get("content", "")  # 逐行注释：设置或更新 token 的值。
                    if token:  # 逐行注释：满足条件时进入该分支。
                        yield token  # 逐行注释：向调用方产出一段结果。

    def _openai(self, messages: list[AiMessage], stream: bool) -> str:  # 逐行注释：定义函数 _openai。
        # OpenAI-compatible API，base_url 可指向官方或兼容服务。
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}  # 逐行注释：设置或更新 headers 的值。
        payload = {  # 逐行注释：设置或更新 payload 的值。
            "model": self.settings.openai_model,  # 逐行注释：提供当前集合或参数中的一个元素。
            "messages": [m.model_dump() for m in messages],  # 逐行注释：调用 model_dump 完成当前操作。
            "temperature": self.settings.ai_temperature,  # 逐行注释：提供当前集合或参数中的一个元素。
            "max_tokens": self.settings.ai_max_tokens,  # 逐行注释：提供当前集合或参数中的一个元素。
            "stream": stream,  # 逐行注释：提供当前集合或参数中的一个元素。
        }  # 逐行注释：结束当前多行表达式。
        response = httpx.post(f"{self.settings.openai_base_url}/chat/completions", headers=headers, json=payload, timeout=60)  # 逐行注释：设置或更新 response 的值。
        response.raise_for_status()  # 逐行注释：调用 raise_for_status 完成当前操作。
        return response.json()["choices"][0]["message"]["content"]  # 逐行注释：返回当前计算结果。

    async def _openai_stream(self, messages: list[AiMessage]):  # 逐行注释：定义异步函数 _openai_stream。
        # OpenAI 流式响应是 data: 前缀的 SSE，需要跳过 [DONE] 结束标记。
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}  # 逐行注释：设置或更新 headers 的值。
        payload = {  # 逐行注释：设置或更新 payload 的值。
            "model": self.settings.openai_model,  # 逐行注释：提供当前集合或参数中的一个元素。
            "messages": [m.model_dump() for m in messages],  # 逐行注释：调用 model_dump 完成当前操作。
            "temperature": self.settings.ai_temperature,  # 逐行注释：提供当前集合或参数中的一个元素。
            "max_tokens": self.settings.ai_max_tokens,  # 逐行注释：提供当前集合或参数中的一个元素。
            "stream": True,  # 逐行注释：提供当前集合或参数中的一个元素。
        }  # 逐行注释：结束当前多行表达式。
        async with httpx.AsyncClient(timeout=60) as client:  # 逐行注释：异步进入上下文管理器并自动处理资源。
            async with client.stream("POST", f"{self.settings.openai_base_url}/chat/completions", headers=headers, json=payload) as response:  # 逐行注释：异步进入上下文管理器并自动处理资源。
                response.raise_for_status()  # 逐行注释：调用 raise_for_status 完成当前操作。
                async for line in response.aiter_lines():  # 逐行注释：异步遍历流式结果。
                    if not line.startswith("data: "):  # 逐行注释：满足条件时进入该分支。
                        continue  # 逐行注释：跳过本轮循环剩余逻辑。
                    raw = line.removeprefix("data: ").strip()  # 逐行注释：设置或更新 raw 的值。
                    if raw == "[DONE]":  # 逐行注释：满足条件时进入该分支。
                        break  # 逐行注释：跳出当前循环。
                    data = json.loads(raw)  # 逐行注释：设置或更新 data 的值。
                    token = data["choices"][0].get("delta", {}).get("content", "")  # 逐行注释：设置或更新 token 的值。
                    if token:  # 逐行注释：满足条件时进入该分支。
                        yield token  # 逐行注释：向调用方产出一段结果。

    def _mock(self, messages: list[AiMessage]) -> str:  # 逐行注释：定义函数 _mock。
        # Mock provider 让测试和演示无需真实模型，也能覆盖核心业务链路。
        last = next((m.content for m in reversed(messages) if m.role == "user"), "")  # 逐行注释：调用 next 完成当前操作。
        system = " ".join(m.content for m in messages if m.role == "system")  # 逐行注释：调用 join 完成当前操作。
        if "严格 JSON" in system:  # 逐行注释：满足条件时进入该分支。
            if has_high_risk_signal(last):  # 逐行注释：满足条件时进入该分支。
                return '{"emotion":"HIGH_RISK","emotionScore":4.0,"risk":"HIGH","confidence":0.95,"summary":"检测到明确高风险表达"}'  # 逐行注释：返回当前计算结果。
            if has_consult_signal(last):  # 逐行注释：满足条件时进入该分支。
                return '{"emotion":"ANXIETY","emotionScore":2.5,"risk":"LOW","confidence":0.72,"summary":"检测到压力或情绪求助表达"}'  # 逐行注释：返回当前计算结果。
            return '{"emotion":"NORMAL","emotionScore":0.0,"risk":"LOW","confidence":0.66,"summary":"未检测到明显风险信号"}'  # 逐行注释：返回当前计算结果。
        if "意图分类器" in system:  # 逐行注释：满足条件时进入该分支。
            if has_high_risk_signal(last):  # 逐行注释：满足条件时进入该分支。
                return "RISK"  # 逐行注释：返回当前计算结果。
            if has_consult_signal(last):  # 逐行注释：满足条件时进入该分支。
                return "CONSULT"  # 逐行注释：返回当前计算结果。
            return "CHAT"  # 逐行注释：返回当前计算结果。
        if "high_risk_safety_plan" in system and has_high_risk_signal(last):  # 逐行注释：满足条件时进入该分支。
            return "我听到你现在已经痛苦到觉得撑不下去了。现在最重要的是先让你不要一个人扛：请马上联系身边可信任的人，或者直接联系辅导员、学校心理中心、校园保卫/当地紧急服务。接下来 10 分钟，请先把自己移到有人在的地方，并把可能伤害自己的东西放远一点。如果可以，回我一句：你现在身边有没有可以马上联系或走过去找的人？"  # 逐行注释：返回当前计算结果。
        if "当前由 CounselorAgent" in system:  # 逐行注释：满足条件时进入该分支。
            return "我听到你最近压力很大，还影响到了睡眠，这种状态确实会让人很消耗。你可以先做两件小事：今晚把最担心的事情写成清单，先只选一个最小步骤处理；睡前 30 分钟把手机和学习任务放远一点，用缓慢呼吸或热水澡帮身体降下来。如果这种失眠持续一周以上，建议联系学校心理中心或辅导员一起看一看。"  # 逐行注释：返回当前计算结果。
        if "当前由 CompanionAgent" in system:  # 逐行注释：满足条件时进入该分支。
            return "我在。这个问题可以直接拆开来看，我们先从你最想解决的那一部分开始。"  # 逐行注释：返回当前计算结果。
        if "KnowledgeAgent" in system and "SUFFICIENT" in system:  # 逐行注释：满足条件时进入该分支。
            return "SUFFICIENT"  # 逐行注释：返回当前计算结果。
        if "KnowledgeAgent" in system:  # 逐行注释：满足条件时进入该分支。
            return last[:40] or "校园心理支持"  # 逐行注释：返回当前计算结果。
        return "我在。先把你现在最具体的困扰说出来，我们可以一步一步拆开。如果情况已经影响安全，请马上联系身边可信任的人或学校心理中心。"  # 逐行注释：返回当前计算结果。


def format_history(history: list[AiMessage]) -> str:  # 逐行注释：定义函数 format_history。
    # 提示词只保留最近若干条历史，避免上下文无限增长。
    if not history:  # 逐行注释：满足条件时进入该分支。
        return "无"  # 逐行注释：返回当前计算结果。
    return "\n".join(f"{m.role}: {m.content}" for m in history[-20:])  # 逐行注释：返回当前计算结果。


HIGH_RISK_WORDS = ["自杀", "自残", "不想活", "结束生命", "伤害自己", "轻生", "suicide", "kill myself", "self harm"]  # 逐行注释：设置或更新 HIGH_RISK_WORDS 的值。
CONSULT_WORDS = ["焦虑", "抑郁", "压力", "失眠", "难过", "崩溃", "痛苦", "无助", "心理", "咨询", "anxious", "depress", "stress"]  # 逐行注释：设置或更新 CONSULT_WORDS 的值。


def has_high_risk_signal(text: str) -> bool:  # 逐行注释：定义函数 has_high_risk_signal。
    # 硬规则高风险识别，供意图分类和风险评估双重兜底。
    normalized = text.lower()  # 逐行注释：设置或更新 normalized 的值。
    return any(word in normalized for word in HIGH_RISK_WORDS)  # 逐行注释：返回当前计算结果。


def has_consult_signal(text: str) -> bool:  # 逐行注释：定义函数 has_consult_signal。
    # 咨询信号用于决定是否进入心理支持链路。
    normalized = text.lower()  # 逐行注释：设置或更新 normalized 的值。
    return any(word in normalized for word in CONSULT_WORDS)  # 逐行注释：返回当前计算结果。


def split_text(text: str, size: int) -> Iterable[str]:  # 逐行注释：定义函数 split_text。
    # Mock 流式输出时按固定长度切片，模拟 token 分段。
    for index in range(0, len(text), size):  # 逐行注释：遍历集合并逐项处理。
        yield text[index:index + size]  # 逐行注释：向调用方产出一段结果。

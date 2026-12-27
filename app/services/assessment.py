from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
from dataclasses import dataclass  # 逐行注释：从 dataclasses 导入当前文件需要的对象。

from app.core.enums import EmotionLabel, RiskLevel  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。
from app.schemas.dtos import AiMessage  # 逐行注释：从 app.schemas.dtos 导入当前文件需要的对象。
from app.services.ai import AiClient, PromptTemplates, has_consult_signal, has_high_risk_signal  # 逐行注释：从 app.services.ai 导入当前文件需要的对象。

#保存情绪标签、情绪分数、风险等级、置信度和摘要。
@dataclass  # 逐行注释：为下面的定义应用装饰器。
class PsychologyAssessment:  # 逐行注释：定义 PsychologyAssessment 类。
    emotion: EmotionLabel  # 逐行注释：执行当前业务语句。
    emotion_score: float  # 逐行注释：执行当前业务语句。
    risk: RiskLevel  # 逐行注释：执行当前业务语句。
    confidence: float  # 逐行注释：执行当前业务语句。
    summary: str  # 逐行注释：执行当前业务语句。


class PsychologicalAssessmentService:  # 逐行注释：定义 PsychologicalAssessmentService 类。
    def __init__(self, ai: AiClient):#评估服务保存 `AiClient`
        self.ai = ai  # 逐行注释：设置或更新 ai 的值。
    #先检查高风险硬规则，命中直接返回 HIGH。
    def assess(self, text: str, history: list[AiMessage] | None = None) -> PsychologyAssessment:  # 逐行注释：定义函数 assess。
        # 明确高风险词优先于模型判断，避免模型漏报自伤/自杀等安全信号。
        if has_high_risk_signal(text):  # 逐行注释：满足条件时进入该分支。
            return PsychologyAssessment(EmotionLabel.HIGH_RISK, 4.0, RiskLevel.HIGH, 0.95, "检测到明确高风险表达")  # 逐行注释：返回当前计算结果。
        try:  # 逐行注释：开始捕获可能出现的异常。
            # 正常路径让模型返回严格 JSON，再做字段枚举化和置信度裁剪。
            raw = self.ai.complete(PromptTemplates.psychology_prompt(history or [], text))  # 逐行注释：设置或更新 raw 的值。
            start = raw.find("{")  # 逐行注释：设置或更新 start 的值。
            end = raw.rfind("}")  # 逐行注释：设置或更新 end 的值。
            data = json.loads(raw[start:end + 1] if start >= 0 and end > start else raw)  # 逐行注释：调用 loads 完成当前操作。
            emotion = EmotionLabel(data.get("emotion", "NORMAL").upper())  # 逐行注释：设置或更新 emotion 的值。
            score = float(data.get("emotionScore", score_for_emotion(emotion)))  # 逐行注释：设置或更新 score 的值。
            risk = RiskLevel(data.get("risk", risk_from_score(score).value).upper())  # 逐行注释：设置或更新 risk 的值。
            confidence = max(0.0, min(1.0, float(data.get("confidence", 0.75))))  # 逐行注释：设置或更新 confidence 的值。
            score_risk = risk_from_score(score)  # 逐行注释：设置或更新 score_risk 的值。
            # 分数推导出的风险只允许上调，不允许覆盖掉更保守的模型风险等级。
            if risk_order(score_risk) > risk_order(risk):  # 逐行注释：满足条件时进入该分支。
                risk = score_risk  # 逐行注释：设置或更新 risk 的值。
            if emotion == EmotionLabel.HIGH_RISK:  # 逐行注释：满足条件时进入该分支。
                risk = RiskLevel.HIGH  # 逐行注释：设置或更新 risk 的值。
            return PsychologyAssessment(emotion, score, risk, confidence, data.get("summary", "模型评估结果"))  # 逐行注释：返回当前计算结果。
        except Exception:  # 逐行注释：处理指定异常情况。
            # 模型不可用或 JSON 解析失败时，用关键词兜底，保证咨询链路不中断。
            return heuristic(text)  # 逐行注释：返回当前计算结果。


def heuristic(text: str) -> PsychologyAssessment:  # 逐行注释：定义函数 heuristic。
    # 兜底逻辑保持保守：有咨询信号时至少给出低/中风险评估，否则归为普通。
    if has_consult_signal(text):  # 逐行注释：满足条件时进入该分支。
        if any(word in text.lower() for word in ["抑郁", "低落", "崩溃", "难过", "depress", "hopeless"]):  # 逐行注释：满足条件时进入该分支。
            return PsychologyAssessment(EmotionLabel.DEPRESSED, 3.1, RiskLevel.MEDIUM, 0.75, "检测到低落或抑郁相关表达")  # 逐行注释：返回当前计算结果。
        return PsychologyAssessment(EmotionLabel.ANXIETY, 2.2, RiskLevel.LOW, 0.72, "检测到焦虑或压力相关表达")  # 逐行注释：返回当前计算结果。
    return PsychologyAssessment(EmotionLabel.NORMAL, 0.0, RiskLevel.LOW, 0.66, "未检测到明显风险信号")  # 逐行注释：返回当前计算结果。


def score_for_emotion(emotion: EmotionLabel) -> float:  # 逐行注释：定义函数 score_for_emotion。
    return {  # 逐行注释：返回当前计算结果。
        EmotionLabel.HIGH_RISK: 4.0,  # 逐行注释：提供当前集合或参数中的一个元素。
        EmotionLabel.DEPRESSED: 3.0,  # 逐行注释：提供当前集合或参数中的一个元素。
        EmotionLabel.ANXIETY: 2.0,  # 逐行注释：提供当前集合或参数中的一个元素。
        EmotionLabel.NORMAL: 0.0,  # 逐行注释：提供当前集合或参数中的一个元素。
    }[emotion]  # 逐行注释：执行当前业务语句。


def risk_from_score(score: float) -> RiskLevel:  # 逐行注释：定义函数 risk_from_score。
    if score >= 4:  # 逐行注释：满足条件时进入该分支。
        return RiskLevel.HIGH  # 逐行注释：返回当前计算结果。
    if score >= 3:  # 逐行注释：满足条件时进入该分支。
        return RiskLevel.MEDIUM  # 逐行注释：返回当前计算结果。
    return RiskLevel.LOW  # 逐行注释：返回当前计算结果。


def risk_order(risk: RiskLevel) -> int:  # 逐行注释：定义函数 risk_order。
    return {RiskLevel.LOW: 1, RiskLevel.MEDIUM: 2, RiskLevel.HIGH: 3}[risk]  # 逐行注释：返回当前计算结果。

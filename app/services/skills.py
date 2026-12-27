from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import re  # 逐行注释：导入当前文件需要的模块。
from dataclasses import dataclass, field  # 逐行注释：从 dataclasses 导入当前文件需要的对象。
from pathlib import Path  # 逐行注释：从 pathlib 导入当前文件需要的对象。

from app.core.enums import IntentType, RiskLevel  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。
from app.models.entities import PsychologicalReport, UserAccount  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。


class SkillLoadError(RuntimeError):  # 逐行注释：定义 SkillLoadError 类。
    pass  # 逐行注释：占位语句，不执行实际操作。


@dataclass(frozen=True)  # 逐行注释：为下面的定义应用装饰器。
class SkillValidationIssue:  # 逐行注释：定义 SkillValidationIssue 类。
    level: str  # 逐行注释：执行当前业务语句。
    message: str  # 逐行注释：执行当前业务语句。


@dataclass(frozen=True)  # 逐行注释：为下面的定义应用装饰器。
class MindBridgeSkill:  # 逐行注释：定义 MindBridgeSkill 类。
    # 一个标准 Skill 对应 skills/<name>/SKILL.md，运行时会被拼进模型上下文。
    name: str  # 逐行注释：执行当前业务语句。
    description: str  # 逐行注释：执行当前业务语句。
    body: str  # 逐行注释：执行当前业务语句。
    path: Path  # 逐行注释：执行当前业务语句。
    metadata: dict[str, str] = field(default_factory=dict)  # 逐行注释：设置或更新 metadata 的值。

    def prompt_context(self) -> str:  # 逐行注释：定义函数 prompt_context。
        # 给 prompt 加上明确 skill 名称，方便模型和 trace 都能知道应用了哪条准则。
        return f"应用 skill: {self.name}\n{self.body.strip()}"  # 逐行注释：返回当前计算结果。

    def validation_issues(self) -> list[SkillValidationIssue]:  # 逐行注释：定义函数 validation_issues。
        # 启动状态页会展示这些校验结果，用来发现 Skill 文件格式漂移。
        issues: list[SkillValidationIssue] = []  # 逐行注释：设置或更新 issues 的值。
        if self.path.parent.name != self.name:  # 逐行注释：满足条件时进入该分支。
            issues.append(SkillValidationIssue("WARN", f"目录名 {self.path.parent.name} 与 skill name {self.name} 不一致"))  # 逐行注释：调用 append 完成当前操作。
        if "## Workflow" not in self.body:  # 逐行注释：满足条件时进入该分支。
            issues.append(SkillValidationIssue("WARN", "建议包含 ## Workflow 小节，便于人工审阅和模型稳定加载"))  # 逐行注释：执行当前业务语句。
        if len(self.description) < 20:  # 逐行注释：满足条件时进入该分支。
            issues.append(SkillValidationIssue("WARN", "description 太短，可能无法准确表达触发场景"))  # 逐行注释：调用 append 完成当前操作。
        if self.name == "counselor_handoff_summary" and "```text" not in self.body:  # 逐行注释：满足条件时进入该分支。
            issues.append(SkillValidationIssue("ERROR", "counselor_handoff_summary 必须包含 text 模板"))  # 逐行注释：调用 append 完成当前操作。
        return issues  # 逐行注释：返回当前计算结果。


class MindBridgeSkillRegistry:  # 逐行注释：定义 MindBridgeSkillRegistry 类。
    def __init__(self, root: Path | None = None):  # 逐行注释：定义函数 __init__。
        # 默认读取项目根目录下的 skills，不依赖 Python 包资源。
        self.root = root or Path(__file__).resolve().parents[2] / "skills"  # 逐行注释：设置或更新 root 的值。

    def list_skills(self) -> list[MindBridgeSkill]:  # 逐行注释：定义函数 list_skills。
        # 每次按文件系统扫描，方便本地修改 SKILL.md 后刷新即可生效。
        if not self.root.exists():  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。
        skills = []  # 逐行注释：设置或更新 skills 的值。
        for skill_file in sorted(self.root.glob("*/SKILL.md")):  # 逐行注释：遍历集合并逐项处理。
            skills.append(self._load_skill_file(skill_file))  # 逐行注释：调用 append 完成当前操作。
        return skills  # 逐行注释：返回当前计算结果。

    def status_items(self) -> list[dict]:  # 逐行注释：定义函数 status_items。
        if not self.root.exists():  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。
        items = []  # 逐行注释：设置或更新 items 的值。
        for skill_file in sorted(self.root.glob("*/SKILL.md")):  # 逐行注释：遍历集合并逐项处理。
            try:  # 逐行注释：开始捕获可能出现的异常。
                skill = self._load_skill_file(skill_file)  # 逐行注释：设置或更新 skill 的值。
                issues = skill.validation_issues()  # 逐行注释：设置或更新 issues 的值。
            except SkillLoadError as exc:  # 逐行注释：处理指定异常情况。
                items.append(  # 逐行注释：开始构造当前多行表达式。
                    {  # 逐行注释：开始构造当前多行表达式。
                        "name": skill_file.parent.name,  # 逐行注释：提供当前集合或参数中的一个元素。
                        "status": "FAILED",  # 逐行注释：提供当前集合或参数中的一个元素。
                        "description": str(exc),  # 逐行注释：调用 str 完成当前操作。
                        "path": str(skill_file.relative_to(self.root.parent)),  # 逐行注释：调用 str 完成当前操作。
                        "issues": [{"level": "ERROR", "message": str(exc)}],  # 逐行注释：调用 str 完成当前操作。
                    }  # 逐行注释：结束当前多行表达式。
                )  # 逐行注释：结束当前多行表达式。
                continue  # 逐行注释：跳过本轮循环剩余逻辑。
            has_error = any(issue.level == "ERROR" for issue in issues)  # 逐行注释：调用 any 完成当前操作。
            items.append(  # 逐行注释：开始构造当前多行表达式。
                {  # 逐行注释：开始构造当前多行表达式。
                    "name": skill.name,  # 逐行注释：提供当前集合或参数中的一个元素。
                    "status": "FAILED" if has_error else "READY" if not issues else "WARN",  # 逐行注释：提供当前集合或参数中的一个元素。
                    "description": skill.description,  # 逐行注释：提供当前集合或参数中的一个元素。
                    "path": str(skill.path.relative_to(self.root.parent)),  # 逐行注释：调用 str 完成当前操作。
                    "issues": [{"level": issue.level, "message": issue.message} for issue in issues],  # 逐行注释：提供当前集合或参数中的一个元素。
                    "metadata": skill.metadata,  # 逐行注释：提供当前集合或参数中的一个元素。
                }  # 逐行注释：结束当前多行表达式。
            )  # 逐行注释：结束当前多行表达式。
        return items  # 逐行注释：返回当前计算结果。

    def get_required(self, name: str) -> MindBridgeSkill:  # 逐行注释：定义函数 get_required。
        for skill in self.list_skills():  # 逐行注释：遍历集合并逐项处理。
            if skill.name == name:  # 逐行注释：满足条件时进入该分支。
                return skill  # 逐行注释：返回当前计算结果。
        raise SkillLoadError(f"required standard skill not found: {name}")  # 逐行注释：抛出异常并中断当前流程。

    def template_for(self, name: str) -> str:  # 逐行注释：定义函数 template_for。
        # counselor_handoff_summary 使用 fenced text 模板生成后台交接摘要。
        skill = self.get_required(name)  # 逐行注释：设置或更新 skill 的值。
        match = re.search(r"```text\s*\n(?P<template>.*?)\n```", skill.body, re.DOTALL)  # 逐行注释：设置或更新 match 的值。
        if match is None:  # 逐行注释：满足条件时进入该分支。
            raise SkillLoadError(f"standard skill {name} does not define a text template")  # 逐行注释：抛出异常并中断当前流程。
        return match.group("template").strip()  # 逐行注释：返回当前计算结果。

    def _load_skill_file(self, path: Path) -> MindBridgeSkill:  # 逐行注释：定义函数 _load_skill_file。
        # 只实现项目所需的简易 frontmatter 解析，避免引入额外 YAML 依赖。
        text = path.read_text(encoding="utf-8")  # 逐行注释：设置或更新 text 的值。
        metadata, body = _split_frontmatter(text, path)  # 逐行注释：设置或更新 metadata, body 的值。
        name = metadata.get("name") or path.parent.name  # 逐行注释：设置或更新 name 的值。
        description = metadata.get("description", "")  # 逐行注释：设置或更新 description 的值。
        if not name.strip():  # 逐行注释：满足条件时进入该分支。
            raise SkillLoadError(f"{path} is missing frontmatter name")  # 逐行注释：抛出异常并中断当前流程。
        if not description.strip():  # 逐行注释：满足条件时进入该分支。
            raise SkillLoadError(f"{path} is missing frontmatter description")  # 逐行注释：抛出异常并中断当前流程。
        if not body.strip():  # 逐行注释：满足条件时进入该分支。
            raise SkillLoadError(f"{path} is missing skill body")  # 逐行注释：抛出异常并中断当前流程。
        return MindBridgeSkill(name=name.strip(), description=description.strip(), body=body.strip(), path=path, metadata=metadata)  # 逐行注释：返回当前计算结果。


class MindBridgeSkillLibrary:  # 逐行注释：定义 MindBridgeSkillLibrary 类。
    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def registry() -> MindBridgeSkillRegistry:  # 逐行注释：定义函数 registry。
        return MindBridgeSkillRegistry()  # 逐行注释：返回当前计算结果。

    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def list_skills() -> list[MindBridgeSkill]:  # 逐行注释：定义函数 list_skills。
        return MindBridgeSkillLibrary.registry().list_skills()  # 逐行注释：返回当前计算结果。

    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def status_items() -> list[dict]:  # 逐行注释：定义函数 status_items。
        return MindBridgeSkillLibrary.registry().status_items()  # 逐行注释：返回当前计算结果。

    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def response_skill_context(intent: IntentType, risk: RiskLevel, text: str) -> str:  # 逐行注释：定义函数 response_skill_context。
        # 根据意图、风险等级和关键词选择要注入最终回答 prompt 的 Skills。
        names = MindBridgeSkillLibrary.response_skill_names(intent, risk, text)  # 逐行注释：设置或更新 names 的值。
        registry = MindBridgeSkillLibrary.registry()  # 逐行注释：设置或更新 registry 的值。
        return "\n\n".join(registry.get_required(name).prompt_context() for name in names)  # 逐行注释：返回当前计算结果。

    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def response_skill_names(intent: IntentType, risk: RiskLevel, text: str) -> list[str]:  # 逐行注释：定义函数 response_skill_names。
        # 普通聊天不注入心理支持技能；咨询/风险场景才启用相关准则。
        if intent == IntentType.CHAT:  # 逐行注释：满足条件时进入该分支。
            return []  # 逐行注释：返回当前计算结果。

        if risk == RiskLevel.HIGH:  # 逐行注释：满足条件时进入该分支。
            return ["supportive_response_baseline", "high_risk_safety_plan"]  # 逐行注释：返回当前计算结果。

        lowered = text.lower()  # 逐行注释：设置或更新 lowered 的值。
        names = ["supportive_response_baseline", "referral_resource_guidance"]  # 逐行注释：设置或更新 names 的值。
        if _contains_any(lowered, ["焦虑", "惊恐", "恐慌", "panic", "anxious", "崩溃", "呼吸"]):  # 逐行注释：满足条件时进入该分支。
            names.append("anxiety_grounding_support")  # 逐行注释：调用 append 完成当前操作。
        if _contains_any(lowered, ["失眠", "睡不着", "睡眠", "熬夜", "sleep", "insomnia"]):  # 逐行注释：满足条件时进入该分支。
            names.append("sleep_routine_support")  # 逐行注释：调用 append 完成当前操作。
        if _contains_any(lowered, ["考试", "挂科", "绩点", "论文", "作业", "学业", "学习", "academic", "exam"]):  # 逐行注释：满足条件时进入该分支。
            names.append("academic_stress_planning")  # 逐行注释：调用 append 完成当前操作。
        return _dedupe(names)  # 逐行注释：返回当前计算结果。

    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def high_risk_safety_plan_prompt() -> str:  # 逐行注释：定义函数 high_risk_safety_plan_prompt。
        return MindBridgeSkillLibrary.registry().get_required("high_risk_safety_plan").prompt_context()  # 逐行注释：返回当前计算结果。

    @staticmethod  # 逐行注释：为下面的定义应用装饰器。
    def counselor_handoff_summary(report: PsychologicalReport, user: UserAccount | None) -> str:  # 逐行注释：定义函数 counselor_handoff_summary。
        # 高风险/中风险报告会生成给管理员看的交接摘要，不直接展示给学生。
        template = MindBridgeSkillLibrary.registry().template_for("counselor_handoff_summary")  # 逐行注释：设置或更新 template 的值。
        student = _student_label(user, report.user_id)  # 逐行注释：设置或更新 student 的值。
        urgency = "立即跟进" if report.risk_level == RiskLevel.HIGH.value else "尽快跟进"  # 逐行注释：执行当前业务语句。
        next_steps = [  # 逐行注释：设置或更新 next_steps 的值。
            f"{urgency}，确认学生当前位置、身边是否有人陪伴，以及当前是否安全。",  # 逐行注释：提供当前集合或参数中的一个元素。
            "联系学生本人或其可用的现实支持人，并记录已采取的联系方式。",  # 逐行注释：提供当前集合或参数中的一个元素。
            "必要时联系校园保卫、心理中心值班老师或当地紧急救助。",  # 逐行注释：提供当前集合或参数中的一个元素。
            "将后续安排、接手人和下一次复访时间写入个案备注。",  # 逐行注释：提供当前集合或参数中的一个元素。
        ]  # 逐行注释：结束当前多行表达式。
        return _render_template(  # 逐行注释：返回当前计算结果。
            template,  # 逐行注释：提供当前集合或参数中的一个元素。
            {  # 逐行注释：开始构造当前多行表达式。
                "report_id": str(report.id),  # 逐行注释：调用 str 完成当前操作。
                "student": student,  # 逐行注释：提供当前集合或参数中的一个元素。
                "risk_level": report.risk_level,  # 逐行注释：提供当前集合或参数中的一个元素。
                "emotion": report.emotion,  # 逐行注释：提供当前集合或参数中的一个元素。
                "confidence": f"{report.confidence:.2f}",  # 逐行注释：提供当前集合或参数中的一个元素。
                "summary": report.summary,  # 逐行注释：提供当前集合或参数中的一个元素。
                "next_steps": "\n".join(f"- {step}" for step in next_steps),  # 逐行注释：调用 join 完成当前操作。
                "content_excerpt": _truncate(report.content, 700),  # 逐行注释：调用 _truncate 完成当前操作。
            },  # 逐行注释：结束当前多行表达式。
        )  # 逐行注释：结束当前多行表达式。


def _split_frontmatter(text: str, path: Path) -> tuple[dict[str, str], str]:  # 逐行注释：定义函数 _split_frontmatter。
    # Skill 文件必须包含 name/description 等元数据，便于状态页和选择逻辑使用。
    if not text.startswith("---\n"):  # 逐行注释：满足条件时进入该分支。
        raise SkillLoadError(f"{path} is missing YAML frontmatter")  # 逐行注释：抛出异常并中断当前流程。
    end = text.find("\n---", 4)  # 逐行注释：设置或更新 end 的值。
    if end == -1:  # 逐行注释：满足条件时进入该分支。
        raise SkillLoadError(f"{path} has unterminated YAML frontmatter")  # 逐行注释：抛出异常并中断当前流程。
    metadata = {}  # 逐行注释：设置或更新 metadata 的值。
    for line in text[4:end].splitlines():  # 逐行注释：遍历集合并逐项处理。
        stripped = line.strip()  # 逐行注释：设置或更新 stripped 的值。
        if not stripped or stripped.startswith("#"):  # 逐行注释：满足条件时进入该分支。
            continue  # 逐行注释：跳过本轮循环剩余逻辑。
        if ":" not in stripped:  # 逐行注释：满足条件时进入该分支。
            raise SkillLoadError(f"{path} has invalid frontmatter line: {line}")  # 逐行注释：抛出异常并中断当前流程。
        key, value = stripped.split(":", 1)  # 逐行注释：设置或更新 key, value 的值。
        metadata[key.strip()] = value.strip().strip("\"'")  # 逐行注释：设置或更新 metadata[key.strip()] 的值。
    return metadata, text[end + len("\n---") :].strip()  # 逐行注释：返回当前计算结果。


def _contains_any(text: str, terms: list[str]) -> bool:  # 逐行注释：定义函数 _contains_any。
    return any(term in text for term in terms)  # 逐行注释：返回当前计算结果。


def _dedupe(values: list[str]) -> list[str]:  # 逐行注释：定义函数 _dedupe。
    # 保持原始顺序去重，避免重复注入同一个 Skill。
    seen = set()  # 逐行注释：设置或更新 seen 的值。
    result = []  # 逐行注释：设置或更新 result 的值。
    for value in values:  # 逐行注释：遍历集合并逐项处理。
        if value in seen:  # 逐行注释：满足条件时进入该分支。
            continue  # 逐行注释：跳过本轮循环剩余逻辑。
        seen.add(value)  # 逐行注释：调用 add 完成当前操作。
        result.append(value)  # 逐行注释：调用 append 完成当前操作。
    return result  # 逐行注释：返回当前计算结果。


def _render_template(template: str, values: dict[str, str]) -> str:  # 逐行注释：定义函数 _render_template。
    # 交接摘要模板只需要简单变量替换，避免引入模板引擎。
    rendered = template  # 逐行注释：设置或更新 rendered 的值。
    for key, value in values.items():  # 逐行注释：遍历集合并逐项处理。
        rendered = rendered.replace("{{" + key + "}}", value)  # 逐行注释：设置或更新 rendered 的值。
    return rendered  # 逐行注释：返回当前计算结果。


def _student_label(user: UserAccount | None, user_id: int) -> str:  # 逐行注释：定义函数 _student_label。
    if user is None:  # 逐行注释：满足条件时进入该分支。
        return f"userId={user_id}"  # 逐行注释：返回当前计算结果。
    if user.display_name:  # 逐行注释：满足条件时进入该分支。
        return f"{user.display_name} ({user.username})"  # 逐行注释：返回当前计算结果。
    return user.username  # 逐行注释：返回当前计算结果。


def _truncate(text: str, limit: int) -> str:  # 逐行注释：定义函数 _truncate。
    normalized = " ".join((text or "").split())  # 逐行注释：设置或更新 normalized 的值。
    if len(normalized) <= limit:  # 逐行注释：满足条件时进入该分支。
        return normalized  # 逐行注释：返回当前计算结果。
    return f"{normalized[:limit - 3]}..."  # 逐行注释：返回当前计算结果。

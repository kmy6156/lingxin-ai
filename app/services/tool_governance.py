
from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
from dataclasses import asdict, dataclass  # 逐行注释：从 dataclasses 导入当前文件需要的对象。
from datetime import datetime  # 逐行注释：从 datetime 导入当前文件需要的对象。
from typing import Any  # 逐行注释：从 typing 导入当前文件需要的对象。

from sqlalchemy.orm import Session  # 逐行注释：从 sqlalchemy.orm 导入当前文件需要的对象。

from app.core.enums import RiskLevel, ToolJobKind  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。
from app.models.entities import PsychologicalReport, ToolAuditRecord, ToolJob  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。


@dataclass(frozen=True)  # 逐行注释：为下面的定义应用装饰器。
class ToolPolicy:  # 逐行注释：定义 ToolPolicy 类。
    # 每种工具声明允许处理的风险等级，避免低风险报告触发高风险副作用。
    name: str  # 逐行注释：执行当前业务语句。
    description: str  # 逐行注释：执行当前业务语句。
    allowed_risks: tuple[str, ...]  # 逐行注释：执行当前业务语句。
    requires_report: bool = True  # 逐行注释：设置或更新 requires_report 的值。


class ToolPolicyRegistry:  # 逐行注释：定义 ToolPolicyRegistry 类。
    # 工具治理策略集中定义，测试可以直接验证每种工具的授权边界。
    POLICIES: dict[str, ToolPolicy] = {  # 逐行注释：设置或更新 POLICIES: dict[str, ToolPolicy] 的值。
        ToolJobKind.EXCEL_REPORT.value: ToolPolicy(  # 逐行注释：开始构造当前多行表达式。
            name=ToolJobKind.EXCEL_REPORT.value,  # 逐行注释：设置或更新 name 的值。
            description="Write a psychological report row into the counselor-facing Excel ledger.",  # 逐行注释：设置或更新 description 的值。
            allowed_risks=(RiskLevel.LOW.value, RiskLevel.MEDIUM.value, RiskLevel.HIGH.value),  # 逐行注释：设置或更新 allowed_risks 的值。
        ),  # 逐行注释：结束当前多行表达式。
        ToolJobKind.CASE_CREATE.value: ToolPolicy(  # 逐行注释：开始构造当前多行表达式。
            name=ToolJobKind.CASE_CREATE.value,  # 逐行注释：设置或更新 name 的值。
            description="Create or reuse a counselor-facing risk case for medium/high risk reports.",  # 逐行注释：设置或更新 description 的值。
            allowed_risks=(RiskLevel.MEDIUM.value, RiskLevel.HIGH.value),  # 逐行注释：设置或更新 allowed_risks 的值。
        ),  # 逐行注释：结束当前多行表达式。
        ToolJobKind.ALERT_SEND.value: ToolPolicy(  # 逐行注释：开始构造当前多行表达式。
            name=ToolJobKind.ALERT_SEND.value,  # 逐行注释：设置或更新 name 的值。
            description="Send or log an urgent counselor alert for high risk reports.",  # 逐行注释：设置或更新 description 的值。
            allowed_risks=(RiskLevel.HIGH.value,),  # 逐行注释：设置或更新 allowed_risks 的值。
        ),  # 逐行注释：结束当前多行表达式。
        ToolJobKind.RISK_ALERT.value: ToolPolicy(  # 逐行注释：开始构造当前多行表达式。
            name=ToolJobKind.RISK_ALERT.value,  # 逐行注释：设置或更新 name 的值。
            description="Legacy high-risk alert action; retained for compatibility.",  # 逐行注释：设置或更新 description 的值。
            allowed_risks=(RiskLevel.HIGH.value,),  # 逐行注释：设置或更新 allowed_risks 的值。
        ),  # 逐行注释：结束当前多行表达式。
    }  # 逐行注释：结束当前多行表达式。

    @classmethod  # 逐行注释：为下面的定义应用装饰器。
    def policy_for(cls, tool_name: str) -> ToolPolicy | None:  # 逐行注释：定义函数 policy_for。
        return cls.POLICIES.get(tool_name)  # 逐行注释：返回当前计算结果。

    @classmethod  # 逐行注释：为下面的定义应用装饰器。
    def authorize(cls, tool_name: str, report: PsychologicalReport | None) -> tuple[bool, str, ToolPolicy | None]:  # 逐行注释：定义函数 authorize。
        # 返回三元组而不是直接抛错，便于调用方同时写审计记录和决定是否中断。
        policy = cls.policy_for(tool_name)  # 逐行注释：设置或更新 policy 的值。
        if policy is None:  # 逐行注释：满足条件时进入该分支。
            return False, f"未知工具：{tool_name}", None  # 逐行注释：返回当前计算结果。
        if policy.requires_report and report is None:  # 逐行注释：满足条件时进入该分支。
            return False, "工具执行需要心理报告，但未找到 report", policy  # 逐行注释：返回当前计算结果。
        risk = report.risk_level if report is not None else ""  # 逐行注释：设置或更新 risk 的值。
        if risk not in policy.allowed_risks:  # 逐行注释：满足条件时进入该分支。
            return False, f"工具 {tool_name} 不允许处理风险等级 {risk}", policy  # 逐行注释：返回当前计算结果。
        return True, "允许执行", policy  # 逐行注释：返回当前计算结果。


class ToolGovernanceService:  # 逐行注释：定义 ToolGovernanceService 类。
    def __init__(self, db: Session):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。

    def start_job(self, job: ToolJob, report: PsychologicalReport | None) -> ToolAuditRecord:  # 逐行注释：定义函数 start_job。
        # 任务开始前记录一次授权审计，即使被阻断也能在后台看到原因。
        allowed, reason, policy = ToolPolicyRegistry.authorize(job.kind, report)  # 逐行注释：设置或更新 allowed, reason, policy 的值。
        record = ToolAuditRecord(  # 逐行注释：设置或更新 record 的值。
            job_id=job.id,  # 逐行注释：设置或更新 job_id 的值。
            report_id=job.report_id,  # 逐行注释：设置或更新 report_id 的值。
            tool_name=job.kind,  # 逐行注释：设置或更新 tool_name 的值。
            policy=policy.name if policy else "unknown",  # 逐行注释：设置或更新 policy 的值。
            allowed=allowed,  # 逐行注释：设置或更新 allowed 的值。
            status="AUTHORIZED" if allowed else "BLOCKED",  # 逐行注释：设置或更新 status 的值。
            reason=reason,  # 逐行注释：设置或更新 reason 的值。
            payload=_json(  # 逐行注释：设置或更新 payload 的值。
                {  # 逐行注释：开始构造当前多行表达式。
                    "jobId": job.id,  # 逐行注释：提供当前集合或参数中的一个元素。
                    "kind": job.kind,  # 逐行注释：提供当前集合或参数中的一个元素。
                    "attempts": job.attempts,  # 逐行注释：提供当前集合或参数中的一个元素。
                    "riskLevel": report.risk_level if report is not None else None,  # 逐行注释：提供当前集合或参数中的一个元素。
                    "policy": asdict(policy) if policy else None,  # 逐行注释：调用 asdict 完成当前操作。
                }  # 逐行注释：结束当前多行表达式。
            ),  # 逐行注释：结束当前多行表达式。
        )  # 逐行注释：结束当前多行表达式。
        self.db.add(record)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        self.db.refresh(record)  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。

    def require_allowed(self, job: ToolJob, report: PsychologicalReport | None) -> None:  # 逐行注释：定义函数 require_allowed。
        # 需要强制阻断时使用该方法，把未授权工具转成运行时错误。
        allowed, reason, _ = ToolPolicyRegistry.authorize(job.kind, report)  # 逐行注释：设置或更新 allowed, reason, _ 的值。
        if not allowed:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(reason)  # 逐行注释：抛出异常并中断当前流程。

    def finish(self, record: ToolAuditRecord, status: str, reason: str = "", payload: dict[str, Any] | None = None) -> ToolAuditRecord:  # 逐行注释：定义函数 finish。
        # 工具执行结束后补全状态和 payload，形成完整审计闭环。
        record.status = status  # 逐行注释：设置或更新 record.status 的值。
        record.reason = reason or record.reason  # 逐行注释：设置或更新 record.reason 的值。
        if payload is not None:  # 逐行注释：满足条件时进入该分支。
            record.payload = _json(payload)  # 逐行注释：设置或更新 record.payload 的值。
        record.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 record.updated_at 的值。
        self.db.add(record)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。


def _json(value: Any) -> str:  # 逐行注释：定义函数 _json。
    # 审计 payload 存为 JSON 字符串，方便直接落入 Text 字段。
    return json.dumps(value, ensure_ascii=False, default=str)  # 逐行注释：返回当前计算结果。

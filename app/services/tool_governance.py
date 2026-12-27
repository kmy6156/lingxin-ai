
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.enums import RiskLevel, ToolJobKind
from app.models.entities import PsychologicalReport, ToolAuditRecord, ToolJob


@dataclass(frozen=True)
class ToolPolicy:
    # 每种工具声明允许处理的风险等级，避免低风险报告触发高风险副作用。
    name: str
    description: str
    allowed_risks: tuple[str, ...]
    requires_report: bool = True


class ToolPolicyRegistry:
    # 工具治理策略集中定义，测试可以直接验证每种工具的授权边界。
    POLICIES: dict[str, ToolPolicy] = {
        ToolJobKind.EXCEL_REPORT.value: ToolPolicy(
            name=ToolJobKind.EXCEL_REPORT.value,
            description="Write a psychological report row into the counselor-facing Excel ledger.",
            allowed_risks=(RiskLevel.LOW.value, RiskLevel.MEDIUM.value, RiskLevel.HIGH.value),
        ),
        ToolJobKind.CASE_CREATE.value: ToolPolicy(
            name=ToolJobKind.CASE_CREATE.value,
            description="Create or reuse a counselor-facing risk case for medium/high risk reports.",
            allowed_risks=(RiskLevel.MEDIUM.value, RiskLevel.HIGH.value),
        ),
        ToolJobKind.ALERT_SEND.value: ToolPolicy(
            name=ToolJobKind.ALERT_SEND.value,
            description="Send or log an urgent counselor alert for high risk reports.",
            allowed_risks=(RiskLevel.HIGH.value,),
        ),
        ToolJobKind.RISK_ALERT.value: ToolPolicy(
            name=ToolJobKind.RISK_ALERT.value,
            description="Legacy high-risk alert action; retained for compatibility.",
            allowed_risks=(RiskLevel.HIGH.value,),
        ),
    }

    @classmethod
    def policy_for(cls, tool_name: str) -> ToolPolicy | None:
        return cls.POLICIES.get(tool_name)

    @classmethod
    def authorize(cls, tool_name: str, report: PsychologicalReport | None) -> tuple[bool, str, ToolPolicy | None]:
        # 返回三元组而不是直接抛错，便于调用方同时写审计记录和决定是否中断。
        policy = cls.policy_for(tool_name)
        if policy is None:
            return False, f"未知工具：{tool_name}", None
        if policy.requires_report and report is None:
            return False, "工具执行需要心理报告，但未找到 report", policy
        risk = report.risk_level if report is not None else ""
        if risk not in policy.allowed_risks:
            return False, f"工具 {tool_name} 不允许处理风险等级 {risk}", policy
        return True, "允许执行", policy


class ToolGovernanceService:
    def __init__(self, db: Session):
        self.db = db

    def start_job(self, job: ToolJob, report: PsychologicalReport | None) -> ToolAuditRecord:
        # 任务开始前记录一次授权审计，即使被阻断也能在后台看到原因。
        allowed, reason, policy = ToolPolicyRegistry.authorize(job.kind, report)
        record = ToolAuditRecord(
            job_id=job.id,
            report_id=job.report_id,
            tool_name=job.kind,
            policy=policy.name if policy else "unknown",
            allowed=allowed,
            status="AUTHORIZED" if allowed else "BLOCKED",
            reason=reason,
            payload=_json(
                {
                    "jobId": job.id,
                    "kind": job.kind,
                    "attempts": job.attempts,
                    "riskLevel": report.risk_level if report is not None else None,
                    "policy": asdict(policy) if policy else None,
                }
            ),
        )
        self.db.add(record)
        self.db.commit()
        self.db.refresh(record)
        return record

    def require_allowed(self, job: ToolJob, report: PsychologicalReport | None) -> None:
        # 需要强制阻断时使用该方法，把未授权工具转成运行时错误。
        allowed, reason, _ = ToolPolicyRegistry.authorize(job.kind, report)
        if not allowed:
            raise RuntimeError(reason)

    def finish(self, record: ToolAuditRecord, status: str, reason: str = "", payload: dict[str, Any] | None = None) -> ToolAuditRecord:
        # 工具执行结束后补全状态和 payload，形成完整审计闭环。
        record.status = status
        record.reason = reason or record.reason
        if payload is not None:
            record.payload = _json(payload)
        record.updated_at = datetime.utcnow()
        self.db.add(record)
        self.db.commit()
        return record


def _json(value: Any) -> str:
    # 审计 payload 存为 JSON 字符串，方便直接落入 Text 字段。
    return json.dumps(value, ensure_ascii=False, default=str)

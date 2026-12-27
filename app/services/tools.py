from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import smtplib  # 逐行注释：导入当前文件需要的模块。
import ssl  # 逐行注释：导入当前文件需要的模块。
import threading  # 逐行注释：导入当前文件需要的模块。
from datetime import datetime  # 逐行注释：从 datetime 导入当前文件需要的对象。
from email.message import EmailMessage  # 逐行注释：从 email.message 导入当前文件需要的对象。
from pathlib import Path  # 逐行注释：从 pathlib 导入当前文件需要的对象。

from openpyxl import Workbook, load_workbook  # 逐行注释：从 openpyxl 导入当前文件需要的对象。
from sqlalchemy.orm import Session  # 逐行注释：从 sqlalchemy.orm 导入当前文件需要的对象。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.core.enums import RiskCaseStatus, ToolStatus  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。
from app.models.entities import AlertRecord, CaseNote, ExcelRecord, PsychologicalReport, RiskCase, UserAccount  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。
from app.services.skills import MindBridgeSkillLibrary  # 逐行注释：从 app.services.skills 导入当前文件需要的对象。


EXCEL_WRITE_LOCK = threading.Lock()  # 逐行注释：设置或更新 EXCEL_WRITE_LOCK 的值。


class ToolOrchestrationService:  # 逐行注释：定义 ToolOrchestrationService 类。
    def __init__(self, db: Session, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。

    def write_excel(self, report: PsychologicalReport) -> ExcelRecord:  # 逐行注释：定义函数 write_excel。
        # Excel 写入需要幂等：同一个报告成功写过后直接复用记录，避免重复台账行。
        existing = (  # 逐行注释：设置或更新 existing 的值。
            self.db.query(ExcelRecord)  # 逐行注释：调用当前对象的方法完成处理。
            .filter(ExcelRecord.report_id == report.id, ExcelRecord.status == ToolStatus.SUCCESS.value)  # 逐行注释：调用 filter 完成当前操作。
            .first()  # 逐行注释：调用 first 完成当前操作。
        )  # 逐行注释：结束当前多行表达式。
        if existing is not None:  # 逐行注释：满足条件时进入该分支。
            return existing  # 逐行注释：返回当前计算结果。
        path = Path(self.settings.excel_path)  # 逐行注释：设置或更新 path 的值。
        path.parent.mkdir(parents=True, exist_ok=True)  # 逐行注释：设置或更新 path.parent.mkdir(parents 的值。
        # openpyxl 写文件不是并发安全的，用进程内锁串行化写入。
        with EXCEL_WRITE_LOCK:  # 逐行注释：进入上下文管理器并自动处理资源。
            if path.exists():  # 逐行注释：满足条件时进入该分支。
                workbook = load_workbook(path)  # 逐行注释：设置或更新 workbook 的值。
                sheet = workbook.active  # 逐行注释：设置或更新 sheet 的值。
            else:  # 逐行注释：处理前面条件都不满足的情况。
                workbook = Workbook()  # 逐行注释：设置或更新 workbook 的值。
                sheet = workbook.active  # 逐行注释：设置或更新 sheet 的值。
                sheet.title = "聆心AI Risk Ledger"  # 逐行注释：设置或更新 sheet.title 的值。
                sheet.append(["reportId", "riskLevel", "emotion", "confidence", "summary", "createdAt"])  # 逐行注释：调用 append 完成当前操作。
            sheet.append([report.id, report.risk_level, report.emotion, report.confidence, report.summary, report.created_at.isoformat()])  # 逐行注释：调用 append 完成当前操作。
            workbook.save(path)  # 逐行注释：调用 save 完成当前操作。
        record = ExcelRecord(report_id=report.id, file_path=str(path), status=ToolStatus.SUCCESS.value, message="Excel 台账已写入")  # 逐行注释：设置或更新 record 的值。
        self.db.add(record)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。

    def create_case(self, report: PsychologicalReport) -> RiskCase:  # 逐行注释：定义函数 create_case。
        # 中高风险报告会创建或复用一个风险个案，供管理员后续跟进。
        existing = self.db.query(RiskCase).filter(RiskCase.report_id == report.id).first()  # 逐行注释：调用 query 完成当前操作。
        if existing is not None:  # 逐行注释：满足条件时进入该分支。
            return existing  # 逐行注释：返回当前计算结果。
        user = self.db.get(UserAccount, report.user_id)  # 逐行注释：设置或更新 user 的值。
        case = RiskCase(  # 逐行注释：设置或更新 case 的值。
            report_id=report.id,  # 逐行注释：设置或更新 report_id 的值。
            risk_level=report.risk_level,  # 逐行注释：设置或更新 risk_level 的值。
            status=RiskCaseStatus.OPEN.value,  # 逐行注释：设置或更新 status 的值。
            owner=self._primary_owner(),  # 逐行注释：设置或更新 owner 的值。
            summary=report.summary,  # 逐行注释：设置或更新 summary 的值。
            handoff_summary=MindBridgeSkillLibrary.counselor_handoff_summary(report, user),  # 逐行注释：设置或更新 handoff_summary 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.db.add(case)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return case  # 逐行注释：返回当前计算结果。

    def send_case_alert(self, case: RiskCase) -> AlertRecord:  # 逐行注释：定义函数 send_case_alert。
        # 发送预警成功后，把个案状态推进到 ALERT_SENT。
        report = self.db.get(PsychologicalReport, case.report_id)  # 逐行注释：设置或更新 report 的值。
        if report is None:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(f"report {case.report_id} not found")  # 逐行注释：抛出异常并中断当前流程。
        record = self.notify(report, case)  # 逐行注释：设置或更新 record 的值。
        if record.status == ToolStatus.SUCCESS.value and case.status == RiskCaseStatus.OPEN.value:  # 逐行注释：满足条件时进入该分支。
            case.status = RiskCaseStatus.ALERT_SENT.value  # 逐行注释：设置或更新 case.status 的值。
        case.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 case.updated_at 的值。
        self.db.add(case)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。

    def acknowledge_case(self, case_id: int, actor: str, note: str = "") -> RiskCase:  # 逐行注释：定义函数 acknowledge_case。
        # 管理员确认接手后记录确认人、时间和一条个案备注。
        case = self.db.get(RiskCase, case_id)  # 逐行注释：匹配当前模式分支。
        if case is None:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(f"case {case_id} not found")  # 逐行注释：抛出异常并中断当前流程。
        actor_name = actor.strip() or "unknown"  # 逐行注释：设置或更新 actor_name 的值。
        case.status = RiskCaseStatus.ACKNOWLEDGED.value  # 逐行注释：设置或更新 case.status 的值。
        case.acknowledged_by = actor_name  # 逐行注释：设置或更新 case.acknowledged_by 的值。
        case.acknowledged_at = datetime.utcnow()  # 逐行注释：设置或更新 case.acknowledged_at 的值。
        case.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 case.updated_at 的值。
        self.db.add(case)  # 逐行注释：调用当前对象的方法完成处理。
        self._add_case_note(case.id, actor_name, note.strip() or "已确认接手该个案")  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return case  # 逐行注释：返回当前计算结果。

    def add_case_note(self, case_id: int, actor: str, note: str) -> CaseNote:  # 逐行注释：定义函数 add_case_note。
        case = self.db.get(RiskCase, case_id)  # 逐行注释：匹配当前模式分支。
        if case is None:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(f"case {case_id} not found")  # 逐行注释：抛出异常并中断当前流程。
        case.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 case.updated_at 的值。
        self.db.add(case)  # 逐行注释：调用当前对象的方法完成处理。
        record = self._add_case_note(case.id, actor.strip() or "unknown", note.strip())  # 逐行注释：设置或更新 record 的值。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。

    def notify(self, report: PsychologicalReport, case: RiskCase | None = None) -> AlertRecord:  # 逐行注释：定义函数 notify。
        # 预警发送也做幂等，避免重试时重复通知同一报告。
        existing = (  # 逐行注释：设置或更新 existing 的值。
            self.db.query(AlertRecord)  # 逐行注释：调用当前对象的方法完成处理。
            .filter(AlertRecord.report_id == report.id, AlertRecord.status == ToolStatus.SUCCESS.value)  # 逐行注释：调用 filter 完成当前操作。
            .first()  # 逐行注释：调用 first 完成当前操作。
        )  # 逐行注释：结束当前多行表达式。
        if existing is not None:  # 逐行注释：满足条件时进入该分支。
            return existing  # 逐行注释：返回当前计算结果。
        recipient = self.settings.alert_email_to.strip() or "unconfigured"  # 逐行注释：设置或更新 recipient 的值。
        mode = self.settings.alert_email_delivery_mode.strip().lower()  # 逐行注释：设置或更新 mode 的值。
        # log 模式适合本地演示和测试：只落库不真正发邮件。
        if mode == "log":  # 逐行注释：满足条件时进入该分支。
            return self._save_alert(  # 逐行注释：返回当前计算结果。
                report,  # 逐行注释：提供当前集合或参数中的一个元素。
                recipient if recipient != "unconfigured" else "log",  # 逐行注释：提供当前集合或参数中的一个元素。
                ToolStatus.SUCCESS.value,  # 逐行注释：提供当前集合或参数中的一个元素。
                f"高风险预警已记录：reportId={report.id}，caseId={case.id if case else 'none'}，deliveryMode=log",  # 逐行注释：提供日志模式下的预警记录说明。
            )  # 逐行注释：结束当前多行表达式。
        if mode != "smtp":  # 逐行注释：满足条件时进入该分支。
            return self._save_alert(  # 逐行注释：返回当前计算结果。
                report,  # 逐行注释：提供当前集合或参数中的一个元素。
                recipient,  # 逐行注释：提供当前集合或参数中的一个元素。
                ToolStatus.FAILED.value,  # 逐行注释：提供当前集合或参数中的一个元素。
                f"高风险预警邮件未发送：未知投递模式 {self.settings.alert_email_delivery_mode}",  # 逐行注释：提供当前集合或参数中的一个元素。
            )  # 逐行注释：结束当前多行表达式。
        missing = self._missing_email_config()  # 逐行注释：设置或更新 missing 的值。
        if missing:  # 逐行注释：满足条件时进入该分支。
            return self._save_alert(  # 逐行注释：返回当前计算结果。
                report,  # 逐行注释：提供当前集合或参数中的一个元素。
                recipient,  # 逐行注释：提供当前集合或参数中的一个元素。
                ToolStatus.FAILED.value,  # 逐行注释：提供当前集合或参数中的一个元素。
                f"高风险预警邮件未发送：缺少配置 {', '.join(missing)}",  # 逐行注释：调用 join 完成当前操作。
            )  # 逐行注释：结束当前多行表达式。
        try:  # 逐行注释：开始捕获可能出现的异常。
            self._send_alert_email(report, case)  # 逐行注释：调用当前对象的方法完成处理。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            return self._save_alert(  # 逐行注释：返回当前计算结果。
                report,  # 逐行注释：提供当前集合或参数中的一个元素。
                recipient,  # 逐行注释：提供当前集合或参数中的一个元素。
                ToolStatus.FAILED.value,  # 逐行注释：提供当前集合或参数中的一个元素。
                f"高风险预警邮件发送失败：{type(exc).__name__}: {exc}",  # 逐行注释：调用 type 完成当前操作。
            )  # 逐行注释：结束当前多行表达式。
        return self._save_alert(report, recipient, ToolStatus.SUCCESS.value, f"高风险预警邮件已发送：reportId={report.id}")  # 逐行注释：返回当前计算结果。

    def _save_alert(self, report: PsychologicalReport, recipient: str, status: str, message: str) -> AlertRecord:  # 逐行注释：定义函数 _save_alert。
        record = AlertRecord(  # 逐行注释：设置或更新 record 的值。
            report_id=report.id,  # 逐行注释：设置或更新 report_id 的值。
            channel="email",  # 逐行注释：设置或更新 channel 的值。
            recipient=recipient,  # 逐行注释：设置或更新 recipient 的值。
            status=status,  # 逐行注释：设置或更新 status 的值。
            message=message,  # 逐行注释：设置或更新 message 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.db.add(record)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。

    def _add_case_note(self, case_id: int, actor: str, note: str) -> CaseNote:  # 逐行注释：定义函数 _add_case_note。
        if not note:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError("case note cannot be empty")  # 逐行注释：抛出异常并中断当前流程。
        record = CaseNote(case_id=case_id, actor=actor, note=note)  # 逐行注释：设置或更新 record 的值。
        self.db.add(record)  # 逐行注释：调用当前对象的方法完成处理。
        return record  # 逐行注释：返回当前计算结果。

    def _missing_email_config(self) -> list[str]:  # 逐行注释：定义函数 _missing_email_config。
        # SMTP 模式下先检查必要配置，把缺项写进 AlertRecord 便于后台排查。
        missing = []  # 逐行注释：设置或更新 missing 的值。
        if not self.settings.smtp_host.strip():  # 逐行注释：满足条件时进入该分支。
            missing.append("SMTP_HOST")  # 逐行注释：调用 append 完成当前操作。
        if not self._sender():  # 逐行注释：满足条件时进入该分支。
            missing.append("ALERT_EMAIL_FROM 或 SMTP_USERNAME")  # 逐行注释：调用 append 完成当前操作。
        if not self._recipients():  # 逐行注释：满足条件时进入该分支。
            missing.append("ALERT_EMAIL_TO")  # 逐行注释：调用 append 完成当前操作。
        return missing  # 逐行注释：返回当前计算结果。

    def _send_alert_email(self, report: PsychologicalReport, case: RiskCase | None = None) -> None:  # 逐行注释：定义函数 _send_alert_email。
        # 支持 SMTP_SSL 和 STARTTLS 两种常见邮件投递方式。
        message = EmailMessage()  # 逐行注释：设置或更新 message 的值。
        message["Subject"] = f"{self.settings.alert_email_subject_prefix} reportId={report.id}"  # 逐行注释：设置或更新 message["Subject"] 的值。
        message["From"] = self._sender()  # 逐行注释：设置或更新 message["From"] 的值。
        message["To"] = ", ".join(self._recipients())  # 逐行注释：设置或更新 message["To"] 的值。
        message.set_content(self._email_body(report, case))  # 逐行注释：调用 set_content 完成当前操作。

        context = ssl.create_default_context()  # 逐行注释：设置或更新 context 的值。
        if self.settings.smtp_use_ssl:  # 逐行注释：满足条件时进入该分支。
            with smtplib.SMTP_SSL(  # 逐行注释：进入上下文管理器并自动处理资源。
                self.settings.smtp_host,  # 逐行注释：提供当前集合或参数中的一个元素。
                self.settings.smtp_port,  # 逐行注释：提供当前集合或参数中的一个元素。
                timeout=self.settings.smtp_timeout_seconds,  # 逐行注释：设置或更新 timeout 的值。
                context=context,  # 逐行注释：设置或更新 context 的值。
            ) as server:  # 逐行注释：开始一个新的代码块。
                self._send_message(server, message)  # 逐行注释：调用当前对象的方法完成处理。
            return  # 逐行注释：结束当前函数并返回空值。

        with smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=self.settings.smtp_timeout_seconds) as server:  # 逐行注释：进入上下文管理器并自动处理资源。
            server.ehlo()  # 逐行注释：调用 ehlo 完成当前操作。
            if self.settings.smtp_use_tls:  # 逐行注释：满足条件时进入该分支。
                server.starttls(context=context)  # 逐行注释：设置或更新 server.starttls(context 的值。
                server.ehlo()  # 逐行注释：调用 ehlo 完成当前操作。
            self._send_message(server, message)  # 逐行注释：调用当前对象的方法完成处理。

    def _send_message(self, server: smtplib.SMTP, message: EmailMessage) -> None:  # 逐行注释：定义函数 _send_message。
        if self.settings.smtp_username:  # 逐行注释：满足条件时进入该分支。
            server.login(self.settings.smtp_username, self.settings.smtp_password)  # 逐行注释：调用 login 完成当前操作。
        server.send_message(message)  # 逐行注释：调用 send_message 完成当前操作。

    def _email_body(self, report: PsychologicalReport, case: RiskCase | None = None) -> str:  # 逐行注释：定义函数 _email_body。
        # 邮件正文面向咨询师/管理员，包含交接摘要和后台风险信息。
        user = self.db.get(UserAccount, report.user_id)  # 逐行注释：设置或更新 user 的值。
        username = user.username if user else f"userId={report.user_id}"  # 逐行注释：设置或更新 username 的值。
        display_name = user.display_name if user else ""  # 逐行注释：设置或更新 display_name 的值。
        handoff = case.handoff_summary if case else MindBridgeSkillLibrary.counselor_handoff_summary(report, user)  # 逐行注释：设置或更新 handoff 的值。
        return "\n".join(  # 逐行注释：返回当前计算结果。
            [  # 逐行注释：开始构造当前多行表达式。
                "聆心AI 检测到一条高风险心理预警，请尽快安排辅导员或管理员跟进。",  # 逐行注释：提供当前集合或参数中的一个元素。
                "",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"个案ID：{case.id}" if case else "个案ID：未创建",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"报告ID：{report.id}",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"学生：{display_name} ({username})" if display_name else f"学生：{username}",  # 逐行注释：调用 当前函数 完成当前操作。
                f"风险等级：{report.risk_level}",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"情绪标签：{report.emotion}",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"置信度：{report.confidence}",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"摘要：{report.summary}",  # 逐行注释：提供当前集合或参数中的一个元素。
                f"创建时间：{report.created_at.isoformat()}",  # 逐行注释：调用 isoformat 完成当前操作。
                "",  # 逐行注释：提供当前集合或参数中的一个元素。
                "交接摘要：",  # 逐行注释：提供当前集合或参数中的一个元素。
                handoff,  # 逐行注释：提供当前集合或参数中的一个元素。
            ]  # 逐行注释：结束当前多行表达式。
        )  # 逐行注释：结束当前多行表达式。

    def _primary_owner(self) -> str:  # 逐行注释：定义函数 _primary_owner。
        recipients = self._recipients()  # 逐行注释：设置或更新 recipients 的值。
        if recipients:  # 逐行注释：满足条件时进入该分支。
            return recipients[0]  # 逐行注释：返回当前计算结果。
        return "unassigned"  # 逐行注释：返回当前计算结果。

    def _sender(self) -> str:  # 逐行注释：定义函数 _sender。
        return self.settings.alert_email_from.strip() or self.settings.smtp_username.strip()  # 逐行注释：返回当前计算结果。

    def _recipients(self) -> list[str]:  # 逐行注释：定义函数 _recipients。
        normalized = self.settings.alert_email_to.replace(";", ",")  # 逐行注释：设置或更新 normalized 的值。
        return [recipient.strip() for recipient in normalized.split(",") if recipient.strip()]  # 逐行注释：返回当前计算结果。

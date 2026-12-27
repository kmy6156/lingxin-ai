from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

from sqlalchemy.orm import Session  # 逐行注释：从 sqlalchemy.orm 导入当前文件需要的对象。

from app.models.entities import AlertRecord, AgentRunTrace, CaseNote, ChatMessage, ChatSession, DeadLetterRecord, ExcelRecord, PsychologicalReport, RiskCase, ToolAuditRecord, ToolJob, UserAccount  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。
from app.schemas.dtos import AgentRunTraceResponse, CaseNoteResponse, ConversationMessageResponse, ConversationResponse, DeadLetterResponse, ReportResponse, RiskCaseResponse, ToolAuditResponse, ToolJobResponse, ToolRecordResponse  # 逐行注释：从 app.schemas.dtos 导入当前文件需要的对象。


class ReportService:  # 逐行注释：定义 ReportService 类。
    def __init__(self, db: Session):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。

    def latest_reports(self, user_id: int | None = None) -> list[ReportResponse]:  # 逐行注释：定义函数 latest_reports。
        # 管理员看全量最近报告，学生端传 user_id 时只看自己的报告。
        query = self.db.query(PsychologicalReport).order_by(PsychologicalReport.created_at.desc())  # 逐行注释：设置或更新 query 的值。
        if user_id is not None:  # 逐行注释：满足条件时进入该分支。
            query = query.filter(PsychologicalReport.user_id == user_id)  # 逐行注释：调用 filter 完成当前操作。
        return [self._report_response(item) for item in query.limit(100).all()]  # 逐行注释：返回当前计算结果。

    def excel_records(self) -> list[ToolRecordResponse]:  # 逐行注释：定义函数 excel_records。
        # 后台展示 Excel 台账写入结果，最多返回最近 100 条。
        rows = self.db.query(ExcelRecord).order_by(ExcelRecord.created_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        return [  # 逐行注释：返回当前计算结果。
            ToolRecordResponse(id=row.id, reportId=row.report_id, status=row.status, message=row.message, createdAt=row.created_at, filePath=row.file_path)  # 逐行注释：设置或更新 ToolRecordResponse(id 的值。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。

    def alert_records(self) -> list[ToolRecordResponse]:  # 逐行注释：定义函数 alert_records。
        # 后台展示邮件/log 预警投递结果，便于排查 SMTP 配置或限流问题。
        rows = self.db.query(AlertRecord).order_by(AlertRecord.created_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        return [  # 逐行注释：返回当前计算结果。
            ToolRecordResponse(  # 逐行注释：开始构造当前多行表达式。
                id=row.id,  # 逐行注释：设置或更新 id 的值。
                reportId=row.report_id,  # 逐行注释：设置或更新 reportId 的值。
                status=row.status,  # 逐行注释：设置或更新 status 的值。
                message=row.message,  # 逐行注释：设置或更新 message 的值。
                createdAt=row.created_at,  # 逐行注释：设置或更新 createdAt 的值。
                channel=row.channel,  # 逐行注释：设置或更新 channel 的值。
                recipient=row.recipient,  # 逐行注释：设置或更新 recipient 的值。
            )  # 逐行注释：结束当前多行表达式。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。

    def risk_cases(self) -> list[RiskCaseResponse]:  # 逐行注释：定义函数 risk_cases。
        # 风险个案按更新时间倒序展示，确认接手或新增备注后会靠前。
        rows = self.db.query(RiskCase).order_by(RiskCase.updated_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        return [  # 逐行注释：返回当前计算结果。
            RiskCaseResponse(  # 逐行注释：开始构造当前多行表达式。
                id=row.id,  # 逐行注释：设置或更新 id 的值。
                reportId=row.report_id,  # 逐行注释：设置或更新 reportId 的值。
                riskLevel=row.risk_level,  # 逐行注释：设置或更新 riskLevel 的值。
                status=row.status,  # 逐行注释：设置或更新 status 的值。
                owner=row.owner,  # 逐行注释：设置或更新 owner 的值。
                summary=row.summary,  # 逐行注释：设置或更新 summary 的值。
                handoffSummary=row.handoff_summary,  # 逐行注释：设置或更新 handoffSummary 的值。
                acknowledgedBy=row.acknowledged_by,  # 逐行注释：设置或更新 acknowledgedBy 的值。
                acknowledgedAt=row.acknowledged_at,  # 逐行注释：设置或更新 acknowledgedAt 的值。
                createdAt=row.created_at,  # 逐行注释：设置或更新 createdAt 的值。
                updatedAt=row.updated_at,  # 逐行注释：设置或更新 updatedAt 的值。
            )  # 逐行注释：结束当前多行表达式。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。

    def case_notes(self, case_id: int) -> list[CaseNoteResponse]:  # 逐行注释：定义函数 case_notes。
        rows = self.db.query(CaseNote).filter(CaseNote.case_id == case_id).order_by(CaseNote.created_at.asc()).all()  # 逐行注释：调用 query 完成当前操作。
        return [  # 逐行注释：返回当前计算结果。
            CaseNoteResponse(id=row.id, caseId=row.case_id, actor=row.actor, note=row.note, createdAt=row.created_at)  # 逐行注释：设置或更新 CaseNoteResponse(id 的值。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。

    def tool_jobs(self) -> list[ToolJobResponse]:  # 逐行注释：定义函数 tool_jobs。
        # 查看后台队列任务状态，包括重试次数、依赖和最后一次错误。
        rows = self.db.query(ToolJob).order_by(ToolJob.created_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        return [  # 逐行注释：返回当前计算结果。
            ToolJobResponse(  # 逐行注释：开始构造当前多行表达式。
                id=row.id,  # 逐行注释：设置或更新 id 的值。
                reportId=row.report_id,  # 逐行注释：设置或更新 reportId 的值。
                kind=row.kind,  # 逐行注释：设置或更新 kind 的值。
                status=row.status,  # 逐行注释：设置或更新 status 的值。
                attempts=row.attempts,  # 逐行注释：设置或更新 attempts 的值。
                maxAttempts=row.max_attempts,  # 逐行注释：设置或更新 maxAttempts 的值。
                dependsOnJobId=row.depends_on_job_id,  # 逐行注释：设置或更新 dependsOnJobId 的值。
                runAfter=row.run_after,  # 逐行注释：设置或更新 runAfter 的值。
                lastError=row.last_error,  # 逐行注释：设置或更新 lastError 的值。
                createdAt=row.created_at,  # 逐行注释：设置或更新 createdAt 的值。
                updatedAt=row.updated_at,  # 逐行注释：设置或更新 updatedAt 的值。
            )  # 逐行注释：结束当前多行表达式。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。

    def dead_letters(self) -> list[DeadLetterResponse]:  # 逐行注释：定义函数 dead_letters。
        # 死信表保存多次失败仍无法完成的工具任务，供人工介入。
        rows = self.db.query(DeadLetterRecord).order_by(DeadLetterRecord.created_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        return [  # 逐行注释：返回当前计算结果。
            DeadLetterResponse(  # 逐行注释：开始构造当前多行表达式。
                id=row.id,  # 逐行注释：设置或更新 id 的值。
                jobId=row.job_id,  # 逐行注释：设置或更新 jobId 的值。
                reportId=row.report_id,  # 逐行注释：设置或更新 reportId 的值。
                kind=row.kind,  # 逐行注释：设置或更新 kind 的值。
                reason=row.reason,  # 逐行注释：设置或更新 reason 的值。
                payload=row.payload,  # 逐行注释：设置或更新 payload 的值。
                createdAt=row.created_at,  # 逐行注释：设置或更新 createdAt 的值。
            )  # 逐行注释：结束当前多行表达式。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。


    def agent_run_traces(self) -> list[AgentRunTraceResponse]:  # 逐行注释：定义函数 agent_run_traces。
        # 将 trace 中的 JSON 字符串还原成结构化对象，供后台查看 Agent 执行过程。
        rows = self.db.query(AgentRunTrace).order_by(AgentRunTrace.created_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        responses = []  # 逐行注释：设置或更新 responses 的值。
        for row in rows:  # 逐行注释：遍历集合并逐项处理。
            user = self.db.get(UserAccount, row.user_id)  # 逐行注释：设置或更新 user 的值。
            session = self.db.get(ChatSession, row.session_id)  # 逐行注释：设置或更新 session 的值。
            responses.append(  # 逐行注释：开始构造当前多行表达式。
                AgentRunTraceResponse(  # 逐行注释：开始构造当前多行表达式。
                    id=row.id,  # 逐行注释：设置或更新 id 的值。
                    sessionId=session.public_id if session else "",  # 逐行注释：设置或更新 sessionId 的值。
                    reportId=row.report_id,  # 逐行注释：设置或更新 reportId 的值。
                    username=user.username if user else "",  # 逐行注释：设置或更新 username 的值。
                    intent=row.intent,  # 逐行注释：设置或更新 intent 的值。
                    riskLevel=row.risk_level,  # 逐行注释：设置或更新 riskLevel 的值。
                    originalInput=row.original_input,  # 逐行注释：设置或更新 originalInput 的值。
                    sanitizedInput=row.sanitized_input,  # 逐行注释：设置或更新 sanitizedInput 的值。
                    memoryBrief=row.memory_brief,  # 逐行注释：设置或更新 memoryBrief 的值。
                    agentSteps=_loads(row.agent_steps_json, []),  # 逐行注释：设置或更新 agentSteps 的值。
                    retrievedKnowledge=_loads(row.retrieved_knowledge_json, []),  # 逐行注释：设置或更新 retrievedKnowledge 的值。
                    responseMessages=_loads(row.response_messages_json, []),  # 逐行注释：设置或更新 responseMessages 的值。
                    assessment=_loads(row.assessment_json, {}),  # 逐行注释：设置或更新 assessment 的值。
                    createdAt=row.created_at,  # 逐行注释：设置或更新 createdAt 的值。
                )  # 逐行注释：结束当前多行表达式。
            )  # 逐行注释：结束当前多行表达式。
        return responses  # 逐行注释：返回当前计算结果。

    def tool_audits(self) -> list[ToolAuditResponse]:  # 逐行注释：定义函数 tool_audits。
        # 工具审计记录展示每次授权、阻断或执行完成后的策略判断。
        rows = self.db.query(ToolAuditRecord).order_by(ToolAuditRecord.created_at.desc()).limit(100).all()  # 逐行注释：设置或更新 rows 的值。
        return [  # 逐行注释：返回当前计算结果。
            ToolAuditResponse(  # 逐行注释：开始构造当前多行表达式。
                id=row.id,  # 逐行注释：设置或更新 id 的值。
                jobId=row.job_id,  # 逐行注释：设置或更新 jobId 的值。
                reportId=row.report_id,  # 逐行注释：设置或更新 reportId 的值。
                toolName=row.tool_name,  # 逐行注释：设置或更新 toolName 的值。
                policy=row.policy,  # 逐行注释：设置或更新 policy 的值。
                allowed=row.allowed,  # 逐行注释：设置或更新 allowed 的值。
                status=row.status,  # 逐行注释：设置或更新 status 的值。
                reason=row.reason,  # 逐行注释：设置或更新 reason 的值。
                payload=_loads(row.payload, {}),  # 逐行注释：设置或更新 payload 的值。
                createdAt=row.created_at,  # 逐行注释：设置或更新 createdAt 的值。
                updatedAt=row.updated_at,  # 逐行注释：设置或更新 updatedAt 的值。
            )  # 逐行注释：结束当前多行表达式。
            for row in rows  # 逐行注释：遍历集合并逐项处理。
        ]  # 逐行注释：结束当前多行表达式。

    def conversation(self, public_id: str) -> ConversationResponse:  # 逐行注释：定义函数 conversation。
        # 后台按 sessionId 查看完整会话，按消息创建时间恢复对话顺序。
        session = self.db.query(ChatSession).filter(ChatSession.public_id == public_id).first()  # 逐行注释：调用 query 完成当前操作。
        if session is None:  # 逐行注释：满足条件时进入该分支。
            raise ValueError("Session not found")  # 逐行注释：抛出异常并中断当前流程。
        rows = self.db.query(ChatMessage).filter(ChatMessage.session_id == session.id).order_by(ChatMessage.created_at.asc()).all()  # 逐行注释：调用 query 完成当前操作。
        return ConversationResponse(  # 逐行注释：返回当前计算结果。
            sessionId=session.public_id,  # 逐行注释：设置或更新 sessionId 的值。
            title=session.title,  # 逐行注释：设置或更新 title 的值。
            messages=[ConversationMessageResponse(role=row.role, content=row.content, createdAt=row.created_at) for row in rows],  # 逐行注释：设置或更新 messages 的值。
        )  # 逐行注释：结束当前多行表达式。

    def _report_response(self, report: PsychologicalReport) -> ReportResponse:  # 逐行注释：定义函数 _report_response。
        # ORM 实体转换成前端 DTO，同时补上用户和会话的展示字段。
        user = self.db.get(UserAccount, report.user_id)  # 逐行注释：设置或更新 user 的值。
        session = self.db.get(ChatSession, report.session_id)  # 逐行注释：设置或更新 session 的值。
        return ReportResponse(  # 逐行注释：返回当前计算结果。
            id=report.id,  # 逐行注释：设置或更新 id 的值。
            sessionId=session.public_id if session else "",  # 逐行注释：设置或更新 sessionId 的值。
            username=user.username if user else "",  # 逐行注释：设置或更新 username 的值。
            displayName=user.display_name if user else "",  # 逐行注释：设置或更新 displayName 的值。
            content=report.content,  # 逐行注释：设置或更新 content 的值。
            intent=report.intent,  # 逐行注释：设置或更新 intent 的值。
            emotion=report.emotion,  # 逐行注释：设置或更新 emotion 的值。
            emotionScore=report.emotion_score,  # 逐行注释：设置或更新 emotionScore 的值。
            riskLevel=report.risk_level,  # 逐行注释：设置或更新 riskLevel 的值。
            confidence=report.confidence,  # 逐行注释：设置或更新 confidence 的值。
            summary=report.summary,  # 逐行注释：设置或更新 summary 的值。
            createdAt=report.created_at,  # 逐行注释：设置或更新 createdAt 的值。
        )  # 逐行注释：结束当前多行表达式。


def _loads(raw: str, default):  # 逐行注释：定义函数 _loads。
    # 后台展示容错：JSON 字段异常时返回默认结构，不影响列表渲染。
    import json  # 逐行注释：导入当前文件需要的模块。

    try:  # 逐行注释：开始捕获可能出现的异常。
        return json.loads(raw or "")  # 逐行注释：返回当前计算结果。
    except Exception:  # 逐行注释：处理指定异常情况。
        return default  # 逐行注释：返回当前计算结果。

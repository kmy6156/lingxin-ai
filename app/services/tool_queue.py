from __future__ import annotations  # 逐行注释：从 __future__ 导入当前文件需要的对象。

import json  # 逐行注释：导入当前文件需要的模块。
import logging  # 逐行注释：导入当前文件需要的模块。
import threading  # 逐行注释：导入当前文件需要的模块。
import time  # 逐行注释：导入当前文件需要的模块。
from collections import deque  # 逐行注释：从 collections 导入当前文件需要的对象。
from concurrent.futures import ThreadPoolExecutor  # 逐行注释：从 concurrent.futures 导入当前文件需要的对象。
from datetime import datetime, timedelta  # 逐行注释：从 datetime 导入当前文件需要的对象。

from sqlalchemy.orm import Session  # 逐行注释：从 sqlalchemy.orm 导入当前文件需要的对象。

from app.core.config import Settings  # 逐行注释：从 app.core.config 导入当前文件需要的对象。
from app.core.database import SessionLocal  # 逐行注释：从 app.core.database 导入当前文件需要的对象。
from app.core.enums import RiskLevel, ToolJobKind, ToolJobStatus, ToolStatus  # 逐行注释：从 app.core.enums 导入当前文件需要的对象。
from app.models.entities import DeadLetterRecord, ExcelRecord, PsychologicalReport, ToolJob  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。
from app.services.tool_governance import ToolGovernanceService  # 逐行注释：从 app.services.tool_governance 导入当前文件需要的对象。
from app.services.tools import ToolOrchestrationService  # 逐行注释：从 app.services.tools 导入当前文件需要的对象。


logger = logging.getLogger(__name__)  # 逐行注释：设置或更新 logger 的值。


class ToolQueueService:  # 逐行注释：定义 ToolQueueService 类。
    def __init__(self, db: Session, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.db = db  # 逐行注释：设置或更新 db 的值。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。

    def enqueue_report(self, report_id: int, risk_level: str | None) -> list[ToolJob]:  # 逐行注释：定义函数 enqueue_report。
        # 每个咨询/风险报告至少写 Excel；中高风险建个案，高风险再发送预警。
        excel_job = self._find_or_create(ToolJobKind.EXCEL_REPORT.value, report_id)  # 逐行注释：设置或更新 excel_job 的值。
        jobs = [excel_job]  # 逐行注释：设置或更新 jobs 的值。
        case_job = None  # 逐行注释：设置或更新 case_job 的值。
        if risk_level in {RiskLevel.MEDIUM.value, RiskLevel.HIGH.value}:  # 逐行注释：满足条件时进入该分支。
            case_job = self._find_or_create(ToolJobKind.CASE_CREATE.value, report_id)  # 逐行注释：设置或更新 case_job 的值。
            jobs.append(case_job)  # 逐行注释：调用 append 完成当前操作。
        if risk_level == RiskLevel.HIGH.value:  # 逐行注释：满足条件时进入该分支。
            alert_job = self._find_or_create(ToolJobKind.ALERT_SEND.value, report_id, case_job.id if case_job else None)  # 逐行注释：设置或更新 alert_job 的值。
            jobs.append(alert_job)  # 逐行注释：调用 append 完成当前操作。
        self.db.commit()  # 逐行注释：调用当前对象的方法完成处理。
        return jobs  # 逐行注释：返回当前计算结果。

    def _find_or_create(self, kind: str, report_id: int, depends_on_job_id: int | None = None) -> ToolJob:  # 逐行注释：定义函数 _find_or_create。
        # 队列任务按报告和类型幂等，避免重复点击或重试制造多份副作用。
        existing = (  # 逐行注释：设置或更新 existing 的值。
            self.db.query(ToolJob)  # 逐行注释：调用当前对象的方法完成处理。
            .filter(ToolJob.report_id == report_id, ToolJob.kind == kind)  # 逐行注释：调用 filter 完成当前操作。
            .filter(ToolJob.status.in_([ToolJobStatus.PENDING.value, ToolJobStatus.RUNNING.value, ToolJobStatus.SUCCESS.value]))  # 逐行注释：调用 filter 完成当前操作。
            .first()  # 逐行注释：调用 first 完成当前操作。
        )  # 逐行注释：结束当前多行表达式。
        if existing is not None:  # 逐行注释：满足条件时进入该分支。
            return existing  # 逐行注释：返回当前计算结果。
        job = ToolJob(  # 逐行注释：设置或更新 job 的值。
            report_id=report_id,  # 逐行注释：设置或更新 report_id 的值。
            kind=kind,  # 逐行注释：设置或更新 kind 的值。
            status=ToolJobStatus.PENDING.value,  # 逐行注释：设置或更新 status 的值。
            attempts=0,  # 逐行注释：设置或更新 attempts 的值。
            max_attempts=self.settings.tool_queue_max_attempts,  # 逐行注释：设置或更新 max_attempts 的值。
            depends_on_job_id=depends_on_job_id,  # 逐行注释：设置或更新 depends_on_job_id 的值。
            run_after=datetime.utcnow(),  # 逐行注释：设置或更新 run_after 的值。
            last_error="",  # 逐行注释：设置或更新 last_error 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.db.add(job)  # 逐行注释：调用当前对象的方法完成处理。
        self.db.flush()  # 逐行注释：调用当前对象的方法完成处理。
        return job  # 逐行注释：返回当前计算结果。


class RateLimiter:  # 逐行注释：定义 RateLimiter 类。
    def __init__(self, limit_per_minute: int):  # 逐行注释：定义函数 __init__。
        self.limit = max(0, limit_per_minute)  # 逐行注释：设置或更新 limit 的值。
        self.events: deque[float] = deque()  # 逐行注释：设置或更新 events 的值。
        self.lock = threading.Lock()  # 逐行注释：设置或更新 lock 的值。

    def allow(self) -> tuple[bool, float]:  # 逐行注释：定义函数 allow。
        # 简单滑动窗口限流，用于控制邮件预警发送速度。
        if self.limit <= 0:  # 逐行注释：满足条件时进入该分支。
            return True, 0.0  # 逐行注释：返回当前计算结果。
        now_ts = time.monotonic()  # 逐行注释：设置或更新 now_ts 的值。
        with self.lock:  # 逐行注释：进入上下文管理器并自动处理资源。
            while self.events and now_ts - self.events[0] >= 60.0:  # 逐行注释：在条件成立时持续循环。
                self.events.popleft()  # 逐行注释：调用当前对象的方法完成处理。
            if len(self.events) < self.limit:  # 逐行注释：满足条件时进入该分支。
                self.events.append(now_ts)  # 逐行注释：调用当前对象的方法完成处理。
                return True, 0.0  # 逐行注释：返回当前计算结果。
            retry_after = max(1.0, 60.0 - (now_ts - self.events[0]))  # 逐行注释：设置或更新 retry_after 的值。
            return False, retry_after  # 逐行注释：返回当前计算结果。


class ToolQueueWorker:  # 逐行注释：定义 ToolQueueWorker 类。
    def __init__(self, settings: Settings):  # 逐行注释：定义函数 __init__。
        self.settings = settings  # 逐行注释：设置或更新 settings 的值。
        self.stop_event = threading.Event()  # 逐行注释：设置或更新 stop_event 的值。
        self.dispatcher: threading.Thread | None = None  # 逐行注释：设置或更新 dispatcher 的值。
        self.excel_executor = ThreadPoolExecutor(  # 逐行注释：设置或更新 excel_executor 的值。
            max_workers=max(1, settings.tool_queue_excel_workers),  # 逐行注释：设置或更新 max_workers 的值。
            thread_name_prefix="mindbridge-excel",  # 逐行注释：设置或更新 thread_name_prefix 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.email_executor = ThreadPoolExecutor(  # 逐行注释：设置或更新 email_executor 的值。
            max_workers=max(1, settings.tool_queue_email_workers),  # 逐行注释：设置或更新 max_workers 的值。
            thread_name_prefix="mindbridge-email",  # 逐行注释：设置或更新 thread_name_prefix 的值。
        )  # 逐行注释：结束当前多行表达式。
        self.email_limiter = RateLimiter(settings.alert_email_rate_limit_per_minute)  # 逐行注释：设置或更新 email_limiter 的值。

    def start(self) -> None:  # 逐行注释：定义函数 start。
        # 后台 worker 只启动一次；禁用队列时由 MCP client 同步处理工具。
        if not self.settings.tool_queue_enabled or self.dispatcher is not None:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        self._recover_running_jobs()  # 逐行注释：调用当前对象的方法完成处理。
        self.dispatcher = threading.Thread(target=self._loop, name="mindbridge-tool-dispatcher", daemon=True)  # 逐行注释：设置或更新 dispatcher 的值。
        self.dispatcher.start()  # 逐行注释：调用当前对象的方法完成处理。

    def stop(self) -> None:  # 逐行注释：定义函数 stop。
        # 用事件通知轮询线程退出，再关闭线程池。
        self.stop_event.set()  # 逐行注释：调用当前对象的方法完成处理。
        if self.dispatcher is not None:  # 逐行注释：满足条件时进入该分支。
            self.dispatcher.join(timeout=5)  # 逐行注释：设置或更新 dispatcher.join(timeout 的值。
        self.excel_executor.shutdown(wait=False, cancel_futures=True)  # 逐行注释：设置或更新 excel_executor.shutdown(wait 的值。
        self.email_executor.shutdown(wait=False, cancel_futures=True)  # 逐行注释：设置或更新 email_executor.shutdown(wait 的值。

    def _loop(self) -> None:  # 逐行注释：定义函数 _loop。
        while not self.stop_event.is_set():  # 逐行注释：在条件成立时持续循环。
            try:  # 逐行注释：开始捕获可能出现的异常。
                self._dispatch_once()  # 逐行注释：调用当前对象的方法完成处理。
            except Exception:  # 逐行注释：处理指定异常情况。
                logger.exception("Tool queue dispatch failed")  # 逐行注释：调用 exception 完成当前操作。
            self.stop_event.wait(self.settings.tool_queue_poll_interval_seconds)  # 逐行注释：调用当前对象的方法完成处理。

    def _dispatch_once(self) -> None:  # 逐行注释：定义函数 _dispatch_once。
        # 批量取到期的 PENDING 任务，先标记 RUNNING，再交给对应线程池执行。
        db = SessionLocal()  # 逐行注释：设置或更新 db 的值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            now = datetime.utcnow()  # 逐行注释：设置或更新 now 的值。
            jobs = (  # 逐行注释：设置或更新 jobs 的值。
                db.query(ToolJob)  # 逐行注释：调用 query 完成当前操作。
                .filter(ToolJob.status == ToolJobStatus.PENDING.value, ToolJob.run_after <= now)  # 逐行注释：调用 filter 完成当前操作。
                .order_by(ToolJob.created_at.asc())  # 逐行注释：调用 order_by 完成当前操作。
                .limit(self.settings.tool_queue_batch_size)  # 逐行注释：调用 limit 完成当前操作。
                .all()  # 逐行注释：调用 all 完成当前操作。
            )  # 逐行注释：结束当前多行表达式。
            for job in jobs:  # 逐行注释：遍历集合并逐项处理。
                job.status = ToolJobStatus.RUNNING.value  # 逐行注释：设置或更新 job.status 的值。
                job.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 job.updated_at 的值。
                db.add(job)  # 逐行注释：调用 add 完成当前操作。
                db.commit()  # 逐行注释：调用 commit 完成当前操作。
                executor = self._executor_for(job)  # 逐行注释：设置或更新 executor 的值。
                executor.submit(self._run_job, job.id)  # 逐行注释：调用 submit 完成当前操作。
        finally:  # 逐行注释：无论是否异常都执行清理逻辑。
            db.close()  # 逐行注释：调用 close 完成当前操作。

    def _executor_for(self, job: ToolJob) -> ThreadPoolExecutor:  # 逐行注释：定义函数 _executor_for。
        # Excel/个案串行度较低，邮件预警可配置更多并发。
        if job.kind in {ToolJobKind.EXCEL_REPORT.value, ToolJobKind.CASE_CREATE.value}:  # 逐行注释：满足条件时进入该分支。
            return self.excel_executor  # 逐行注释：返回当前计算结果。
        return self.email_executor  # 逐行注释：返回当前计算结果。

    def _run_job(self, job_id: int) -> None:  # 逐行注释：定义函数 _run_job。
        # 每个任务独立开数据库 Session，避免跨线程共享 ORM Session。
        db = SessionLocal()  # 逐行注释：设置或更新 db 的值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            job = db.get(ToolJob, job_id)  # 逐行注释：设置或更新 job 的值。
            if job is None or job.status != ToolJobStatus.RUNNING.value:  # 逐行注释：满足条件时进入该分支。
                return  # 逐行注释：结束当前函数并返回空值。
            if not self._dependency_ready(db, job):  # 逐行注释：满足条件时进入该分支。
                # 依赖未完成时不算失败，延迟后重新入队。
                self._requeue(db, job, self._dependency_wait_reason(job), 2.0)  # 逐行注释：调用当前对象的方法完成处理。
                return  # 逐行注释：结束当前函数并返回空值。
            if job.kind in {ToolJobKind.RISK_ALERT.value, ToolJobKind.ALERT_SEND.value}:  # 逐行注释：满足条件时进入该分支。
                allowed, retry_after = self.email_limiter.allow()  # 逐行注释：设置或更新 allowed, retry_after 的值。
                if not allowed:  # 逐行注释：满足条件时进入该分支。
                    self._requeue(db, job, "邮件预警限流中，稍后重试", retry_after)  # 逐行注释：调用当前对象的方法完成处理。
                    return  # 逐行注释：结束当前函数并返回空值。
            job.attempts += 1  # 逐行注释：设置或更新 job.attempts 的值。
            job.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 job.updated_at 的值。
            db.add(job)  # 逐行注释：调用 add 完成当前操作。
            db.commit()  # 逐行注释：调用 commit 完成当前操作。
            self._execute(db, job)  # 逐行注释：调用当前对象的方法完成处理。
            job.status = ToolJobStatus.SUCCESS.value  # 逐行注释：设置或更新 job.status 的值。
            job.last_error = ""  # 逐行注释：设置或更新 job.last_error 的值。
            job.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 job.updated_at 的值。
            db.add(job)  # 逐行注释：调用 add 完成当前操作。
            db.commit()  # 逐行注释：调用 commit 完成当前操作。
        except Exception as exc:  # 逐行注释：处理指定异常情况。
            try:  # 逐行注释：开始捕获可能出现的异常。
                self._fail_or_dead_letter(db, job_id, exc)  # 逐行注释：调用当前对象的方法完成处理。
            except Exception:  # 逐行注释：处理指定异常情况。
                logger.exception("Failed to record tool job failure")  # 逐行注释：调用 exception 完成当前操作。
        finally:  # 逐行注释：无论是否异常都执行清理逻辑。
            db.close()  # 逐行注释：调用 close 完成当前操作。

    def _execute(self, db: Session, job: ToolJob) -> None:  # 逐行注释：定义函数 _execute。
        # 真正的工具副作用集中在 ToolOrchestrationService，这里只做 job -> action 的路由。
        report = db.get(PsychologicalReport, job.report_id)  # 逐行注释：设置或更新 report 的值。
        if report is None:  # 逐行注释：满足条件时进入该分支。
            raise RuntimeError(f"report {job.report_id} not found")  # 逐行注释：抛出异常并中断当前流程。
        tools = ToolOrchestrationService(db, self.settings)  # 逐行注释：设置或更新 tools 的值。
        if job.kind == ToolJobKind.EXCEL_REPORT.value:  # 逐行注释：满足条件时进入该分支。
            record = tools.write_excel(report)  # 逐行注释：设置或更新 record 的值。
            if record.status != ToolStatus.SUCCESS.value:  # 逐行注释：满足条件时进入该分支。
                raise RuntimeError(record.message)  # 逐行注释：抛出异常并中断当前流程。
            return  # 逐行注释：结束当前函数并返回空值。
        if job.kind == ToolJobKind.CASE_CREATE.value:  # 逐行注释：满足条件时进入该分支。
            tools.create_case(report)  # 逐行注释：调用 create_case 完成当前操作。
            return  # 逐行注释：结束当前函数并返回空值。
        if job.kind == ToolJobKind.ALERT_SEND.value:  # 逐行注释：满足条件时进入该分支。
            case = tools.create_case(report)  # 逐行注释：匹配当前模式分支。
            record = tools.send_case_alert(case)  # 逐行注释：设置或更新 record 的值。
            if record.status != ToolStatus.SUCCESS.value:  # 逐行注释：满足条件时进入该分支。
                raise RuntimeError(record.message)  # 逐行注释：抛出异常并中断当前流程。
            return  # 逐行注释：结束当前函数并返回空值。
        if job.kind == ToolJobKind.RISK_ALERT.value:  # 逐行注释：满足条件时进入该分支。
            record = tools.notify(report)  # 逐行注释：设置或更新 record 的值。
            if record.status != ToolStatus.SUCCESS.value:  # 逐行注释：满足条件时进入该分支。
                raise RuntimeError(record.message)  # 逐行注释：抛出异常并中断当前流程。
            return  # 逐行注释：结束当前函数并返回空值。
        raise RuntimeError(f"unknown tool job kind: {job.kind}")  # 逐行注释：抛出异常并中断当前流程。

    def _dependency_ready(self, db: Session, job: ToolJob) -> bool:  # 逐行注释：定义函数 _dependency_ready。
        # 预警必须等个案或 Excel 等前置动作成功，避免通知里缺少关键上下文。
        if job.kind not in {ToolJobKind.RISK_ALERT.value, ToolJobKind.ALERT_SEND.value}:  # 逐行注释：满足条件时进入该分支。
            return True  # 逐行注释：返回当前计算结果。
        if job.depends_on_job_id:  # 逐行注释：满足条件时进入该分支。
            dependency = db.get(ToolJob, job.depends_on_job_id)  # 逐行注释：设置或更新 dependency 的值。
            return dependency is not None and dependency.status == ToolJobStatus.SUCCESS.value  # 逐行注释：返回当前计算结果。
        if job.kind == ToolJobKind.ALERT_SEND.value:  # 逐行注释：满足条件时进入该分支。
            from app.models.entities import RiskCase  # 逐行注释：从 app.models.entities 导入当前文件需要的对象。

            return db.query(RiskCase).filter(RiskCase.report_id == job.report_id).first() is not None  # 逐行注释：返回当前计算结果。
        return (  # 逐行注释：返回当前计算结果。
            db.query(ExcelRecord)  # 逐行注释：调用 query 完成当前操作。
            .filter(ExcelRecord.report_id == job.report_id, ExcelRecord.status == ToolStatus.SUCCESS.value)  # 逐行注释：调用 filter 完成当前操作。
            .first()  # 逐行注释：调用 first 完成当前操作。
            is not None  # 逐行注释：执行当前业务语句。
        )  # 逐行注释：结束当前多行表达式。

    def _dependency_wait_reason(self, job: ToolJob) -> str:  # 逐行注释：定义函数 _dependency_wait_reason。
        if job.kind == ToolJobKind.ALERT_SEND.value:  # 逐行注释：满足条件时进入该分支。
            return "等待风险个案创建成功后再发送预警"  # 逐行注释：返回当前计算结果。
        return "等待 Excel 台账写入成功后再发送预警"  # 逐行注释：返回当前计算结果。

    def _requeue(self, db: Session, job: ToolJob, reason: str, delay_seconds: float) -> None:  # 逐行注释：定义函数 _requeue。
        # 可恢复问题进入延迟重试，run_after 控制下一次被扫描的时间。
        job.status = ToolJobStatus.PENDING.value  # 逐行注释：设置或更新 job.status 的值。
        job.last_error = reason  # 逐行注释：设置或更新 job.last_error 的值。
        job.run_after = datetime.utcnow() + timedelta(seconds=max(1.0, delay_seconds))  # 逐行注释：设置或更新 job.run_after 的值。
        job.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 job.updated_at 的值。
        db.add(job)  # 逐行注释：调用 add 完成当前操作。
        db.commit()  # 逐行注释：调用 commit 完成当前操作。

    def _fail_or_dead_letter(self, db: Session, job_id: int, exc: Exception) -> None:  # 逐行注释：定义函数 _fail_or_dead_letter。
        # 达到最大尝试次数后进入死信表，便于管理员人工排查。
        job = db.get(ToolJob, job_id)  # 逐行注释：设置或更新 job 的值。
        if job is None:  # 逐行注释：满足条件时进入该分支。
            return  # 逐行注释：结束当前函数并返回空值。
        message = f"{type(exc).__name__}: {exc}"  # 逐行注释：设置或更新 message 的值。
        job.last_error = message  # 逐行注释：设置或更新 job.last_error 的值。
        job.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 job.updated_at 的值。
        if job.attempts >= job.max_attempts:  # 逐行注释：满足条件时进入该分支。
            job.status = ToolJobStatus.DEAD.value  # 逐行注释：设置或更新 job.status 的值。
            db.add(  # 逐行注释：开始构造当前多行表达式。
                DeadLetterRecord(  # 逐行注释：开始构造当前多行表达式。
                    job_id=job.id,  # 逐行注释：设置或更新 job_id 的值。
                    report_id=job.report_id,  # 逐行注释：设置或更新 report_id 的值。
                    kind=job.kind,  # 逐行注释：设置或更新 kind 的值。
                    reason=message,  # 逐行注释：设置或更新 reason 的值。
                    payload=json.dumps(  # 逐行注释：设置或更新 payload 的值。
                        {"reportId": job.report_id, "kind": job.kind, "attempts": job.attempts},  # 逐行注释：提供当前集合或参数中的一个元素。
                        ensure_ascii=False,  # 逐行注释：设置或更新 ensure_ascii 的值。
                    ),  # 逐行注释：结束当前多行表达式。
                )  # 逐行注释：结束当前多行表达式。
            )  # 逐行注释：结束当前多行表达式。
        else:  # 逐行注释：处理前面条件都不满足的情况。
            job.status = ToolJobStatus.PENDING.value  # 逐行注释：设置或更新 job.status 的值。
            job.run_after = datetime.utcnow() + timedelta(seconds=self.settings.tool_queue_retry_delay_seconds * max(1, job.attempts))  # 逐行注释：设置或更新 job.run_after 的值。
        db.add(job)  # 逐行注释：调用 add 完成当前操作。
        db.commit()  # 逐行注释：调用 commit 完成当前操作。

    def _recover_running_jobs(self) -> None:  # 逐行注释：定义函数 _recover_running_jobs。
        # 服务重启时把卡在 RUNNING 的任务恢复成 PENDING，避免永远不再执行。
        db = SessionLocal()  # 逐行注释：设置或更新 db 的值。
        try:  # 逐行注释：开始捕获可能出现的异常。
            rows = db.query(ToolJob).filter(ToolJob.status == ToolJobStatus.RUNNING.value).all()  # 逐行注释：调用 query 完成当前操作。
            for job in rows:  # 逐行注释：遍历集合并逐项处理。
                job.status = ToolJobStatus.PENDING.value  # 逐行注释：设置或更新 job.status 的值。
                job.last_error = "服务重启后恢复未完成任务"  # 逐行注释：设置或更新 job.last_error 的值。
                job.run_after = datetime.utcnow()  # 逐行注释：设置或更新 job.run_after 的值。
                job.updated_at = datetime.utcnow()  # 逐行注释：设置或更新 job.updated_at 的值。
                db.add(job)  # 逐行注释：调用 add 完成当前操作。
            db.commit()  # 逐行注释：调用 commit 完成当前操作。
        finally:  # 逐行注释：无论是否异常都执行清理逻辑。
            db.close()  # 逐行注释：调用 close 完成当前操作。


_worker: ToolQueueWorker | None = None  # 逐行注释：设置或更新 _worker 的值。


def get_tool_queue_worker(settings: Settings) -> ToolQueueWorker:  # 逐行注释：定义函数 get_tool_queue_worker。
    # 应用级单例 worker，由 FastAPI 生命周期启动和停止。
    global _worker  # 逐行注释：声明后续使用模块级变量。
    if _worker is None:  # 逐行注释：满足条件时进入该分支。
        _worker = ToolQueueWorker(settings)  # 逐行注释：设置或更新 _worker 的值。
    return _worker  # 逐行注释：返回当前计算结果。

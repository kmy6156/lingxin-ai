from typing import Annotated#导入 `Annotated`，配合 FastAPI `Depends` 写类型清晰的依赖注入。
#导入 FastAPI 路由、依赖、文件上传、HTTP 异常等基础对象。
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, WebSocket
from fastapi.responses import StreamingResponse#导入 `StreamingResponse`，用于 SSE 流式返回聊天 token。
from sqlalchemy.orm import Session#导入 SQLAlchemy `Session` 类型。

from app.agents.factory import agent_framework_status
from app.agents.runtime import AgentRuntimeService
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import authenticate_basic_token, current_user, require_admin
from app.models.entities import UserAccount
from app.schemas.dtos import KnowledgeIngestRequest, KnowledgeIngestResponse, ChatRequest, authority
from app.services.chat import ChatService
from app.services.knowledge import KnowledgeService
from app.services.model_assets import finetuned_model_status
from app.services.report import ReportService
from app.services.skills import MindBridgeSkillLibrary
from app.services.voice_duplex import FullDuplexVoiceSession

router = APIRouter()#创建 `APIRouter`，所有接口都注册到这个 router 上。


@router.get("/actuator/health")
def health():
    # 供 Docker、负载均衡器或测试脚本快速确认服务进程可用。
    return {"status": "UP"}


@router.get("/api/profile")
def profile(user: Annotated[UserAccount, Depends(current_user)]):
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name,
        "roles": [authority(role) for role in user.roles],
    }


@router.post("/api/chat/stream")
async def chat_stream(
    request: ChatRequest,
    user: Annotated[UserAccount, Depends(current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    # 学生端对话会触发心理评估和后台报告，管理员账号只允许查看后台数据。
    if "ROLE_ADMIN" in user.roles:
        raise HTTPException(403, "管理员账号只能查看后台记录，不能发起学生对话。")
    service = ChatService(db, get_settings())
    # 使用 SSE 返回 token 流，浏览器可以一边接收一边渲染打字机效果。
    return StreamingResponse(service.stream_chat(user, request), media_type="text/event-stream")


@router.get("/api/agent/status")
def agent_status(user: Annotated[UserAccount, Depends(current_user)]):
    settings = get_settings()
    provider = settings.ai_provider.lower()
    model = settings.ollama_model if provider == "ollama" else settings.openai_model if provider == "openai" else "mock"
    framework = agent_framework_status(settings)
    # 这个接口给前端展示当前 AI Provider、Agent 框架、模型资产和标准 Skill 状态。
    return {
        "provider": provider,
        "model": model,
        "realModelEnabled": provider in {"ollama", "openai"},
        "agentFramework": framework,
        "finetunedModel": finetuned_model_status(settings),
        "agents": [
            {"name": "MemoryAgent", "status": "READY", "description": "短期上下文与长期记忆摘要"},
            {"name": "SupervisorAgent", "status": "READY", "description": "意图识别与路由"},
            {"name": "KnowledgeAgent", "status": "READY", "description": "RAG 检索与证据补充"},
            {"name": "RiskGuardianAgent", "status": "READY", "description": "心理风险识别与分级"},
            {"name": "CompanionAgent", "status": "READY", "description": "普通陪伴式回复"},
            {"name": "CounselorAgent", "status": "READY", "description": "咨询式支持回复"},
        ],
        "skills": MindBridgeSkillLibrary.status_items(),
        "runtimeHarness": {
            "name": "MindBridgeAgentHarness",
            "status": "READY",
            "description": "统一管理单轮 Agent run 的输入脱敏、上下文注入、风险报告、工具计划和 trace 输出",
        },
        "loop": {
            "type": "bounded-agent-loop",
            "maxSteps": AgentRuntimeService.max_steps,
            "scheduler": "langgraph-controller" if framework["active"] == "langgraph" else "custom-runtime",
        },
        "voiceDuplex": {
            "enabled": settings.voice_enabled,
            "endpoint": "/api/voice/duplex",
            "ttsProvider": settings.voice_tts_provider,
            "voice": settings.voice_tts_voice,
        },
    }


@router.websocket("/api/voice/duplex")
async def voice_duplex_endpoint(
    websocket: WebSocket,
    token: str | None = Query(default=None),
    session_id: str | None = Query(default=None, alias="sessionId"),
):
    """学生端全双工实时语音交互通道（支持边听边说、附和词免打断、随时插话打断与上下文截断）。"""
    settings = get_settings()
    if not settings.voice_enabled:
        await websocket.close(code=1013, reason="Voice module disabled")
        return

    raw_auth = websocket.headers.get("authorization") or token or ""
    db = next(get_db())
    try:
        user = authenticate_basic_token(raw_auth, db)
        user_id = user.id
        is_admin = "ROLE_ADMIN" in user.roles
    except HTTPException:
        await websocket.close(code=1008, reason="Unauthorized")
        return
    finally:
        db.close()

    if is_admin:
        await websocket.close(code=1008, reason="Admin cannot start student voice chat")
        return

    await websocket.accept()
    duplex_session = FullDuplexVoiceSession(
        websocket=websocket,
        user_id=user_id,
        settings=settings,
        session_id=session_id,
    )
    await duplex_session.run_forever()


@router.get("/api/reports/me")
def my_reports(user: Annotated[UserAccount, Depends(current_user)], db: Annotated[Session, Depends(get_db)]):
    # 学生只能看到自己的报告列表，后台风险细节不会混入聊天流中。
    return ReportService(db).latest_reports(user.id)


# 以下 admin 接口统一通过 require_admin 做角色校验，面向咨询师/管理员后台。
@router.get("/api/admin/reports")
def admin_reports(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).latest_reports()


@router.get("/api/admin/excel-records")
def admin_excel(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).excel_records()


@router.get("/api/admin/alerts")
def admin_alerts(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).alert_records()


@router.get("/api/admin/cases")
def admin_cases(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).risk_cases()


@router.get("/api/admin/cases/{case_id}/notes")
def admin_case_notes(case_id: int, _: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).case_notes(case_id)


@router.get("/api/admin/tool-jobs")
def admin_tool_jobs(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).tool_jobs()


@router.get("/api/admin/dead-letters")
def admin_dead_letters(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).dead_letters()


@router.get("/api/admin/agent-traces")
def admin_agent_traces(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).agent_run_traces()


@router.get("/api/admin/tool-audits")
def admin_tool_audits(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return ReportService(db).tool_audits()


@router.get("/api/admin/conversations/{session_id}")
def admin_conversation(session_id: str, _: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    try:
        return ReportService(db).conversation(session_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/api/admin/knowledge")
def ingest_knowledge(
    request: KnowledgeIngestRequest,
    _: Annotated[UserAccount, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    # 管理员追加知识后会重新切块，并尽量同步到向量库；失败时按配置降级。
    chunks = KnowledgeService(db, get_settings()).ingest(request.source, request.content)
    return KnowledgeIngestResponse(source=request.source, chunks=chunks)


@router.get("/api/admin/knowledge/status")
def knowledge_status(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    return KnowledgeService(db, get_settings()).status()


@router.post("/api/admin/knowledge/rebuild-vector")
def rebuild_knowledge_vector(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    try:
        indexed = KnowledgeService(db, get_settings()).rebuild_vector_index()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"indexedChunks": indexed}


@router.post("/api/admin/knowledge/backup")
def backup_knowledge_vector(_: Annotated[UserAccount, Depends(require_admin)], db: Annotated[Session, Depends(get_db)]):
    try:
        snapshot = KnowledgeService(db, get_settings()).backup_vector_index()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"snapshot": snapshot}


@router.post("/api/admin/knowledge/file")
async def ingest_file(
    _: Annotated[UserAccount, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    # 支持 PDF/文本上传，KnowledgeService 内部负责解析和入库。
    chunks = KnowledgeService(db, get_settings()).ingest_file(file.filename or "uploaded-file", await file.read())
    return KnowledgeIngestResponse(source=file.filename or "uploaded-file", chunks=chunks)

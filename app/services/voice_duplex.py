from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
from dataclasses import dataclass, field
from typing import Callable

from fastapi import WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.agents.harness import AgentToolPlan, MindBridgeAgentHarness
from app.core.config import Settings
from app.core.database import SessionLocal
from app.models.entities import ChatSession, UserAccount
from app.schemas.dtos import AiMessage, ChatRequest
from app.services.ai import AiClient
from app.services.voice import (
    BargeInClassifier,
    SentenceStreamChunker,
    ServerAudioTranscriber,
    VoiceSynthesizer,
)

logger = logging.getLogger(__name__)

INTERACTION_INTERRUPTED_SUFFIX = " …[语音打断]"


class DuplexState:
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"


@dataclass(frozen=True)
class PreparedVoiceTurn:
    """跨线程传递的纯值对象，避免把已关闭 Session 的 SQLAlchemy ORM 实体带出线程触发 DetachedInstanceError。"""
    session_pk: int
    session_public_id: str
    response_messages: list[AiMessage]
    report_id: int | None
    tool_plan: AgentToolPlan


@dataclass
class ActiveTurnContext:
    """记录当前正在执行的单轮 AI 语音回复状态，供打断时精确截断上下文。"""
    turn_id: int
    user_text: str
    task: asyncio.Task | None = None
    generated_parts: list[str] = field(default_factory=list)
    synthesized_chars: int = 0
    played_chars: int = 0
    interrupted: bool = False

    @property
    def full_generated_text(self) -> str:
        return "".join(self.generated_parts)

    def resolve_heard_text(self) -> str:
        """计算用户被自己插话打断前，耳朵真正听到的文本前缀。"""
        full_text = self.full_generated_text
        if not full_text:
            return ""
        # 前端实时上报的已播放字数最准；若前端尚未上报则保守退化到已下发的首句字数上限
        effective_len = self.played_chars
        if effective_len <= 0 and self.synthesized_chars > 0:
            effective_len = min(len(full_text), self.synthesized_chars)
        effective_len = max(0, min(len(full_text), effective_len))
        if effective_len <= 0:
            return ""
        prefix = full_text[:effective_len].rstrip()
        if not prefix:
            return ""
        if effective_len < len(full_text):
            return f"{prefix}{INTERACTION_INTERRUPTED_SUFFIX}"
        return prefix


class FullDuplexVoiceSession:
    """单条 WebSocket 全双工语音会话控制器。

    核心职责：
    1. 收发双通道解耦：主循环持续监听学生插话/附和/播放进度，后台 Task 并行跑 LangGraph + 流式分句 TTS；
    2. 流水线低延迟：LLM 流式吐 Token 经 `SentenceStreamChunker` 切出首句后立刻异步喂给 `VoiceSynthesizer`；
    3. 心理安全与精确打断：学生插话时瞬间取消未播完的 LLM/TTS 协程，仅将学生实际听到的字数落库写入 Redis/MySQL，
       但绝不丢弃本轮已触发的高风险报告与 MCP 异步辅导员预警任务。
    """

    def __init__(
        self,
        websocket: WebSocket,
        user_id: int,
        settings: Settings,
        session_id: str | None = None,
        session_factory: Callable[[], Session] = SessionLocal,
        ai_client: AiClient | None = None,
        synthesizer: VoiceSynthesizer | None = None,
        transcriber: ServerAudioTranscriber | None = None,
    ) -> None:
        self.ws = websocket
        self.user_id = user_id
        self.settings = settings
        self.session_id = session_id
        self.session_factory = session_factory
        self.ai = ai_client or AiClient(settings)
        self.synthesizer = synthesizer or VoiceSynthesizer(settings)
        self.transcriber = transcriber or ServerAudioTranscriber(settings)

        self._send_lock = asyncio.Lock()
        self._turn_seq = 0
        self._active_turn: ActiveTurnContext | None = None
        self._audio_buffer: list[bytes] = []
        self._state = DuplexState.LISTENING

    async def send_event(self, payload: dict) -> None:
        async with self._send_lock:
            await self.ws.send_text(json.dumps(payload, ensure_ascii=False, default=str))

    async def _set_state(self, state: str, turn_id: int | None = None) -> None:
        self._state = state
        await self.send_event({
            "type": "state",
            "state": state,
            "turnId": turn_id,
            "sessionId": self.session_id,
        })

    async def run_forever(self) -> None:
        await self.send_event({
            "type": "ready",
            "sessionId": self.session_id,
            "state": DuplexState.LISTENING,
            "ttsProvider": self.settings.voice_tts_provider,
            "voice": self.settings.voice_tts_voice,
        })
        try:
            while True:
                message = await self.ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    self._audio_buffer.append(message["bytes"])
                    continue
                raw_text = message.get("text")
                if not raw_text:
                    continue
                await self._handle_client_frame(raw_text)
        except WebSocketDisconnect:
            logger.info("Full-duplex voice WebSocket disconnected: user_id=%s session=%s", self.user_id, self.session_id)
        finally:
            await self._interrupt_active_turn(reason="disconnect")

    async def _handle_client_frame(self, raw_text: str) -> None:
        try:
            frame = json.loads(raw_text)
        except json.JSONDecodeError:
            await self.send_event({"type": "error", "message": "Invalid JSON frame"})
            return

        msg_type = frame.get("type")

        if msg_type == "ping":
            await self.send_event({"type": "pong"})
            return

        if msg_type == "reset_session":
            await self._interrupt_active_turn(reason="reset_session")
            self.session_id = None
            self._audio_buffer.clear()
            await self._set_state(DuplexState.LISTENING)
            return

        if msg_type == "playback_progress":
            played = int(frame.get("playedChars") or 0)
            turn_id = frame.get("turnId")
            if self._active_turn and (turn_id is None or turn_id == self._active_turn.turn_id):
                self._active_turn.played_chars = max(self._active_turn.played_chars, played)
            return

        if msg_type == "barge_in":
            # 前端 VAD 或用户点击“立即打断”发来的显式打断信令
            if "playedChars" in frame and self._active_turn:
                self._active_turn.played_chars = max(0, int(frame.get("playedChars") or 0))
            await self._interrupt_active_turn(reason="client_barge_in")
            return

        if msg_type == "asr_interim":
            # 用户正在开口说话的流式增量识别：若 AI 正在播报，提前做真假打断甄别！
            interim_text = (frame.get("text") or "").strip()
            if not interim_text:
                return
            if self._is_turn_running():
                decision = BargeInClassifier.evaluate(interim_text)
                if decision.reason == "backchannel":
                    await self.send_event({
                        "type": "backchannel_ignored",
                        "text": interim_text,
                    })
                elif decision.should_interrupt:
                    if "playedChars" in frame and self._active_turn:
                        self._active_turn.played_chars = max(0, int(frame.get("playedChars") or 0))
                    await self._interrupt_active_turn(reason=f"interim_{decision.reason}")
            return

        if msg_type == "audio_chunk":
            b64 = frame.get("audioBase64") or ""
            if b64:
                self._audio_buffer.append(base64.b64decode(b64))
            return

        if msg_type == "audio_commit":
            if not self._audio_buffer:
                return
            chunks, self._audio_buffer = self._audio_buffer[:], []
            try:
                transcript = await self.transcriber.transcribe_bytes(chunks)
            except Exception as exc:
                await self.send_event({"type": "error", "message": str(exc)})
                return
            if transcript:
                await self.send_event({"type": "asr_final", "text": transcript})
                await self._on_user_utterance(transcript, frame.get("playedChars"))
            return

        if msg_type == "user_utterance":
            text = (frame.get("text") or "").strip()
            if frame.get("sessionId") and not self.session_id:
                self.session_id = frame["sessionId"]
            await self._on_user_utterance(text, frame.get("playedChars"))
            return

        await self.send_event({"type": "error", "message": f"Unknown frame type: {msg_type}"})

    async def _on_user_utterance(self, text: str, played_chars: int | None = None) -> None:
        if not text:
            return
        decision = BargeInClassifier.evaluate(text)
        # 若 AI 正在说话，而学生只是轻声附和“嗯嗯/好的”，不打断当前播报，也不开启新一轮回复
        if self._is_turn_running() and not decision.should_interrupt:
            if decision.reason == "backchannel":
                await self.send_event({"type": "backchannel_ignored", "text": text})
            return

        # 若上一轮 AI 还在思考或播报，先优雅打断并截断上一轮记忆
        if self._is_turn_running():
            if played_chars is not None and self._active_turn:
                self._active_turn.played_chars = max(0, int(played_chars))
            await self._interrupt_active_turn(reason=decision.reason)
            # 若用户仅仅喊了一句控制口令（如“停一下/别说了”），打断闭嘴后直接回到倾听态即可
            if decision.reason == "stop_command":
                return

        self._turn_seq += 1
        turn_ctx = ActiveTurnContext(turn_id=self._turn_seq, user_text=text)
        self._active_turn = turn_ctx
        turn_ctx.task = asyncio.create_task(self._execute_turn(turn_ctx))

    def _is_turn_running(self) -> bool:
        return self._active_turn is not None and self._active_turn.task is not None and not self._active_turn.task.done()

    async def _interrupt_active_turn(self, reason: str) -> None:
        turn = self._active_turn
        if turn is None or turn.task is None or turn.task.done():
            return
        turn.interrupted = True
        turn.task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await turn.task
        await self.send_event({
            "type": "interrupted",
            "turnId": turn.turn_id,
            "reason": reason,
            "heardText": turn.resolve_heard_text(),
            "sessionId": self.session_id,
        })
        await self._set_state(DuplexState.LISTENING, turn_id=turn.turn_id)

    async def _execute_turn(self, turn: ActiveTurnContext) -> None:
        prepared: PreparedVoiceTurn | None = None
        saved_assistant = False
        dispatched_tools = False
        try:
            await self._set_state(DuplexState.THINKING, turn_id=turn.turn_id)

            # 1. 在独立线程运行同步的 LangGraph 6-Agent 编排，避免阻塞当前全双工 WebSocket 事件循环
            prepared = await asyncio.to_thread(self._run_harness_sync, turn.user_text)
            self.session_id = prepared.session_public_id
            await self.send_event({
                "type": "turn_meta",
                "turnId": turn.turn_id,
                "sessionId": self.session_id,
            })

            await self._set_state(DuplexState.SPEAKING, turn_id=turn.turn_id)

            # 2. 生产者-消费者并行流水线：LLM 边吐字切分句 -> 多句并发预合成 TTS + 严格保序推流
            # 用 asyncio.Task 队列实现“并发预合成（最多同时合成 3 句）+ 按原句序 FIFO 下发”，彻底消除句间停顿！
            tts_task_queue: asyncio.Queue[asyncio.Task[ tuple[int, str, object] ] | None] = asyncio.Queue()
            tts_concurrency = asyncio.Semaphore(3)
            chunker = SentenceStreamChunker(
                first_min_chars=self.settings.voice_first_clause_min_chars,
                clause_min_chars=self.settings.voice_clause_min_chars,
                max_chars=self.settings.voice_clause_max_chars,
            )

            async def synth_worker(seg_id: int, text_clause: str):
                async with tts_concurrency:
                    res = await self.synthesizer.synthesize_segment(seg_id, text_clause)
                    return seg_id, text_clause, res

            scheduled_tts_tasks: list[asyncio.Task] = []

            async def llm_producer() -> None:
                seg_seq = 0
                try:
                    async for token in self.ai.stream(prepared.response_messages):
                        turn.generated_parts.append(token)
                        await self.send_event({
                            "type": "llm_token",
                            "turnId": turn.turn_id,
                            "sessionId": self.session_id,
                            "content": token,
                        })
                        for clause in chunker.push(token):
                            seg_seq += 1
                            t = asyncio.create_task(synth_worker(seg_seq, clause))
                            scheduled_tts_tasks.append(t)
                            await tts_task_queue.put(t)
                    tail = chunker.flush()
                    if tail:
                        seg_seq += 1
                        t = asyncio.create_task(synth_worker(seg_seq, tail))
                        scheduled_tts_tasks.append(t)
                        await tts_task_queue.put(t)
                finally:
                    await tts_task_queue.put(None)

            async def tts_consumer() -> None:
                while True:
                    task_item = await tts_task_queue.get()
                    if task_item is None:
                        break
                    _, clause, synthesized = await task_item
                    turn.synthesized_chars += len(clause)
                    await self.send_event({
                        "type": "tts_segment",
                        "turnId": turn.turn_id,
                        "sessionId": self.session_id,
                        "segmentId": synthesized.segment_id,
                        "text": synthesized.text,
                        "mimeType": synthesized.mime_type,
                        "audioBase64": synthesized.audio_base64,
                        "provider": synthesized.provider,
                    })

            producer_task = asyncio.create_task(llm_producer())
            consumer_task = asyncio.create_task(tts_consumer())
            try:
                await asyncio.gather(producer_task, consumer_task)
            except asyncio.CancelledError:
                producer_task.cancel()
                consumer_task.cancel()
                for t in scheduled_tts_tasks:
                    t.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await asyncio.gather(producer_task, consumer_task, *scheduled_tts_tasks)
                raise

            # 3. 完整播报未被中途打断：全量回复落库
            full_reply = turn.full_generated_text.strip()
            if full_reply:
                await asyncio.to_thread(self._save_assistant_reply_sync, prepared.session_pk, full_reply)
                saved_assistant = True

            await self._dispatch_tools_safe(prepared)
            dispatched_tools = True

            await self.send_event({
                "type": "turn_done",
                "turnId": turn.turn_id,
                "sessionId": self.session_id,
            })
            await self._set_state(DuplexState.LISTENING, turn_id=turn.turn_id)

        except asyncio.CancelledError:
            # 4. 被学生插话打断：按学生耳朵实际听到的字数精准截断写入 MySQL 与 Redis 记忆！
            if prepared is not None and not saved_assistant:
                heard = turn.resolve_heard_text()
                if heard:
                    await asyncio.to_thread(self._save_assistant_reply_sync, prepared.session_pk, heard)
                    saved_assistant = True
            # 【心理危机安全底线】：即使语音播报被打断，本轮已识别出的高风险报告与 MCP 异步预警绝不能漏发！
            if prepared is not None and not dispatched_tools:
                await self._dispatch_tools_safe(prepared)
                dispatched_tools = True
            raise
        except Exception as exc:
            logger.exception("Voice duplex turn failed: session=%s", self.session_id)
            await self.send_event({
                "type": "error",
                "turnId": turn.turn_id,
                "message": f"语音对话处理异常：{exc}",
            })
            await self._set_state(DuplexState.LISTENING, turn_id=turn.turn_id)

    def _run_harness_sync(self, user_text: str) -> PreparedVoiceTurn:
        db = self.session_factory()
        try:
            user = db.get(UserAccount, self.user_id)
            if user is None:
                raise RuntimeError("User account not found")
            harness = MindBridgeAgentHarness(db, self.settings)
            outcome = harness.run(user, ChatRequest(sessionId=self.session_id, message=user_text))
            return PreparedVoiceTurn(
                session_pk=outcome.session.id,
                session_public_id=outcome.session.public_id,
                response_messages=list(outcome.response_messages),
                report_id=outcome.report_id,
                tool_plan=outcome.tool_plan,
            )
        finally:
            db.close()

    def _save_assistant_reply_sync(self, session_pk: int, content: str) -> None:
        db = self.session_factory()
        try:
            user = db.get(UserAccount, self.user_id)
            session = db.get(ChatSession, session_pk)
            if user is not None and session is not None:
                MindBridgeAgentHarness(db, self.settings).save_assistant_message(user, session, content)
        finally:
            db.close()

    async def _dispatch_tools_safe(self, prepared: PreparedVoiceTurn) -> None:
        if not prepared.tool_plan.requires_tools:
            return
        db = self.session_factory()
        try:
            await MindBridgeAgentHarness(db, self.settings).dispatch_tools(prepared.tool_plan)
        except Exception as exc:
            logger.warning("Voice turn tool dispatch failed for report_id=%s: %s", prepared.report_id, exc)
        finally:
            db.close()

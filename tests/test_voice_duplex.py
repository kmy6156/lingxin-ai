import asyncio
import unittest

from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.core.enums import RiskLevel
from app.core.security import hash_password
from app.models.entities import Base, ChatMessage, PsychologicalReport, ToolJob, UserAccount
from app.services.voice import BargeInClassifier, SentenceStreamChunker, SynthesizedSegment
from app.services.voice_duplex import FullDuplexVoiceSession, INTERACTION_INTERRUPTED_SUFFIX


class SlowMockSynthesizer:
    """模拟每句耗时 60ms 的流式 TTS，留出充足时间窗口测试全双工中途附和与插话打断。"""

    async def synthesize_segment(self, segment_id: int, text: str) -> SynthesizedSegment:
        await asyncio.sleep(0.06)
        return SynthesizedSegment(
            segment_id=segment_id,
            text=text,
            mime_type="audio/mpeg",
            audio_base64="SUQzBAAAAAA=",
            provider="edge",
        )


class VoiceDuplexTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        self.conn = self.engine.connect()
        Base.metadata.create_all(bind=self.conn)
        self.SessionTesting = sessionmaker(bind=self.conn, autoflush=False, autocommit=False)

        db = self.SessionTesting()
        student = UserAccount(
            username="student_voice",
            display_name="语音测试同学",
            password_hash=hash_password("student123"),
            roles=["ROLE_STUDENT"],
        )
        db.add(student)
        db.commit()
        self.user_id = student.id
        db.close()

        self.settings = Settings(
            ai_provider="mock",
            redis_url="redis://127.0.0.1:1/0",
            redis_socket_timeout_seconds=0.05,
            knowledge_vector_enabled=False,
            tool_queue_enabled=True,
        )

        self.app = FastAPI()
        session_cls = self.SessionTesting
        uid = self.user_id
        cfg = self.settings

        @self.app.websocket("/api/voice/duplex")
        async def duplex_ws(ws: WebSocket):
            await ws.accept()
            session = FullDuplexVoiceSession(
                websocket=ws,
                user_id=uid,
                settings=cfg,
                session_factory=session_cls,
                synthesizer=SlowMockSynthesizer(),
            )
            await session.run_forever()

    def tearDown(self):
        self.conn.close()
        self.engine.dispose()

    def test_sentence_stream_chunker_balances_first_latency_and_natural_clauses(self):
        chunker = SentenceStreamChunker(first_min_chars=4, clause_min_chars=14, max_chars=40)
        tokens = ["我听到", "你最近，", "晚上睡不好，心里很累吧。", "先深呼吸放松一下"]
        segments = []
        for tok in tokens:
            segments.extend(chunker.push(tok))
        tail = chunker.flush()
        if tail:
            segments.append(tail)

        self.assertEqual(
            segments,
            ["我听到你最近，", "晚上睡不好，心里很累吧。", "先深呼吸放松一下"],
        )

    def test_barge_in_classifier_filters_backchannel_and_catches_intent(self):
        self.assertFalse(BargeInClassifier.evaluate("嗯嗯").should_interrupt)
        self.assertEqual(BargeInClassifier.evaluate("好的，").reason, "backchannel")
        self.assertFalse(BargeInClassifier.evaluate("...").should_interrupt)

        self.assertTrue(BargeInClassifier.evaluate("等一下").should_interrupt)
        self.assertEqual(BargeInClassifier.evaluate("等一下").reason, "stop_command")
        self.assertTrue(BargeInClassifier.evaluate("我是因为室友太吵睡不着").should_interrupt)

    def test_full_duplex_complete_turn_persists_entire_reply(self):
        client = TestClient(self.app)
        with client.websocket_connect("/api/voice/duplex") as ws:
            ready = ws.receive_json()
            self.assertEqual(ready["type"], "ready")

            ws.send_json({"type": "user_utterance", "text": "你好，请问今天可以聊聊天吗"})
            tts_segments = []
            while True:
                ev = ws.receive_json()
                if ev["type"] == "tts_segment":
                    tts_segments.append(ev["text"])
                if ev["type"] == "turn_done":
                    break

        self.assertGreaterEqual(len(tts_segments), 1)
        db = self.SessionTesting()
        messages = db.query(ChatMessage).order_by(ChatMessage.id).all()
        db.close()
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1].content, "".join(tts_segments))

    def test_backchannel_ignored_and_barge_in_truncates_memory_to_played_chars(self):
        client = TestClient(self.app)
        interrupted_event = None
        with client.websocket_connect("/api/voice/duplex") as ws:
            ws.receive_json()  # ready
            ws.send_json({"type": "user_utterance", "text": "我最近考试压力很大，晚上总是失眠"})
            saw_backchannel = False
            while True:
                ev = ws.receive_json()
                if ev["type"] == "tts_segment" and ev["segmentId"] == 1:
                    ws.send_json({"type": "asr_interim", "text": "嗯嗯"})
                elif ev["type"] == "backchannel_ignored":
                    saw_backchannel = True
                    ws.send_json({"type": "barge_in", "playedChars": 11})
                elif ev["type"] == "interrupted":
                    interrupted_event = ev
                    break

        self.assertTrue(saw_backchannel)
        self.assertIsNotNone(interrupted_event)
        self.assertTrue(interrupted_event["heardText"].endswith(INTERACTION_INTERRUPTED_SUFFIX))

        db = self.SessionTesting()
        messages = db.query(ChatMessage).order_by(ChatMessage.id).all()
        db.close()
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[1].content, interrupted_event["heardText"])
        prefix = messages[1].content.replace(INTERACTION_INTERRUPTED_SUFFIX, "")
        self.assertEqual(len(prefix), 11)

    def test_high_risk_alert_never_lost_even_when_voice_interrupted(self):
        client = TestClient(self.app)
        with client.websocket_connect("/api/voice/duplex") as ws:
            ws.receive_json()  # ready
            ws.send_json({"type": "user_utterance", "text": "我真的撑不下去了，不想活了"})
            while True:
                ev = ws.receive_json()
                if ev["type"] == "tts_segment" and ev["segmentId"] == 1:
                    ws.send_json({"type": "barge_in", "playedChars": 8})
                elif ev["type"] == "interrupted":
                    break

        db = self.SessionTesting()
        reports = db.query(PsychologicalReport).all()
        jobs = db.query(ToolJob).all()
        db.close()
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0].risk_level, RiskLevel.HIGH.value)
        job_kinds = {j.kind for j in jobs}
        self.assertIn("ALERT_SEND", job_kinds)
        self.assertIn("CASE_CREATE", job_kinds)


if __name__ == "__main__":
    unittest.main()

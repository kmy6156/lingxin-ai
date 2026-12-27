from __future__ import annotations

import base64
import logging
import re
from dataclasses import dataclass
from typing import Iterable

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)

# 强句末标点：遇到后只要达到最短字数即可自然切句。
STRONG_PUNCTUATION = frozenset("。！？!?；;\n")
# 弱停顿标点：首句为了抢低延迟（TTFA）可快速切分，后续句需攒够一定长度再切以保证语调连贯。
WEAK_PUNCTUATION = frozenset("，,、：:")

# 心理倾诉场景下的“附和词（Backchannel）”：学生边听边说“嗯、好的”表示在听，不应粗暴打断咨询师语音。
BACKCHANNEL_PHRASES = frozenset({
    "嗯", "嗯嗯", "嗯呐", "哦", "哦哦", "噢", "好", "好的", "好吧",
    "对", "对的", "是", "是的", "行", "明白", "知道了", "我在听", "然后呢",
})

# 明确打断意图词：即便只有两三个字，也必须立刻切断当前 TTS 播报。
EXPLICIT_STOP_WORDS = frozenset({
    "等一下", "等等", "停", "停一下", "别说了", "打住", "不对", "不是", "换个话题",
})

_PUNCT_STRIP_RE = re.compile(r"[\s\.,，。！？!?、；;：:“”\"'（）()…·\-~～]+")


@dataclass(frozen=True)
class BargeInDecision:
    """判定用户插话是否应当打断当前 AI 播报。"""
    should_interrupt: bool
    normalized_text: str
    reason: str  # "noise" | "backchannel" | "stop_command" | "user_intent"


class BargeInClassifier:
    """真假打断甄别器：过滤环境杂音与心理咨询中的轻声附和（Backchannel）。"""

    @staticmethod
    def evaluate(text: str) -> BargeInDecision:
        cleaned = _PUNCT_STRIP_RE.sub("", (text or "").strip()).lower()
        if not cleaned:
            return BargeInDecision(False, "", "noise")
        if cleaned in EXPLICIT_STOP_WORDS:
            return BargeInDecision(True, cleaned, "stop_command")
        if cleaned in BACKCHANNEL_PHRASES:
            return BargeInDecision(False, cleaned, "backchannel")
        if len(cleaned) <= 1:
            return BargeInDecision(False, cleaned, "noise")
        return BargeInDecision(True, cleaned, "user_intent")


class SentenceStreamChunker:
    """双阈值动态流式分句器：兼顾首包发声延迟（TTFA）与长句 TTS 语调自然度。

    - 首句激进切分：攒够 `first_min_chars`（默认 4 字）且遇到逗号/句号立刻切出，让用户在 <600ms 内听到第一声回应；
    - 后续句稳健切分：遇到句号/问号/叹号立刻切；遇到逗号需满 `clause_min_chars`（默认 14 字）才切；
    - 兜底硬切分：连续无标点超过 `max_chars`（默认 48 字）时强制输出，防止长无标点段落卡住语音流。
    """

    def __init__(
        self,
        first_min_chars: int = 4,
        clause_min_chars: int = 14,
        max_chars: int = 48,
    ) -> None:
        self.first_min_chars = max(2, first_min_chars)
        self.clause_min_chars = max(self.first_min_chars, clause_min_chars)
        self.max_chars = max(self.clause_min_chars + 4, max_chars)
        self._buffer: list[str] = []
        self._emitted_first = False

    def push(self, token: str) -> list[str]:
        if not token:
            return []
        ready: list[str] = []
        for ch in token:
            self._buffer.append(ch)
            current_len = len(self._buffer)
            if self._should_cut(ch, current_len):
                segment = "".join(self._buffer).strip()
                self._buffer.clear()
                if segment:
                    self._emitted_first = True
                    ready.append(segment)
        return ready

    def flush(self) -> str | None:
        if not self._buffer:
            return None
        segment = "".join(self._buffer).strip()
        self._buffer.clear()
        if segment:
            self._emitted_first = True
            return segment
        return None

    def _should_cut(self, last_char: str, length: int) -> bool:
        if length >= self.max_chars:
            return True
        if not self._emitted_first:
            if last_char in STRONG_PUNCTUATION and length >= 2:
                return True
            if last_char in WEAK_PUNCTUATION and length >= self.first_min_chars:
                return True
            return False
        if last_char in STRONG_PUNCTUATION and length >= 4:
            return True
        if last_char in WEAK_PUNCTUATION and length >= self.clause_min_chars:
            return True
        return False


@dataclass
class SynthesizedSegment:
    """单句 TTS 合成产物：携带音频 Base64（成功时）或前端原生朗读降级标记。"""
    segment_id: int
    text: str
    mime_type: str | None
    audio_base64: str | None
    provider: str  # "edge" | "browser_fallback"


class VoiceSynthesizer:
    """流式分句 TTS 合成器：优先用 Edge-TTS 神经网络语音，断网或未装依赖时自动降级到浏览器原生 TTS。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def synthesize_segment(self, segment_id: int, text: str) -> SynthesizedSegment:
        provider = (self.settings.voice_tts_provider or "edge").lower()
        if provider == "edge":
            audio_bytes = await self._edge_synthesize(text)
            if audio_bytes:
                return SynthesizedSegment(
                    segment_id=segment_id,
                    text=text,
                    mime_type="audio/mpeg",
                    audio_base64=base64.b64encode(audio_bytes).decode("ascii"),
                    provider="edge",
                )
        # 断网、超时或显式配置 browser/mock 时，平滑降级为前端 Web Speech API，不中断全双工对话
        return SynthesizedSegment(
            segment_id=segment_id,
            text=text,
            mime_type=None,
            audio_base64=None,
            provider="browser_fallback",
        )

    async def _edge_synthesize(self, text: str) -> bytes | None:
        try:
            import edge_tts  # 延迟导入：即使环境未装 edge-tts 也不会影响应用启动
        except ImportError:
            logger.debug("edge-tts not installed; falling back to browser speechSynthesis")
            return None

        try:
            communicate = edge_tts.Communicate(
                text=text,
                voice=self.settings.voice_tts_voice,
                rate=self.settings.voice_tts_rate,
            )
            chunks: list[bytes] = []
            async for item in communicate.stream():
                if item.get("type") == "audio" and item.get("data"):
                    chunks.append(item["data"])
            return b"".join(chunks) if chunks else None
        except Exception as exc:
            logger.warning("Edge-TTS synthesis failed for segment=%r, falling back: %s", text[:24], exc)
            return None


class ServerAudioTranscriber:
    """服务端音频流转写器（预留扩展接口）：当客户端上行 PCM/WebM 二进制音频帧时，可对接 OpenAI Whisper 兼容接口。"""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def transcribe_bytes(self, audio_chunks: Iterable[bytes], filename: str = "speech.webm") -> str:
        raw_audio = b"".join(audio_chunks)
        if not raw_audio:
            return ""
        if not self.settings.openai_api_key:
            raise RuntimeError("服务端音频流 ASR 需要配置 OPENAI_API_KEY（当前默认使用前端实时流式识别）")
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}
        files = {"file": (filename, raw_audio, "audio/webm")}
        data = {"model": self.settings.voice_asr_model, "language": "zh"}
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{self.settings.openai_base_url}/audio/transcriptions",
                headers=headers,
                data=data,
                files=files,
            )
            resp.raise_for_status()
            return (resp.json().get("text") or "").strip()

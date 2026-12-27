/**
 * 聆心AI 学生端全双工实时语音模块 (voice-duplex.js)
 *
 * 四大核心职责：
 * 1. WebRTC 硬件级 3A 采集：getUserMedia 开启 echoCancellation(回声消除) + noiseSuppression(降噪) + autoGainControl；
 * 2. 实时声波能量监测 (WebAudio AnalyserNode VAD) + 浏览器连续流式语音识别 (SpeechRecognition interim/final)；
 * 3. 流式分句音频排队播放器：接收后端推送的 Edge-TTS MP3 分片（或断网自动切换浏览器原生 speechSynthesis），无缝串行播报；
 * 4. 毫秒级打断与耳朵字数记账：持续向后端上报扬声器实际已播字数 (playback_progress)，一旦学生开口插话立刻本地秒静音 + 通知后端取消协程并截断记忆。
 */
(function () {
  const ui = {
    toggleBtn: document.querySelector("#voiceToggleBtn"),
    bar: document.querySelector("#voiceCallBar"),
    vadMeter: document.querySelector("#vadMeter"),
    stateLabel: document.querySelector("#voiceStateLabel"),
    hintTag: document.querySelector("#voiceHintTag"),
    transcript: document.querySelector("#voiceLiveTranscript"),
    backchannelBtn: document.querySelector("#voiceBackchannelBtn"),
    interruptBtn: document.querySelector("#voiceInterruptBtn"),
  };

  if (!ui.toggleBtn) return;

  const duplex = {
    active: false,
    ws: null,
    serverState: "IDLE",
    currentTurnId: null,
    turnBubbles: new Map(),
    turnTexts: new Map(),
    turnDoneSet: new Set(),
    // 音频播放队列、预加载解码与声字同步（Audio-Driven Subtitle Sync）
    audioQueue: [],
    playingSegment: false,
    currentAudio: null,
    progressTimer: null,
    lastReportedChars: -1,
    completedText: "",
    activeSegmentVisibleText: "",
    completedPlayedChars: 0,
    activeSegmentPlayedChars: 0,
    // 麦克风 WebRTC 媒体流、WebAudio VAD、防外放回声自激 (Anti-Echo) 与流式 ASR
    mediaStream: null,
    audioCtx: null,
    analyser: null,
    vadRafId: null,
    lastHumanVoiceTs: 0,
    lastTtsEndedTs: 0,
    recentAiSpokenText: "",
    recognition: null,
    keepRecognitionAlive: false,
  };

  function totalPlayedChars() {
    return duplex.completedPlayedChars + duplex.activeSegmentPlayedChars;
  }

  function sendWs(payload) {
    if (duplex.ws && duplex.ws.readyState === WebSocket.OPEN) {
      duplex.ws.send(JSON.stringify(payload));
    }
  }

  function updateStatusUI(label, hint, isSpeaking = false) {
    ui.stateLabel.textContent = label;
    if (hint) ui.hintTag.textContent = hint;
    ui.bar.classList.toggle("speaking", isSpeaking);
  }

  // ==================== 1. 本地秒级静音与清空播放队列 ====================
  function ensureTurnBubble(turnId) {
    const chat = window.MindBridgeChat;
    if (!chat || !turnId) return null;
    let bubble = duplex.turnBubbles.get(turnId);
    if (!bubble) {
      bubble = chat.addMessage("assistant", "🔊 正在组织语音回应...");
      duplex.turnBubbles.set(turnId, bubble);
    }
    return bubble;
  }

  function renderSyncedSubtitle(turnId, showCursor = true) {
    const bubble = ensureTurnBubble(turnId);
    if (!bubble) return;
    const visible = duplex.completedText + duplex.activeSegmentVisibleText;
    if (!visible) {
      bubble.textContent = "🔊 正在合成首句语音...";
      return;
    }
    bubble.textContent = showCursor ? `${visible}▍` : visible;
    window.MindBridgeChat?.scrollToBottom();
  }

  function releasePreloadedSegment(seg) {
    if (seg?._preloadedAudio) {
      try {
        seg._preloadedAudio.pause();
        seg._preloadedAudio.src = "";
      } catch {}
      seg._preloadedAudio = null;
    }
    if (seg?._objectUrl) {
      URL.revokeObjectURL(seg._objectUrl);
      seg._objectUrl = null;
    }
  }

  function stopLocalPlaybackImmediately() {
    if (duplex.progressTimer) {
      clearInterval(duplex.progressTimer);
      duplex.progressTimer = null;
    }
    while (duplex.audioQueue.length > 0) {
      releasePreloadedSegment(duplex.audioQueue.shift());
    }
    if (duplex.currentAudio) {
      try {
        duplex.currentAudio.pause();
        duplex.currentAudio.src = "";
      } catch {}
      if (duplex.currentAudio._objectUrl) {
        URL.revokeObjectURL(duplex.currentAudio._objectUrl);
      }
      duplex.currentAudio = null;
    }
    if ("speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {}
    }
    duplex.playingSegment = false;
  }

  function reportPlaybackProgress(force = false) {
    if (!duplex.currentTurnId) return;
    const current = totalPlayedChars();
    if (!force && current === duplex.lastReportedChars) return;
    duplex.lastReportedChars = current;
    sendWs({
      type: "playback_progress",
      turnId: duplex.currentTurnId,
      playedChars: current,
    });
  }

  // ==================== 2. 流式分句预解码 + 声字同步排队播放器 ====================
  function preloadSegmentAudio(seg) {
    if (!seg.audioBase64) return;
    const bin = atob(seg.audioBase64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const blob = new Blob([bytes], { type: seg.mimeType || "audio/mpeg" });
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audio.preload = "auto";
    audio._objectUrl = url;
    seg._objectUrl = url;
    seg._preloadedAudio = audio;
  }

  function enqueueTtsSegment(seg) {
    if (seg.turnId !== duplex.currentTurnId) return;
    // 入队瞬间立刻在后台预解码 MP3，消除上一句播完到下一句起播之间的解码空隙！
    preloadSegmentAudio(seg);
    duplex.audioQueue.push(seg);
    if (!duplex.playingSegment) {
      playNextSegment();
    }
  }

  function finalizeIfTurnCompleted(turnId) {
    if (duplex.audioQueue.length === 0 && !duplex.playingSegment && duplex.turnDoneSet?.has(turnId)) {
      renderSyncedSubtitle(turnId, false);
      updateStatusUI("🟢 正在倾听（随时开口即可继续聊）", null, false);
      window.MindBridgeChat?.setPill("VOICE READY", "ok");
    }
  }

  function playNextSegment() {
    if (!duplex.active || duplex.audioQueue.length === 0) {
      duplex.playingSegment = false;
      finalizeIfTurnCompleted(duplex.currentTurnId);
      return;
    }
    const seg = duplex.audioQueue.shift();
    if (seg.turnId !== duplex.currentTurnId) {
      releasePreloadedSegment(seg);
      playNextSegment();
      return;
    }

    duplex.playingSegment = true;
    duplex.activeSegmentPlayedChars = 0;
    duplex.activeSegmentVisibleText = "";
    const segText = seg.text || "";
    const segLen = segText.length;
    // 记录最近正在外放的 AI 文本指纹（保留最近 160 字），用于过滤扬声器声音被麦克风录回去的“自激幻听”！
    duplex.recentAiSpokenText = (duplex.recentAiSpokenText + segText).slice(-160);

    // 情况 A：播放已预解码的 Edge-TTS 神经网络 MP3，扣除首尾静音垫片后用 rAF 逐帧同步字幕！
    if (seg._preloadedAudio) {
      const audio = seg._preloadedAudio;
      seg._preloadedAudio = null;
      duplex.currentAudio = audio;

      // Edge-TTS 的 MP3 首部通常自带 ~0.12s 静音、尾部自带 ~0.34s 静音；扣除静音窗口后字幕与发音口型严丝合缝！
      const LEAD_SILENCE_SEC = 0.12;
      const TAIL_SILENCE_SEC = 0.34;

      duplex.progressTimer = setInterval(() => {
        if (audio.duration && Number.isFinite(audio.duration) && audio.duration > 0) {
          const effectiveDur = Math.max(0.22, audio.duration - LEAD_SILENCE_SEC - TAIL_SILENCE_SEC);
          const effectiveTime = Math.max(0, audio.currentTime - LEAD_SILENCE_SEC);
          const ratio = Math.min(1, effectiveTime / effectiveDur);
          const charsNow = ratio <= 0 ? 1 : Math.min(segLen, Math.max(1, Math.ceil(segLen * ratio)));
          if (charsNow !== duplex.activeSegmentPlayedChars) {
            duplex.activeSegmentPlayedChars = charsNow;
            duplex.activeSegmentVisibleText = segText.slice(0, charsNow);
            renderSyncedSubtitle(seg.turnId, true);
            reportPlaybackProgress();
          }
        }
      }, 35);

      const finishSegment = () => {
        if (duplex.progressTimer) {
          clearInterval(duplex.progressTimer);
          duplex.progressTimer = null;
        }
        if (audio._objectUrl) {
          URL.revokeObjectURL(audio._objectUrl);
          audio._objectUrl = null;
        }
        if (duplex.currentAudio === audio) {
          duplex.currentAudio = null;
        }
        duplex.lastTtsEndedTs = performance.now();
        duplex.completedText += segText;
        duplex.activeSegmentVisibleText = "";
        duplex.completedPlayedChars += segLen;
        duplex.activeSegmentPlayedChars = 0;
        renderSyncedSubtitle(seg.turnId, duplex.audioQueue.length > 0 || !duplex.turnDoneSet?.has(seg.turnId));
        reportPlaybackProgress(true);
        playNextSegment();
      };

      audio.onplay = () => {
        if (segLen > 0 && duplex.activeSegmentPlayedChars === 0) {
          duplex.activeSegmentPlayedChars = 1;
          duplex.activeSegmentVisibleText = segText.slice(0, 1);
          renderSyncedSubtitle(seg.turnId, true);
        }
      };
      audio.onended = finishSegment;
      audio.onerror = finishSegment;
      audio.play().catch(() => {
        if (audio._objectUrl) URL.revokeObjectURL(audio._objectUrl);
        duplex.currentAudio = null;
        playWithBrowserSpeech(seg.turnId, segText, segLen);
      });
      return;
    }

    // 情况 B：离线无外网环境，自动走浏览器原生 Web Speech 合成兜底（同样按语速逐字出字幕）
    playWithBrowserSpeech(seg.turnId, segText, segLen);
  }

  function playWithBrowserSpeech(turnId, segText, segLen) {
    if (!("speechSynthesis" in window)) {
      duplex.completedText += segText;
      duplex.completedPlayedChars += segLen;
      renderSyncedSubtitle(turnId, false);
      reportPlaybackProgress(true);
      playNextSegment();
      return;
    }
    const utter = new SpeechSynthesisUtterance(segText);
    utter.lang = "zh-CN";
    utter.rate = 1.03;
    const startedAt = performance.now();
    duplex.progressTimer = setInterval(() => {
      const elapsedSec = (performance.now() - startedAt) / 1000;
      const charsNow = Math.min(segLen, Math.max(1, Math.ceil(elapsedSec * 4.5)));
      if (charsNow !== duplex.activeSegmentPlayedChars) {
        duplex.activeSegmentPlayedChars = charsNow;
        duplex.activeSegmentVisibleText = segText.slice(0, charsNow);
        renderSyncedSubtitle(turnId, true);
        reportPlaybackProgress();
      }
    }, 50);

    const done = () => {
      if (duplex.progressTimer) {
        clearInterval(duplex.progressTimer);
        duplex.progressTimer = null;
      }
      duplex.completedText += segText;
      duplex.activeSegmentVisibleText = "";
      duplex.completedPlayedChars += segLen;
      duplex.activeSegmentPlayedChars = 0;
      renderSyncedSubtitle(turnId, duplex.audioQueue.length > 0 || !duplex.turnDoneSet?.has(turnId));
      reportPlaybackProgress(true);
      playNextSegment();
    };
    utter.onend = done;
    utter.onerror = done;
    window.speechSynthesis.speak(utter);
  }

  // ==================== 3. WebRTC 回声消除麦克风 + WebAudio 声波能量条 ====================
  async function startMicrophoneAndVad() {
    if (!navigator.mediaDevices?.getUserMedia) {
      ui.hintTag.textContent = "当前环境无麦克风 API，可用下方输入框模拟实时插话";
      return;
    }
    try {
      // 核心：开启浏览器底层 WebRTC 硬件级 3A 引擎（AEC 回声消除防 AI 录进自己声音！）
      duplex.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      const AudioContextCls = window.AudioContext || window.webkitAudioContext;
      duplex.audioCtx = new AudioContextCls();
      const source = duplex.audioCtx.createMediaStreamSource(duplex.mediaStream);
      duplex.analyser = duplex.audioCtx.createAnalyser();
      duplex.analyser.fftSize = 256;
      source.connect(duplex.analyser);

      const dataArray = new Uint8Array(duplex.analyser.frequencyBinCount);
      const timeDomain = new Uint8Array(duplex.analyser.fftSize);
      const bars = Array.from(ui.vadMeter.querySelectorAll("span"));

      const renderVad = () => {
        if (!duplex.active || !duplex.analyser) return;
        duplex.analyser.getByteFrequencyData(dataArray);
        duplex.analyser.getByteTimeDomainData(timeDomain);
        // 计算经过 WebRTC AEC 回声消除后的真实近讲人声 RMS 能量（区分“真人贴麦说话”与“扬声器外放漏音”）
        let sumSq = 0;
        for (let i = 0; i < timeDomain.length; i++) {
          const centered = (timeDomain[i] - 128) / 128;
          sumSq += centered * centered;
        }
        const rms = Math.sqrt(sumSq / timeDomain.length);
        if (rms > 0.045) {
          duplex.lastHumanVoiceTs = performance.now();
        }
        for (let i = 0; i < bars.length; i++) {
          const val = dataArray[i * 4 + 2] || 0;
          const height = Math.max(6, Math.min(28, Math.round((val / 255) * 28)));
          bars[i].style.height = `${height}px`;
        }
        duplex.vadRafId = requestAnimationFrame(renderVad);
      };
      renderVad();
      ui.hintTag.textContent = "WebRTC AEC 回声消除 & 降噪已激活";
    } catch {
      ui.hintTag.textContent = "未授予麦克风权限（可直接用输入框或按钮体验实时打断）";
    }
  }

  // 判断 SpeechRecognition 识别出的文字是不是电脑扬声器外放的 AI 自身回声！
  function isLikelySpeakerEcho(recognizedText) {
    const clean = normalizeShortSpeech(recognizedText);
    if (!clean) return true;
    // 明确停止口令（“停一下/等一下”）绝不拦截，保证用户随时可喊停
    if (STOP_COMMANDS.has(clean)) return false;

    const inEchoWindow =
      duplex.playingSegment ||
      duplex.serverState === "SPEAKING" ||
      performance.now() - duplex.lastTtsEndedTs < 1800;

    if (!inEchoWindow) return false;

    // 防线 1：文本指纹比对 —— 如果识别出的字 55% 以上都出现在 AI 刚刚自己念的台词里，100% 是外放回声！
    const aiClean = normalizeShortSpeech(duplex.recentAiSpokenText);
    if (aiClean && clean.length >= 2) {
      if (aiClean.includes(clean)) return true;
      let hit = 0;
      for (const ch of clean) {
        if (aiClean.includes(ch)) hit++;
      }
      if (hit / clean.length >= 0.55) return true;
    }

    // 防线 2：WebRTC AEC 净能量门限 —— 外放期间若 AEC 消除后的麦克风近讲能量一直没有峰值，说明真人没开口！
    if (duplex.analyser && performance.now() - duplex.lastHumanVoiceTs > 1300) {
      return true;
    }
    return false;
  }

  function startBrowserStreamingAsr() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) return;

    const rec = new SpeechRec();
    rec.lang = "zh-CN";
    rec.continuous = true;
    rec.interimResults = true;

    rec.onresult = (event) => {
      let interim = "";
      let finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const piece = event.results[i][0].transcript;
        if (event.results[i].isFinal) {
          finalText += piece;
        } else {
          interim += piece;
        }
      }
      if (interim.trim()) {
        if (isLikelySpeakerEcho(interim)) {
          ui.transcript.textContent = "🔇 已自动过滤扬声器外放回声，等待你的真实开口...";
          return;
        }
        ui.transcript.textContent = `🎙️ 正在听你说：${interim.trim()} ...`;
        sendWs({
          type: "asr_interim",
          text: interim.trim(),
          playedChars: totalPlayedChars(),
        });
      }
      if (finalText.trim()) {
        const clean = finalText.trim();
        if (isLikelySpeakerEcho(clean)) {
          ui.transcript.textContent = "🔇 已拦截扬声器外放回声，防止 AI 自问自答";
          return;
        }
        ui.transcript.textContent = `🗣️ 你说：${clean}`;
        handleUserSpeechFinal(clean);
      }
    };

    rec.onend = () => {
      // 全双工要求麦克风持久在线：非主动挂断时自动无缝续接识别流
      if (duplex.active && duplex.keepRecognitionAlive) {
        try { rec.start(); } catch {}
      }
    };

    rec.onerror = () => {};

    duplex.recognition = rec;
    duplex.keepRecognitionAlive = true;
    try { rec.start(); } catch {}
  }

  function stopMicAndAsr() {
    duplex.keepRecognitionAlive = false;
    if (duplex.recognition) {
      try { duplex.recognition.stop(); } catch {}
      duplex.recognition = null;
    }
    if (duplex.vadRafId) {
      cancelAnimationFrame(duplex.vadRafId);
      duplex.vadRafId = null;
    }
    if (duplex.mediaStream) {
      duplex.mediaStream.getTracks().forEach((t) => t.stop());
      duplex.mediaStream = null;
    }
    if (duplex.audioCtx) {
      try { duplex.audioCtx.close(); } catch {}
      duplex.audioCtx = null;
      duplex.analyser = null;
    }
    ui.vadMeter.querySelectorAll("span").forEach((s) => { s.style.height = "8px"; });
  }

  // ==================== 4. WebSocket 全双工事件编排 ====================
  const BACKCHANNEL_WORDS = new Set([
    "嗯", "嗯嗯", "嗯呐", "哦", "哦哦", "噢", "好", "好的", "好吧",
    "对", "对的", "是", "是的", "行", "明白", "知道了", "我在听", "然后呢",
  ]);
  const STOP_COMMANDS = new Set(["等一下", "等等", "停", "停一下", "别说了", "打住"]);

  function normalizeShortSpeech(s) {
    return (s || "").replace(/[\s，,。！？!?、；;：:“”"'（）()…·]+/g, "").toLowerCase();
  }

  function handleUserSpeechFinal(rawText) {
    const trimmed = (rawText || "").trim();
    if (!trimmed || !duplex.active) return;
    const norm = normalizeShortSpeech(trimmed);
    if (!norm) return;

    const played = totalPlayedChars();
    const aiBusy = duplex.serverState === "SPEAKING" || duplex.serverState === "THINKING" || duplex.playingSegment;

    // 1. AI 正在说话时，学生只是轻声附和“嗯嗯/好的” -> 不渲染新提问气泡、不静音、不打断！
    if (aiBusy && BACKCHANNEL_WORDS.has(norm)) {
      sendWs({ type: "user_utterance", text: trimmed, playedChars: played });
      return;
    }

    // 2. 真实新意图或停止口令：若 AI 正在发声，本地立刻 <20ms 秒静音，同时把刚听到的字数上报后端截断！
    if (aiBusy) {
      stopLocalPlaybackImmediately();
    }
    if (!STOP_COMMANDS.has(norm)) {
      window.MindBridgeChat?.addMessage("user", `🎙️ ${trimmed}`);
    }
    sendWs({
      type: "user_utterance",
      text: trimmed,
      sessionId: window.MindBridgeChat?.getSessionId(),
      playedChars: played,
    });
  }

  function handleServerEvent(ev) {
    const chat = window.MindBridgeChat;
    if (!chat) return;

    if (ev.type === "ready") {
      updateStatusUI("🟢 正在倾听（全双工双通道在线）", `音色: ${ev.voice || "温柔女声"}`);
      return;
    }

    if (ev.type === "state") {
      duplex.serverState = ev.state;
      if (ev.sessionId) chat.setSessionId(ev.sessionId);
      if (ev.state === "THINKING") {
        stopLocalPlaybackImmediately();
        duplex.currentTurnId = ev.turnId;
        duplex.completedPlayedChars = 0;
        duplex.activeSegmentPlayedChars = 0;
        duplex.completedText = "";
        duplex.activeSegmentVisibleText = "";
        duplex.lastReportedChars = -1;
        ensureTurnBubble(ev.turnId);
        updateStatusUI("🟡 聆心AI 正在思考共情回应...", null, false);
        chat.setPill("VOICE THINKING", "warn");
      } else if (ev.state === "SPEAKING") {
        updateStatusUI("🔊 聆心AI 正在语音回应（随时开口可打断）", null, true);
        chat.setPill("VOICE SPEAKING", "ok");
      } else if (ev.state === "LISTENING") {
        if (!duplex.playingSegment && duplex.audioQueue.length === 0) {
          updateStatusUI("🟢 正在倾听（随时开口即可继续聊）", null, false);
          chat.setPill("VOICE READY", "ok");
        }
      }
      return;
    }

    if (ev.type === "turn_meta") {
      if (ev.sessionId) chat.setSessionId(ev.sessionId);
      return;
    }

    if (ev.type === "llm_token") {
      if (ev.turnId !== duplex.currentTurnId) return;
      // 注意：只缓存模型底层生成的全量文本，绝不直接按大模型 50字/秒 的速度刷上屏幕！
      // 屏幕字幕交给音频播放器的时钟 (renderSyncedSubtitle) 按真实发声进度逐字同步揭示！
      ensureTurnBubble(ev.turnId);
      const nextText = (duplex.turnTexts.get(ev.turnId) || "") + (ev.content || "");
      duplex.turnTexts.set(ev.turnId, nextText);
      return;
    }

    if (ev.type === "tts_segment") {
      enqueueTtsSegment(ev);
      return;
    }

    if (ev.type === "backchannel_ignored") {
      ui.transcript.textContent = `💡 已感知你的附和「${ev.text}」，聆心AI 继续温柔播报中...`;
      return;
    }

    if (ev.type === "interrupted") {
      // 按 turnId 精准找到刚才被打断的那条 AI 回复气泡，截断为学生耳朵真正听到的字数！
      stopLocalPlaybackImmediately();
      const targetBubble = duplex.turnBubbles.get(ev.turnId);
      if (targetBubble && ev.heardText) {
        targetBubble.textContent = ev.heardText;
      } else if (targetBubble && !ev.heardText) {
        targetBubble.textContent = "…[思考阶段已被新发言打断]";
      }
      updateStatusUI("⚡ 已响应你的打断，正在认真听你说...", null, false);
      chat.setPill("INTERRUPTED", "warn");
      return;
    }

    if (ev.type === "turn_done") {
      duplex.turnDoneSet.add(ev.turnId);
      finalizeIfTurnCompleted(ev.turnId);
      return;
    }

    if (ev.type === "error") {
      ui.transcript.textContent = `⚠️ ${ev.message || "语音通道异常"}`;
    }
  }

  async function startDuplexCall() {
    const chat = window.MindBridgeChat;
    const auth = chat?.readAuth();
    if (!auth?.token) {
      window.location.replace("/");
      return;
    }

    duplex.active = true;
    ui.bar.hidden = false;
    ui.toggleBtn.classList.add("active");
    ui.toggleBtn.textContent = "⏹️ 结束语音通话";
    updateStatusUI("正在建立全双工语音通道...", "连接中...");

    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const sid = chat.getSessionId() ? `&sessionId=${encodeURIComponent(chat.getSessionId())}` : "";
    const wsUrl = `${proto}//${window.location.host}/api/voice/duplex?token=${encodeURIComponent(auth.token)}${sid}`;

    const ws = new WebSocket(wsUrl);
    duplex.ws = ws;

    ws.onopen = async () => {
      await startMicrophoneAndVad();
      startBrowserStreamingAsr();
    };

    ws.onmessage = (msgEvent) => {
      try {
        handleServerEvent(JSON.parse(msgEvent.data));
      } catch {}
    };

    ws.onclose = () => {
      if (duplex.active) stopDuplexCall();
    };
  }

  function stopDuplexCall() {
    duplex.active = false;
    stopLocalPlaybackImmediately();
    stopMicAndAsr();
    if (duplex.ws) {
      try { duplex.ws.close(); } catch {}
      duplex.ws = null;
    }
    duplex.turnBubbles.clear();
    duplex.turnTexts.clear();
    duplex.turnDoneSet.clear();
    ui.bar.hidden = true;
    ui.toggleBtn.classList.remove("active");
    ui.toggleBtn.textContent = "🎙️ 开启全双工语音";
    window.MindBridgeChat?.setPill("READY", "ok");
  }

  // ==================== 5. 按钮与外部桥接绑定 ====================
  ui.toggleBtn.addEventListener("click", () => {
    if (duplex.active) {
      stopDuplexCall();
    } else {
      startDuplexCall();
    }
  });

  ui.interruptBtn.addEventListener("click", () => {
    if (!duplex.active) return;
    const played = totalPlayedChars();
    stopLocalPlaybackImmediately();
    sendWs({ type: "barge_in", playedChars: played });
  });

  ui.backchannelBtn.addEventListener("click", () => {
    if (!duplex.active) return;
    sendWs({ type: "asr_interim", text: "嗯嗯", playedChars: totalPlayedChars() });
  });

  window.MindBridgeVoice = {
    isActive: () => duplex.active,
    resetSession: () => {
      stopLocalPlaybackImmediately();
      duplex.turnBubbles.clear();
      duplex.turnTexts.clear();
      sendWs({ type: "reset_session" });
    },
    sendTextUtterance: (text) => {
      handleUserSpeechFinal(text);
    },
  };
})();

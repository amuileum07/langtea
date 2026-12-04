/* LangTea Client */

(() => {
  "use strict";

  const THEME_LABELS = { auto: "자동", dark: "다크", light: "라이트" };
  const CURRICULUM_DECKS = new Set([
    "basic-conversation",
    "high-pressure-survival",
    "work-and-academic",
  ]);

  const state = {
    today: new Date().toISOString().slice(0, 10),
    activeDeck: "basic-conversation",
    curriculumPlan: null,
    currentCurrDayNo: null,
    decks: [],
    currentDeckRelPath: null,
    currentChunks: [],
    currentTopicTitle: "",
    drillMode: false,
    ttsReady: false,
    activeAudio: null,
    activeObjectUrl: null,
    playSequenceToken: 0,
    rpScenarios: [],
    rpSession: null,
    rpMicMode: false,
    previewDoc: null,
    previewSourceText: "",
    themeCycle: ["auto", "dark", "light"],
    themeIndex: 0,
    audioCtx: null,
    mediaStream: null,
    processor: null,
    pcmChunks: [],
    recStartTime: 0,
    recTimerId: null,
  };

  const $ = (id) => document.getElementById(id);

  async function api(url, options = {}) {
    const opts = { ...options };
    if (opts.body && typeof opts.body === "object") {
      opts.headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.payload = data;
      throw err;
    }
    return data;
  }

  function escapeHtml(value) {
    const div = document.createElement("div");
    div.textContent = value ?? "";
    return div.innerHTML;
  }

  function switchView(viewName) {
    stopTtsPlayback();
    document.querySelectorAll(".view-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `view-${viewName}`);
    });
    document.querySelectorAll(".nav-link").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    window.scrollTo({ top: 0, behavior: "instant" });

    if (viewName === "home") loadStatus();
    if (viewName === "deck") refreshDeckView();
    if (viewName === "roleplay") loadRoleplayScenarios();
    if (viewName === "speak") loadTranscripts();
    if (viewName === "guard") loadGuardAudit();
  }

  function initTheme() {
    const saved = localStorage.getItem("langtea-theme") || "auto";
    const idx = state.themeCycle.indexOf(saved);
    state.themeIndex = idx >= 0 ? idx : 0;
    applyTheme();

    const savedVoice = localStorage.getItem("langtea-tts-voice");
    if (savedVoice && $("tts-voice-select")) $("tts-voice-select").value = savedVoice;
    const savedSpeed = localStorage.getItem("langtea-tts-speed");
    if (savedSpeed && $("tts-speed-select")) $("tts-speed-select").value = savedSpeed;

    $("theme-toggle").addEventListener("click", () => {
      state.themeIndex = (state.themeIndex + 1) % state.themeCycle.length;
      applyTheme();
    });
  }

  function applyTheme() {
    const mode = state.themeCycle[state.themeIndex];
    if (mode === "auto") {
      document.documentElement.removeAttribute("data-theme");
    } else {
      document.documentElement.setAttribute("data-theme", mode);
    }
    localStorage.setItem("langtea-theme", mode);
    $("theme-toggle").textContent = `테마: ${THEME_LABELS[mode]}`;
  }

  /* Local Voice AI (OpenVINO Kokoro-82M + Browser Fallback) */
  function currentVoice() {
    return ($("tts-voice-select") && $("tts-voice-select").value) || "af_heart";
  }

  function currentSpeed() {
    return Number(($("tts-speed-select") && $("tts-speed-select").value) || 1.0);
  }

  function stopTtsPlayback() {
    state.playSequenceToken += 1;
    if (state.activeAudio) {
      state.activeAudio.pause();
      state.activeAudio = null;
    }
    if (state.activeObjectUrl) {
      URL.revokeObjectURL(state.activeObjectUrl);
      state.activeObjectUrl = null;
    }
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    document.querySelectorAll(".play-chip.playing").forEach((el) => el.classList.remove("playing"));
    if ($("stop-tts-btn")) $("stop-tts-btn").style.display = "none";
    if ($("play-all-btn")) $("play-all-btn").disabled = false;
  }

  function speakBrowserFallback(text, speed) {
    return new Promise((resolve) => {
      if (!("speechSynthesis" in window)) {
        resolve();
        return;
      }
      window.speechSynthesis.cancel();
      const utt = new SpeechSynthesisUtterance(text);
      utt.lang = currentVoice().startsWith("b") ? "en-GB" : "en-US";
      utt.rate = speed;
      utt.onend = () => resolve();
      utt.onerror = () => resolve();
      window.speechSynthesis.speak(utt);
    });
  }

  async function playWavEndpoint(endpoint, payload, triggerBtn) {
    if (triggerBtn) triggerBtn.classList.add("playing");
    if ($("stop-tts-btn")) $("stop-tts-btn").style.display = "inline-block";

    try {
      if (!state.ttsReady) {
        const fallbackText = payload.text || `${payload.line_a}. ${payload.line_b}`;
        await speakBrowserFallback(fallbackText, payload.speed || 1.0);
        return;
      }

      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const fallbackText = payload.text || `${payload.line_a}. ${payload.line_b}`;
        await speakBrowserFallback(fallbackText, payload.speed || 1.0);
        return;
      }

      const blob = await res.blob();
      if (state.activeObjectUrl) URL.revokeObjectURL(state.activeObjectUrl);
      const url = URL.createObjectURL(blob);
      state.activeObjectUrl = url;

      await new Promise((resolve) => {
        const audio = new Audio(url);
        state.activeAudio = audio;
        audio.onended = () => resolve();
        audio.onerror = () => resolve();
        audio.play().catch(() => resolve());
      });
    } finally {
      if (triggerBtn) triggerBtn.classList.remove("playing");
    }
  }

  async function playSingleUtterance(text, btn, speedOverride = null, voiceOverride = null) {
    stopTtsPlayback();
    const myToken = state.playSequenceToken;
    await playWavEndpoint(
      "/api/tts/speak",
      {
        text,
        voice: voiceOverride || currentVoice(),
        speed: speedOverride || currentSpeed(),
      },
      btn
    );
    if (state.playSequenceToken === myToken && $("stop-tts-btn")) {
      $("stop-tts-btn").style.display = "none";
    }
  }

  async function playDialogueUtterance(lineA, lineB, btn) {
    stopTtsPlayback();
    const myToken = state.playSequenceToken;
    await playWavEndpoint(
      "/api/tts/dialogue",
      { line_a: lineA, line_b: lineB, voice: currentVoice(), speed: currentSpeed() },
      btn
    );
    if (state.playSequenceToken === myToken && $("stop-tts-btn")) {
      $("stop-tts-btn").style.display = "none";
    }
  }

  async function playAllChunksSequentially() {
    if (!state.currentChunks.length) return;
    stopTtsPlayback();
    const token = state.playSequenceToken;
    $("play-all-btn").disabled = true;
    $("stop-tts-btn").style.display = "inline-block";

    try {
      for (let i = 0; i < state.currentChunks.length; i++) {
        if (state.playSequenceToken !== token) break;
        const item = state.currentChunks[i];
        const card = document.querySelector(`.chunk-card[data-idx="${i}"]`);
        const headBtn = card ? card.querySelector(".play-head-chip") : null;

        await playWavEndpoint(
          "/api/tts/speak",
          {
            text: `${item.chunk}. ${item.example}`,
            voice: currentVoice(),
            speed: currentSpeed(),
          },
          headBtn
        );
        if (state.playSequenceToken !== token) break;

        if (item.dialogue_a && item.dialogue_b) {
          const dlgBtn = card ? card.querySelector(".play-dlg-chip") : null;
          await playWavEndpoint(
            "/api/tts/dialogue",
            {
              line_a: item.dialogue_a,
              line_b: item.dialogue_b,
              voice: currentVoice(),
              speed: currentSpeed(),
            },
            dlgBtn
          );
        }
      }
    } finally {
      if (state.playSequenceToken === token) {
        $("play-all-btn").disabled = false;
        $("stop-tts-btn").style.display = "none";
      }
    }
  }

  async function loadStatus() {
    try {
      const data = await api("/api/status");
      state.today = data.today || state.today;
      for (const id of ["ext-date", "spk-date", "bundle-date-input"]) {
        if (!$(id).value) $(id).value = state.today;
      }

      const caps = data.capabilities || {};
      state.ttsReady = Boolean(caps.tts_model_ready);
      const stats = data.stats || { total_chunks: 0, total_sessions: 0 };
      const devices = (caps.available_devices || []).join(" · ") || "CPU";
      const allModels = caps.llm_model_ready && caps.stt_model_ready && caps.tts_model_ready;
      const llmShort = caps.llm_model_ready ? `OpenVINO (${devices})` : "기본 모드";
      const guardShort = data.guard_passed ? "정상" : `확인 필요 ${data.guard_errors}건`;

      $("runtime-summary").textContent = `${llmShort} · ${guardShort}`;
      $("footer-stats").textContent =
        `${stats.total_chunks} chunks · ${data.learned_count ?? 0} learned`;

      $("stat-chunks").textContent = `${stats.total_chunks}개`;
      $("stat-learned").textContent = `${data.learned_count ?? 0}개`;
      $("stat-transcripts").textContent = `${data.transcript_count ?? 0}건`;
      $("stat-ai").textContent = allModels
        ? `전체 준비됨 (${devices})`
        : caps.tts_model_ready
          ? "음성 준비됨"
          : "기본 내장";

      const deckList = data.decks || [];
      const byId = Object.fromEntries(deckList.map((d) => [d.id, d]));
      if (byId["basic-conversation"]) {
        $("tab-deck-basic").textContent = `기본 일상회화 (${byId["basic-conversation"].chunk_count})`;
      }
      if (byId["high-pressure-survival"]) {
        $("tab-deck-survival").textContent =
          `긴급·트러블슈팅 (${byId["high-pressure-survival"].chunk_count})`;
      }
      if (byId["work-and-academic"]) {
        $("tab-deck-work").textContent =
          `대학·실무 토론 (${byId["work-and-academic"].chunk_count})`;
      }
      if (byId["my-notes"]) {
        $("tab-deck-notes").textContent = `내 추출 노트 (${byId["my-notes"].chunk_count})`;
      }

      renderCapabilitiesList(caps);
    } catch (err) {
      $("runtime-summary").textContent = `오류: ${err.message}`;
    }
  }

  function renderCapabilitiesList(caps) {
    const rows = [
      ["OpenVINO GenAI", caps.openvino_genai_installed ? "설치됨" : "미설치"],
      ["가속 장치", (caps.available_devices || []).join(", ") || "CPU"],
      ["청크 추출·롤플레이 LLM (models/llm)", caps.llm_model_ready ? "준비됨" : "미설치"],
      ["음성 인식 Whisper (models/stt)", caps.stt_model_ready ? "준비됨" : "미설치"],
      ["음성 합성 Kokoro TTS (models/tts)", caps.tts_model_ready ? "준비됨" : "미설치 (브라우저 음성 사용)"],
      ["유튜브 자막 추출 (yt-dlp)", caps.yt_dlp_installed ? "설치됨" : "미설치"],
    ];
    $("capabilities-list").innerHTML = rows
      .map(
        ([k, v]) =>
          `<li><span class="muted">${escapeHtml(k)}</span><span class="mono">${escapeHtml(v)}</span></li>`
      )
      .join("");
  }

  /* 1. 청크장 (기본 3종 + 내 추출 노트) */
  async function refreshDeckView() {
    stopTtsPlayback();
    $("deck-detail-pane").style.display = "none";
    $("deck-list-pane").style.display = "block";
    document.querySelectorAll(".deck-tab").forEach((tab) => {
      tab.classList.toggle("active", tab.dataset.deck === state.activeDeck);
    });

    if (CURRICULUM_DECKS.has(state.activeDeck)) {
      $("curriculum-pane").style.display = "block";
      $("user-notes-pane").style.display = "none";
      await loadCurriculum(state.activeDeck);
    } else {
      $("curriculum-pane").style.display = "none";
      $("user-notes-pane").style.display = "block";
      await loadUserNotes();
    }
  }

  async function loadCurriculum(deckId) {
    const plan = await api(`/api/curriculum?deck=${encodeURIComponent(deckId)}`);
    applyCurriculumPlan(plan);
  }

  function applyCurriculumPlan(plan) {
    state.curriculumPlan = plan;
    $("pace-select").value = plan.difficulty || "standard";
    $("custom-daily-input").value = plan.custom_daily_chunks || plan.daily_chunks;
    $("custom-pace-wrap").style.display = plan.difficulty === "custom" ? "block" : "none";

    const weekSel = $("curr-week-filter");
    const prevWeek = weekSel.value;
    let weekOpts = '<option value="">전체 주차</option>';
    for (let w = 1; w <= plan.total_weeks; w++) {
      weekOpts += `<option value="${w}">${w}주차</option>`;
    }
    weekSel.innerHTML = weekOpts;
    if (prevWeek && Number(prevWeek) <= plan.total_weeks) {
      weekSel.value = prevWeek;
    }

    $("curr-summary-line").textContent =
      `총 ${plan.total_weeks}주 (${plan.total_days}일) 과정 · 하루 ${plan.daily_chunks}개씩 · 완료 ${plan.completed_days}/${plan.total_days}일 (${plan.learned_chunks}/${plan.total_chunks}개)`;

    renderCurriculumList();
  }

  function renderCurriculumList() {
    const plan = state.curriculumPlan;
    if (!plan) return;
    const filterWeek = Number($("curr-week-filter").value || 0);
    const sessions = (plan.sessions || []).filter(
      (s) => !filterWeek || s.week_no === filterWeek
    );

    const listEl = $("curr-session-list");
    if (!sessions.length) {
      listEl.innerHTML = `<li class="muted" style="padding:1rem 0">표시할 학습 일차가 없습니다.</li>`;
      return;
    }

    listEl.innerHTML = sessions
      .map((s) => {
        const dayLabel = `${s.week_no}주차 ${s.day_in_week}일`;
        const metaParts = [`Day ${s.day_no}`, `${s.chunk_count}개`, ...(s.tags || [])];
        const doneBadge = s.completed
          ? `<span class="done-mark">✓ 완료</span>`
          : s.learned_count > 0
            ? `<span class="mono muted">${s.learned_count}/${s.chunk_count}</span>`
            : "";
        return `
          <li class="post-item">
            <span class="post-date">${escapeHtml(dayLabel)}</span>
            <button class="post-title-btn" data-day="${s.day_no}">
              ${escapeHtml(s.title)}
            </button>
            ${doneBadge}
            <span class="post-tags">${escapeHtml(metaParts.join(" · "))}</span>
          </li>
        `;
      })
      .join("");

    listEl.querySelectorAll(".post-title-btn").forEach((btn) => {
      btn.addEventListener("click", () => openCurriculumDay(Number(btn.dataset.day)));
    });
  }

  function openCurriculumDay(dayNo) {
    stopTtsPlayback();
    const plan = state.curriculumPlan;
    if (!plan) return;
    const session = (plan.sessions || []).find((s) => s.day_no === dayNo);
    if (!session) return;

    state.currentCurrDayNo = dayNo;
    state.currentDeckRelPath = null;
    state.currentTopicTitle = session.title;

    $("deck-list-pane").style.display = "none";
    $("deck-detail-pane").style.display = "block";
    $("toggle-complete-btn").style.display = "inline-block";
    $("toggle-raw-md-btn").style.display = "none";
    $("delete-deck-btn").style.display = "none";
    $("curr-day-nav").style.display = "flex";
    $("detail-raw-md").style.display = "none";

    $("detail-topic").textContent = `${session.week_no}주차 ${session.day_in_week}일 · ${session.title}`;
    $("detail-meta").textContent =
      `Day ${session.day_no} / ${plan.total_days} · ${session.chunk_count}개 표현` +
      (session.completed ? " · 학습 완료됨" : "");

    $("toggle-complete-btn").textContent = session.completed ? "완료 해제" : "학습 완료 표시";
    $("prev-day-btn").disabled = dayNo <= 1;
    $("next-day-btn").disabled = dayNo >= plan.total_days;

    renderChunkCards(session.chunks || []);
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  async function loadUserNotes() {
    const week = $("week-filter").value;
    const query = `?deck=my-notes` + (week ? `&week=${encodeURIComponent(week)}` : "");
    const data = await api(`/api/decks${query}`);
    state.decks = data.items || [];

    if (!week) {
      const weeks = [...new Set(state.decks.map((d) => d.week))].sort((a, b) => a - b);
      const sel = $("week-filter");
      const prev = sel.value;
      sel.innerHTML =
        '<option value="">전체</option>' +
        weeks.map((w) => `<option value="${w}">week${String(w).padStart(2, "0")}</option>`).join("");
      sel.value = prev;
    }

    const listEl = $("deck-list");
    if (!state.decks.length) {
      listEl.innerHTML = `<li class="muted" style="padding:1rem 0">아직 직접 추가한 노트가 없습니다. '3. 청크 추가'에서 새 노트를 만들어 보세요.</li>`;
      return;
    }

    listEl.innerHTML = state.decks
      .map((item) => {
        const weekLabel = `week${String(item.week).padStart(2, "0")}`;
        const tagParts = [weekLabel, `${item.chunk_count}개`, ...(item.tags || [])];
        return `
          <li class="post-item">
            <span class="post-date">${escapeHtml(item.date)}</span>
            <button class="post-title-btn" data-path="${escapeHtml(item.rel_path)}">
              ${escapeHtml(item.topic)}
            </button>
            <span class="post-tags">${escapeHtml(tagParts.join(" · "))}</span>
          </li>
        `;
      })
      .join("");

    listEl.querySelectorAll(".post-title-btn").forEach((btn) => {
      btn.addEventListener("click", () => openDeckDetail(btn.dataset.path));
    });
  }

  async function openDeckDetail(relPath) {
    stopTtsPlayback();
    const data = await api(`/api/decks/item?path=${encodeURIComponent(relPath)}`);
    state.currentDeckRelPath = data.rel_path;
    state.currentCurrDayNo = null;
    state.activeDeck = data.doc.deck || "my-notes";
    state.currentTopicTitle = data.doc.topic;
    const doc = data.doc;

    document.querySelectorAll(".view-panel").forEach((el) => {
      el.classList.toggle("active", el.id === "view-deck");
    });
    document.querySelectorAll(".nav-link").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === "deck");
    });

    $("deck-list-pane").style.display = "none";
    $("deck-detail-pane").style.display = "block";
    $("toggle-complete-btn").style.display = "none";
    $("toggle-raw-md-btn").style.display = "inline-block";
    $("delete-deck-btn").style.display = "inline-block";
    $("curr-day-nav").style.display = "none";

    $("detail-topic").textContent = doc.topic;
    const metaParts = [
      doc.date,
      `week${String(doc.week).padStart(2, "0")}`,
      `${(doc.chunks || []).length}개 표현`,
      ...(doc.tags || []),
    ];
    $("detail-meta").textContent = metaParts.join(" · ");
    $("detail-raw-md").textContent = data.markdown;
    $("detail-raw-md").style.display = "none";

    renderChunkCards(doc.chunks || []);
  }

  function renderChunkCards(chunks) {
    state.currentChunks = chunks;
    const container = $("detail-chunks");
    container.innerHTML = chunks
      .map((c, idx) => {
        const hasDlg = c.dialogue_a && c.dialogue_b;
        const dlgHtml = hasDlg
          ? `
            <div class="dialogue-box concealable">
              <div class="dialogue-top">
                <span class="mono muted">실전 대화</span>
                <button class="play-chip play-dlg-chip" data-idx="${idx}" title="2인 음성 대화 듣기">▶ 대화 듣기</button>
              </div>
              <div class="dialogue-line"><strong>A:</strong> ${escapeHtml(c.dialogue_a)}</div>
              <div class="dialogue-line"><strong>B:</strong> ${escapeHtml(c.dialogue_b)}</div>
            </div>
          `
          : "";

        return `
          <div class="chunk-card" data-idx="${idx}">
            <div class="chunk-heading">
              <div>
                <span class="concealable">${idx + 1}. ${escapeHtml(c.chunk)}</span>
                <button class="play-chip play-head-chip" data-say="${escapeHtml(c.chunk)}" title="발음 듣기">▶ 발음</button>
              </div>
              <span class="mono muted">#${idx + 1}</span>
            </div>
            <ul class="chunk-lines">
              ${c.meaning_ko ? `<li><strong>뜻:</strong> ${escapeHtml(c.meaning_ko)}</li>` : ""}
              <li><strong>풀이:</strong> ${escapeHtml(c.meaning)}</li>
              <li>
                <strong>질문:</strong> ${escapeHtml(c.drill_question)}
                <button class="play-chip" data-say="${escapeHtml(c.drill_question)}">▶</button>
              </li>
              <li class="concealable">
                <strong>예문:</strong> ${escapeHtml(c.example)}
                <button class="play-chip" data-say="${escapeHtml(c.example)}">▶</button>
              </li>
              <li class="concealable">
                <strong>과거형:</strong> ${escapeHtml(c.drill_past)}
                <button class="play-chip" data-say="${escapeHtml(c.drill_past)}">▶</button>
              </li>
            </ul>
            ${dlgHtml}
          </div>
        `;
      })
      .join("");

    container.querySelectorAll(".play-chip[data-say]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        playSingleUtterance(btn.dataset.say, btn);
      });
    });

    container.querySelectorAll(".play-dlg-chip").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const item = state.currentChunks[Number(btn.dataset.idx)];
        if (item) playDialogueUtterance(item.dialogue_a, item.dialogue_b, btn);
      });
    });

    container.querySelectorAll(".chunk-card").forEach((card) => {
      card.addEventListener("click", () => {
        if (state.drillMode) card.classList.toggle("revealed");
      });
    });
    applyDrillState();
  }

  function applyDrillState() {
    const container = $("detail-chunks");
    container.classList.toggle("drill-hidden", state.drillMode);
    if (!state.drillMode) {
      container.querySelectorAll(".chunk-card").forEach((c) => c.classList.remove("revealed"));
    }
    $("toggle-drill-btn").textContent = state.drillMode ? "영어 가리기: 켬" : "영어 가리기: 끔";
    $("drill-hint").style.display = state.drillMode ? "block" : "none";
  }

  /* 2. 실전 롤플레이 (CIA/FSI Voice Immersion) */
  async function loadRoleplayScenarios() {
    const data = await api("/api/roleplay/scenarios");
    state.rpScenarios = data.scenarios || [];
    populateRoleplayScenarioDropdown();
  }

  function populateRoleplayScenarioDropdown() {
    const deckVal = $("rp-deck-select").value;
    if (deckVal === "custom") {
      $("rp-scenario-wrap").style.display = "none";
      $("rp-custom-wrap").style.display = "block";
      return;
    }
    $("rp-scenario-wrap").style.display = "block";
    $("rp-custom-wrap").style.display = "none";

    const filtered = state.rpScenarios.filter((s) => s.deck === deckVal);
    $("rp-scenario-select").innerHTML = filtered
      .map(
        (s) =>
          `<option value="${s.day}">Day ${s.day} · ${escapeHtml(s.topic)} (${s.chunk_count}개)</option>`
      )
      .join("");
  }

  async function startRoleplayWithPayload(payload) {
    const statusEl = $("rp-status");
    $("rp-start-btn").disabled = true;
    statusEl.innerHTML = `<div class="status-line">상대방 역할을 준비하는 중입니다... (첫 실행 시 로컬 LLM 로딩에 잠시 걸릴 수 있습니다)</div>`;
    try {
      const res = await api("/api/roleplay/start", { method: "POST", body: payload });
      state.rpSession = res.session;
      statusEl.innerHTML = "";
      $("rp-setup-box").style.display = "none";
      $("rp-arena").style.display = "block";
      renderRoleplayArena();

      const firstTurn = state.rpSession.turns[0];
      if (firstTurn && $("rp-autoplay-chk").checked) {
        playSingleUtterance(
          firstTurn.text,
          null,
          state.rpSession.recommended_speed || 1.0,
          "am_michael"
        );
      }
    } catch (err) {
      statusEl.innerHTML = `<div class="status-line err">시작 실패: ${escapeHtml(err.message)}</div>`;
    } finally {
      $("rp-start-btn").disabled = false;
    }
  }

  function renderRoleplayArena() {
    const s = state.rpSession;
    if (!s) return;

    $("rp-active-title").textContent = s.scenario_title;
    $("rp-turn-badge").textContent =
      `턴 ${s.user_turn_count}/${s.max_turns} · 미션 ${s.used_count}/${s.mission_chunks.length} · ${s.engine_label}`;

    $("rp-mission-strip").innerHTML = (s.mission_chunks || [])
      .map(
        (m) => `
        <span class="mission-item ${m.used ? "used" : ""}" title="${escapeHtml(m.meaning_ko || m.example)}">
          ${m.used ? "✓ " : ""}${escapeHtml(m.chunk)}
        </span>
      `
      )
      .join("");

    const feed = $("rp-feed");
    feed.innerHTML = (s.turns || [])
      .map((t, idx) => {
        if (t.role === "npc") {
          return `
            <div class="rp-turn npc">
              <div class="rp-turn-head">
                <span>상대방</span>
                <button class="play-chip rp-play-btn" data-text="${escapeHtml(t.text)}" data-voice="am_michael">▶ 다시 듣기</button>
              </div>
              <div>${escapeHtml(t.text)}</div>
            </div>
          `;
        }
        const badge =
          t.newly_used_chunks && t.newly_used_chunks.length
            ? `<span class="done-mark">미션 달성: ${escapeHtml(t.newly_used_chunks.join(", "))}</span>`
            : "";
        const coachHtml =
          t.feedback_ko || t.better_en
            ? `
              <div class="rp-coach">
                ${t.feedback_ko ? `<div><strong>코칭:</strong> ${escapeHtml(t.feedback_ko)}</div>` : ""}
                ${
                  t.better_en
                    ? `<div><strong>자연스러운 표현:</strong> ${escapeHtml(t.better_en)} <button class="play-chip rp-play-btn" data-text="${escapeHtml(t.better_en)}" data-voice="af_heart">▶ 따라 듣기</button></div>`
                    : ""
                }
              </div>
            `
            : "";

        return `
          <div class="rp-turn user" data-turn="${idx}">
            <div class="rp-turn-head">
              <span>나</span>
              ${badge}
            </div>
            <div>${escapeHtml(t.text)}</div>
            ${coachHtml}
          </div>
        `;
      })
      .join("");

    feed.querySelectorAll(".rp-play-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        playSingleUtterance(
          btn.dataset.text,
          btn,
          s.recommended_speed || 1.0,
          btn.dataset.voice || null
        );
      });
    });
    feed.scrollTop = feed.scrollHeight;

    const done = Boolean(s.is_finished);
    $("rp-input-box").style.display = done ? "none" : "block";
    if (done) {
      $("rp-status").innerHTML =
        `<div class="status-line ok">롤플레이 완료! 미션 표현 ${s.used_count}/${s.mission_chunks.length}개를 사용했습니다. 우측 '비공개 기록 저장'으로 복습 로그를 남길 수 있습니다.</div>`;
    }
  }

  async function submitRoleplayTurn(payload) {
    if (!state.rpSession) return;
    const statusEl = $("rp-status");
    $("rp-send-text-btn").disabled = true;
    $("rp-mic-start-btn").disabled = true;
    statusEl.innerHTML = `<div class="status-line">상대방 응답과 즉석 교정을 생성하는 중입니다...</div>`;

    try {
      const res = await api("/api/roleplay/turn", {
        method: "POST",
        body: {
          session_id: state.rpSession.session_id,
          engine: $("rp-engine-select").value,
          ...payload,
        },
      });
      state.rpSession = res.session;
      statusEl.innerHTML = "";
      $("rp-text-input").value = "";
      renderRoleplayArena();

      const lastTurn = state.rpSession.turns[state.rpSession.turns.length - 1];
      if (lastTurn && lastTurn.role === "npc" && $("rp-autoplay-chk").checked) {
        playSingleUtterance(
          lastTurn.text,
          null,
          state.rpSession.recommended_speed || 1.0,
          "am_michael"
        );
      }
    } catch (err) {
      statusEl.innerHTML = `<div class="status-line err">응답 오류: ${escapeHtml(err.message)}</div>`;
    } finally {
      $("rp-send-text-btn").disabled = false;
      $("rp-mic-start-btn").disabled = false;
    }
  }

  /* 3. 청크 추가 */
  function renderEditableChunks() {
    const doc = state.previewDoc;
    if (!doc) return;
    $("extract-preview-area").style.display = "block";
    const wrap = $("editable-chunks-list");
    wrap.innerHTML = doc.chunks
      .map(
        (c, idx) => `
        <div class="edit-chunk-item" data-idx="${idx}">
          <div class="edit-chunk-top">
            <strong class="mono">#${idx + 1}</strong>
            <button class="text-btn quiet remove-chunk-btn" data-idx="${idx}">삭제</button>
          </div>
          <div class="field-row">
            <div>
              <label class="field-label">표현 (2~6단어)</label>
              <input type="text" data-field="chunk" value="${escapeHtml(c.chunk)}" />
            </div>
            <div>
              <label class="field-label">한국어 뜻</label>
              <input type="text" data-field="meaning_ko" value="${escapeHtml(c.meaning_ko || "")}" />
            </div>
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">영영 풀이</label>
            <input type="text" data-field="meaning" value="${escapeHtml(c.meaning)}" />
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">예문</label>
            <input type="text" data-field="example" value="${escapeHtml(c.example)}" />
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">과거형 예문</label>
            <input type="text" data-field="drill_past" value="${escapeHtml(c.drill_past)}" />
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">질문형 예문</label>
            <input type="text" data-field="drill_question" value="${escapeHtml(c.drill_question)}" />
          </div>
          <div class="field-row" style="margin-bottom:0">
            <div>
              <label class="field-label">실전 대화 A (선택)</label>
              <input type="text" data-field="dialogue_a" value="${escapeHtml(c.dialogue_a || "")}" />
            </div>
            <div>
              <label class="field-label">실전 대화 B (선택)</label>
              <input type="text" data-field="dialogue_b" value="${escapeHtml(c.dialogue_b || "")}" />
            </div>
          </div>
        </div>
      `
      )
      .join("");

    wrap.querySelectorAll(".remove-chunk-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const i = Number(btn.dataset.idx);
        state.previewDoc.chunks.splice(i, 1);
        renderEditableChunks();
        revalidatePreview();
      });
    });

    wrap.querySelectorAll("input[data-field]").forEach((inp) => {
      inp.addEventListener("input", (e) => {
        const box = e.target.closest(".edit-chunk-item");
        const idx = Number(box.dataset.idx);
        const field = e.target.dataset.field;
        state.previewDoc.chunks[idx][field] = e.target.value;
      });
      inp.addEventListener("change", () => revalidatePreview());
    });
  }

  function syncPreviewHeaderFromInputs() {
    if (!state.previewDoc) return;
    state.previewDoc.deck = "my-notes";
    state.previewDoc.date = $("ext-date").value || state.today;
    state.previewDoc.week = Number($("ext-week").value || 1);
    state.previewDoc.topic = $("ext-topic").value.trim() || "Study Notes";
    state.previewDoc.tags = $("ext-tags")
      .value.split(",")
      .map((t) => t.trim())
      .filter(Boolean);
  }

  function renderGuardBanner(report, engineUsed) {
    const banner = $("guard-live-banner");
    const prefix = engineUsed ? `[${engineUsed}] ` : "";
    if (report.passed) {
      banner.className = "status-line ok";
      banner.textContent = `${prefix}검사 통과 — 그대로 저장할 수 있습니다.`;
      $("save-public-deck-btn").disabled = false;
    } else {
      banner.className = "status-line err";
      const msgs = (report.findings || [])
        .map((f) => `${f.location}: ${f.message}`)
        .join(" | ");
      banner.textContent = `${prefix}확인 필요 (${report.error_count}건): ${msgs}`;
      $("save-public-deck-btn").disabled = true;
    }
  }

  async function revalidatePreview() {
    if (!state.previewDoc) return;
    syncPreviewHeaderFromInputs();
    try {
      const res = await api("/api/guard/validate", {
        method: "POST",
        body: { doc: state.previewDoc, source_text: state.previewSourceText },
      });
      renderGuardBanner(res.guard_report, "");
    } catch (err) {
      renderGuardBanner(
        { passed: false, error_count: 1, findings: [{ location: "doc", message: err.message }] },
        ""
      );
    }
  }

  /* Shared 16kHz Mono PCM WAV Recorder (used by both Speak tab & Roleplay tab) */
  function encodeMonoWav16k(float32Samples, inputSampleRate) {
    const targetRate = 16000;
    let samples = float32Samples;
    if (inputSampleRate !== targetRate && float32Samples.length > 0) {
      const ratio = inputSampleRate / targetRate;
      const newLength = Math.max(1, Math.round(float32Samples.length / ratio));
      samples = new Float32Array(newLength);
      for (let i = 0; i < newLength; i++) {
        const srcIdx = Math.min(float32Samples.length - 1, Math.floor(i * ratio));
        samples[i] = float32Samples[srcIdx];
      }
    }

    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const writeStr = (offset, str) => {
      for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
    };

    writeStr(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, targetRate, true);
    view.setUint32(28, targetRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, samples.length * 2, true);

    let offset = 44;
    for (let i = 0; i < samples.length; i++, offset += 2) {
      const clamped = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    }
    return new Uint8Array(buffer);
  }

  function uint8ToBase64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  async function beginMicCapture(timerElId) {
    stopTtsPlayback();
    state.mediaStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    const source = state.audioCtx.createMediaStreamSource(state.mediaStream);
    state.processor = state.audioCtx.createScriptProcessor(4096, 1, 1);
    state.pcmChunks = [];

    state.processor.onaudioprocess = (event) => {
      const ch = event.inputBuffer.getChannelData(0);
      state.pcmChunks.push(new Float32Array(ch));
    };

    source.connect(state.processor);
    state.processor.connect(state.audioCtx.destination);
    state.recStartTime = Date.now();

    state.recTimerId = setInterval(() => {
      const sec = Math.floor((Date.now() - state.recStartTime) / 1000);
      const mm = String(Math.floor(sec / 60)).padStart(2, "0");
      const ss = String(sec % 60).padStart(2, "0");
      $(timerElId).textContent = `녹음 중 ${mm}:${ss}`;
    }, 300);
  }

  async function endMicCapture() {
    clearInterval(state.recTimerId);
    const sampleRate = state.audioCtx ? state.audioCtx.sampleRate : 16000;
    if (state.processor) state.processor.disconnect();
    if (state.mediaStream) state.mediaStream.getTracks().forEach((t) => t.stop());
    if (state.audioCtx) await state.audioCtx.close();

    const totalLen = state.pcmChunks.reduce((acc, arr) => acc + arr.length, 0);
    const merged = new Float32Array(totalLen);
    let pos = 0;
    for (const arr of state.pcmChunks) {
      merged.set(arr, pos);
      pos += arr.length;
    }
    return encodeMonoWav16k(merged, sampleRate);
  }

  async function submitWavForTranscription(wavUint8) {
    const statusEl = $("speak-status");
    statusEl.innerHTML = `<div class="status-line">음성을 텍스트로 변환하는 중입니다...</div>`;
    try {
      const res = await api("/api/transcribe", {
        method: "POST",
        body: {
          wav_base64: uint8ToBase64(wavUint8),
          date: $("spk-date").value || state.today,
          kind: $("spk-kind").value,
        },
      });
      statusEl.innerHTML = `<div class="status-line ok">저장됨: private/transcripts/${escapeHtml(res.saved_filename)}</div>`;
      $("manual-transcript-text").value = res.transcript.text || "";
      await loadTranscripts();
      await loadStatus();
    } catch (err) {
      statusEl.innerHTML = `<div class="status-line err">오류: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadTranscripts() {
    const data = await api("/api/transcripts");
    const listEl = $("transcript-list");
    const items = data.items || [];
    if (!items.length) {
      listEl.innerHTML = `<li class="muted" style="padding:0.8rem 0">저장된 기록이 없습니다.</li>`;
      return;
    }
    listEl.innerHTML = items
      .map(
        (tr) => `
        <li class="flat-box">
          <div class="mono muted" style="margin-bottom:0.35rem">
            ${escapeHtml(tr.date)} · ${escapeHtml(tr.kind)} · ${tr.duration_sec}s · ${tr.word_count} words
          </div>
          <div>${escapeHtml(tr.text)}</div>
        </li>
      `
      )
      .join("");
  }

  /* 6. 설정 */
  async function loadGuardAudit() {
    const data = await api("/api/guard/audit");
    const rep = data.report;
    const box = $("audit-result-box");
    const list = $("audit-findings-list");

    if (rep.passed) {
      box.className = "status-line ok";
      box.textContent =
        `이상 없음 — study/ 폴더 내 검출 항목 0건 (등록된 제외 단어: ${data.blocklist_count}개)`;
      list.innerHTML = "";
    } else {
      box.className = "status-line err";
      box.textContent = `확인 필요 — 총 ${rep.error_count}건이 발견되었습니다.`;
      list.innerHTML = (rep.findings || [])
        .map(
          (f) =>
            `<li><span class="mono">[${escapeHtml(f.category)}] ${escapeHtml(f.location)}</span> — ${escapeHtml(f.message)}</li>`
        )
        .join("");
    }
    $("blocklist-editor").value = data.blocklist_raw || "";
    await loadStatus();
  }

  async function updatePaceSetting() {
    const difficulty = $("pace-select").value;
    $("custom-pace-wrap").style.display = difficulty === "custom" ? "block" : "none";
    const customDaily = Number($("custom-daily-input").value || 7);
    const plan = await api("/api/curriculum/pace", {
      method: "POST",
      body: {
        deck: state.activeDeck,
        difficulty,
        custom_daily_chunks: customDaily,
      },
    });
    applyCurriculumPlan(plan);
  }

  function bindEvents() {
    $("home-title").addEventListener("click", () => switchView("home"));

    document.querySelectorAll(".nav-link").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    document.querySelectorAll(".jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.jump));
    });

    document.querySelectorAll(".deck-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.activeDeck = tab.dataset.deck;
        refreshDeckView();
      });
    });

    $("tts-voice-select").addEventListener("change", (e) => {
      localStorage.setItem("langtea-tts-voice", e.target.value);
    });

    $("tts-speed-select").addEventListener("change", (e) => {
      localStorage.setItem("langtea-tts-speed", e.target.value);
    });

    $("play-all-btn").addEventListener("click", () => playAllChunksSequentially());
    $("stop-tts-btn").addEventListener("click", () => stopTtsPlayback());

    $("launch-day-roleplay-btn").addEventListener("click", async () => {
      const topic = state.currentTopicTitle || "English Roleplay";
      const missions = (state.currentChunks || []).slice(0, 5);
      switchView("roleplay");
      await startRoleplayWithPayload({
        scenario_title: topic,
        scenario_brief: `Practice speaking naturally in the situation: ${topic}`,
        mission_chunks: missions,
        pressure: $("rp-pressure-select").value,
        max_turns: Number($("rp-turns-select").value || 6),
        engine: $("rp-engine-select").value,
      });
    });

    $("pace-select").addEventListener("change", () => updatePaceSetting());
    $("custom-daily-input").addEventListener("change", () => updatePaceSetting());
    $("curr-week-filter").addEventListener("change", () => renderCurriculumList());

    $("prev-day-btn").addEventListener("click", () => {
      if (state.currentCurrDayNo > 1) openCurriculumDay(state.currentCurrDayNo - 1);
    });

    $("next-day-btn").addEventListener("click", () => {
      if (state.curriculumPlan && state.currentCurrDayNo < state.curriculumPlan.total_days) {
        openCurriculumDay(state.currentCurrDayNo + 1);
      }
    });

    $("toggle-complete-btn").addEventListener("click", async () => {
      if (!state.curriculumPlan || !state.currentCurrDayNo) return;
      const session = state.curriculumPlan.sessions.find(
        (s) => s.day_no === state.currentCurrDayNo
      );
      if (!session) return;
      await api("/api/curriculum/progress", {
        method: "POST",
        body: {
          chunks: session.chunks.map((c) => c.chunk),
          completed: !session.completed,
        },
      });
      const refreshed = await api(`/api/curriculum?deck=${encodeURIComponent(state.activeDeck)}`);
      applyCurriculumPlan(refreshed);
      openCurriculumDay(state.currentCurrDayNo);
      await loadStatus();
    });

    /* Roleplay events */
    $("rp-deck-select").addEventListener("change", () => populateRoleplayScenarioDropdown());

    $("rp-start-btn").addEventListener("click", async () => {
      const deckVal = $("rp-deck-select").value;
      const pressure = $("rp-pressure-select").value;
      const maxTurns = Number($("rp-turns-select").value || 6);
      const engine = $("rp-engine-select").value;

      if (deckVal === "custom") {
        const customPrompt = $("rp-custom-input").value.trim();
        if (!customPrompt) {
          $("rp-status").innerHTML = `<div class="status-line err">원하는 롤플레이 상황을 입력해 주세요.</div>`;
          return;
        }
        await startRoleplayWithPayload({
          scenario_title: customPrompt.slice(0, 42),
          scenario_brief: customPrompt,
          pressure,
          max_turns: maxTurns,
          engine,
        });
      } else {
        await startRoleplayWithPayload({
          deck: deckVal,
          day: Number($("rp-scenario-select").value || 1),
          pressure,
          max_turns: maxTurns,
          engine,
        });
      }
    });

    $("rp-reset-btn").addEventListener("click", () => {
      stopTtsPlayback();
      state.rpSession = null;
      $("rp-arena").style.display = "none";
      $("rp-setup-box").style.display = "block";
      $("rp-status").innerHTML = "";
    });

    $("rp-send-text-btn").addEventListener("click", () => {
      const txt = $("rp-text-input").value.trim();
      if (txt) submitRoleplayTurn({ text: txt });
    });

    $("rp-text-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        const txt = $("rp-text-input").value.trim();
        if (txt) submitRoleplayTurn({ text: txt });
      }
    });

    $("rp-mic-start-btn").addEventListener("click", async () => {
      try {
        await beginMicCapture("rp-mic-timer");
        $("rp-mic-start-btn").disabled = true;
        $("rp-mic-stop-btn").disabled = false;
      } catch (err) {
        $("rp-status").innerHTML = `<div class="status-line err">마이크 오류: ${escapeHtml(err.message)}</div>`;
      }
    });

    $("rp-mic-stop-btn").addEventListener("click", async () => {
      $("rp-mic-stop-btn").disabled = true;
      $("rp-mic-timer").textContent = "음성 인식 중...";
      const wavBytes = await endMicCapture();
      await submitRoleplayTurn({ wav_base64: uint8ToBase64(wavBytes) });
      $("rp-mic-timer").textContent = "00:00";
    });

    $("rp-save-log-btn").addEventListener("click", async () => {
      if (!state.rpSession) return;
      const res = await api("/api/roleplay/save", {
        method: "POST",
        body: { session_id: state.rpSession.session_id },
      });
      $("rp-status").innerHTML =
        `<div class="status-line ok">비공개 로그 저장됨: ${escapeHtml(res.saved_path)}</div>`;
    });

    /* Folder open & deck detail */
    document.querySelectorAll(".open-dir-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await api("/api/open-folder", {
            method: "POST",
            body: { target: btn.dataset.dir },
          });
        } catch (err) {
          alert(`폴더 열기 오류: ${err.message}`);
        }
      });
    });

    $("go-extract-btn").addEventListener("click", () => switchView("extract"));
    $("week-filter").addEventListener("change", () => loadUserNotes());
    $("back-to-list-btn").addEventListener("click", () => refreshDeckView());

    $("toggle-drill-btn").addEventListener("click", () => {
      state.drillMode = !state.drillMode;
      applyDrillState();
    });

    $("toggle-raw-md-btn").addEventListener("click", () => {
      const pre = $("detail-raw-md");
      pre.style.display = pre.style.display === "none" ? "block" : "none";
    });

    $("delete-deck-btn").addEventListener("click", async () => {
      if (!state.currentDeckRelPath) return;
      if (!confirm(`'${state.currentDeckRelPath}' 노트를 삭제할까요?`)) return;
      await api(`/api/decks/item?path=${encodeURIComponent(state.currentDeckRelPath)}`, {
        method: "DELETE",
      });
      await loadStatus();
      await refreshDeckView();
    });

    /* Extract events */
    $("run-extract-btn").addEventListener("click", async () => {
      const source = $("ext-source").value.trim();
      const statusEl = $("extract-status");
      if (!source) {
        statusEl.innerHTML = `<div class="status-line err">원문 텍스트나 파일 경로, 링크를 입력해 주세요.</div>`;
        return;
      }
      $("run-extract-btn").disabled = true;
      statusEl.innerHTML = `<div class="status-line">청크를 추출하는 중입니다... (첫 실행 시 모델 로딩에 시간이 걸릴 수 있습니다)</div>`;
      try {
        const res = await api("/api/extract/preview", {
          method: "POST",
          body: {
            source,
            date: $("ext-date").value || state.today,
            week: Number($("ext-week").value || 1),
            count: Number($("ext-count").value || 5),
            topic: $("ext-topic").value.trim(),
            tags: $("ext-tags").value,
            engine: $("ext-engine").value,
          },
        });
        state.previewDoc = res.doc;
        state.previewSourceText = res.source_text || "";
        if (!$("ext-topic").value.trim()) $("ext-topic").value = res.doc.topic;
        statusEl.innerHTML = "";
        renderEditableChunks();
        renderGuardBanner(res.guard_report, res.engine_used);
      } catch (err) {
        statusEl.innerHTML = `<div class="status-line err">오류: ${escapeHtml(err.message)}</div>`;
      } finally {
        $("run-extract-btn").disabled = false;
      }
    });

    $("new-manual-chunk-btn").addEventListener("click", () => {
      state.previewSourceText = "";
      state.previewDoc = {
        deck: "my-notes",
        date: $("ext-date").value || state.today,
        week: Number($("ext-week").value || 1),
        topic: $("ext-topic").value.trim() || "Study Notes",
        tags: $("ext-tags")
          .value.split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        chunks: [
          {
            chunk: "",
            meaning: "",
            meaning_ko: "",
            example: "",
            drill_past: "",
            drill_question: "",
            dialogue_a: "",
            dialogue_b: "",
          },
        ],
      };
      renderEditableChunks();
      revalidatePreview();
    });

    $("add-chunk-row-btn").addEventListener("click", () => {
      if (!state.previewDoc) return;
      state.previewDoc.chunks.push({
        chunk: "",
        meaning: "",
        meaning_ko: "",
        example: "",
        drill_past: "",
        drill_question: "",
        dialogue_a: "",
        dialogue_b: "",
      });
      renderEditableChunks();
      revalidatePreview();
    });

    for (const hdrId of ["ext-topic", "ext-tags", "ext-week", "ext-date"]) {
      $(hdrId).addEventListener("change", () => revalidatePreview());
    }

    $("save-public-deck-btn").addEventListener("click", async () => {
      if (!state.previewDoc) return;
      syncPreviewHeaderFromInputs();
      const statusEl = $("extract-status");
      try {
        const res = await api("/api/decks/save", {
          method: "POST",
          body: { doc: state.previewDoc, source_text: state.previewSourceText },
        });
        statusEl.innerHTML = `
          <div class="status-line ok">
            저장됨: study/${escapeHtml(res.rel_path)} —
            <button class="text-btn" id="open-saved-deck-now">노트 열기 →</button>
          </div>
        `;
        $("open-saved-deck-now").addEventListener("click", () => openDeckDetail(res.rel_path));
        await loadStatus();
      } catch (err) {
        if (err.payload && err.payload.guard_report) {
          renderGuardBanner(err.payload.guard_report, "");
        }
        statusEl.innerHTML = `<div class="status-line err">${escapeHtml(err.message)}</div>`;
      }
    });

    /* Speak tab events */
    $("rec-start-btn").addEventListener("click", async () => {
      try {
        await beginMicCapture("rec-timer");
        $("rec-start-btn").disabled = true;
        $("rec-stop-btn").disabled = false;
      } catch (err) {
        $("speak-status").innerHTML = `<div class="status-line err">마이크 오류: ${escapeHtml(err.message)}</div>`;
      }
    });

    $("rec-stop-btn").addEventListener("click", async () => {
      $("rec-stop-btn").disabled = true;
      $("rec-start-btn").disabled = false;
      $("rec-timer").textContent = "변환 중...";
      const wavBytes = await endMicCapture();
      await submitWavForTranscription(wavBytes);
      $("rec-timer").textContent = "00:00";
    });

    $("wav-upload-input").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const buf = new Uint8Array(await file.arrayBuffer());
      await submitWavForTranscription(buf);
      e.target.value = "";
    });

    $("save-manual-transcript-btn").addEventListener("click", async () => {
      const text = $("manual-transcript-text").value.trim();
      const statusEl = $("speak-status");
      if (!text) return;
      try {
        const res = await api("/api/transcripts/manual", {
          method: "POST",
          body: {
            text,
            date: $("spk-date").value || state.today,
            kind: $("spk-kind").value,
          },
        });
        statusEl.innerHTML = `<div class="status-line ok">저장됨: private/transcripts/${escapeHtml(res.saved_filename)}</div>`;
        $("manual-transcript-text").value = "";
        await loadTranscripts();
        await loadStatus();
      } catch (err) {
        statusEl.innerHTML = `<div class="status-line err">${escapeHtml(err.message)}</div>`;
      }
    });

    /* Export & Guard */
    $("save-anki-btn").addEventListener("click", async () => {
      const deckVal = $("export-deck-select").value;
      const w = $("export-week-input").value.trim();
      const statusEl = $("anki-export-status");
      try {
        const res = await api("/api/export/anki-save", {
          method: "POST",
          body: { deck: deckVal || null, week: w || null },
        });
        statusEl.innerHTML = `<div class="status-line ok" style="margin-bottom:0;margin-top:0.75rem">저장됨 (${res.card_count}장): ${escapeHtml(res.saved_path)}</div>`;
      } catch (err) {
        statusEl.innerHTML = `<div class="status-line err">${escapeHtml(err.message)}</div>`;
      }
    });

    $("generate-bundle-btn").addEventListener("click", async () => {
      const d = $("bundle-date-input").value || state.today;
      const res = await api("/api/export/bundle", {
        method: "POST",
        body: { date: d },
      });
      $("bundle-status").innerHTML = `<div class="status-line ok">생성됨: ${escapeHtml(res.saved_path)}</div>`;
      const out = $("bundle-output");
      out.textContent = res.bundle_text;
      out.style.display = "block";
      $("copy-bundle-btn").disabled = false;
    });

    $("copy-bundle-btn").addEventListener("click", async () => {
      const text = $("bundle-output").textContent;
      await navigator.clipboard.writeText(text);
      $("copy-bundle-btn").textContent = "복사됨";
      setTimeout(() => {
        $("copy-bundle-btn").textContent = "복사";
      }, 1500);
    });

    $("run-audit-btn").addEventListener("click", () => loadGuardAudit());

    $("save-blocklist-btn").addEventListener("click", async () => {
      await api("/api/guard/blocklist", {
        method: "POST",
        body: { content: $("blocklist-editor").value },
      });
      await loadGuardAudit();
    });
  }

  document.addEventListener("DOMContentLoaded", async () => {
    initTheme();
    bindEvents();
    await loadStatus();
  });
})();

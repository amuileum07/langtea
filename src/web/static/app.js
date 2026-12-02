/* LangTea Desktop Studio Client — Clear workflow & Chan's Log aesthetic */

(() => {
  "use strict";

  const THEME_LABELS = { auto: "자동", dark: "다크", light: "라이트" };

  const state = {
    today: new Date().toISOString().slice(0, 10),
    decks: [],
    currentDeckRelPath: null,
    drillMode: false,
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
    document.querySelectorAll(".view-panel").forEach((el) => {
      el.classList.toggle("active", el.id === `view-${viewName}`);
    });
    document.querySelectorAll(".nav-link").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    window.scrollTo({ top: 0, behavior: "instant" });

    if (viewName === "home") loadStatus();
    if (viewName === "deck") loadDecks();
    if (viewName === "speak") loadTranscripts();
    if (viewName === "guard") loadGuardAudit();
  }

  /* Theme handling */
  function initTheme() {
    const saved = localStorage.getItem("langtea-theme") || "auto";
    const idx = state.themeCycle.indexOf(saved);
    state.themeIndex = idx >= 0 ? idx : 0;
    applyTheme();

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

  /* Status, Home Metrics & Capabilities */
  async function loadStatus() {
    try {
      const data = await api("/api/status");
      state.today = data.today || state.today;
      for (const id of ["ext-date", "spk-date", "bundle-date-input"]) {
        if (!$(id).value) $(id).value = state.today;
      }

      const caps = data.capabilities || {};
      const stats = data.stats || { total_chunks: 0, total_sessions: 0, total_weeks: 0 };
      const devices = (caps.available_devices || []).join(" · ") || "CPU";
      const aiReady = caps.llm_model_ready && caps.stt_model_ready;
      const llmShort = caps.llm_model_ready ? "LLM 준비됨" : "LLM 오프라인모드";
      const guardShort = data.guard_passed ? "공개폴더 안전" : `보안경고 ${data.guard_errors}건`;

      $("runtime-summary").textContent = `${llmShort} (${devices}) · ${guardShort}`;
      $("footer-stats").textContent =
        `공개 청크 ${stats.total_chunks}개 · 세션 ${stats.total_sessions}회`;

      $("stat-chunks").textContent = `${stats.total_chunks}개`;
      $("stat-sessions").textContent = `${stats.total_sessions}회 (${stats.total_weeks}주)`;
      $("stat-transcripts").textContent = `${data.transcript_count ?? 0}건`;
      $("stat-ai").textContent = aiReady
        ? `준비 완료 (${devices})`
        : caps.llm_model_ready
          ? "LLM 준비됨"
          : "기본 모드";

      renderCapabilitiesList(caps);
    } catch (err) {
      $("runtime-summary").textContent = `상태 확인 오류: ${err.message}`;
    }
  }

  function renderCapabilitiesList(caps) {
    const rows = [
      ["OpenVINO GenAI 설치 여부", caps.openvino_genai_installed ? "설치됨" : "미설치 (uv sync --extra ai)"],
      ["인식된 로컬 가속 장치", (caps.available_devices || []).join(", ") || "CPU"],
      ["청크 추출 LLM 모델 (models/llm)", caps.llm_model_ready ? "준비 완료" : "미설치 (오프라인 추천 청크 사용 중)"],
      ["음성 전사 Whisper 모델 (models/stt)", caps.stt_model_ready ? "준비 완료" : "미설치 (langtea models --download stt)"],
      ["유튜브 자막 도구 (yt-dlp)", caps.yt_dlp_installed ? "사용 가능" : "미설치"],
    ];
    $("capabilities-list").innerHTML = rows
      .map(
        ([k, v]) =>
          `<li><span class="muted">${escapeHtml(k)}</span><span class="mono">${escapeHtml(v)}</span></li>`
      )
      .join("");
  }

  /* 2. DECK VIEW (내 청크장) */
  async function loadDecks() {
    const week = $("week-filter").value;
    const query = week ? `?week=${encodeURIComponent(week)}` : "";
    const data = await api(`/api/decks${query}`);
    state.decks = data.items || [];

    if (!week) {
      const weeks = [...new Set(state.decks.map((d) => d.week))].sort((a, b) => a - b);
      const sel = $("week-filter");
      const prev = sel.value;
      sel.innerHTML =
        '<option value="">전체 주차 보기</option>' +
        weeks.map((w) => `<option value="${w}">${w}주차 (week${String(w).padStart(2, "0")})</option>`).join("");
      sel.value = prev;
    }

    const listEl = $("deck-list");
    if (!state.decks.length) {
      listEl.innerHTML = `<li class="muted" style="padding:1rem 0">저장된 청크장이 없습니다. 상단 '1. 청크 추출'에서 첫 청크를 만들어 보세요.</li>`;
      return;
    }

    listEl.innerHTML = state.decks
      .map((item) => {
        const weekLabel = `${item.week}주차`;
        const tagParts = [weekLabel, `${item.chunk_count}개 표현`, ...(item.tags || [])];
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
    const data = await api(`/api/decks/item?path=${encodeURIComponent(relPath)}`);
    state.currentDeckRelPath = data.rel_path;
    const doc = data.doc;

    switchView("deck");
    $("deck-list-pane").style.display = "none";
    $("deck-detail-pane").style.display = "block";
    $("detail-topic").textContent = doc.topic;
    const metaParts = [
      doc.date,
      `${doc.week}주차 (week${String(doc.week).padStart(2, "0")})`,
      `${(doc.chunks || []).length}개 청크`,
      ...(doc.tags || []),
    ];
    $("detail-meta").textContent = metaParts.join(" · ");
    $("detail-raw-md").textContent = data.markdown;
    $("detail-raw-md").style.display = "none";

    const container = $("detail-chunks");
    container.innerHTML = (doc.chunks || [])
      .map(
        (c, idx) => `
        <div class="chunk-card" data-idx="${idx}">
          <div class="chunk-heading">
            <span class="concealable">${idx + 1}. ${escapeHtml(c.chunk)}</span>
            <span class="mono muted">#${idx + 1}</span>
          </div>
          <ul class="chunk-lines">
            ${c.meaning_ko ? `<li><strong>한국어 뜻:</strong> ${escapeHtml(c.meaning_ko)}</li>` : ""}
            <li><strong>영영 풀이:</strong> ${escapeHtml(c.meaning)}</li>
            <li><strong>스피킹 질문:</strong> ${escapeHtml(c.drill_question)}</li>
            <li class="concealable"><strong>기본 예문:</strong> ${escapeHtml(c.example)}</li>
            <li class="concealable"><strong>과거형 변형:</strong> ${escapeHtml(c.drill_past)}</li>
          </ul>
        </div>
      `
      )
      .join("");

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
    $("toggle-drill-btn").textContent = state.drillMode
      ? "암기 드릴 모드 (영어 가리기): 켜짐"
      : "암기 드릴 모드 (영어 가리기): 꺼짐";
    $("drill-hint").style.display = state.drillMode ? "block" : "none";
  }

  /* 1. EXTRACT & LIVE GUARD EDIT */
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
            <strong class="mono">청크 #${idx + 1}</strong>
            <button class="text-btn quiet remove-chunk-btn" data-idx="${idx}">이 항목 삭제</button>
          </div>
          <div class="field-row">
            <div>
              <label class="field-label">목표 청크 (2~6단어 영어 표현)</label>
              <input type="text" data-field="chunk" value="${escapeHtml(c.chunk)}" />
            </div>
            <div>
              <label class="field-label">한국어 뜻</label>
              <input type="text" data-field="meaning_ko" value="${escapeHtml(c.meaning_ko || "")}" />
            </div>
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">영영 풀이 (meaning)</label>
            <input type="text" data-field="meaning" value="${escapeHtml(c.meaning)}" />
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">기본 예문 (원문 복붙 금지 · 자체 예문)</label>
            <input type="text" data-field="example" value="${escapeHtml(c.example)}" />
          </div>
          <div style="margin-bottom:0.55rem">
            <label class="field-label">과거 시제 드릴 예문</label>
            <input type="text" data-field="drill_past" value="${escapeHtml(c.drill_past)}" />
          </div>
          <div>
            <label class="field-label">스피킹 질문 드릴</label>
            <input type="text" data-field="drill_question" value="${escapeHtml(c.drill_question)}" />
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
    state.previewDoc.date = $("ext-date").value || state.today;
    state.previewDoc.week = Number($("ext-week").value || 1);
    state.previewDoc.topic = $("ext-topic").value.trim() || "Study Session";
    state.previewDoc.tags = $("ext-tags")
      .value.split(",")
      .map((t) => t.trim())
      .filter(Boolean);
  }

  function renderGuardBanner(report, engineUsed) {
    const banner = $("guard-live-banner");
    const prefix = engineUsed ? `[추론 엔진: ${engineUsed}] ` : "";
    if (report.passed) {
      banner.className = "status-line ok";
      banner.textContent =
        `${prefix}안전 검사 통과 — 개인정보 및 원문 복붙 요소가 없습니다. 아래 버튼을 눌러 저장하세요.`;
      $("save-public-deck-btn").disabled = false;
    } else {
      banner.className = "status-line err";
      const msgs = (report.findings || [])
        .map((f) => `${f.location}: ${f.message}`)
        .join(" | ");
      banner.textContent = `${prefix}저장 차단 (${report.error_count}건 수정 필요): ${msgs}`;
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

  /* 3. SPEAK VIEW — 16kHz Mono PCM WAV Encoder in Pure JS */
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

  async function startRecording() {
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
    $("rec-start-btn").disabled = true;
    $("rec-stop-btn").disabled = false;

    state.recTimerId = setInterval(() => {
      const sec = Math.floor((Date.now() - state.recStartTime) / 1000);
      const mm = String(Math.floor(sec / 60)).padStart(2, "0");
      const ss = String(sec % 60).padStart(2, "0");
      $("rec-timer").textContent = `녹음 중 (${mm}:${ss})`;
    }, 300);
  }

  async function stopRecordingAndTranscribe() {
    clearInterval(state.recTimerId);
    $("rec-stop-btn").disabled = true;
    $("rec-start-btn").disabled = false;
    $("rec-timer").textContent = "전사 처리 중...";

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

    const wavBytes = encodeMonoWav16k(merged, sampleRate);
    await submitWavForTranscription(wavBytes);
    $("rec-timer").textContent = "대기 중 (00:00)";
  }

  async function submitWavForTranscription(wavUint8) {
    const statusEl = $("speak-status");
    statusEl.innerHTML = `<div class="status-line">로컬 Whisper 모델로 음성을 받아적는 중입니다... (최초 실행 시 NPU/GPU 컴파일로 수십 초가 걸릴 수 있습니다)</div>`;
    try {
      const res = await api("/api/transcribe", {
        method: "POST",
        body: {
          wav_base64: uint8ToBase64(wavUint8),
          date: $("spk-date").value || state.today,
          kind: $("spk-kind").value,
        },
      });
      statusEl.innerHTML = `<div class="status-line ok">[${escapeHtml(res.engine_used)}] 비공개 전사본 저장 완료: private/transcripts/${escapeHtml(res.saved_filename)}</div>`;
      $("manual-transcript-text").value = res.transcript.text || "";
      await loadTranscripts();
      await loadStatus();
    } catch (err) {
      statusEl.innerHTML = `<div class="status-line err">전사 오류: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadTranscripts() {
    const data = await api("/api/transcripts");
    const listEl = $("transcript-list");
    const items = data.items || [];
    if (!items.length) {
      listEl.innerHTML = `<li class="muted" style="padding:0.8rem 0">아직 녹음된 비공개 발화 기록이 없습니다.</li>`;
      return;
    }
    listEl.innerHTML = items
      .map(
        (tr) => `
        <li class="flat-box">
          <div class="mono muted" style="margin-bottom:0.35rem">
            ${escapeHtml(tr.date)} · ${escapeHtml(tr.kind)} · ${tr.duration_sec}초 · ${tr.word_count}단어 · 내 PC 전용 비공개
          </div>
          <div>${escapeHtml(tr.text)}</div>
        </li>
      `
      )
      .join("");
  }

  /* 5. GUARD VIEW */
  async function loadGuardAudit() {
    const data = await api("/api/guard/audit");
    const rep = data.report;
    const box = $("audit-result-box");
    const list = $("audit-findings-list");

    if (rep.passed) {
      box.className = "status-line ok";
      box.textContent =
        `안전 확인 완료 — study/ 폴더 및 Git 스테이징 영역에 개인정보·저작권 위험 요소가 0건입니다. (등록된 개인 금지어: ${data.blocklist_count}개)`;
      list.innerHTML = "";
    } else {
      box.className = "status-line err";
      box.textContent = `주의 — 총 ${rep.error_count}건의 차단 항목이 발견되었습니다.`;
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

  /* Event Wiring */
  function bindEvents() {
    $("home-title").addEventListener("click", () => switchView("home"));

    document.querySelectorAll(".nav-link").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.view === "deck") {
          $("deck-detail-pane").style.display = "none";
          $("deck-list-pane").style.display = "block";
        }
        switchView(btn.dataset.view);
      });
    });

    document.querySelectorAll(".jump-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.jump));
    });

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
    $("week-filter").addEventListener("change", () => loadDecks());

    $("back-to-list-btn").addEventListener("click", () => {
      $("deck-detail-pane").style.display = "none";
      $("deck-list-pane").style.display = "block";
      loadDecks();
    });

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
      if (!confirm(`정말 '${state.currentDeckRelPath}' 노트를 삭제할까요?`)) return;
      await api(`/api/decks/item?path=${encodeURIComponent(state.currentDeckRelPath)}`, {
        method: "DELETE",
      });
      $("deck-detail-pane").style.display = "none";
      $("deck-list-pane").style.display = "block";
      await loadStatus();
      await loadDecks();
    });

    $("run-extract-btn").addEventListener("click", async () => {
      const source = $("ext-source").value.trim();
      const statusEl = $("extract-status");
      if (!source) {
        statusEl.innerHTML = `<div class="status-line err">영어 텍스트, 파일 경로, 또는 유튜브 URL을 먼저 입력해 주세요.</div>`;
        return;
      }
      $("run-extract-btn").disabled = true;
      statusEl.innerHTML =
        `<div class="status-line">로컬 AI가 청크를 추출하고 개인정보·저작권 유사도를 검사 중입니다... (첫 실행 시 모델 로딩에 잠시 걸릴 수 있습니다)</div>`;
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
        statusEl.innerHTML = `<div class="status-line err">추출 실패: ${escapeHtml(err.message)}</div>`;
      } finally {
        $("run-extract-btn").disabled = false;
      }
    });

    $("new-manual-chunk-btn").addEventListener("click", () => {
      state.previewSourceText = "";
      state.previewDoc = {
        date: $("ext-date").value || state.today,
        week: Number($("ext-week").value || 1),
        topic: $("ext-topic").value.trim() || "Custom Chunk Drill",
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
            저장 완료: study/${escapeHtml(res.rel_path)} —
            <button class="text-btn" id="open-saved-deck-now">방금 저장한 청크장 바로 열기 →</button>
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

    $("rec-start-btn").addEventListener("click", async () => {
      try {
        await startRecording();
      } catch (err) {
        $("speak-status").innerHTML = `<div class="status-line err">마이크 접근 오류: ${escapeHtml(err.message)}</div>`;
      }
    });

    $("rec-stop-btn").addEventListener("click", () => stopRecordingAndTranscribe());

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
        statusEl.innerHTML = `<div class="status-line ok">비공개 기록 저장됨: private/transcripts/${escapeHtml(res.saved_filename)}</div>`;
        $("manual-transcript-text").value = "";
        await loadTranscripts();
        await loadStatus();
      } catch (err) {
        statusEl.innerHTML = `<div class="status-line err">${escapeHtml(err.message)}</div>`;
      }
    });

    $("save-anki-btn").addEventListener("click", async () => {
      const w = $("export-week-input").value.trim();
      const statusEl = $("anki-export-status");
      try {
        const res = await api("/api/export/anki-save", {
          method: "POST",
          body: { week: w || null },
        });
        statusEl.innerHTML = `<div class="status-line ok" style="margin-bottom:0;margin-top:0.75rem">생성 완료 (${res.card_count}장): ${escapeHtml(res.saved_path)} — 우측 '저장 폴더 열기'를 눌러 Anki에 가져오세요.</div>`;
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
      $("bundle-status").innerHTML = `<div class="status-line ok">생성 및 마스킹 완료: ${escapeHtml(res.saved_path)}</div>`;
      const out = $("bundle-output");
      out.textContent = res.bundle_text;
      out.style.display = "block";
      $("copy-bundle-btn").disabled = false;
    });

    $("copy-bundle-btn").addEventListener("click", async () => {
      const text = $("bundle-output").textContent;
      await navigator.clipboard.writeText(text);
      $("copy-bundle-btn").textContent = "복사됨!";
      setTimeout(() => {
        $("copy-bundle-btn").textContent = "클립보드에 복사";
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

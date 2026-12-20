(() => {
  const THEME_LIST = ["abyss", "cyber", "obsidian", "emerald", "inferno"];
  let currentTheme = "abyss";
  let configLoaded = false;
  let isAuthenticated = false;
  let micEnabled = false;
  let wakeOnly = false;
  let handEnabled = false;
  let cursorEnabled = false;
  let handsPolling = false;
  let camRetries = 0;
  let pendingConfirmId = "";
  let allAppsCache = [];
  let audioCtx = null, analyser = null, micStream = null, lastSoundTime = 0, noiseFloor = 12;

  const $ = (id) => document.getElementById(id);
  const api = () => (window.pywebview && window.pywebview.api) || null;
  const esc = (s) => String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const setBtnLabel = (id, text) => {
    const el = $(id);
    if (!el) return;
    const lbl = el.querySelector(".d-lbl");
    if (lbl) lbl.textContent = text;
    else el.textContent = text;
  };
  const getBtnLabel = (id) => {
    const el = $(id);
    if (!el) return "";
    const lbl = el.querySelector(".d-lbl");
    return (lbl ? lbl.textContent : el.textContent) || "";
  };

  const loginOverlay = $("login-overlay");
  const lockOverlay = $("lock-overlay");
  const pdfOverlay = $("pdf-overlay");
  const phoneOverlay = $("phone-overlay");
  const hubOverlay = $("hub-overlay");
  const confirmOverlay = $("confirm-overlay");
  const subtitle = $("ai-subtitle");
  const statePill = $("state-pill");
  const rightCamPanel = $("right-cam-panel");
  const cursorFeed = $("cursor-feed");

  function showToast(p) {
    const stack = $("toast-stack"); if (!stack) return;
    const el = document.createElement("div"); el.className = "toast";
    el.innerHTML = `<strong>${esc(p.title || "DIABLO")}</strong><span>${esc(p.message || "")}</span>`;
    stack.appendChild(el); setTimeout(() => el.remove(), 5000);
  }

  function applyTheme(name, persist = false) {
    currentTheme = THEME_LIST.includes(name) ? name : "abyss";
    document.body.setAttribute("data-theme", currentTheme);
    window.DiabloGraphics && window.DiabloGraphics.setTheme(currentTheme);
    document.querySelectorAll("[data-theme-pick]").forEach((b) => b.classList.toggle("active", b.getAttribute("data-theme-pick") === currentTheme));
    try { localStorage.setItem("diablo_theme", currentTheme); } catch (e) {}
    if (persist && api() && api().set_theme) {
      Promise.resolve(api().set_theme(currentTheme)).catch((err) => console.warn("set_theme failed", err));
    }
  }

  document.querySelectorAll("[data-theme-pick]").forEach((b) => b.addEventListener("click", () => applyTheme(b.getAttribute("data-theme-pick"), true)));
  const STYLE_NAMES = {
    abyss: "ABYSS (Gothic Left Dock)",
    cyber: "CYBER (Sci-Fi Top Deck + Grid)",
    obsidian: "OBSIDIAN (Luxury Gold Right Rail)",
    emerald: "EMERALD (Matrix Hacker Terminal)",
    inferno: "INFERNO (Tactical War-Room Deck)",
  };
  $("btn-theme-cycle").addEventListener("click", () => {
    const next = THEME_LIST[(THEME_LIST.indexOf(currentTheme) + 1) % THEME_LIST.length];
    applyTheme(next, true);
    subtitle.textContent = `Layout: ${STYLE_NAMES[next] || next.toUpperCase()}`;
  });

  // Shape pills
  document.querySelectorAll("#shape-strip button[data-shape]").forEach((b) => {
    b.addEventListener("click", () => {
      window.DiabloGraphics && window.DiabloGraphics.setShape(b.getAttribute("data-shape"));
      document.querySelectorAll("#shape-strip button[data-shape]").forEach((x) => x.classList.toggle("active", x === b));
    });
  });

  // Tabs
  document.querySelectorAll("#settings-tabs .tab-btn").forEach((b) => b.addEventListener("click", () => {
    const k = b.getAttribute("data-stab");
    document.querySelectorAll("#settings-tabs .tab-btn").forEach((x) => x.classList.toggle("active", x === b));
    document.querySelectorAll("[data-spane]").forEach((p) => p.classList.toggle("active", p.getAttribute("data-spane") === k));
  }));
  document.querySelectorAll("#hub-tabs .tab-btn").forEach((b) => b.addEventListener("click", () => switchHubTab(b.getAttribute("data-htab"))));

  // Light status poll (engine/reminders only — no fake CPU/RAM!)
  setInterval(async () => {
    if (document.hidden || !api() || !api().get_system_stats) return;
    try {
      const st = await api().get_system_stats();
      if (st.engine && st.engine !== "NONE") $("tele-engine").textContent = st.engine;
      const badge = $("hub-badge");
      if (st.due_reminders > 0) { badge.textContent = String(st.due_reminders); badge.classList.remove("hidden"); }
      else badge.classList.add("hidden");
    } catch (e) {}
  }, 3000);

  function updateAutostartBtn(active) {
    setBtnLabel("btn-autostart", active ? "BOOT: ON" : "BOOT: OFF");
    $("btn-autostart").classList.toggle("active", !!active);
  }
  function updateWakeBtn(on) {
    wakeOnly = !!on;
    setBtnLabel("btn-wake", wakeOnly ? "WAKE: ON" : "WAKE: OFF");
    $("btn-wake").classList.toggle("active", wakeOnly);
    $("cfg-wake-only").checked = wakeOnly;
  }

  function finishUnlock(username) {
    isAuthenticated = true;
    loginOverlay.classList.add("hidden");
    lockOverlay.classList.add("hidden");
    $("tele-operator").textContent = username.toUpperCase();
    subtitle.textContent = `Hey ${username}, I'm ready.`;
    api() && api().greet_user && api().greet_user(username);
  }

  let configRetries = 0;
  async function checkSavedConfig() {
    if (configLoaded) return;
    if (!api() || !api().get_user_config) {
      if (configRetries++ < 25) setTimeout(checkSavedConfig, 180);
      return;
    }
    try {
      const cfg = await api().get_user_config();
      configLoaded = true;
      applyTheme(cfg.theme || "abyss", false);
      updateAutostartBtn(!!cfg.autostart);
      updateWakeBtn(!!cfg.wake_only);

      $("login-username").value = cfg.username || "";
      $("cfg-ai-provider").value = cfg.ai_provider || "auto";
      $("cfg-voice-provider").value = cfg.voice_provider || "auto";
      $("cfg-gemini-voice").value = cfg.gemini_tts_voice || "Charon";
      $("cfg-gemini-tts-model").value = cfg.gemini_tts_model || "gemini-3.8-flash-lite-tts";
      $("cfg-edge-en").value = cfg.edge_voice_en || "en-US-BrianMultilingualNeural";
      $("cfg-edge-hi").value = cfg.edge_voice_hi || "hi-IN-MadhurNeural";
      if (!$("cfg-gemini-voice").value) $("cfg-gemini-voice").value = "Charon";
      if (!$("cfg-edge-en").value) $("cfg-edge-en").value = "en-US-BrianMultilingualNeural";
      if (!$("cfg-edge-hi").value) $("cfg-edge-hi").value = "hi-IN-MadhurNeural";
      $("cfg-tone").value = cfg.tone || "natural";
      $("cfg-cam-index").value = String(cfg.camera_index || "0");
      $("clear-pw-row").classList.toggle("hidden", !cfg.has_password);

      $("login-gemini-key").placeholder = cfg.has_gemini ? "Saved ✓ (blank to keep)" : "AIza... (recommended)";
      $("login-groq-key").placeholder = cfg.has_groq ? "Saved ✓ (blank to keep)" : "gsk_... (recommended)";
      $("login-deepseek-key").placeholder = cfg.has_deepseek ? "Saved ✓ (blank to keep)" : "sk-... (optional)";

      const engs = [];
      if (cfg.has_gemini) engs.push("GEMINI");
      if (cfg.has_groq) engs.push("GROQ");
      if (cfg.has_deepseek) engs.push("DEEPSEEK");
      $("tele-engine").textContent = engs.length ? engs.join("+") : "NO KEY";

      if (cfg.username && cfg.has_keys) {
        if (cfg.has_password) {
          loginOverlay.classList.add("hidden");
          $("lock-user").value = cfg.username;
          lockOverlay.classList.remove("hidden");
        } else {
          finishUnlock(cfg.username);
        }
      }
    } catch (e) { console.warn(e); }
  }
  window.addEventListener("pywebviewready", checkSavedConfig);
  window.addEventListener("DOMContentLoaded", () => {
    try {
      const cached = localStorage.getItem("diablo_theme");
      if (cached && THEME_LIST.includes(cached)) applyTheme(cached, false);
    } catch (e) {}
    setTimeout(checkSavedConfig, 150);
  });

  // Optional Local Password Unlock
  $("lock-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await api().unlock_local($("lock-user").value.trim(), $("lock-pass").value);
    if (!res || !res.ok) { $("lock-error").textContent = (res && res.error) || "Wrong password."; return; }
    $("lock-pass").value = ""; $("lock-error").textContent = "";
    finishUnlock(res.username);
  });

  // Save Settings
  $("login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      username: $("login-username").value.trim(),
      local_password: $("cfg-local-pass").value,
      clear_password: $("cfg-clear-pass").checked,
      gemini_key: $("login-gemini-key").value.trim(),
      groq_key: $("login-groq-key").value.trim(),
      deepseek_key: $("login-deepseek-key").value.trim(),
      gemini_tts_voice: $("cfg-gemini-voice").value,
      gemini_tts_model: $("cfg-gemini-tts-model").value,
      edge_voice_en: $("cfg-edge-en").value,
      edge_voice_hi: $("cfg-edge-hi").value,
      ai_provider: $("cfg-ai-provider").value,
      voice_provider: $("cfg-voice-provider").value,
      tone: $("cfg-tone").value,
      camera_index: $("cfg-cam-index").value,
      wake_only: $("cfg-wake-only").checked,
      theme: currentTheme,
      skip_verify: $("cfg-skip-verify").checked,
    };
    const btn = e.target.querySelector('button[type="submit"]');
    btn.disabled = true; btn.textContent = "SAVING...";
    $("login-error").textContent = "";
    try {
      const res = await api().save_user_config(payload);
      if (!res || !res.ok) { $("login-error").textContent = (res && res.error) || "Save failed."; return; }
      ["cfg-local-pass", "login-gemini-key", "login-groq-key", "login-deepseek-key"].forEach((id) => { $(id).value = ""; });
      $("cfg-clear-pass").checked = false;
      updateWakeBtn(payload.wake_only);
      $("clear-pw-row").classList.toggle("hidden", !(res.config && res.config.has_password));
      showToast({ title: "SAVED", message: res.message || "Settings updated." });
      finishUnlock(payload.username);
    } finally { btn.disabled = false; btn.textContent = "SAVE & CONTINUE"; }
  });

  $("btn-settings").addEventListener("click", () => {
    $("login-error").textContent = "";
    $("btn-login-cancel").classList.toggle("hidden", !isAuthenticated);
    loginOverlay.classList.remove("hidden");
  });
  $("btn-login-cancel").addEventListener("click", () => isAuthenticated && loginOverlay.classList.add("hidden"));
  async function runVoiceTest(lang) {
    if (!api() || !api().test_voice) return;
    $("login-error").textContent = "Testing voice...";
    const overrides = {
      gemini_key: $("login-gemini-key").value.trim(),
      gemini_tts_voice: $("cfg-gemini-voice").value,
      gemini_tts_model: $("cfg-gemini-tts-model").value,
      edge_voice_en: $("cfg-edge-en").value,
      edge_voice_hi: $("cfg-edge-hi").value,
      voice_provider: $("cfg-voice-provider").value,
    };
    try {
      const r = await api().test_voice(lang, overrides);
      const prov = (r && r.provider) || "TTS";
      if (r && r.error && !prov.startsWith("GEMINI-TTS")) {
        $("login-error").textContent = `${r.error} (played via ${prov})`;
        showToast({ title: "VOICE FALLBACK", message: r.error });
      } else {
        $("login-error").textContent = "";
        showToast({ title: "VOICE OK", message: `Speaking via ${prov}` });
      }
    } catch (e) {
      $("login-error").textContent = "Voice test failed.";
    }
  }
  $("btn-test-voice-en").addEventListener("click", () => runVoiceTest("en"));
  $("btn-test-voice-hi").addEventListener("click", () => runVoiceTest("hi"));

  $("btn-autostart").addEventListener("click", async () => {
    const res = await api().toggle_autostart(getBtnLabel("btn-autostart").includes("OFF"));
    updateAutostartBtn(res && res.active);
    subtitle.textContent = res && res.active ? "Auto-boot ON." : "Auto-boot OFF (removed from Windows Startup & Registry).";
  });
  $("btn-wake").addEventListener("click", async () => {
    const res = await api().toggle_wake_only(!wakeOnly);
    updateWakeBtn(res && res.wake_only);
    subtitle.textContent = wakeOnly ? 'Wake word ON — say "Diablo ..." before commands.' : "Wake word OFF — listening directly.";
  });

  // PDF Guide (available on BOTH Account/Keys tab AND Voice & Style tab!)
  $("btn-open-guide").addEventListener("click", () => pdfOverlay.classList.remove("hidden"));
  const voiceGuideBtn = $("btn-open-guide-voice");
  if (voiceGuideBtn) voiceGuideBtn.addEventListener("click", () => pdfOverlay.classList.remove("hidden"));
  $("btn-close-pdf").addEventListener("click", () => pdfOverlay.classList.add("hidden"));
  document.querySelectorAll(".open-ext-btn").forEach((b) => b.addEventListener("click", () => api() && api().open_external_url(b.getAttribute("data-ext-url"))));
  $("btn-pdf-external").addEventListener("click", () => api() && api().open_api_guide(true));
  $("btn-pdf-download").addEventListener("click", async () => {
    const r = await api().download_api_guide();
    $("pdf-status-note").textContent = r && r.ok ? `Saved to ${r.path}` : (r && r.error) || "Error.";
  });

  // Confirm Gate
  $("btn-confirm-yes").addEventListener("click", () => { pendingConfirmId && api().respond_confirm(pendingConfirmId, true); confirmOverlay.classList.add("hidden"); });
  $("btn-confirm-no").addEventListener("click", () => { pendingConfirmId && api().respond_confirm(pendingConfirmId, false); confirmOverlay.classList.add("hidden"); });

  // Mini-Avatar
  $("btn-mini").addEventListener("click", () => api() && api().set_mini_avatar(true));

  // Remote
  function renderRemoteInfo(info) {
    if (!info) return;
    $("remote-url-text").textContent = info.url || "";
    $("remote-lan-text").textContent = `LAN: ${info.lan_url || ""}`;
    $("remote-pin-text").textContent = info.token || "------";
    if (info.qr_data_url) $("remote-qr-img").src = info.qr_data_url;
    const ts = $("remote-ts-text");
    if (info.tailscale_url) { ts.textContent = `Tailscale: ${info.tailscale_url}`; ts.classList.remove("hidden"); }
    else ts.classList.add("hidden");
    const badge = $("tunnel-status-badge"), st = info.tunnel_status || "OFF";
    badge.textContent = st; badge.className = st === "ONLINE" ? "status-online" : "status-offline";
    $("btn-tunnel-start").classList.toggle("hidden", st === "ONLINE");
    $("btn-tunnel-stop").classList.toggle("hidden", st !== "ONLINE");
  }
  async function openRemoteModal() { phoneOverlay.classList.remove("hidden"); renderRemoteInfo(await api().get_remote_info()); }
  $("btn-phone").addEventListener("click", openRemoteModal);
  $("btn-close-phone").addEventListener("click", () => phoneOverlay.classList.add("hidden"));
  $("btn-rotate-pin").addEventListener("click", async () => renderRemoteInfo(await api().rotate_remote_pin()));
  $("btn-copy-remote").addEventListener("click", () => { navigator.clipboard && navigator.clipboard.writeText($("remote-url-text").textContent || ""); showToast({ title: "COPIED", message: "Remote URL copied." }); });
  $("btn-tunnel-start").addEventListener("click", async () => {
    const b = $("btn-tunnel-start"); b.disabled = true; b.textContent = "STARTING...";
    try { const info = await api().start_worldwide_tunnel(); renderRemoteInfo(info); if (!info.ok && info.error) showToast({ title: "TUNNEL", message: info.error }); }
    finally { b.disabled = false; b.textContent = "ENABLE WORLDWIDE"; }
  });
  $("btn-tunnel-stop").addEventListener("click", async () => renderRemoteInfo(await api().stop_worldwide_tunnel()));

  // Hub: ALL APPS (ON/OFF AI ACCESS) + SCHEDULED MEMORY + LEARNED BRAIN
  function renderAppsList(filterText = "") {
    const q = filterText.trim().toLowerCase();
    const list = q ? allAppsCache.filter((a) => a.name.toLowerCase().includes(q) || (a.category || "").toLowerCase().includes(q)) : allAppsCache;
    const onCount = allAppsCache.filter((a) => a.allowed).length;
    $("apps-summary").textContent = `${allAppsCache.length} apps found • ${onCount} allowed • ${allAppsCache.length - onCount} blocked from AI.`;
    const grid = $("apps-grid");
    grid.innerHTML = list.map((a) => `
      <div class="app-perm-card ${a.allowed ? "" : "blocked"}">
        <div class="app-perm-info" data-open-app="${esc(a.target)}">
          <strong title="Click to open ${esc(a.name)}">${esc(a.name)}</strong>
          <span>${esc(a.category)}${a.is_open ? " • OPEN" : (a.installed ? " • Installed" : " • Web")}</span>
        </div>
        <button type="button" class="perm-toggle ${a.allowed ? "on" : "off"}" data-perm-name="${esc(a.name)}" data-perm-next="${a.allowed ? "0" : "1"}">${a.allowed ? "ON" : "OFF"}</button>
      </div>`).join("");
    grid.querySelectorAll("[data-open-app]").forEach((el) => el.addEventListener("click", async () => {
      const r = await api().hub_open_app(el.getAttribute("data-open-app"));
      showToast({ title: "APP", message: (r && r.message) || "Done." });
    }));
    grid.querySelectorAll("[data-perm-name]").forEach((btn) => btn.addEventListener("click", async () => {
      const nm = btn.getAttribute("data-perm-name"), nxt = btn.getAttribute("data-perm-next") === "1";
      await api().hub_set_app_permission(nm, nxt);
      const item = allAppsCache.find((x) => x.name === nm);
      if (item) item.allowed = nxt;
      renderAppsList($("app-search").value);
    }));
  }

  async function loadHubState() {
    if (!api() || !api().get_hub_state) return;
    const st = await api().get_hub_state();
    allAppsCache = st.apps || [];
    renderAppsList($("app-search").value);
    const rl = $("rem-list");
    rl.innerHTML = (st.reminders || []).length
      ? st.reminders.map((r) => `
        <div class="hub-item" style="opacity:${r.done ? 0.5 : 1}">
          <div class="hub-item-meta">
            <strong>${esc(r.title)} ${r.done ? "(DONE)" : ""}</strong>
            <span>${esc(r.due_str)} • ${esc(r.repeat)}${r.command ? " • Auto: " + esc(r.command) : ""}</span>
          </div>
          <button class="mini-pill-btn" data-del-rem="${esc(r.id)}">DEL</button>
        </div>`).join("")
      : `<div class="remote-sub-note">Nothing scheduled yet — just tell Diablo a time and task!</div>`;
    rl.querySelectorAll("[data-del-rem]").forEach((b) => b.addEventListener("click", async () => {
      await api().hub_delete_reminder(b.getAttribute("data-del-rem"));
      loadHubState();
    }));
  }

  async function loadMemoryInspector() {
    const m = await api().get_memory_snapshot();
    const recCount = (m.recipes || []).length;
    $("mem-summary").textContent = `${m.commands_count} commands archived • ${recCount} working recipes • ${(m.mistakes || []).length} mistakes learned`;
    $("mem-mistakes").innerHTML = (m.mistakes || []).length
      ? m.mistakes.map((x) => `<div class="hub-item"><div class="hub-item-meta"><strong>[x${x.hits || 1}] ${esc(x.avoid_rule)}</strong><span>${esc((x.error || "").slice(0, 120))}</span></div><button class="mini-pill-btn" data-del-m="${x.id}">DEL</button></div>`).join("")
      : `<div class="remote-sub-note">No mistakes recorded yet.</div>`;
    $("mem-mistakes").querySelectorAll("[data-del-m]").forEach((b) => b.addEventListener("click", async () => { await api().delete_memory_mistake(Number(b.getAttribute("data-del-m"))); loadMemoryInspector(); }));

    const recs = (m.recipes || []).slice(0, 10).map((r) => `<div class="hub-item"><div class="hub-item-meta"><strong>⚡ [x${r.hits || 1}] ${esc(r.command)}</strong><span>${esc(r.sig)}</span></div></div>`).join("");
    const les = (m.lessons || []).map((l) => `<div class="hub-item"><div class="hub-item-meta"><span>${esc(l)}</span></div><button class="mini-pill-btn" data-del-l="${esc(l)}">DEL</button></div>`).join("");
    const cmds = (m.recent_commands || []).slice(0, 10).map((c) => `<div class="hub-item"><div class="hub-item-meta"><strong>${c.success ? "✓" : "✕"} ${esc(c.command)}</strong><span>${esc((c.reply || "").slice(0, 90))}</span></div></div>`).join("");
    $("mem-lessons").innerHTML = recs + les + cmds;
    $("mem-lessons").querySelectorAll("[data-del-l]").forEach((b) => b.addEventListener("click", async () => { await api().delete_memory_lesson(b.getAttribute("data-del-l")); loadMemoryInspector(); }));
  }

  function switchHubTab(k) {
    document.querySelectorAll("#hub-tabs .tab-btn").forEach((x) => x.classList.toggle("active", x.getAttribute("data-htab") === k));
    document.querySelectorAll(".hub-pane").forEach((p) => p.classList.toggle("active", p.getAttribute("data-hpane") === k));
    if (k === "memory") loadMemoryInspector();
    else loadHubState();
  }
  $("btn-hub").addEventListener("click", () => { hubOverlay.classList.remove("hidden"); switchHubTab("apps"); });
  $("btn-close-hub").addEventListener("click", () => hubOverlay.classList.add("hidden"));
  $("app-search").addEventListener("input", (e) => renderAppsList(e.target.value));
  $("btn-apps-allow-all").addEventListener("click", async () => { await api().hub_set_bulk_permissions(true); loadHubState(); });
  $("btn-apps-block-all").addEventListener("click", async () => { await api().hub_set_bulk_permissions(false); loadHubState(); });
  $("btn-clear-chat").addEventListener("click", async () => { await api().clear_chat_history(); showToast({ title: "MEMORY", message: "Chat cleared." }); });

  $("btn-terminate").addEventListener("click", () => api() ? api().terminate_app() : window.close());
  $("btn-cam-toggle-size").addEventListener("click", () => {
    const big = rightCamPanel.classList.toggle("big");
    $("btn-cam-toggle-size").textContent = big ? "SMALL" : "BIG";
  });

  // Mic
  async function toggleMic() {
    if (micEnabled) {
      micEnabled = false; api() && api().toggle_mic_voice(false);
      if (micStream) micStream.getTracks().forEach((t) => t.stop());
      if (audioCtx) audioCtx.close().catch(() => {});
      window.DiabloGraphics.setAudio(false, 0);
      setBtnLabel("btn-mic", "MIC: OFF"); $("btn-mic").classList.remove("active");
      statePill.textContent = "READY"; return;
    }
    micEnabled = true; setBtnLabel("btn-mic", "MIC: ON"); $("btn-mic").classList.add("active");
    statePill.textContent = "LISTENING";
    api() && api().toggle_mic_voice(true).catch(() => {});
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const src = audioCtx.createMediaStreamSource(micStream);
      analyser = audioCtx.createAnalyser(); analyser.fftSize = 256; src.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);
      const loop = () => {
        if (!micEnabled) return;
        analyser.getByteFrequencyData(data);
        let sum = 0; for (let i = 0; i < data.length; i++) sum += data[i];
        const avg = sum / data.length; noiseFloor = noiseFloor * 0.96 + avg * 0.04;
        const now = performance.now();
        if (avg > Math.max(16, noiseFloor + 8)) { lastSoundTime = now; window.DiabloGraphics.setAudio(true, Math.min(1, avg / 55)); }
        else if (now - lastSoundTime < 900) window.DiabloGraphics.setAudio(true, Math.min(1, avg / 120));
        else window.DiabloGraphics.setAudio(false, 0);
        requestAnimationFrame(loop);
      };
      loop();
    } catch (e) {}
  }

  // Camera
  function startCamFeed() {
    camRetries = 0;
    rightCamPanel.classList.remove("collapsed");
    cursorFeed.onerror = () => {
      if (!(handEnabled || cursorEnabled) || camRetries >= 5) return;
      camRetries++;
      setTimeout(() => { if (handEnabled || cursorEnabled) cursorFeed.src = "http://127.0.0.1:8765/cursor_feed?t=" + Date.now(); }, 300 * camRetries);
    };
    cursorFeed.src = "http://127.0.0.1:8765/cursor_feed?t=" + Date.now();
  }
  function hideCamFeed() {
    rightCamPanel.classList.add("collapsed");
    cursorFeed.onerror = null; cursorFeed.src = "";
    $("cam-status-text").textContent = "OFF"; $("cam-status-text").className = "status-offline";
  }
  async function pollHandsLoop() {
    if (!handEnabled || handsPolling) return;
    handsPolling = true;
    try {
      while (handEnabled) {
        if (!document.hidden) {
          try {
            const r = await fetch("http://127.0.0.1:8765/api/hands", { cache: "no-store" });
            if (r.ok && handEnabled) {
              const d = await r.json();
              window.DiabloGraphics.setHands(d.hands || [], !!d.closed, d.gesture || "STANDBY", d.face || []);
              $("cam-badge").textContent = d.gesture || "LIVE";
            }
          } catch (e) {}
        }
        await new Promise((res) => setTimeout(res, 34));
      }
    } finally { handsPolling = false; }
  }
  async function toggleCursor() {
    if (!cursorEnabled) {
      if (handEnabled) { handEnabled = false; setBtnLabel("btn-hand", "CAM: OFF"); $("btn-hand").classList.remove("active"); window.DiabloGraphics.setHands([], false, "STANDBY"); }
      const r = await api().toggle_cursor(true);
      if (!r || !r.active) { subtitle.textContent = (r && r.error) || "Webcam busy."; hideCamFeed(); return; }
      cursorEnabled = true; setBtnLabel("btn-cursor", "CURSOR: ON"); $("btn-cursor").classList.add("active");
      $("cam-status-text").textContent = "CURSOR"; $("cam-status-text").className = "status-online"; $("cam-badge").textContent = "AIR CURSOR";
      startCamFeed();
    } else {
      await api().toggle_cursor(false); cursorEnabled = false;
      setBtnLabel("btn-cursor", "CURSOR: OFF"); $("btn-cursor").classList.remove("active"); hideCamFeed();
    }
  }
  async function toggleHandCam() {
    if (!handEnabled) {
      if (cursorEnabled) { cursorEnabled = false; setBtnLabel("btn-cursor", "CURSOR: OFF"); $("btn-cursor").classList.remove("active"); }
      const r = await api().toggle_hand_cam(true);
      if (!r || !r.active) { subtitle.textContent = (r && r.error) || "Webcam busy."; hideCamFeed(); return; }
      handEnabled = true; setBtnLabel("btn-hand", "CAM: ON"); $("btn-hand").classList.add("active");
      $("cam-status-text").textContent = "LIVE"; $("cam-status-text").className = "status-online";
      startCamFeed(); pollHandsLoop();
    } else {
      handEnabled = false; window.DiabloGraphics.setHands([], false, "STANDBY");
      await api().toggle_hand_cam(false);
      setBtnLabel("btn-hand", "CAM: OFF"); $("btn-hand").classList.remove("active"); hideCamFeed();
    }
  }

  $("btn-mic").addEventListener("click", toggleMic);
  $("btn-hand").addEventListener("click", toggleHandCam);
  $("btn-cursor").addEventListener("click", toggleCursor);

  $("cmd-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const txt = $("cmd-input").value.trim(); if (!txt) return;
    $("cmd-input").value = ""; subtitle.textContent = `YOU: ${txt}`; statePill.textContent = "THINKING";
    api() && api().handle_command(txt).catch(() => {});
  });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { pdfOverlay.classList.add("hidden"); phoneOverlay.classList.add("hidden"); hubOverlay.classList.add("hidden"); }
  });

  window.diabloUI = {
    setSubtitle(msg) {
      subtitle.textContent = msg;
      if (msg.includes("Thinking")) statePill.textContent = "THINKING";
      else if (!micEnabled) statePill.textContent = "READY";
    },
    setSpeaking(active, level = 0.6) {
      window.DiabloGraphics && window.DiabloGraphics.setAudio(active, level);
      statePill.textContent = active ? "SPEAKING" : (micEnabled ? "LISTENING" : "READY");
    },
    setTheme(t) { applyTheme(t, false); },
    showToast,
    showConfirm(p) { pendingConfirmId = p.id || ""; $("confirm-prompt").textContent = p.prompt || "Approve?"; confirmOverlay.classList.remove("hidden"); },
    hideConfirm() { confirmOverlay.classList.add("hidden"); pendingConfirmId = ""; },
    openHub(tab = "apps") { hubOverlay.classList.remove("hidden"); switchHubTab(tab); },
    openRemote() { openRemoteModal(); },
    toggleCam() { toggleHandCam(); },
    toggleMic() { toggleMic(); },
    syncMicState(on) {
      micEnabled = !!on;
      setBtnLabel("btn-mic", micEnabled ? "MIC: ON" : "MIC: OFF");
      $("btn-mic").classList.toggle("active", micEnabled);
      if (!micEnabled) {
        if (micStream) { micStream.getTracks().forEach((t) => t.stop()); micStream = null; }
        if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
        window.DiabloGraphics && window.DiabloGraphics.setAudio(false, 0);
        statePill.textContent = "READY";
      } else {
        statePill.textContent = "LISTENING";
      }
    },
  };
})();

(() => {
  const loginOverlay = document.getElementById("login-overlay");
  const loginForm = document.getElementById("login-form");
  const loginUsername = document.getElementById("login-username");
  const loginGeminiKey = document.getElementById("login-gemini-key");
  const loginDeepseekKey = document.getElementById("login-deepseek-key");
  const loginGroqKey = document.getElementById("login-groq-key");
  const loginError = document.getElementById("login-error");
  const loginSubmitBtn = loginForm.querySelector('button[type="submit"]');
  const btnLoginCancel = document.getElementById("btn-login-cancel");

  const btnOpenGuide = document.getElementById("btn-open-guide");
  const pdfOverlay = document.getElementById("pdf-overlay");
  const btnPdfExternal = document.getElementById("btn-pdf-external");
  const btnPdfDownload = document.getElementById("btn-pdf-download");
  const btnClosePdf = document.getElementById("btn-close-pdf");
  const btnBackPdfBottom = document.getElementById("btn-back-pdf-bottom");
  const pdfStatusNote = document.getElementById("pdf-status-note");
  const creepyGraph = document.getElementById("creepy-graph");
  const bpmVal = document.getElementById("bpm-val");

  const phoneOverlay = document.getElementById("phone-overlay");
  const remoteQrImg = document.getElementById("remote-qr-img");
  const remoteUrlText = document.getElementById("remote-url-text");
  const btnClosePhone = document.getElementById("btn-close-phone");

  const btnMic = document.getElementById("btn-mic");
  const btnHand = document.getElementById("btn-hand");
  const btnCursor = document.getElementById("btn-cursor");
  const btnPhone = document.getElementById("btn-phone");
  const btnAutostart = document.getElementById("btn-autostart");
  const btnSettings = document.getElementById("btn-settings");
  const btnTerminate = document.getElementById("btn-terminate");

  const rightCamPanel = document.getElementById("right-cam-panel");
  const camWrapper = document.getElementById("cam-wrapper");
  const btnCamToggleSize = document.getElementById("btn-cam-toggle-size");
  const camStatusText = document.getElementById("cam-status-text");
  const camBadge = document.getElementById("cam-badge");
  const camOffTitle = document.getElementById("cam-off-title");
  const camOffSub = document.getElementById("cam-off-sub");
  const gestureGuide = document.getElementById("gesture-guide");

  const teleOperator = document.getElementById("tele-operator");
  const teleEngine = document.getElementById("tele-engine");
  const teleMode = document.getElementById("tele-mode");
  const cpuVal = document.getElementById("cpu-val");
  const cpuBar = document.getElementById("cpu-bar");
  const ramVal = document.getElementById("ram-val");
  const ramBar = document.getElementById("ram-bar");

  const subtitle = document.getElementById("ai-subtitle");
  const cmdForm = document.getElementById("cmd-form");
  const cmdInput = document.getElementById("cmd-input");
  const cursorFeed = document.getElementById("cursor-feed");

  let configLoaded = false;
  let isAuthenticated = false;
  let micEnabled = false;
  let handEnabled = false;
  let cursorEnabled = false;
  let handsPolling = false;
  let audioCtx = null;
  let analyser = null;
  let micStream = null;
  let lastSoundTime = 0;
  let noiseFloor = 12;

  setInterval(() => {
    const cpu = 12 + Math.floor(Math.random() * 14);
    const ram = 38 + Math.floor(Math.random() * 10);
    cpuVal.textContent = `${cpu}%`;
    cpuBar.style.width = `${cpu}%`;
    ramVal.textContent = `${ram}%`;
    ramBar.style.width = `${ram}%`;
    if (cursorEnabled) {
      teleMode.textContent = "AIR CURSOR";
    } else if (window.DiabloGraphics) {
      teleMode.textContent = window.DiabloGraphics.state.gestureName || "STANDBY";
    }
  }, 1200);

  // --- 1. AUTO-LOGIN & VOICE GREETING ---
  async function checkSavedConfig() {
    if (configLoaded) return;
    if (!(window.pywebview && window.pywebview.api && window.pywebview.api.get_user_config)) return;
    try {
      const cfg = await window.pywebview.api.get_user_config();
      configLoaded = true;
      if (cfg && cfg.username) loginUsername.value = cfg.username;
      if (btnAutostart) {
        if (cfg.autostart) {
          btnAutostart.textContent = "BOOT: ON";
          btnAutostart.classList.add("active");
        } else {
          btnAutostart.textContent = "BOOT: OFF";
          btnAutostart.classList.remove("active");
        }
      }
      if (cfg && cfg.username && cfg.has_gemini && cfg.has_deepseek) {
        isAuthenticated = true;
        loginOverlay.classList.add("hidden");
        loginGeminiKey.required = false;
        loginGeminiKey.placeholder = "Gemini key verified & saved";
        loginDeepseekKey.required = false;
        loginDeepseekKey.placeholder = "DeepSeek key verified & saved";
        if (loginGroqKey) {
          loginGroqKey.placeholder = cfg.has_groq ? "Groq key verified & saved (optional)" : "Enter Groq key (optional)...";
        }
        teleOperator.textContent = cfg.username.toUpperCase();
        teleEngine.textContent = cfg.has_groq ? "GEMINI + DEEPSEEK + GROQ" : "GEMINI + DEEPSEEK";
        subtitle.textContent = `Welcome back, ${cfg.username}. Diablo is online.`;
        if (window.pywebview && window.pywebview.api && window.pywebview.api.greet_user) {
          window.pywebview.api.greet_user(cfg.username);
        }
      }
    } catch (e) {
      console.warn("Failed checking user config:", e);
    }
  }

  window.addEventListener("pywebviewready", checkSavedConfig);
  window.addEventListener("DOMContentLoaded", () => setTimeout(checkSavedConfig, 450));

  if (btnAutostart) {
    btnAutostart.addEventListener("click", async () => {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.toggle_autostart) {
        const isNowOn = btnAutostart.textContent.includes("OFF");
        const res = await window.pywebview.api.toggle_autostart(isNowOn);
        if (res && res.active) {
          btnAutostart.textContent = "BOOT: ON";
          btnAutostart.classList.add("active");
          subtitle.textContent = "Autostart ON: Diablo will launch silently on Windows boot.";
        } else {
          btnAutostart.textContent = "BOOT: OFF";
          btnAutostart.classList.remove("active");
          subtitle.textContent = "Autostart OFF: Diablo removed from Windows boot.";
        }
      }
    });
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const user = loginUsername.value.trim();
    const geminiKey = loginGeminiKey.value.trim();
    const deepseekKey = loginDeepseekKey.value.trim();
    const groqKey = loginGroqKey ? loginGroqKey.value.trim() : "";

    if (!user || (!isAuthenticated && (!geminiKey || !deepseekKey))) {
      loginError.textContent = "Operator Name, Google Gemini Key and DeepSeek Key are all required.";
      return;
    }

    loginError.textContent = "";
    loginSubmitBtn.disabled = true;
    loginSubmitBtn.textContent = "VERIFYING ENGINES...";

    try {
      if (window.pywebview && window.pywebview.api) {
        const res = await window.pywebview.api.save_user_config(user, geminiKey, deepseekKey, groqKey);
        if (!res || !res.ok) {
          loginError.textContent = (res && res.error) || "Invalid API keys. Verification failed.";
          return;
        }
      }
      isAuthenticated = true;
      loginGeminiKey.value = "";
      loginGeminiKey.required = false;
      loginGeminiKey.placeholder = "Gemini key saved";
      loginDeepseekKey.value = "";
      loginDeepseekKey.required = false;
      loginDeepseekKey.placeholder = "DeepSeek key saved";
      if (loginGroqKey) {
        loginGroqKey.value = "";
        loginGroqKey.placeholder = "Groq key saved";
      }
      teleOperator.textContent = user.toUpperCase();
      teleEngine.textContent = groqKey || (window.pywebview && window.pywebview.api) ? "GEMINI + DEEPSEEK + GROQ" : "GEMINI + DEEPSEEK";
      loginOverlay.classList.add("hidden");
      subtitle.textContent = `Welcome, ${user}. Dual engines online.`;
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.greet_user(user);
      }
    } finally {
      loginSubmitBtn.disabled = false;
      loginSubmitBtn.textContent = "UNLOCK DIABLO";
    }
  });

  btnSettings.addEventListener("click", () => {
    loginError.textContent = "";
    btnLoginCancel.classList.toggle("hidden", !isAuthenticated);
    loginOverlay.classList.remove("hidden");
  });

  btnLoginCancel.addEventListener("click", () => {
    if (isAuthenticated) loginOverlay.classList.add("hidden");
  });

  if (btnOpenGuide && pdfOverlay) {
    btnOpenGuide.addEventListener("click", () => {
      if (pdfStatusNote) pdfStatusNote.textContent = "All links launch externally — click BACK TO DIABLO anytime to enter keys.";
      pdfOverlay.classList.remove("hidden");
    });
  }

  document.querySelectorAll(".open-ext-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const extUrl = btn.getAttribute("data-ext-url");
      if (!extUrl) return;
      if (window.pywebview && window.pywebview.api && window.pywebview.api.open_external_url) {
        const res = await window.pywebview.api.open_external_url(extUrl);
        if (pdfStatusNote) {
          pdfStatusNote.textContent = (res && res.ok)
            ? `Opened ${extUrl} in your system browser. Return here to paste your key!`
            : (res && res.error) || "Could not open browser.";
        }
      } else {
        window.open(extUrl, "_blank", "noopener,noreferrer");
      }
    });
  });

  if (btnPdfExternal) {
    btnPdfExternal.addEventListener("click", async () => {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.open_api_guide) {
        const res = await window.pywebview.api.open_api_guide(true);
        if (pdfStatusNote) {
          pdfStatusNote.textContent = (res && res.ok)
            ? "Opened Diablo_AI_API_Key_Guide.pdf in your default PDF viewer."
            : (res && res.error) || "Could not open external viewer.";
        }
      } else {
        window.open("http://127.0.0.1:8765/api/guide.pdf", "_blank", "noopener,noreferrer");
      }
    });
  }

  if (btnPdfDownload) {
    btnPdfDownload.addEventListener("click", async () => {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.download_api_guide) {
        const res = await window.pywebview.api.download_api_guide();
        if (pdfStatusNote) {
          pdfStatusNote.textContent = (res && res.ok)
            ? `Saved PDF to: ${res.path}`
            : (res && res.error) || "Could not save PDF.";
        }
      }
    });
  }

  const closeGuideModal = () => {
    if (pdfOverlay) pdfOverlay.classList.add("hidden");
  };
  if (btnClosePdf) btnClosePdf.addEventListener("click", closeGuideModal);
  if (btnBackPdfBottom) btnBackPdfBottom.addEventListener("click", closeGuideModal);
  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && pdfOverlay && !pdfOverlay.classList.contains("hidden")) {
      closeGuideModal();
    }
  });

  // --- 2. OFFLINE QR PHONE REMOTE MODAL ---
  if (btnPhone) {
    btnPhone.addEventListener("click", async () => {
      phoneOverlay.classList.remove("hidden");
      remoteUrlText.textContent = "Generating local QR...";
      remoteQrImg.src = "";
      try {
        let info = null;
        if (window.pywebview && window.pywebview.api && window.pywebview.api.get_remote_info) {
          info = await window.pywebview.api.get_remote_info();
        } else {
          const resp = await fetch("http://127.0.0.1:8765/api/remote_info");
          info = await resp.json();
        }
        if (info && info.url) {
          remoteUrlText.textContent = info.url;
          if (info.qr_data_url) {
            remoteQrImg.src = info.qr_data_url;
          } else {
            remoteQrImg.src = `https://api.qrserver.com/v1/create-qr-code/?size=200x200&data=${encodeURIComponent(info.url)}`;
          }
        }
      } catch (e) {
        remoteUrlText.textContent = "Failed to load remote info.";
        console.warn("Could not retrieve remote info:", e);
      }
    });
  }
  if (btnClosePhone) {
    btnClosePhone.addEventListener("click", () => {
      phoneOverlay.classList.add("hidden");
    });
  }

  // --- 3. TERMINATE & CAM SIZE ---
  btnTerminate.addEventListener("click", async () => {
    if (window.pywebview && window.pywebview.api) await window.pywebview.api.terminate_app();
    else window.close();
  });

  btnCamToggleSize.addEventListener("click", () => {
    const isBig = rightCamPanel.classList.toggle("big");
    btnCamToggleSize.textContent = isBig ? "SMALL CAM" : "BIG CAM";
  });

  // --- 4. MICROPHONE (VOICE COMMANDS + DEVIL FACE) ---
  async function toggleMic() {
    if (micEnabled) {
      micEnabled = false;
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.toggle_mic_voice(false);
      } else {
        fetch("http://127.0.0.1:8765/api/toggle_mic", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enable: false })
        }).catch(() => {});
      }
      if (micStream) micStream.getTracks().forEach((t) => t.stop());
      if (audioCtx) audioCtx.close();
      window.DiabloGraphics.setAudio(false, 0);
      btnMic.textContent = "MIC: OFF";
      btnMic.classList.remove("active");
      subtitle.textContent = "Microphone OFF.";
      return;
    }

    micEnabled = true;
    btnMic.textContent = "MIC: ON";
    btnMic.classList.add("active");
    if (window.pywebview && window.pywebview.api && window.pywebview.api.toggle_mic_voice) {
      window.pywebview.api.toggle_mic_voice(true).catch(() => {});
    } else {
      fetch("http://127.0.0.1:8765/api/toggle_mic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enable: true })
      }).catch(() => {});
    }
    subtitle.textContent = "Listening... speak naturally to Diablo.";

    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const source = audioCtx.createMediaStreamSource(micStream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      const data = new Uint8Array(analyser.frequencyBinCount);
      const monitorAudio = () => {
        if (!micEnabled) return;
        analyser.getByteFrequencyData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) sum += data[i];
        const avg = sum / data.length;
        const normalized = Math.min(1, avg / 55);

        noiseFloor = noiseFloor * 0.96 + avg * 0.04;
        const now = performance.now();
        if (avg > Math.max(16, noiseFloor + 8)) {
          lastSoundTime = now;
          window.DiabloGraphics.setAudio(true, normalized);
        } else if (now - lastSoundTime < 1200) {
          window.DiabloGraphics.setAudio(true, normalized * 0.4);
        } else {
          window.DiabloGraphics.setAudio(false, 0);
        }
        requestAnimationFrame(monitorAudio);
      };
      monitorAudio();
    } catch (err) {
      subtitle.textContent = "PC Microphone ON (voice commands active).";
    }
  }

  // --- 5. NATIVE C++ PYTHON HAND TRACKER STREAM FOR 3D SWORDS & AIR CURSOR ---
  async function callBackendToggle(kind, enable) {
    try {
      if (window.pywebview && window.pywebview.api) {
        if (kind === "cursor") return await window.pywebview.api.toggle_cursor(enable);
        return await window.pywebview.api.toggle_hand_cam(enable);
      }
    } catch (e) {
      console.warn("pywebview toggle error, trying HTTP fallback:", e);
    }
    try {
      const url = kind === "cursor" ? "http://127.0.0.1:8765/api/toggle_cursor" : "http://127.0.0.1:8765/api/toggle_hand_cam";
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enable })
      });
      return await r.json();
    } catch (err) {
      return { active: false, error: `Backend error: ${err.message || err}` };
    }
  }

  async function pollHandsLoop() {
    if (!handEnabled || handsPolling) return;
    handsPolling = true;
    try {
      while (handEnabled) {
        try {
          const resp = await fetch("http://127.0.0.1:8765/api/hands", { cache: "no-store" });
          if (resp.ok && handEnabled) {
            const data = await resp.json();
            window.DiabloGraphics.setHands(data.hands || [], !!data.closed, data.gesture || "STANDBY", data.face || []);
            if (teleMode && !cursorEnabled) {
              teleMode.textContent = data.gesture || "STANDBY";
            }
          }
        } catch (e) {}
        await new Promise((r) => setTimeout(r, 28));
      }
    } finally {
      handsPolling = false;
    }
  }

  function startCamFeed() {
    if (!cursorFeed) return;
    cursorFeed.classList.remove("hidden");
    cursorFeed.style.display = "block";
    cursorFeed.onerror = () => {
      setTimeout(() => {
        if ((handEnabled || cursorEnabled) && cursorFeed) {
          cursorFeed.src = "http://127.0.0.1:8765/cursor_feed?t=" + Date.now();
        }
      }, 280);
    };
    if (!cursorFeed.src.includes("/cursor_feed")) {
      cursorFeed.src = "http://127.0.0.1:8765/cursor_feed?t=" + Date.now();
    }
  }

  function showFeedOff() {
    camWrapper.classList.remove("cursor-active");
    if (cursorFeed) {
      cursorFeed.onerror = null;
      cursorFeed.src = "";
      cursorFeed.style.display = "none";
    }
    camStatusText.textContent = "OFFLINE";
    camStatusText.className = "status-offline";
    camBadge.textContent = "CAMERA OFF";
    camOffTitle.textContent = "CAMERA IS OFF";
    camOffSub.textContent = "Click [ CAM: OFF ] or [ CURSOR: OFF ] to start.";
    if (teleMode) teleMode.textContent = "STANDBY";
  }

  const HAND_GUIDE_HTML = `
    <p><b>1 HAND OPEN:</b> Swords copy your exact hand</p>
    <p><b>2 HANDS OPEN:</b> Fluid Liquid Water Flow</p>
    <p><b>2 HANDS POINT (☝☝):</b> 3D Square + Live 3D Face</p>
    <p><b>2 HANDS V-SIGN (✌✌):</b> Vortex | <b>PINCH (👌👌):</b> Orb</p>
    <p><b>CLOSED FIST (✊):</b> Summon Diablo Devil Face</p>
  `;

  async function toggleCursor() {
    if (!cursorEnabled) {
      if (handEnabled) {
        handEnabled = false;
        btnHand.textContent = "CAM: OFF";
        btnHand.classList.remove("active");
        window.DiabloGraphics.setHands([], false, "STANDBY");
      }
      const res = await callBackendToggle("cursor", true);
      if (res && res.active === false) {
        subtitle.textContent = res.error || "Air Cursor could not start webcam.";
        showFeedOff();
        return;
      }
      cursorEnabled = true;
      btnCursor.textContent = "CURSOR: ON";
      btnCursor.classList.add("active");
      camWrapper.classList.add("cursor-active");
      camStatusText.textContent = "CURSOR LIVE";
      camStatusText.className = "status-online";
      camBadge.textContent = "AIR CURSOR ON";
      startCamFeed();
      if (teleMode) teleMode.textContent = "AIR CURSOR";
      gestureGuide.innerHTML = `
        <p><b>RED BOX:</b> Move hand comfortably to reach full screen</p>
        <p><b>THUMB + INDEX TOUCH:</b> Left Click / Hold Drag</p>
        <p><b>THUMB + MIDDLE TOUCH:</b> Right Click</p>
        <p><b>2 FINGERS UP:</b> Scroll Up / Down</p>
        <p><b>CLOSED FIST:</b> Lock / Freeze Cursor</p>
      `;
      subtitle.textContent = "Air Cursor ON (Move hand inside red box to cover whole screen).";
    } else {
      await callBackendToggle("cursor", false);
      cursorEnabled = false;
      btnCursor.textContent = "CURSOR: OFF";
      btnCursor.classList.remove("active");
      showFeedOff();
      gestureGuide.innerHTML = HAND_GUIDE_HTML;
      subtitle.textContent = "Air Cursor OFF.";
    }
  }

  async function toggleHandCam() {
    if (!handEnabled) {
      if (cursorEnabled) {
        cursorEnabled = false;
        btnCursor.textContent = "CURSOR: OFF";
        btnCursor.classList.remove("active");
      }
      const res = await callBackendToggle("sword", true);
      if (res && res.active === false) {
        subtitle.textContent = res.error || "Webcam busy or not found.";
        showFeedOff();
        return;
      }
      handEnabled = true;
      btnHand.textContent = "CAM: ON";
      btnHand.classList.add("active");
      camWrapper.classList.add("cursor-active");
      camStatusText.textContent = "ONLINE";
      camStatusText.className = "status-online";
      camBadge.textContent = "HAND CAM ON";
      startCamFeed();
      gestureGuide.innerHTML = HAND_GUIDE_HTML;
      subtitle.textContent = "Hand Cam ON. 2 Hands Open = Water | Point = Square | V = Vortex | Pinch = Sphere.";
      pollHandsLoop();
    } else {
      handEnabled = false;
      window.DiabloGraphics.setHands([], false, "STANDBY");
      await callBackendToggle("sword", false);
      btnHand.textContent = "CAM: OFF";
      btnHand.classList.remove("active");
      showFeedOff();
      subtitle.textContent = "Sword Hand Cam OFF.";
    }
  }

  btnMic.addEventListener("click", toggleMic);
  btnHand.addEventListener("click", toggleHandCam);
  btnCursor.addEventListener("click", toggleCursor);

  // --- 6. NON-BLOCKING CHAT / COMMAND INPUT ---
  cmdForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = cmdInput.value.trim();
    if (!text) return;
    cmdInput.value = "";
    subtitle.textContent = `YOU: ${text}  •  Thinking...`;

    if (window.pywebview && window.pywebview.api && window.pywebview.api.handle_command) {
      window.pywebview.api.handle_command(text).catch((err) => {
        console.warn("handle_command error:", err);
        fetch("http://127.0.0.1:8765/api/command_async", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ command: text })
        }).catch(() => {});
      });
    } else {
      fetch("http://127.0.0.1:8765/api/command_async", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: text })
      }).catch((err) => console.warn("fallback command error:", err));
    }
  });

  // --- 7. CREEPY NEURAL ECG & SPECTRAL OSCILLOSCOPE (Zero UI Lag, 18 FPS) ---
  if (creepyGraph) {
    const gCtx = creepyGraph.getContext("2d");
    const gw = creepyGraph.width;
    const gh = creepyGraph.height;
    const ecgHist = new Array(64).fill(0);
    let ecgPhase = 0;

    setInterval(() => {
      const gfx = window.DiabloGraphics ? window.DiabloGraphics.state : null;
      const lvl = gfx ? gfx.audioLevel || 0 : 0;
      const active = (gfx && (gfx.voiceActive || gfx.forceFace || (gfx.handsLandmarks && gfx.handsLandmarks.length > 0))) || cursorEnabled;
      const bpm = Math.round(62 + lvl * 78 + (active ? 14 : 0) + (Math.random() * 4 - 2));
      if (bpmVal) bpmVal.textContent = `${bpm} BPM`;

      ecgPhase = (ecgPhase + (active ? 0.24 : 0.14)) % 1.0;
      let val = Math.sin(ecgPhase * Math.PI * 2) * 0.08 + (Math.random() - 0.5) * (0.06 + lvl * 0.45);
      if (ecgPhase > 0.42 && ecgPhase < 0.46) val = -0.32;
      else if (ecgPhase >= 0.46 && ecgPhase < 0.51) val = 0.88 + lvl * 0.25;
      else if (ecgPhase >= 0.51 && ecgPhase < 0.56) val = -0.58 - lvl * 0.2;
      else if (ecgPhase >= 0.62 && ecgPhase < 0.72) val = 0.24;

      ecgHist.shift();
      ecgHist.push(Math.max(-1, Math.min(1, val)));

      gCtx.clearRect(0, 0, gw, gh);
      gCtx.strokeStyle = "rgba(255, 26, 53, 0.14)";
      gCtx.lineWidth = 1;
      gCtx.beginPath();
      gCtx.moveTo(0, gh * 0.5);
      gCtx.lineTo(gw, gh * 0.5);
      gCtx.stroke();

      // Eerie background spectral bars
      gCtx.fillStyle = "rgba(255, 26, 53, 0.22)";
      const bars = 24;
      const barW = gw / bars;
      for (let b = 0; b < bars; b++) {
        const s = Math.abs(ecgHist[(b * 2) % ecgHist.length]);
        const bh = Math.max(3, s * gh * 0.55 + (active ? Math.random() * 8 : 2));
        gCtx.fillRect(b * barW + 1, gh - bh, Math.max(2, barW - 3), bh);
      }

      // Razor crimson ECG heartbeat wave
      gCtx.strokeStyle = active ? "#ff4d63" : "#ff1a35";
      gCtx.lineWidth = 1.6;
      gCtx.beginPath();
      for (let i = 0; i < ecgHist.length; i++) {
        const px = (i / (ecgHist.length - 1)) * gw;
        const py = gh * 0.48 - ecgHist[i] * (gh * 0.38);
        if (i === 0) gCtx.moveTo(px, py);
        else gCtx.lineTo(px, py);
      }
      gCtx.stroke();
    }, 55);
  }

  window.diabloUI = {
    setSubtitle(msg) { subtitle.textContent = msg; },
    setSpeaking(active, level = 0.6) { window.DiabloGraphics.setAudio(active, level); },
    toggleCam() { toggleHandCam(); },
    toggleMic() { toggleMic(); }
  };
})();

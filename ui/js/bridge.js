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
  const videoEl = document.getElementById("gesture-video");
  const cursorFeed = document.getElementById("cursor-feed");

  let isAuthenticated = false;
  let micEnabled = false;
  let cameraEnabled = false;
  let cursorEnabled = false;
  let audioCtx = null;
  let analyser = null;
  let micStream = null;
  let lastSoundTime = 0;
  let mpCamera = null;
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
    if (!(window.pywebview && window.pywebview.api && window.pywebview.api.get_user_config)) return;
    try {
      const cfg = await window.pywebview.api.get_user_config();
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
      if (cfg && cfg.username && (cfg.has_keys || (cfg.has_gemini && cfg.has_deepseek) || (cfg.has_gemini && cfg.has_groq))) {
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
        setTimeout(() => {
          if (!micEnabled) toggleMic();
        }, 1200);
      }
    } catch (e) {
      console.warn("Failed checking user config:", e);
    }
  }

  window.addEventListener("pywebviewready", checkSavedConfig);
  window.addEventListener("DOMContentLoaded", () => setTimeout(checkSavedConfig, 500));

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
        setTimeout(() => {
          if (!micEnabled) toggleMic();
        }, 1000);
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

  // --- 2. PHONE REMOTE MODAL ---
  if (btnPhone) {
    btnPhone.addEventListener("click", async () => {
      phoneOverlay.classList.remove("hidden");
      if (window.pywebview && window.pywebview.api && window.pywebview.api.get_remote_info) {
        try {
          const info = await window.pywebview.api.get_remote_info();
          remoteUrlText.textContent = info.url;
          remoteQrImg.src = `https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(info.url)}`;
        } catch (e) {
          console.warn("Could not retrieve remote info:", e);
        }
      }
    });
  }
  if (btnClosePhone) {
    btnClosePhone.addEventListener("click", () => {
      phoneOverlay.classList.add("hidden");
    });
  }

  // --- 3. TERMINATE ---
  btnTerminate.addEventListener("click", async () => {
    if (window.pywebview && window.pywebview.api) await window.pywebview.api.terminate_app();
    else window.close();
  });

  // --- 3. BIG CAM / SMALL CAM ---
  btnCamToggleSize.addEventListener("click", () => {
    const isBig = rightCamPanel.classList.toggle("big");
    btnCamToggleSize.textContent = isBig ? "SMALL CAM" : "BIG CAM";
  });

  // --- 4. MICROPHONE (NATIVE SYSTEM VOICE LISTENER) ---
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
      window.DiabloGraphics.setAudio(false, 0);
      btnMic.textContent = "MIC: OFF";
      btnMic.classList.remove("active");
      subtitle.textContent = "Microphone OFF.";
      return;
    }

    micEnabled = true;
    btnMic.textContent = "MIC: ON";
    btnMic.classList.add("active");
    if (window.pywebview && window.pywebview.api) {
      window.pywebview.api.toggle_mic_voice(true);
    } else {
      fetch("http://127.0.0.1:8765/api/toggle_mic", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enable: true })
      }).catch(() => {});
    }
    subtitle.textContent = "Listening... speak naturally to Diablo.";
  }

  // --- 5. CAMERA & AIR CURSOR CONTROLS ---
  function updateCameraFeed(active) {
    if (active) {
      camWrapper.classList.add("cursor-active");
      camStatusText.textContent = "ONLINE";
      camStatusText.className = "status-online";
      camBadge.textContent = "AIR CURSOR ON";
      if (cursorFeed) {
        cursorFeed.src = "http://127.0.0.1:8765/cursor_feed?t=" + Date.now();
      }
    } else {
      camWrapper.classList.remove("cursor-active");
      if (cursorFeed) cursorFeed.src = "";
      camStatusText.textContent = "OFFLINE";
      camStatusText.className = "status-offline";
      camBadge.textContent = "CAMERA OFF";
      if (teleMode) teleMode.textContent = "STANDBY";
    }
  }

  async function toggleCamera() {
    const nextState = !cameraEnabled;
    cameraEnabled = nextState;
    cursorEnabled = nextState;

    if (nextState) {
      if (window.pywebview && window.pywebview.api) {
        await window.pywebview.api.toggle_camera(true);
      } else {
        fetch("http://127.0.0.1:8765/api/toggle_camera", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enable: true })
        }).catch(() => {});
      }
      btnHand.textContent = "CAM: ON";
      btnHand.classList.add("active");
      btnCursor.textContent = "CURSOR: ON";
      btnCursor.classList.add("active");
      if (teleMode) teleMode.textContent = "AIR CURSOR";
      updateCameraFeed(true);
      gestureGuide.innerHTML = `
        <p><b>POINTING FINGER:</b> Move Cursor to Any Corner</p>
        <p><b>THUMB + INDEX PINCH:</b> Left Click / Hold & Drag</p>
        <p><b>THUMB + MIDDLE PINCH:</b> Right Click</p>
        <p><b>2 FINGERS UP:</b> Scroll Up / Down</p>
        <p><b>CLOSED FIST:</b> Freeze / Lock Cursor</p>
      `;
      subtitle.textContent = "Air Cursor ON: Point your finger to move cursor.";
    } else {
      if (window.pywebview && window.pywebview.api) {
        await window.pywebview.api.toggle_camera(false);
      } else {
        fetch("http://127.0.0.1:8765/api/toggle_camera", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ enable: false })
        }).catch(() => {});
      }
      btnHand.textContent = "CAM: OFF";
      btnHand.classList.remove("active");
      btnCursor.textContent = "CURSOR: OFF";
      btnCursor.classList.remove("active");
      updateCameraFeed(false);
      gestureGuide.innerHTML = `
        <p><b>POINTING FINGER:</b> Move Cursor</p>
        <p><b>THUMB + INDEX PINCH:</b> Left Click</p>
        <p><b>THUMB + MIDDLE PINCH:</b> Right Click</p>
      `;
      subtitle.textContent = "Air Cursor OFF: Physical mouse restored.";
    }
  }

  async function toggleCursor() {
    await toggleCamera();
  }

  btnMic.addEventListener("click", toggleMic);
  btnHand.addEventListener("click", toggleCamera);
  btnCursor.addEventListener("click", toggleCamera);
  if (camPlaceholder) camPlaceholder.addEventListener("click", toggleCamera);

  cmdForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = cmdInput.value.trim();
    if (!text) return;
    cmdInput.value = "";
    subtitle.textContent = `YOU: ${text}`;

    if (window.pywebview && window.pywebview.api && window.pywebview.api.handle_command) {
      try {
        await window.pywebview.api.handle_command(text);
        return;
      } catch (err) {
        console.warn("pywebview handle_command failed, using fallback:", err);
      }
    }
    // Reliable HTTP fallback
    try {
      await fetch("http://127.0.0.1:8765/api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: text })
      });
    } catch (netErr) {
      console.warn("HTTP command delivery error:", netErr);
    }
  });

  // State sync loop: polls local server for live status and audio state
  setInterval(async () => {
    try {
      const res = await fetch("http://127.0.0.1:8765/api/state", { cache: "no-store" });
      if (res.ok) {
        const data = await res.json();
        if (data && data.subtitle && data.subtitle !== subtitle.textContent && !subtitle.textContent.startsWith("YOU:")) {
          subtitle.textContent = data.subtitle;
        }
        if (data && typeof data.is_speaking === "boolean") {
          window.DiabloGraphics.setAudio(data.is_speaking, data.is_speaking ? 0.65 : 0.0);
        }
      }
    } catch (e) {
      // Standby when server is starting
    }
  }, 350);

  window.diabloUI = {
    setSubtitle(msg) { subtitle.textContent = msg; },
    setSpeaking(active, level = 0.6) { window.DiabloGraphics.setAudio(active, level); },
    toggleCam() { toggleCamera(); },
    toggleCursor() { toggleCamera(); },
    toggleMic() { toggleMic(); }
  };
})();

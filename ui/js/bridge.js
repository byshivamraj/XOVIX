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
  let handEnabled = false;
  let cursorEnabled = false;
  let audioCtx = null;
  let analyser = null;
  let micStream = null;
  let lastSoundTime = 0;
  let mpCamera = null;
  let mpHands = null;
  let smoothedHands = [];
  let lastValidHandsTime = 0;
  let lastTwoHandTime = 0;
  let closedFistStreak = 0;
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

  // --- 4. MICROPHONE (VOICE COMMANDS + DEVIL FACE) ---
  async function toggleMic() {
    if (micEnabled) {
      micEnabled = false;
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.toggle_mic_voice(false);
      }
      if (micStream) micStream.getTracks().forEach((t) => t.stop());
      if (audioCtx) audioCtx.close();
      window.DiabloGraphics.setAudio(false, 0);
      btnMic.textContent = "MIC: OFF";
      btnMic.classList.remove("active");
      subtitle.textContent = "Microphone OFF.";
      return;
    }

    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      const source = audioCtx.createMediaStreamSource(micStream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);

      micEnabled = true;
      btnMic.textContent = "MIC: ON";
      btnMic.classList.add("active");
      if (window.pywebview && window.pywebview.api) {
        window.pywebview.api.toggle_mic_voice(true);
      }
      subtitle.textContent = "Listening... speak naturally to Diablo.";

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
      subtitle.textContent = "Microphone access denied.";
    }
  }

  // --- 5. BACKGROUND AIR CURSOR ---
  async function toggleCursor() {
    if (!cursorEnabled) {
      if (handEnabled) {
        stopSwordCam();
        await new Promise((r) => setTimeout(r, 350));
      }
      if (window.pywebview && window.pywebview.api) {
        const res = await window.pywebview.api.toggle_cursor(true);
        if (res && res.active === false) {
          subtitle.textContent = res.error || "Air Cursor could not start webcam.";
          return;
        }
      }
      cursorEnabled = true;
      btnCursor.textContent = "CURSOR: ON";
      btnCursor.classList.add("active");
      camWrapper.classList.add("cursor-active");
      camStatusText.textContent = "CURSOR LIVE";
      camStatusText.className = "status-online";
      camBadge.textContent = "AIR CURSOR ON";
      if (cursorFeed) {
        cursorFeed.src = "http://127.0.0.1:8765/cursor_feed?t=" + Date.now();
      }
      if (teleMode) teleMode.textContent = "AIR CURSOR";
      gestureGuide.innerHTML = `
        <p><b>HAND / INDEX:</b> Move Arrow Cursor smoothly</p>
        <p><b>THUMB + INDEX TOUCH:</b> Left Click / Hold Drag</p>
        <p><b>THUMB + MIDDLE TOUCH:</b> Right Click</p>
        <p><b>2 FINGERS UP:</b> Scroll Up / Down</p>
        <p><b>CLOSED FIST:</b> Lock / Freeze Cursor</p>
      `;
      subtitle.textContent = "Air Cursor ON (Works across desktop even when minimized).";
    } else {
      if (window.pywebview && window.pywebview.api) {
        await window.pywebview.api.toggle_cursor(false);
      }
      cursorEnabled = false;
      btnCursor.textContent = "CURSOR: OFF";
      btnCursor.classList.remove("active");
      camWrapper.classList.remove("cursor-active");
      camStatusText.textContent = "OFFLINE";
      camStatusText.className = "status-offline";
      camBadge.textContent = "CAMERA OFF";
      camOffTitle.textContent = "CAMERA IS OFF";
      camOffSub.textContent = "Click [ CAM: OFF ] or [ CURSOR: OFF ] to start.";
      if (cursorFeed) {
        cursorFeed.src = "";
      }
      if (teleMode) teleMode.textContent = "STANDBY";
      gestureGuide.innerHTML = `
        <p><b>1 HAND:</b> Swords copy your exact hand shape</p>
        <p><b>2 HANDS:</b> Water Flow mode — swirl freely</p>
        <p><b>CLOSED FIST:</b> Summon Diablo Devil Face</p>
      `;
      subtitle.textContent = "Air Cursor OFF.";
    }
  }

  // --- 6. STOP SWORD CAM ---
  function stopSwordCam() {
    handEnabled = false;
    if (mpCamera) {
      try { mpCamera.stop(); } catch (e) {}
      mpCamera = null;
    }
    if (mpHands) {
      try { mpHands.close(); } catch (e) {}
      mpHands = null;
    }
    if (videoEl.srcObject) {
      videoEl.srcObject.getTracks().forEach((t) => t.stop());
      videoEl.srcObject = null;
    }
    smoothedHands = [];
    lastValidHandsTime = 0;
    lastTwoHandTime = 0;
    closedFistStreak = 0;
    camWrapper.classList.remove("active");
    window.DiabloGraphics.setHands([], false, "STANDBY");
    btnHand.textContent = "CAM: OFF";
    btnHand.classList.remove("active");
  }

  // --- 7. SWORD HAND CAM (Accurate Single-Hand Mimic, 2-Hand Water Flow, Closed Fist) ---
  function isHandClosed(lm) {
    const wrist = lm[0];
    const palm = lm[9];
    const palmSize = Math.max(0.05, Math.hypot(palm.x - wrist.x, palm.y - wrist.y));
    const fingers = [
      [8, 6],   // Index tip & PIP
      [12, 10], // Middle tip & PIP
      [16, 14], // Ring tip & PIP
      [20, 18]  // Pinky tip & PIP
    ];
    let curledCount = 0;
    let indexCurled = false;
    let middleCurled = false;
    for (let i = 0; i < fingers.length; i++) {
      const [tipIdx, pipIdx] = fingers[i];
      const tipWrist = Math.hypot(lm[tipIdx].x - wrist.x, lm[tipIdx].y - wrist.y);
      const pipWrist = Math.hypot(lm[pipIdx].x - wrist.x, lm[pipIdx].y - wrist.y);
      const tipPalm = Math.hypot(lm[tipIdx].x - palm.x, lm[tipIdx].y - palm.y);
      const isCurled = (tipWrist < pipWrist * 1.03) || (tipPalm < palmSize * 0.56);
      if (isCurled) {
        curledCount++;
        if (i === 0) indexCurled = true;
        if (i === 1) middleCurled = true;
      }
    }
    return curledCount >= 4 || (curledCount >= 3 && indexCurled && middleCurled);
  }

  function smoothLandmarks(rawList) {
    const sorted = [...rawList].sort((a, b) => a[9].x - b[9].x);
    if (smoothedHands.length !== sorted.length) {
      smoothedHands = sorted.map((lm) => lm.map((pt) => ({ x: pt.x, y: pt.y, z: pt.z || 0 })));
      return smoothedHands;
    }
    const alpha = 0.52;
    smoothedHands = sorted.map((lm, hIdx) => {
      const prev = smoothedHands[hIdx];
      return lm.map((pt, k) => ({
        x: prev[k].x + (pt.x - prev[k].x) * alpha,
        y: prev[k].y + (pt.y - prev[k].y) * alpha,
        z: prev[k].z + ((pt.z || 0) - prev[k].z) * alpha
      }));
    });
    return smoothedHands;
  }

  async function toggleHandCam() {
    if (handEnabled) {
      stopSwordCam();
      camStatusText.textContent = "OFFLINE";
      camStatusText.className = "status-offline";
      camBadge.textContent = "CAMERA OFF";
      camOffTitle.textContent = "CAMERA IS OFF";
      camOffSub.textContent = "Click [ CAM: OFF ] or [ CURSOR: OFF ] to start.";
      if (teleMode) teleMode.textContent = "STANDBY";
      subtitle.textContent = "Sword Hand Cam OFF.";
      return;
    }

    if (cursorEnabled) {
      await toggleCursor();
      await new Promise((r) => setTimeout(r, 350));
    }

    if (typeof Hands === "undefined" || typeof Camera === "undefined") {
      subtitle.textContent = "MediaPipe scripts still loading... check internet & try again.";
      return;
    }

    mpHands = new Hands({
      locateFile: (file) => `https://cdn.jsdelivr.net/npm/@mediapipe/hands/${file}`
    });
    mpHands.setOptions({
      maxNumHands: 2,
      modelComplexity: 0,
      minDetectionConfidence: 0.60,
      minTrackingConfidence: 0.55
    });

    mpHands.onResults((res) => {
      if (!handEnabled) return;
      const now = performance.now();
      const rawList = res.multiHandLandmarks || [];

      if (rawList.length === 0) {
        // Hold last tracked hands across brief fast-motion drop frames (up to 380ms)
        if (smoothedHands.length > 0 && (now - lastValidHandsTime) < 380) {
          return;
        }
        smoothedHands = [];
        closedFistStreak = 0;
        window.DiabloGraphics.setHands([], false, "STANDBY");
        if (teleMode && !cursorEnabled) teleMode.textContent = "STANDBY";
        return;
      }

      const list = smoothLandmarks(rawList);
      lastValidHandsTime = now;

      const closedNow = list.some((lm) => isHandClosed(lm));
      closedFistStreak = closedNow ? (closedFistStreak + 1) : 0;

      if (closedFistStreak >= 2) {
        window.DiabloGraphics.setHands(list, true, "DEVIL FACE");
        if (teleMode) teleMode.textContent = "DEVIL FACE";
      } else if (list.length >= 2) {
        lastTwoHandTime = now;
        window.DiabloGraphics.setHands(list, false, "WATER FLOW");
        if (teleMode) teleMode.textContent = "WATER FLOW";
      } else if ((now - lastTwoHandTime) < 280) {
        // Keep Water Flow active cleanly if 2nd hand overlaps briefly
        window.DiabloGraphics.setHands(list, false, "WATER FLOW");
        if (teleMode) teleMode.textContent = "WATER FLOW";
      } else {
        window.DiabloGraphics.setHands(list, false, "HAND MIMIC");
        if (teleMode) teleMode.textContent = "HAND MIMIC";
      }
    });

    try {
      let isSendingFrame = false;
      mpCamera = new Camera(videoEl, {
        onFrame: async () => {
          if (!handEnabled || !mpHands || isSendingFrame) return;
          if (!videoEl.videoWidth || !videoEl.videoHeight) return;
          isSendingFrame = true;
          try {
            await mpHands.send({ image: videoEl });
          } catch (e) {
          } finally {
            isSendingFrame = false;
          }
        },
        width: 480,
        height: 360
      });
      await mpCamera.start();
      handEnabled = true;
      camWrapper.classList.add("active");
      camStatusText.textContent = "ONLINE";
      camStatusText.className = "status-online";
      camBadge.textContent = "CAMERA ON";
      btnHand.textContent = "CAM: ON";
      btnHand.classList.add("active");
      subtitle.textContent = "Sword Hand Cam ON. 1 Hand = Shape | 2 Hands = Water Flow | Fist = Devil Face.";
    } catch (err) {
      stopSwordCam();
      subtitle.textContent = "Webcam access denied or busy.";
    }
  }

  btnMic.addEventListener("click", toggleMic);
  btnHand.addEventListener("click", toggleHandCam);
  btnCursor.addEventListener("click", toggleCursor);

  cmdForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = cmdInput.value.trim();
    if (!text) return;
    cmdInput.value = "";
    subtitle.textContent = `YOU: ${text}`;

    if (window.pywebview && window.pywebview.api && window.pywebview.api.handle_command) {
      window.pywebview.api.handle_command(text).catch((err) => {
        console.warn("handle_command error:", err);
      });
    } else {
      fetch("http://127.0.0.1:8765/api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: text })
      }).catch((err) => console.warn("fallback command error:", err));
    }
  });

  window.diabloUI = {
    setSubtitle(msg) { subtitle.textContent = msg; },
    setSpeaking(active, level = 0.6) { window.DiabloGraphics.setAudio(active, level); },
    toggleCam() { toggleHandCam(); },
    toggleMic() { toggleMic(); }
  };
})();

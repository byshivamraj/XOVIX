(() => {
  /* =========================================================
     1. EASY CONFIG â€” Edit counts, blood drips, and face size
     ========================================================= */
  const CONFIG = {
    SWORD_COUNT: 600,
    IDLE_SHAPES: ["DIABLO_TEXT", "VORTEX", "SPHERE", "WINGS"],
    HAND_SCALE_X: 16,
    HAND_SCALE_Y: 11,
    HAND_SCALE_Z: 10,
    BLOOD_STREAKS: 14,
    BLOOD_DROPS: 18,
    FACE_SWORD_SCALE: 0.82
  };

  const HAND_BONES = [
    [0, 1], [1, 2], [2, 3], [3, 4],
    [0, 5], [5, 6], [6, 7], [7, 8],
    [5, 9], [9, 10], [10, 11], [11, 12],
    [9, 13], [13, 14], [14, 15], [15, 16],
    [13, 17], [17, 18], [18, 19], [19, 20],
    [0, 17],
    // Palm interior fill segments so 1-hand silhouette is solid & accurate
    [0, 9], [0, 13], [5, 13], [9, 17], [1, 9]
  ];

  /* =========================================================
     2. FAST DRIPPING BLOOD BACKGROUND (30 FPS, No Gradients)
     ========================================================= */
  const bloodCanvas = document.getElementById("blood-canvas");
  const bCtx = bloodCanvas.getContext("2d");

  function resizeBloodCanvas() {
    bloodCanvas.width = window.innerWidth;
    bloodCanvas.height = window.innerHeight;
  }
  resizeBloodCanvas();

  const bloodStreaks = Array.from({ length: CONFIG.BLOOD_STREAKS }, () => ({
    x: Math.random() * window.innerWidth,
    len: 40 + Math.random() * 160,
    width: 2 + Math.random() * 4.5,
    speed: 0.45 + Math.random() * 0.9,
    maxLen: 180 + Math.random() * 360,
    alpha: 0.25 + Math.random() * 0.35
  }));

  const bloodDrops = Array.from({ length: CONFIG.BLOOD_DROPS }, () => ({
    x: Math.random() * window.innerWidth,
    y: Math.random() * window.innerHeight,
    r: 1.5 + Math.random() * 2.8,
    vy: 2.2 + Math.random() * 3.5,
    alpha: 0.2 + Math.random() * 0.35
  }));

  let bloodFrame = 0;
  function renderBloodBackground() {
    bloodFrame++;
    if (bloodFrame % 3 !== 0) return; // Smooth 20 FPS background to keep foreground 60 FPS effortless

    const w = bloodCanvas.width;
    const h = bloodCanvas.height;
    bCtx.clearRect(0, 0, w, h);
    bCtx.lineCap = "round";

    for (let i = 0; i < bloodStreaks.length; i++) {
      const st = bloodStreaks[i];
      st.len += st.speed;
      if (st.len > st.maxLen) {
        st.len = 20 + Math.random() * 40;
        st.x = Math.random() * w;
      }
      bCtx.strokeStyle = `rgba(155, 8, 22, ${st.alpha})`;
      bCtx.lineWidth = st.width;
      bCtx.beginPath();
      bCtx.moveTo(st.x, -4);
      bCtx.lineTo(st.x, st.len);
      bCtx.stroke();

      bCtx.fillStyle = `rgba(195, 12, 30, ${st.alpha})`;
      bCtx.beginPath();
      bCtx.arc(st.x, st.len, st.width * 0.72, 0, Math.PI * 2);
      bCtx.fill();
    }

    for (let i = 0; i < bloodDrops.length; i++) {
      const d = bloodDrops[i];
      d.y += d.vy;
      if (d.y > h + 20) {
        d.y = -15;
        d.x = Math.random() * w;
      }
      bCtx.fillStyle = `rgba(180, 10, 26, ${d.alpha})`;
      bCtx.beginPath();
      bCtx.ellipse(d.x, d.y, d.r * 0.7, d.r * 1.7, 0, 0, Math.PI * 2);
      bCtx.fill();
    }
  }

  /* =========================================================
     3. HIGH-FPS THREE.JS SCENE & SWORD MESH
     ========================================================= */
  const canvas = document.getElementById("diablo-canvas");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(1); // Locked to 1 for buttery 60 FPS on integrated GPU
  renderer.setSize(window.innerWidth, window.innerHeight);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, 0.1, 200);
  camera.position.set(0, 0, 18);

  scene.add(new THREE.AmbientLight(0xffffff, 0.85));
  const keyLight = new THREE.DirectionalLight(0xffffff, 0.9);
  keyLight.position.set(6, 10, 14);
  scene.add(keyLight);
  const redRim = new THREE.DirectionalLight(0xff1a35, 0.5);
  redRim.position.set(-10, -6, -8);
  scene.add(redRim);

  function createSwordGeometry() {
    const verts = [];
    const pushTri = (a, b, c) => verts.push(...a, ...b, ...c);

    const tip = [0, 1.18, 0];
    const bL = [-0.072, 0.05, 0], bR = [0.072, 0.05, 0];
    const bF = [0, 0.05, 0.036], bB = [0, 0.05, -0.036];
    pushTri(bL, bF, tip); pushTri(bF, bR, tip);
    pushTri(bR, bB, tip); pushTri(bB, bL, tip);

    const gL = [-0.21, 0.03, 0], gR = [0.21, 0.03, 0];
    const gT = [0, 0.09, 0.025], gB = [0, -0.03, 0.025];
    const gTB = [0, 0.09, -0.025], gBB = [0, -0.03, -0.025];
    pushTri(gL, gB, gT); pushTri(gR, gT, gB);
    pushTri(gL, gTB, gBB); pushTri(gR, gBB, gTB);

    const pTip = [0, -0.32, 0];
    const hL = [-0.032, 0, 0], hR = [0.032, 0, 0];
    const hF = [0, 0, 0.022], hB = [0, 0, -0.022];
    pushTri(hL, pTip, hF); pushTri(hF, pTip, hR);
    pushTri(hR, pTip, hB); pushTri(hB, pTip, hL);

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(verts, 3));
    geo.computeVertexNormals();
    return geo;
  }

  // MeshLambertMaterial is 3x faster than MeshStandardMaterial while staying crisp
  const swordMat = new THREE.MeshLambertMaterial({
    color: 0xffffff,
    side: THREE.DoubleSide
  });

  const swordMesh = new THREE.InstancedMesh(createSwordGeometry(), swordMat, CONFIG.SWORD_COUNT);
  swordMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);

  // Creepy rotating geometric occult sigil ring in background (1 lightweight draw call)
  const sigilVerts = [];
  const pushSeg = (x1, y1, z1, x2, y2, z2) => sigilVerts.push(x1, y1, z1, x2, y2, z2);
  const segs = 36;
  for (let k = 0; k < segs; k++) {
    const a1 = (k / segs) * Math.PI * 2;
    const a2 = ((k + 1) / segs) * Math.PI * 2;
    pushSeg(Math.cos(a1) * 7.2, Math.sin(a1) * 7.2, -3.5, Math.cos(a2) * 7.2, Math.sin(a2) * 7.2, -3.5);
    if (k % 2 === 0) {
      pushSeg(Math.cos(a1) * 6.3, Math.sin(a1) * 6.3, -3.5, Math.cos(a1) * 7.6, Math.sin(a1) * 7.6, -3.5);
    }
  }
  for (let p = 0; p < 5; p++) {
    const a1 = (p * 2 / 5) * Math.PI * 2 - Math.PI * 0.5;
    const a2 = (((p + 2) % 5) * 2 / 5) * Math.PI * 2 - Math.PI * 0.5;
    pushSeg(Math.cos(a1) * 6.25, Math.sin(a1) * 6.25, -3.6, Math.cos(a2) * 6.25, Math.sin(a2) * 6.25, -3.6);
  }
  const sigilGeo = new THREE.BufferGeometry();
  sigilGeo.setAttribute("position", new THREE.Float32BufferAttribute(sigilVerts, 3));
  const sigilMat = new THREE.LineBasicMaterial({ color: 0xff1a35, transparent: true, opacity: 0.20 });
  const sigilRing = new THREE.LineSegments(sigilGeo, sigilMat);
  scene.add(sigilRing);

  const tmpColor = new THREE.Color(0xffffff);
  for (let i = 0; i < CONFIG.SWORD_COUNT; i++) {
    swordMesh.setColorAt(i, tmpColor);
  }
  scene.add(swordMesh);

  /* =========================================================
     4. GENERATE "DIABLO AI" TEXT POINTS & DEVIL FACE POINTS
     ========================================================= */
  function generateTextPoints(text, count) {
    const c = document.createElement("canvas");
    c.width = 600;
    c.height = 140;
    const ctx = c.getContext("2d");
    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#ffffff";
    ctx.font = "900 84px 'Cinzel Decorative', Georgia, serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, c.width / 2, c.height / 2);

    const img = ctx.getImageData(0, 0, c.width, c.height).data;
    const valid = [];
    for (let y = 0; y < c.height; y += 2) {
      for (let x = 0; x < c.width; x += 2) {
        if (img[(y * c.width + x) * 4] > 128) {
          valid.push([
            ((x / c.width) - 0.5) * 18.5,
            (0.5 - (y / c.height)) * 4.4
          ]);
        }
      }
    }

    const pts = [];
    for (let i = 0; i < count; i++) {
      const pick = valid[Math.floor((i / count) * valid.length)] || [0, 0];
      pts.push(new THREE.Vector3(pick[0], pick[1], (Math.random() - 0.5) * 0.4));
    }
    return pts;
  }

  const diabloTextPoints = generateTextPoints("DIABLO AI", CONFIG.SWORD_COUNT);

  const swords = [];
  for (let i = 0; i < CONFIG.SWORD_COUNT; i++) {
    // Spawn directly near the DIABLO AI text so it forms cleanly on startup
    const tp = diabloTextPoints[i];
    swords.push({
      pos: new THREE.Vector3(tp.x + (Math.random() - 0.5) * 2, tp.y + (Math.random() - 0.5) * 2, (Math.random() - 0.5) * 3),
      vel: new THREE.Vector3(),
      dir: new THREE.Vector3(0, 1, 0),
      phase: Math.random() * Math.PI * 2,
      speed: 0.6 + Math.random() * 1.2,
      baseScale: 0.36 + Math.random() * 0.55,
      scaleAmp: 0.18 + Math.random() * 0.3,
      randA: Math.random(),
      randB: Math.random(),
      randC: Math.random(),
      role: "MASK"
    });
  }

  const devilFacePoints = [];
  for (let i = 0; i < CONFIG.SWORD_COUNT; i++) {
    let x = 0, y = 0, z = 0, role = "MASK";
    const depthLayer = (Math.random() - 0.5) * 0.65;
    const ratio = i / CONFIG.SWORD_COUNT;

    if (ratio < 0.42) {
      const u = ((i * 137.5) % 360) * (Math.PI / 180);
      const v = (ratio / 0.42) * 2 - 1;
      const jawTaper = v < 0 ? 1 - Math.abs(v) * 0.45 : 1 - v * 0.1;
      const cheekBulge = Math.exp(-Math.pow((v - 0.05) * 3, 2)) * 0.85;
      const rX = (4.3 * Math.sqrt(Math.max(0.05, 1 - v * v * 0.85)) * jawTaper) + cheekBulge;
      x = Math.cos(u) * rX;
      y = v * 5.6;
      z = Math.abs(Math.sin(u)) * 2.8 + depthLayer;
      role = "MASK";
    } else if (ratio < 0.63) {
      const isRight = i % 2 === 0;
      const side = isRight ? 1 : -1;
      const t = (ratio - 0.42) / 0.21;
      const radius = (1 - t * 0.78) * 1.05;
      const twist = (i * 2.3) % (Math.PI * 2);
      x = side * (1.75 + t * 3.1 - Math.pow(t, 2.2) * 1.4) + Math.cos(twist) * radius;
      y = 3.5 + t * 4.5 + Math.sin(t * Math.PI) * 0.55;
      z = 1.2 - t * 1.3 + Math.sin(twist) * radius;
      role = "HORN";
    } else if (ratio < 0.75) {
      const isRight = i % 2 === 0;
      const side = isRight ? 1 : -1;
      const t = ((ratio - 0.63) / 0.12) * Math.PI * 2;
      const rx = 1.15 * Math.cos(t);
      const ry = 0.38 * Math.sin(t);
      const tilt = side * 0.42;
      x = side * 1.75 + rx * Math.cos(tilt) - ry * Math.sin(tilt);
      y = 1.3 + rx * Math.sin(tilt) + ry * Math.cos(tilt);
      z = 3.15 + depthLayer * 0.5;
      role = "EYE";
    } else if (ratio < 0.81) {
      const t = (ratio - 0.75) / 0.06;
      x = (Math.random() - 0.5) * (0.25 + t * 0.65);
      y = 1.15 - t * 2.1;
      z = 3.25 + (1 - Math.abs(t - 0.7)) * 0.55;
      role = "NOSE";
    } else {
      const isLower = i % 2 === 0;
      const t = ((ratio - 0.81) / 0.19) * 2 - 1;
      const grinCurve = Math.pow(t, 2) * 0.75;
      x = t * 2.35;
      y = -2.0 + grinCurve + (isLower ? -0.32 : 0.18) + (Math.random() - 0.5) * 0.25;
      z = 2.95 - Math.abs(t) * 0.55 + depthLayer * 0.4;
      role = isLower ? "JAW_LOWER" : "JAW_UPPER";
    }

    swords[i].role = role;
    devilFacePoints.push(new THREE.Vector3(x, y, z));
  }

  /* =========================================================
     5. ZERO-ALLOCATION FORMATIONS
     ========================================================= */
  const tempPos = new THREE.Vector3();
  const tempDir = new THREE.Vector3();
  const ptA = new THREE.Vector3();
  const ptB = new THREE.Vector3();
  const velNorm = new THREE.Vector3();
  const handCenters = [new THREE.Vector3(), new THREE.Vector3()];
  const prevHandCenters = [new THREE.Vector3(), new THREE.Vector3()];
  const handVelocities = [new THREE.Vector3(), new THREE.Vector3()];

  function landmarkToWorld(lm, out) {
    return out.set(
      (0.5 - lm.x) * CONFIG.HAND_SCALE_X,
      (0.5 - lm.y) * CONFIG.HAND_SCALE_Y,
      -lm.z * CONFIG.HAND_SCALE_Z
    );
  }

  const Formations = {
    DIABLO_TEXT(i, t) {
      const tp = diabloTextPoints[i];
      const s = swords[i];
      tempPos.set(
        tp.x + Math.sin(t * 1.5 + s.phase) * 0.04,
        tp.y + Math.cos(t * 1.4 + s.phase) * 0.04,
        tp.z
      );
      tempDir.set(0, 1, 0);
      return true; // has custom dir
    },

    HAND_MIMIC(i, t, state) {
      const hands = state.handsLandmarks;
      const handCount = hands.length;
      const half = CONFIG.SWORD_COUNT >> 1;
      const handIdx = handCount === 2 ? (i < half ? 0 : 1) : 0;
      const localIdx = handCount === 2 ? (i % half) : i;
      const lm = hands[handIdx];

      const boneIdx = localIdx % HAND_BONES.length;
      const bone = HAND_BONES[boneIdx];
      const s = swords[i];

      landmarkToWorld(lm[bone[0]], ptA);
      landmarkToWorld(lm[bone[1]], ptB);

      const isPalmFill = boneIdx >= 21;
      const spread = isPalmFill ? 0.22 : 0.11;
      tempPos.lerpVectors(ptA, ptB, s.randA);
      tempPos.x += (s.randB - 0.5) * spread;
      tempPos.y += (s.randC - 0.5) * spread;
      tempPos.z += Math.sin(t * 2 + s.phase) * 0.08;

      tempDir.subVectors(ptB, ptA);
      if (tempDir.lengthSq() > 0.0001) tempDir.normalize();
      else tempDir.set(0, 1, 0);
      return true;
    },

    DEVIL_FACE(i, t, state) {
      const s = swords[i];
      const fp = devilFacePoints[i];
      tempPos.copy(fp);
      if (s.role === "JAW_LOWER") tempPos.y -= state.audioLevel * 1.6;
      tempPos.x += Math.sin(t * 1.5 + s.phase) * 0.05;
      tempPos.y += Math.cos(t * 1.4 + s.phase) * 0.05;
      return false;
    },

    VORTEX(i, t, state) {
      const s = swords[i];
      const ratio = i / CONFIG.SWORD_COUNT;
      const arm = i % 5;
      const angle = ratio * Math.PI * 10 + t * (0.45 + s.randA * 0.4) + (arm * Math.PI * 2) / 5;
      const radius = 2.2 + ratio * 7.8;
      tempPos.set(
        state.mousePos.x * 0.5 + Math.cos(angle) * radius,
        state.mousePos.y * 0.5 + Math.sin(angle * 2 + t + s.phase) * 2.2 + (s.randB - 0.5) * 3.0,
        Math.sin(angle) * radius * 0.75
      );
      return false;
    },

    SPHERE(i, t, state) {
      const s = swords[i];
      const ratio = i / CONFIG.SWORD_COUNT;
      const phi = Math.acos(1 - 2 * ratio);
      const theta = Math.PI * (1 + Math.sqrt(5)) * i + t * (0.4 + s.randA * 0.3);
      const r = 3.6 + Math.sin(t * 2.2 + s.phase) * 0.55;
      tempPos.set(
        state.mousePos.x * 0.5 + r * Math.sin(phi) * Math.cos(theta),
        state.mousePos.y * 0.5 + r * Math.cos(phi),
        r * Math.sin(phi) * Math.sin(theta)
      );
      return false;
    },

    WINGS(i, t, state) {
      const s = swords[i];
      const side = i % 2 === 0 ? 1 : -1;
      const half = CONFIG.SWORD_COUNT >> 1;
      const u = (i % half) / half;
      const flap = Math.sin(t * 2.2 - u * 2.5) * 1.2;
      const span = 1.5 + u * 8.5;
      const height = Math.sin(u * Math.PI) * 5.2 - (1 - u) * 1.2 + (s.randB - 0.5) * 1.8;
      tempPos.set(
        state.mousePos.x * 0.5 + side * span,
        state.mousePos.y * 0.5 + height + flap * u,
        -u * 2.2 + Math.cos(t * 1.8 + s.phase) * 0.8
      );
      return false;
    },

    TWO_HAND_SQUARE(i, t, state) {
      const h0 = handCenters[0];
      const h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5;
      const cy = (h0.y + h1.y) * 0.5;
      const span = Math.max(2.8, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.88);
      const hw = span * 0.52;
      const hh = Math.max(1.7, span * 0.48);
      const hz = Math.max(1.3, span * 0.36);
      const tilt = Math.atan2(h1.y - h0.y, h1.x - h0.x) * 0.40;
      const cosT = Math.cos(tilt);
      const sinT = Math.sin(tilt);
      const s = swords[i];

      const frameCount = 192;
      if (i < frameCount) {
        const edges = [
          [[-1,-1,1],[1,-1,1]], [[1,-1,1],[1,1,1]], [[1,1,1],[-1,1,1]], [[-1,1,1],[-1,-1,1]],
          [[-1,-1,-1],[1,-1,-1]], [[1,-1,-1],[1,1,-1]], [[1,1,-1],[-1,1,-1]], [[-1,1,-1],[-1,-1,-1]],
          [[-1,-1,1],[-1,-1,-1]], [[1,-1,1],[1,-1,-1]], [[1,1,1],[1,1,-1]], [[-1,1,1],[-1,1,-1]]
        ];
        const e = edges[i % 12];
        const u = s.randA;
        const lx = (e[0][0] + (e[1][0] - e[0][0]) * u) * hw;
        const ly = (e[0][1] + (e[1][1] - e[0][1]) * u) * hh;
        const lz = (e[0][2] + (e[1][2] - e[0][2]) * u) * hz;
        const dx = (e[1][0] - e[0][0]) * hw;
        const dy = (e[1][1] - e[0][1]) * hh;
        const dz = (e[1][2] - e[0][2]) * hz;

        tempPos.set(
          cx + lx * cosT - ly * sinT + (s.randB - 0.5) * 0.08,
          cy + lx * sinT + ly * cosT + (s.randC - 0.5) * 0.08,
          lz + Math.sin(t * 2.0 + s.phase) * 0.06
        );
        tempDir.set(dx * cosT - dy * sinT, dx * sinT + dy * cosT, dz);
        if (tempDir.lengthSq() > 0.0001) tempDir.normalize();
        else tempDir.set(0, 1, 0);
        return true;
      }

      // Live sensed 3D Face model floating right inside the 2-Hand Square!
      const fPts = state.facePoints;
      if (fPts && fPts.length > 0) {
        const fp = fPts[(i - frameCount) % fPts.length];
        const faceScale = Math.min(hw, hh) * 1.45;
        const fx = fp[0] * faceScale;
        const fy = fp[1] * faceScale;
        const fz = fp[2] * faceScale * 1.35;
        tempPos.set(
          cx + fx * cosT - fy * sinT + (s.randB - 0.5) * 0.06,
          cy + fx * sinT + fy * cosT + (s.randC - 0.5) * 0.06,
          fz
        );
        tempDir.set(fp[0] * 0.35, fp[1] * 0.35, 1.0).normalize();
        return true;
      }

      // Standby rotating holographic bust/core inside cube if face isn't in view yet
      const innerIdx = i - frameCount;
      const ratio = innerIdx / Math.max(1, CONFIG.SWORD_COUNT - frameCount);
      const phi = Math.acos(1 - 2 * ratio);
      const theta = Math.PI * (1 + Math.sqrt(5)) * innerIdx + t * 1.5;
      const r = Math.min(hw, hh) * 0.58;
      tempPos.set(
        cx + r * Math.sin(phi) * Math.cos(theta) * 0.8,
        cy + r * Math.cos(phi) * 1.05,
        r * Math.sin(phi) * Math.sin(theta) * 0.7
      );
      tempDir.set(-Math.sin(theta), 0.25, Math.cos(theta)).normalize();
      return true;
    },

    TWO_HAND_SPHERE(i, t) {
      const s = swords[i];
      const h0 = handCenters[0];
      const h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5;
      const cy = (h0.y + h1.y) * 0.5;
      const radius = Math.max(1.4, Math.min(5.2, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.48));
      const ratio = i / CONFIG.SWORD_COUNT;
      const phi = Math.acos(1 - 2 * ratio);
      const theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 1.1;
      const pulse = radius + Math.sin(t * 3.0 + s.phase) * 0.14;
      const sx = pulse * Math.sin(phi) * Math.cos(theta);
      const sy = pulse * Math.cos(phi);
      const sz = pulse * Math.sin(phi) * Math.sin(theta);
      tempPos.set(cx + sx, cy + sy, sz);
      tempDir.set(-Math.sin(theta), 0.35, Math.cos(theta)).normalize();
      return true;
    },

    TWO_HAND_VORTEX(i, t) {
      const s = swords[i];
      const h0 = handCenters[0];
      const h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5;
      const cy = (h0.y + h1.y) * 0.5;
      const span = Math.max(2.2, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.72);
      const ratio = i / CONFIG.SWORD_COUNT;
      const angle = ratio * Math.PI * 14 + t * 2.8 + (i % 4) * (Math.PI * 0.5);
      const r = 0.6 + ratio * span * 0.65;
      tempPos.set(
        cx + Math.cos(angle) * r,
        cy + (ratio - 0.5) * span * 1.05 + Math.sin(t * 2.5 + s.phase) * 0.2,
        Math.sin(angle) * r * 0.85
      );
      tempDir.set(-Math.sin(angle), 0.45, Math.cos(angle)).normalize();
      return true;
    }
  };

  /* =========================================================
     6. MAIN ANIMATION LOOP & PUBLIC API
     ========================================================= */
  const state = {
    shape: "DIABLO_TEXT",     // Starts as "DIABLO AI" written in swords
    handMode: "MIMIC",
    forceFace: false,
    audioLevel: 0,
    voiceActive: false,
    handsLandmarks: [],
    handsClosed: false,
    gestureName: "STANDBY",
    facePoints: [],
    mousePos: new THREE.Vector3(0, 0, 0)
  };

  window.addEventListener("mousemove", (e) => {
    state.mousePos.set(
      ((e.clientX / window.innerWidth) * 2 - 1) * 6,
      (-(e.clientY / window.innerHeight) * 2 + 1) * 4,
      0
    );
  });

  window.addEventListener("resize", () => {
    resizeBloodCanvas();
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  const dummy = new THREE.Object3D();
  const upVec = new THREE.Vector3(0, 1, 0);
  const lookVec = new THREE.Vector3();
  const clock = new THREE.Clock();

  function getActiveMode() {
    // 1. Hand tracking takes top priority when hands are visible
    if (state.handsLandmarks && state.handsLandmarks.length > 0) {
      if (state.handsClosed) return "DEVIL_FACE";
      if (state.gestureName === "TWO HAND SQUARE") return "TWO_HAND_SQUARE";
      if (state.gestureName === "TWO HAND SPHERE") return "TWO_HAND_SPHERE";
      if (state.gestureName === "TWO HAND VORTEX") return "TWO_HAND_VORTEX";
      if (state.handsLandmarks.length >= 2 || state.gestureName === "WATER FLOW") return "WATER_FLOW";
      return "HAND_MIMIC";
    }
    // 2. Idle / no hands: voice speaking or manual trigger summons DEVIL_FACE
    if (state.voiceActive || state.forceFace) return "DEVIL_FACE";
    return state.shape;
  }

  let prevActiveHands = 0;

  function animate() {
    requestAnimationFrame(animate);
    const t = clock.getElapsedTime();

    renderBloodBackground();

    const activeHands = state.handsLandmarks.length;
    for (let h = 0; h < activeHands; h++) {
      landmarkToWorld(state.handsLandmarks[h][9], handCenters[h]);
      if (h >= prevActiveHands) {
        prevHandCenters[h].copy(handCenters[h]);
        handVelocities[h].set(0, 0, 0);
      } else {
        handVelocities[h].subVectors(handCenters[h], prevHandCenters[h]).clampLength(0, 1.6);
        prevHandCenters[h].copy(handCenters[h]);
      }
    }
    prevActiveHands = activeHands;

    const mode = getActiveMode();
    const formationFn = Formations[mode] || Formations.DIABLO_TEXT;

    if (sigilRing) {
      sigilRing.rotation.z = t * (state.voiceActive || mode === "DEVIL_FACE" ? 0.38 : 0.12);
      sigilMat.opacity = (state.voiceActive || mode === "DEVIL_FACE")
        ? 0.24 + state.audioLevel * 0.35
        : 0.14 + Math.sin(t * 1.4) * 0.04;
    }

    for (let i = 0; i < CONFIG.SWORD_COUNT; i++) {
      const s = swords[i];

      if (mode === "WATER_FLOW") {
        // Real liquid current simulation: traveling river waves + smooth fluid ripples + dual-hand splash wakes
        const wave1 = Math.sin(s.pos.x * 0.52 - t * 2.6 + s.pos.y * 0.25);
        const wave2 = Math.cos(s.pos.y * 0.62 + t * 2.1 - s.pos.x * 0.22);
        s.vel.x += (wave2 * 0.022) + Math.sin(t * 0.9 + s.pos.y * 0.35) * 0.014;
        s.vel.y += (wave1 * 0.024) + Math.cos(t * 1.1 + s.pos.x * 0.40) * 0.014;
        s.vel.z += Math.sin(s.pos.x * 0.45 + s.pos.y * 0.45 - t * 2.2) * 0.015;

        for (let h = 0; h < activeHands; h++) {
          const hc = handCenters[h];
          const hv = handVelocities[h];
          const dx = s.pos.x - hc.x;
          const dy = s.pos.y - hc.y;
          const dz = s.pos.z - hc.z;
          const distSq = dx * dx + dy * dy + dz * dz;

          if (distSq < 81.0) { // 9.0^2 generous fluid wake radius
            const dist = Math.sqrt(distSq) + 0.001;
            const influence = 1 - dist / 9.0;
            const swirlSign = h === 0 ? 1 : -1;
            const push = hv.length() * 0.14;
            // Liquid splash + curl swirl wake around moving palms
            s.vel.x += hv.x * influence * 0.46 + (-dy / dist) * swirlSign * influence * (0.065 + push * 0.3);
            s.vel.y += hv.y * influence * 0.46 + (dx / dist) * swirlSign * influence * (0.065 + push * 0.3);
            s.vel.z += Math.sin(dist * 1.4 - t * 4.0) * influence * 0.035;
          }
        }

        // Gentle river bridge stream pulling water smoothly between both hands
        if (activeHands >= 2) {
          const midX = (handCenters[0].x + handCenters[1].x) * 0.5;
          const midY = (handCenters[0].y + handCenters[1].y) * 0.5;
          s.vel.x += (midX - s.pos.x) * 0.0032;
          s.vel.y += (midY - s.pos.y) * 0.0036;
        }

        // Soft aquarium boundary containment
        if (s.pos.x > 8.5) s.vel.x -= (s.pos.x - 8.5) * 0.03;
        else if (s.pos.x < -8.5) s.vel.x -= (s.pos.x + 8.5) * 0.03;
        if (s.pos.y > 5.0) s.vel.y -= (s.pos.y - 5.0) * 0.035;
        else if (s.pos.y < -5.0) s.vel.y -= (s.pos.y + 5.0) * 0.035;
        s.vel.z -= s.pos.z * 0.008;

        s.vel.multiplyScalar(0.945);
        s.pos.add(s.vel);

        if (s.vel.lengthSq() > 0.0001) {
          velNorm.copy(s.vel).normalize();
          s.dir.lerp(velNorm, 0.28).normalize();
        }
      } else {
        const hasDir = formationFn(i, t, state);
        const lerpSpeed = mode.startsWith("TWO_HAND") ? 0.26 : mode === "HAND_MIMIC" ? 0.28 : mode === "DIABLO_TEXT" ? 0.14 : mode === "DEVIL_FACE" ? 0.12 : 0.06;
        s.vel.subVectors(tempPos, s.pos).multiplyScalar(lerpSpeed);
        s.pos.add(s.vel);

        if (hasDir) {
          s.dir.lerp(tempDir, 0.28).normalize();
        } else if (mode === "DEVIL_FACE") {
          lookVec.set(s.pos.x * 0.15, s.pos.y * 0.15, 7).sub(s.pos).normalize();
          s.dir.lerp(lookVec, 0.16).normalize();
        } else if (s.vel.lengthSq() > 0.0001) {
          velNorm.copy(s.vel).normalize();
          s.dir.lerp(velNorm, 0.14).normalize();
        }
      }

      let scale = s.baseScale + Math.sin(t * s.speed * 2.0 + s.phase) * s.scaleAmp;
      if (mode === "DIABLO_TEXT") scale = 0.34;
      else if (mode === "HAND_MIMIC") scale = 0.32 + s.randA * 0.16;
      else if (mode === "TWO_HAND_SQUARE" && i >= 192 && state.facePoints.length > 0) scale = 0.24 + s.randA * 0.08;
      else if (mode.startsWith("TWO_HAND")) scale = 0.32 + s.randA * 0.14;
      else if (mode === "WATER_FLOW") scale = 0.36 + s.randA * 0.24;
      else if (mode === "DEVIL_FACE") {
        scale = s.role === "HORN"
          ? CONFIG.FACE_SWORD_SCALE * 1.15
          : CONFIG.FACE_SWORD_SCALE + state.audioLevel * 0.25;
      }
      scale = Math.max(0.2, scale);

      dummy.position.copy(s.pos);
      dummy.quaternion.setFromUnitVectors(upVec, s.dir);
      dummy.scale.set(scale, scale * 1.12, scale);
      dummy.updateMatrix();
      swordMesh.setMatrixAt(i, dummy.matrix);

      // Black <-> White shift with movement
      const speed = s.vel.length();
      const brightness = mode === "DIABLO_TEXT"
        ? 0.78 + 0.22 * Math.sin(t * 2.5 + s.phase)
        : Math.min(1, Math.max(0.08, (0.5 + 0.5 * Math.sin(t * 2.2 + s.phase + speed * 7)) * 0.65 + Math.min(1, speed * 2.2) * 0.55));
      tmpColor.setRGB(brightness, brightness, brightness);
      swordMesh.setColorAt(i, tmpColor);
    }

    swordMesh.instanceMatrix.needsUpdate = true;
    if (swordMesh.instanceColor) swordMesh.instanceColor.needsUpdate = true;
    renderer.render(scene, camera);
  }

  animate();

  window.DiabloGraphics = {
    state,
    getActiveMode,
    toggleHandMode() {
      state.handMode = state.handMode === "MIMIC" ? "FLOW" : "MIMIC";
      return state.handMode;
    },
    cycleShape() {
      const idx = (CONFIG.IDLE_SHAPES.indexOf(state.shape) + 1) % CONFIG.IDLE_SHAPES.length;
      state.shape = CONFIG.IDLE_SHAPES[idx];
      return state.shape;
    },
    setShape(name) {
      if (CONFIG.IDLE_SHAPES.includes(name)) state.shape = name;
    },
    setForceFace(enabled) {
      state.forceFace = enabled;
    },
    setAudio(active, level = 0) {
      state.voiceActive = active;
      state.audioLevel = Math.min(1, Math.max(0, level));
    },
    setHands(landmarksList, closed, gestureName, facePoints) {
      state.handsLandmarks = landmarksList || [];
      state.handsClosed = closed;
      state.gestureName = gestureName || "STANDBY";
      state.facePoints = facePoints || [];
    }
  };
})();

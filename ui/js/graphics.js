(() => {
  const THEME_PALETTES = {
    xovix:   { c1: 0x38e8ff, c2: 0xc084fc, r1: [56, 232, 255], r2: [192, 132, 252], metal: 0x1a2840 },
    astra:   { c1: 0x00f0ff, c2: 0x3b82f6, r1: [0, 240, 255],  r2: [59, 130, 246],  metal: 0x0e2a46 },
    nexus:   { c1: 0xfde68a, c2: 0xf59e0b, r1: [253, 230, 138],r2: [245, 158, 11],  metal: 0x2c2414 },
    emerald: { c1: 0x2dd4bf, c2: 0x10b981, r1: [45, 212, 191], r2: [16, 185, 129],  metal: 0x0e2e26 },
    plasma:  { c1: 0x818cf8, c2: 0xf472b6, r1: [129, 140, 248],r2: [244, 114, 182], metal: 0x24143e },
  };

  let activeThemeKey = "xovix";
  let pal = THEME_PALETTES.xovix;

  const CONFIG = {
    SHARD_COUNT: 420,
    ORBIT_SPARKS: 220,
    IDLE_SHAPES: ["CORE", "XOVIX_TEXT", "GALAXY", "PRISM", "WINGS", "DNA_HELIX", "CROWN_HALO", "MATRIX_WAVE", "AEGIS_SHIELD", "SUPERNOVA"],
    HAND_SCALE_X: 16,
    HAND_SCALE_Y: 11,
    HAND_SCALE_Z: 10,
  };

  const HAND_BONES = [
    [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8],
    [5, 9], [9, 10], [10, 11], [11, 12], [9, 13], [13, 14], [14, 15], [15, 16],
    [13, 17], [17, 18], [18, 19], [19, 20], [0, 17], [0, 9], [0, 13], [5, 13], [9, 17], [1, 9],
  ];

  // --- DPR-SHARP ANIMATED VECTOR HUD BACKDROP (72-tick compass + radar sweep + PCB comets!) ---
  const bgCanvas = document.getElementById("neural-canvas");
  const bCtx = bgCanvas.getContext("2d");
  let bgW = 0, bgH = 0, bgDpr = 1;
  let traces = [], comets = [], shocks = [];

  function triggerPulse(strength = 1.0) {
    shocks.push({ r: 0.08, life: 1.0, spd: 0.022 + 0.01 * strength });
    if (shocks.length > 5) shocks.shift();
  }

  function buildTraces() {
    traces = []; comets = [];
    const cx = bgW * 0.5, cy = bgH * 0.455;
    const rad = Math.min(bgW, bgH) * 0.27;
    for (const side of [-1, 1]) {
      for (let i = -4; i <= 4; i++) {
        const yOff = i * 32 + (i % 2) * 7;
        const x0 = cx + side * (rad * 0.80);
        const x1 = cx + side * (rad * 1.48 + Math.abs(i) * 26);
        const x2 = x1 + side * (72 + Math.abs(i) * 22);
        const y2 = cy + yOff + (i === 0 ? 0 : (i > 0 ? 22 : -22));
        const x3 = side < 0 ? 0 : bgW;
        traces.push({ side, pts: [[x0, cy + yOff], [x1, cy + yOff], [x2, y2], [x3, y2]] });
        comets.push({ trace: traces.length - 1, u: Math.random(), spd: 0.005 + Math.random() * 0.007 });
      }
    }
    for (let i = -2; i <= 2; i++) {
      const xo = i * 38;
      traces.push({ side: i <= 0 ? -1 : 1, pts: [[cx + xo, cy - rad * 0.80], [cx + xo, cy - rad * 1.32], [cx + xo * 1.65, 0]] });
      comets.push({ trace: traces.length - 1, u: Math.random(), spd: 0.0045 + Math.random() * 0.005 });
    }
  }

  function resizeBg() {
    bgDpr = Math.min(window.devicePixelRatio || 1, 2.0);
    bgW = window.innerWidth; bgH = window.innerHeight;
    bgCanvas.width = Math.round(bgW * bgDpr);
    bgCanvas.height = Math.round(bgH * bgDpr);
    bCtx.setTransform(bgDpr, 0, 0, bgDpr, 0, 0);
    buildTraces();
  }
  resizeBg();

  function sampleTrace(tr, u) {
    const segs = tr.pts.length - 1;
    const f = Math.max(0, Math.min(1, u)) * segs;
    const idx = Math.min(segs - 1, Math.floor(f));
    const loc = f - idx;
    return [
      tr.pts[idx][0] + (tr.pts[idx + 1][0] - tr.pts[idx][0]) * loc,
      tr.pts[idx][1] + (tr.pts[idx + 1][1] - tr.pts[idx][1]) * loc,
    ];
  }

  function renderHudBackdrop(t) {
    bCtx.clearRect(0, 0, bgW, bgH);
    const c1 = `rgba(${pal.r1[0]},${pal.r1[1]},${pal.r1[2]},`;
    const c2 = `rgba(${pal.r2[0]},${pal.r2[1]},${pal.r2[2]},`;
    const cx = bgW * 0.5, cy = bgH * 0.455;
    const baseR = Math.min(bgW, bgH) * 0.305;

    // 1. Crisp PCB traces + glowing fading comet tails
    bCtx.lineWidth = 1.1;
    for (let i = 0; i < traces.length; i++) {
      const tr = traces[i];
      bCtx.strokeStyle = (tr.side < 0 ? c1 : c2) + "0.18)";
      bCtx.beginPath();
      bCtx.moveTo(tr.pts[0][0], tr.pts[0][1]);
      for (let k = 1; k < tr.pts.length; k++) bCtx.lineTo(tr.pts[k][0], tr.pts[k][1]);
      bCtx.stroke();
      // Endpoint glowing node dot
      bCtx.fillStyle = (tr.side < 0 ? c1 : c2) + "0.42)";
      bCtx.beginPath(); bCtx.arc(tr.pts[0][0], tr.pts[0][1], 2.2, 0, Math.PI * 2); bCtx.fill();
    }
    const speedBoost = state.voiceActive ? 2.2 : 1.0;
    for (let i = 0; i < comets.length; i++) {
      const cm = comets[i];
      cm.u = (cm.u + cm.spd * speedBoost) % 1.0;
      const tr = traces[cm.trace];
      const base = tr.side < 0 ? c1 : c2;
      for (let tail = 4; tail >= 0; tail--) {
        const pt = sampleTrace(tr, cm.u - tail * 0.018);
        const alpha = (1 - tail / 5) * 0.85;
        bCtx.fillStyle = base + alpha.toFixed(2) + ")";
        bCtx.beginPath(); bCtx.arc(pt[0], pt[1], tail === 0 ? 2.8 : 1.8 - tail * 0.25, 0, Math.PI * 2); bCtx.fill();
      }
    }

    // 2. Rotating 72-tick precision compass ring
    const tickRot = t * (state.voiceActive ? 0.28 : 0.08);
    bCtx.lineWidth = 1.0;
    for (let i = 0; i < 72; i++) {
      const a = (i / 72) * Math.PI * 2 + tickRot;
      const major = i % 6 === 0;
      const rIn = baseR * (major ? 1.05 : 1.075);
      const rOut = baseR * (major ? 1.13 : 1.11);
      const mixRight = Math.cos(a) > 0;
      bCtx.strokeStyle = (mixRight ? c2 : c1) + (major ? "0.52)" : "0.22)");
      bCtx.beginPath();
      bCtx.moveTo(cx + Math.cos(a) * rIn, cy + Math.sin(a) * rIn);
      bCtx.lineTo(cx + Math.cos(a) * rOut, cy + Math.sin(a) * rOut);
      bCtx.stroke();
    }

    // 3. Sweeping dual-tone neon HUD arcs + radar sweep wedge
    const rA = t * (state.voiceActive ? 0.85 : 0.30);
    bCtx.lineWidth = 2.0;
    bCtx.strokeStyle = c1 + "0.48)";
    bCtx.beginPath(); bCtx.arc(cx, cy, baseR, rA, rA + Math.PI * 0.62); bCtx.stroke();
    bCtx.strokeStyle = c2 + "0.52)";
    bCtx.beginPath(); bCtx.arc(cx, cy, baseR, rA + Math.PI, rA + Math.PI * 1.62); bCtx.stroke();

    bCtx.lineWidth = 1.25;
    bCtx.strokeStyle = c2 + "0.34)";
    bCtx.beginPath(); bCtx.arc(cx, cy, baseR * 1.18, -rA * 0.6, -rA * 0.6 + Math.PI * 0.45); bCtx.stroke();
    bCtx.strokeStyle = c1 + "0.34)";
    bCtx.beginPath(); bCtx.arc(cx, cy, baseR * 1.18, -rA * 0.6 + Math.PI, -rA * 0.6 + Math.PI * 1.45); bCtx.stroke();

    // Subtle sweeping radar arc glow
    const sweep = (t * 0.72) % (Math.PI * 2);
    bCtx.strokeStyle = c1 + "0.22)";
    bCtx.lineWidth = 18;
    bCtx.beginPath(); bCtx.arc(cx, cy, baseR * 0.94, sweep, sweep + 0.38); bCtx.stroke();

    // 4. Expanding kinetic shockwave rings (triggered on clicks, gestures, voice!)
    for (let i = shocks.length - 1; i >= 0; i--) {
      const sh = shocks[i];
      sh.r += sh.spd;
      sh.life -= 0.022;
      if (sh.life <= 0) { shocks.splice(i, 1); continue; }
      bCtx.lineWidth = 2.4 * sh.life;
      bCtx.strokeStyle = (i % 2 === 0 ? c1 : c2) + (sh.life * 0.72).toFixed(2) + ")";
      bCtx.beginPath(); bCtx.arc(cx, cy, sh.r * baseR * 2.2, 0, Math.PI * 2); bCtx.stroke();
    }

    // 5. Crisp minimal corner telemetry readout (right-bottom safe area)
    bCtx.font = "700 10px 'Consolas', 'Segoe UI', monospace";
    bCtx.fillStyle = c1 + "0.48)";
    bCtx.textAlign = "right";
    bCtx.fillText(`XOVIX CORE • ${getActiveMode()}`, bgW - 22, bgH - 22);
    bCtx.fillStyle = c2 + "0.45)";
    bCtx.fillText(state.voiceActive ? "AUDIO LOCK • ACTIVE" : (state.handsLandmarks.length ? `GESTURE • ${state.gestureName}` : "NEURAL LINK • READY"), bgW - 22, bgH - 36);
  }

  // --- THREE.JS SCENE: RAZOR-SHARP XOVIX 3D NEURAL 'X' CORE ---
  const canvas = document.getElementById("xovix-canvas");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2.0));
  renderer.setSize(window.innerWidth, window.innerHeight);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(44, window.innerWidth / window.innerHeight, 0.1, 220);
  camera.position.set(0, 0.2, 17.6);

  scene.add(new THREE.AmbientLight(0x283858, 0.95));
  const keyLight = new THREE.DirectionalLight(0xf5fbff, 1.85); keyLight.position.set(4, 10, 14); scene.add(keyLight);
  const rimLight = new THREE.DirectionalLight(0x99ccff, 0.9); rimLight.position.set(0, -6, -10); scene.add(rimLight);
  const leftLight = new THREE.PointLight(pal.c1, 6.0, 28); leftLight.position.set(-6.5, 2.2, 6.5); scene.add(leftLight);
  const rightLight = new THREE.PointLight(pal.c2, 6.0, 28); rightLight.position.set(6.5, -1.2, 6.5); scene.add(rightLight);
  const coreLight = new THREE.PointLight(pal.c1, 3.2, 14); coreLight.position.set(0, 0.3, 4.4); scene.add(coreLight);

  // Procedural radial glow CanvasTexture (zero external images, buttery bloom!)
  function makeGlowTex(innerHex, outerRgba) {
    const c = document.createElement("canvas"); c.width = c.height = 128;
    const ctx = c.getContext("2d");
    const g = ctx.createRadialGradient(64, 64, 2, 64, 64, 64);
    g.addColorStop(0, innerHex);
    g.addColorStop(0.28, outerRgba);
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, 128, 128);
    return new THREE.CanvasTexture(c);
  }
  const coreGlowTex = makeGlowTex("rgba(235,252,255,0.95)", "rgba(56,232,255,0.42)");
  const sparkTex = makeGlowTex("rgba(255,255,255,1)", "rgba(180,220,255,0.35)");

  // Metallic beveled 3D X wings framed by REAL luminous 3D TubeGeometry neon ribbons!
  const coreGroup = new THREE.Group();
  const metalMat = new THREE.MeshStandardMaterial({ color: pal.metal, metalness: 0.90, roughness: 0.18 });
  const cyanNeonMat = new THREE.MeshBasicMaterial({ color: pal.c1 });
  const violetNeonMat = new THREE.MeshBasicMaterial({ color: pal.c2 });
  const cyanGlassMat = new THREE.MeshBasicMaterial({ color: pal.c1, transparent: true, opacity: 0.65 });
  const violetGlassMat = new THREE.MeshBasicMaterial({ color: pal.c2, transparent: true, opacity: 0.65 });

  function addGlowingWing(pts2d, neonMat) {
    const sh = new THREE.Shape();
    sh.moveTo(pts2d[0][0], pts2d[0][1]);
    for (let i = 1; i < pts2d.length; i++) sh.lineTo(pts2d[i][0], pts2d[i][1]);
    sh.closePath();
    const geo = new THREE.ExtrudeGeometry(sh, { depth: 0.42, bevelEnabled: true, bevelThickness: 0.15, bevelSize: 0.12, bevelSegments: 2 });
    geo.translate(0, 0, -0.21);
    coreGroup.add(new THREE.Mesh(geo, metalMat));
    // Crisp closed 3D glowing tube outline on front bevel face (thick & razor-sharp!)
    const loopPts = pts2d.map((p) => new THREE.Vector3(p[0], p[1], 0.36));
    loopPts.push(loopPts[0].clone());
    const curve = new THREE.CatmullRomCurve3(loopPts, false, "catmullrom", 0.0);
    const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 36, 0.055, 6, false), neonMat);
    coreGroup.add(tube);
    // Crisp back highlight rim
    const backLoop = pts2d.map((p) => new THREE.Vector3(p[0], p[1], -0.35));
    backLoop.push(backLoop[0].clone());
    coreGroup.add(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(backLoop, false, "catmullrom", 0.0), 32, 0.036, 5, false), neonMat));
  }

  addGlowingWing([[-3.45, 3.15], [-1.92, 3.15], [-0.40, 0.74], [-1.22, 0.18]], cyanNeonMat);
  addGlowingWing([[-3.45, -3.15], [-1.92, -3.15], [-0.40, -0.74], [-1.22, -0.18]], cyanNeonMat);
  addGlowingWing([[3.45, 3.15], [1.92, 3.15], [0.40, 0.74], [1.22, 0.18]], violetNeonMat);
  addGlowingWing([[3.45, -3.15], [1.92, -3.15], [0.40, -0.74], [1.22, -0.18]], violetNeonMat);

  // Singularity core + bloom halo sprite
  const centerOrb = new THREE.Mesh(new THREE.OctahedronGeometry(0.54, 2), new THREE.MeshBasicMaterial({ color: 0xf0fcff }));
  const coreSprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: coreGlowTex, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true }));
  coreSprite.scale.set(4.8, 4.8, 1);
  coreGroup.add(centerOrb, coreSprite);

  // Triple counter-rotating gyro gimbal rings
  const innerRing1 = new THREE.Mesh(new THREE.TorusGeometry(1.42, 0.052, 10, 64), cyanNeonMat);
  const innerRing2 = new THREE.Mesh(new THREE.TorusGeometry(2.08, 0.038, 10, 72), violetNeonMat);
  innerRing2.rotation.set(1.05, 0.55, 0);
  const tiltOrbit = new THREE.Mesh(new THREE.TorusGeometry(3.88, 0.036, 10, 110), violetGlassMat);
  tiltOrbit.rotation.set(1.16, 0.48, -0.34);
  const outerGyro = new THREE.Mesh(new THREE.TorusGeometry(4.32, 0.024, 8, 120), cyanGlassMat);
  outerGyro.rotation.set(-0.92, 0.35, 0.40);
  coreGroup.add(innerRing1, innerRing2, tiltOrbit, outerGyro);

  // Sacred 12-node neural web behind the X
  const nodeGroup = new THREE.Group();
  const nodeGeo = new THREE.SphereGeometry(0.115, 12, 12);
  const nodePts = [];
  for (let i = 0; i < 12; i++) {
    const a = (i / 12) * Math.PI * 2, r = i % 2 === 0 ? 3.25 : 2.55;
    const x = Math.cos(a) * r, y = Math.sin(a) * r, z = -0.62;
    const nm = new THREE.Mesh(nodeGeo, (x < 0) ? cyanNeonMat : violetNeonMat);
    nm.position.set(x, y, z);
    const ns = new THREE.Sprite(new THREE.SpriteMaterial({ map: sparkTex, color: x < 0 ? pal.c1 : pal.c2, blending: THREE.AdditiveBlending, depthWrite: false, opacity: 0.72 }));
    ns.position.set(x, y, z); ns.scale.set(0.9, 0.9, 1);
    nodeGroup.add(nm, ns);
    nodePts.push(new THREE.Vector3(x, y, z));
  }
  const webVerts = [];
  for (let i = 0; i < nodePts.length; i++) {
    const a = nodePts[i], b = nodePts[(i + 1) % nodePts.length], c = nodePts[(i + 3) % nodePts.length];
    webVerts.push(a.x, a.y, a.z, b.x, b.y, b.z, a.x, a.y, a.z, c.x, c.y, c.z);
  }
  const webGeo = new THREE.BufferGeometry();
  webGeo.setAttribute("position", new THREE.Float32BufferAttribute(webVerts, 3));
  const webMat = new THREE.LineBasicMaterial({ color: pal.c1, transparent: true, opacity: 0.34 });
  nodeGroup.add(new THREE.LineSegments(webGeo, webMat));
  coreGroup.add(nodeGroup);

  // Additive swirling stardust particle orbit ring (220 sparks, 1 draw call!)
  const orbitPos = new Float32Array(CONFIG.ORBIT_SPARKS * 3);
  const orbitCol = new Float32Array(CONFIG.ORBIT_SPARKS * 3);
  const orbitMeta = [];
  for (let i = 0; i < CONFIG.ORBIT_SPARKS; i++) {
    orbitMeta.push({ a: Math.random() * Math.PI * 2, r: 3.35 + Math.random() * 1.45, spd: 0.4 + Math.random() * 0.65, yj: (Math.random() - 0.5) * 0.36 });
  }
  const orbitGeo = new THREE.BufferGeometry();
  orbitGeo.setAttribute("position", new THREE.BufferAttribute(orbitPos, 3));
  orbitGeo.setAttribute("color", new THREE.BufferAttribute(orbitCol, 3));
  const orbitPts = new THREE.Points(orbitGeo, new THREE.PointsMaterial({
    size: 0.30, map: sparkTex, vertexColors: true, transparent: true, opacity: 0.92, blending: THREE.AdditiveBlending, depthWrite: false,
  }));
  orbitPts.rotation.set(0.32, 0.25, -0.35);
  coreGroup.add(orbitPts);

  coreGroup.position.set(0, 0.45, 0);
  scene.add(coreGroup);

  // Crisp glowing diamond crystal energy shards (single InstancedMesh -> 60 FPS zero lag!)
  const shardGeo = new THREE.OctahedronGeometry(0.145, 0);
  shardGeo.scale(0.52, 2.05, 0.52);
  const shardMesh = new THREE.InstancedMesh(
    shardGeo,
    new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.94, blending: THREE.AdditiveBlending, depthWrite: false }),
    CONFIG.SHARD_COUNT
  );
  shardMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  const tmpColor = new THREE.Color(0xffffff);
  for (let i = 0; i < CONFIG.SHARD_COUNT; i++) shardMesh.setColorAt(i, tmpColor);
  scene.add(shardMesh);

  function generateTextPoints(text, count) {
    const c = document.createElement("canvas"); c.width = 640; c.height = 150;
    const ctx = c.getContext("2d"); ctx.fillStyle = "#000"; ctx.fillRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#fff"; ctx.font = "900 104px 'Orbitron', 'Segoe UI', sans-serif";
    ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(text, c.width / 2, c.height / 2);
    const img = ctx.getImageData(0, 0, c.width, c.height).data;
    const valid = [];
    for (let y = 0; y < c.height; y += 2)
      for (let x = 0; x < c.width; x += 2)
        if (img[(y * c.width + x) * 4] > 128) valid.push([((x / c.width) - 0.5) * 16.5, (0.5 - (y / c.height)) * 4.4 + 0.4]);
    return Array.from({ length: count }, (_, i) => {
      const p = valid[Math.floor((i / count) * valid.length)] || [0, 0];
      return new THREE.Vector3(p[0], p[1], (Math.random() - 0.5) * 0.45);
    });
  }
  const xovixTextPoints = generateTextPoints("XOVIX", CONFIG.SHARD_COUNT);

  const shards = Array.from({ length: CONFIG.SHARD_COUNT }, (_, i) => ({
    pos: new THREE.Vector3(Math.cos(i) * 7, Math.sin(i) * 5, (Math.random() - 0.5) * 4),
    vel: new THREE.Vector3(), dir: new THREE.Vector3(0, 1, 0),
    phase: Math.random() * Math.PI * 2, randA: Math.random(), randB: Math.random(), randC: Math.random(),
  }));

  const tempPos = new THREE.Vector3(), tempDir = new THREE.Vector3();
  const ptA = new THREE.Vector3(), ptB = new THREE.Vector3(), velNorm = new THREE.Vector3();
  const handCenters = [new THREE.Vector3(), new THREE.Vector3()];
  const prevHandCenters = [new THREE.Vector3(), new THREE.Vector3()];
  const handVelocities = [new THREE.Vector3(), new THREE.Vector3()];

  function landmarkToWorld(lm, out) {
    return out.set((lm.x - 0.5) * CONFIG.HAND_SCALE_X, (0.5 - lm.y) * CONFIG.HAND_SCALE_Y, -lm.z * CONFIG.HAND_SCALE_Z);
  }

  const Formations = {
    CORE(i, t) {
      const s = shards[i], ratio = i / CONFIG.SHARD_COUNT;
      if (i % 3 === 0) {
        const a = ratio * Math.PI * 2 + t * 0.68;
        const r = 4.65 + Math.sin(t * 2.2 + s.phase) * 0.28;
        tempPos.set(Math.cos(a) * r, Math.sin(a) * r * 0.36 + 0.45, Math.sin(a) * r * 0.85);
        tempDir.set(-Math.sin(a), Math.cos(a) * 0.35, 0.25).normalize();
      } else {
        const a = ratio * Math.PI * 2 - t * 0.28;
        const r = 5.65 + (i % 2) * 1.15 + Math.sin(t * 1.5 + s.phase) * 0.26;
        tempPos.set(Math.cos(a) * r, Math.sin(a) * r * 0.90 + 0.45, -1.4 + Math.cos(a * 3 + t) * 0.85);
        tempDir.set(-Math.sin(a), Math.cos(a), 0.1).normalize();
      }
      return true;
    },
    XOVIX_TEXT(i, t) {
      const tp = xovixTextPoints[i], s = shards[i];
      tempPos.set(tp.x + Math.sin(t * 1.6 + s.phase) * 0.04, tp.y + Math.cos(t * 1.5 + s.phase) * 0.04, tp.z);
      tempDir.set(0, 1, 0); return true;
    },
    HAND_MIMIC(i, t, state) {
      const hands = state.handsLandmarks, half = CONFIG.SHARD_COUNT >> 1;
      const lm = hands[hands.length === 2 ? (i < half ? 0 : 1) : 0];
      const boneIdx = (hands.length === 2 ? i % half : i) % HAND_BONES.length;
      const bone = HAND_BONES[boneIdx], s = shards[i];
      landmarkToWorld(lm[bone[0]], ptA); landmarkToWorld(lm[bone[1]], ptB);
      tempPos.lerpVectors(ptA, ptB, s.randA);
      tempPos.x += (s.randB - 0.5) * 0.14; tempPos.y += (s.randC - 0.5) * 0.14;
      tempDir.subVectors(ptB, ptA);
      if (tempDir.lengthSq() > 0.0001) tempDir.normalize(); else tempDir.set(0, 1, 0);
      return true;
    },
    GALAXY(i, t, state) {
      const s = shards[i], arm = i % 3, ratio = i / CONFIG.SHARD_COUNT;
      const r = 0.7 + ratio * 7.4, a = ratio * Math.PI * 6 + (arm * Math.PI * 2) / 3 + t * 0.8;
      tempPos.set(state.mousePos.x * 0.9 + Math.cos(a) * r, state.mousePos.y * 0.6 + Math.sin(a) * r * 0.52 + 0.4, Math.sin(a) * r * 0.65 + (s.randA - 0.5) * 0.6);
      tempDir.set(-Math.sin(a), Math.cos(a) * 0.5, 0.3).normalize(); return true;
    },
    PRISM(i, t) {
      const s = shards[i], edges = [[1,0,0],[0,1,0],[-1,0,0],[0,-1,0],[0,0,1],[0,0,-1]];
      const pairs = [[0,1],[1,2],[2,3],[3,0],[0,4],[1,4],[2,4],[3,4],[0,5],[1,5],[2,5],[3,5]];
      const e = pairs[i % pairs.length], a = edges[e[0]], b = edges[e[1]], u = s.randA;
      const rx = (a[0] + (b[0] - a[0]) * u) * 4.4, ry = (a[1] + (b[1] - a[1]) * u) * 4.4, rz = (a[2] + (b[2] - a[2]) * u) * 4.4;
      const cs = Math.cos(t * 0.95), sn = Math.sin(t * 0.95);
      tempPos.set(rx * cs - rz * sn, ry * 0.92 + Math.sin(t * 1.4 + s.phase) * 0.14 + 0.4, rx * sn + rz * cs);
      tempDir.set(Math.cos(t + i), Math.sin(t + i), 0.3).normalize(); return true;
    },
    PRISM_CORE(i, t) { return Formations.PRISM(i, t * 1.4); },
    WINGS(i, t) {
      const side = i % 2 === 0 ? 1 : -1, half = CONFIG.SHARD_COUNT >> 1;
      const u = (i % half) / half, flap = Math.sin(t * 2.5 - u * 2.2) * 1.4;
      tempPos.set(side * (1.4 + u * 8.6), Math.sin(u * Math.PI) * 5.2 - (1 - u) * 1.1 + flap * u + 0.25, -u * 2.0);
      return false;
    },
    DNA_HELIX(i, t) {
      const ratio = i / CONFIG.SHARD_COUNT, y = (ratio - 0.5) * 10.4 + 0.2, a = ratio * Math.PI * 5 + t * 2.0;
      if (i % 6 === 0) { const u = (shards[i].randA - 0.5) * 2; tempPos.set(Math.cos(a) * 2.8 * u, y, Math.sin(a) * 2.8 * u); tempDir.set(Math.cos(a), 0, Math.sin(a)).normalize(); }
      else { const st = i % 2 ? 0 : Math.PI; tempPos.set(Math.cos(a + st) * 2.9, y, Math.sin(a + st) * 2.9); tempDir.set(-Math.sin(a + st), 0.7, Math.cos(a + st)).normalize(); }
      return true;
    },
    CROWN_HALO(i, t) {
      const a = (i / CONFIG.SHARD_COUNT) * Math.PI * 2 + t * 0.85;
      if (i % 4 === 0) { tempPos.set(Math.cos(a) * 4.5, Math.abs(Math.sin(a * 4)) * 2.7 + 0.1, Math.sin(a) * 2.3); tempDir.set(0, 1, 0); }
      else { const r = 4.7 + (i % 2) * 0.55; tempPos.set(Math.cos(a) * r, Math.sin(a * 2 + t) * 0.25 - 0.2, Math.sin(a) * 2.5); tempDir.set(-Math.sin(a), 0.15, Math.cos(a)).normalize(); }
      return true;
    },
    MATRIX_WAVE(i, t) {
      const gx = (i % 21) - 10, gz = Math.floor(i / 21) - 9.5;
      const dist = Math.hypot(gx, gz);
      tempPos.set(gx * 0.76, Math.sin(dist * 0.7 - t * 3.4) * 1.7 + 0.25, gz * 0.54);
      tempDir.set(0, 1, Math.cos(dist * 0.7 - t * 3.4) * 0.4).normalize(); return true;
    },
    AEGIS_SHIELD(i, t) {
      const ring = i % 3, a = (i / CONFIG.SHARD_COUNT) * Math.PI * 2 + t * (ring === 1 ? -1.05 : 0.8);
      const r = (ring === 0 ? 2.2 : ring === 1 ? 3.85 : 5.45) + Math.sin(a * 6 + t) * 0.36;
      tempPos.set(Math.cos(a) * r, Math.sin(a) * r + 0.35, (ring - 1) * 0.9);
      tempDir.set(Math.cos(a), Math.sin(a), 0.2).normalize(); return true;
    },
    SUPERNOVA(i, t) {
      const s = shards[i], phi = Math.acos(1 - 2 * (i / CONFIG.SHARD_COUNT)), theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 0.95;
      const pulse = 3.2 + Math.abs(Math.sin(t * 2.8 + s.phase * 0.3)) * 4.6;
      tempPos.set(pulse * Math.sin(phi) * Math.cos(theta), pulse * Math.cos(phi) + 0.35, pulse * Math.sin(phi) * Math.sin(theta));
      tempDir.copy(tempPos).normalize(); return true;
    },
    TWO_HAND_SQUARE(i, t, state) {
      const h0 = handCenters[0], h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5, cy = (h0.y + h1.y) * 0.5;
      const span = Math.max(2.8, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.88);
      const hw = span * 0.52, hh = Math.max(1.7, span * 0.48), hz = Math.max(1.3, span * 0.36);
      const s = shards[i];
      if (i < 168) {
        const edges = [[[-1,-1,1],[1,-1,1]],[[1,-1,1],[1,1,1]],[[1,1,1],[-1,1,1]],[[-1,1,1],[-1,-1,1]],[[-1,-1,-1],[1,-1,-1]],[[1,-1,-1],[1,1,-1]],[[1,1,-1],[-1,1,-1]],[[-1,1,-1],[-1,-1,-1]],[[-1,-1,1],[-1,-1,-1]],[[1,-1,1],[1,-1,-1]],[[1,1,1],[1,1,-1]],[[-1,1,1],[-1,1,-1]]];
        const e = edges[i % 12], u = s.randA;
        tempPos.set(cx + (e[0][0] + (e[1][0] - e[0][0]) * u) * hw, cy + (e[0][1] + (e[1][1] - e[0][1]) * u) * hh, (e[0][2] + (e[1][2] - e[0][2]) * u) * hz);
        tempDir.set(e[1][0] - e[0][0], e[1][1] - e[0][1], e[1][2] - e[0][2]).normalize(); return true;
      }
      const fPts = state.facePoints;
      if (fPts && fPts.length > 0) {
        const fp = fPts[(i - 168) % fPts.length], sc = Math.min(hw, hh) * 1.4;
        tempPos.set(cx + fp[0] * sc, cy + fp[1] * sc, fp[2] * sc * 1.3);
        tempDir.set(fp[0] * 0.35, fp[1] * 0.35, 1.0).normalize(); return true;
      }
      const ratio = (i - 168) / Math.max(1, CONFIG.SHARD_COUNT - 168), phi = Math.acos(1 - 2 * ratio), theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 1.5;
      const r = Math.min(hw, hh) * 0.58;
      tempPos.set(cx + r * Math.sin(phi) * Math.cos(theta), cy + r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
      tempDir.set(-Math.sin(theta), 0.25, Math.cos(theta)).normalize(); return true;
    },
    TWO_HAND_SPHERE(i, t) {
      const h0 = handCenters[0], h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5, cy = (h0.y + h1.y) * 0.5;
      const r = Math.max(1.5, Math.min(5.5, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.50));
      const ratio = i / CONFIG.SHARD_COUNT, phi = Math.acos(1 - 2 * ratio), theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 1.35;
      tempPos.set(cx + r * Math.sin(phi) * Math.cos(theta), cy + r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
      tempDir.set(-Math.sin(theta), 0.3, Math.cos(theta)).normalize(); return true;
    },
    TWO_HAND_VORTEX(i, t) {
      const h0 = handCenters[0], h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5, cy = (h0.y + h1.y) * 0.5;
      const span = Math.max(2.2, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.72);
      const ratio = i / CONFIG.SHARD_COUNT, a = ratio * Math.PI * 14 + t * 3.0 + (i % 4) * Math.PI * 0.5;
      const r = 0.6 + ratio * span * 0.68;
      tempPos.set(cx + Math.cos(a) * r, cy + (ratio - 0.5) * span, Math.sin(a) * r * 0.85);
      tempDir.set(-Math.sin(a), 0.45, Math.cos(a)).normalize(); return true;
    },
  };

  const state = {
    shape: "CORE",
    audioLevel: 0,
    voiceActive: false,
    handsLandmarks: [],
    handsClosed: false,
    gestureName: "STANDBY",
    facePoints: [],
    mousePos: new THREE.Vector3(0, 0, 0),
  };

  window.addEventListener("mousemove", (e) => {
    state.mousePos.set((e.clientX / window.innerWidth) * 2 - 1, -(e.clientY / window.innerHeight) * 2 + 1, 0);
  });
  window.addEventListener("resize", () => {
    resizeBg();
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2.0));
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  const dummy = new THREE.Object3D(), upVec = new THREE.Vector3(0, 1, 0), clock = new THREE.Clock();
  let prevHands = 0, lastGesture = "STANDBY";

  function getActiveMode() {
    if (state.handsLandmarks && state.handsLandmarks.length > 0) {
      const g = state.gestureName;
      if (state.handsClosed || g === "XOVIX CORE") return "CORE";
      if (g === "SUPERNOVA") return "SUPERNOVA";
      if (["TWO HAND SQUARE", "TWO HAND SPHERE", "TWO HAND VORTEX", "DNA HELIX", "CROWN HALO", "MATRIX WAVE", "AEGIS SHIELD", "PRISM CORE", "GALAXY"].includes(g)) return g.replace(/ /g, "_");
      if (state.handsLandmarks.length >= 2 || g === "ENERGY FLOW") return "ENERGY_FLOW";
      return "HAND_MIMIC";
    }
    if (state.voiceActive) return "CORE";
    return state.shape;
  }

  function animate() {
    requestAnimationFrame(animate);
    if (document.hidden) return;
    const t = clock.getElapsedTime();
    renderHudBackdrop(t);

    const activeHands = state.handsLandmarks.length;
    for (let h = 0; h < activeHands; h++) {
      landmarkToWorld(state.handsLandmarks[h][9], handCenters[h]);
      if (h >= prevHands) { prevHandCenters[h].copy(handCenters[h]); handVelocities[h].set(0, 0, 0); }
      else { handVelocities[h].subVectors(handCenters[h], prevHandCenters[h]).clampLength(0, 1.5); prevHandCenters[h].copy(handCenters[h]); }
    }
    prevHands = activeHands;
    if (state.gestureName !== lastGesture && state.gestureName !== "STANDBY") {
      lastGesture = state.gestureName;
      triggerPulse(0.9);
    }

    const mode = getActiveMode();
    const showCore = mode === "CORE";
    const targetScale = showCore ? (1.02 + (state.voiceActive ? 0.10 * (0.5 + state.audioLevel) : 0.0)) : 0.001;
    const curS = coreGroup.scale.x + (targetScale - coreGroup.scale.x) * 0.16;
    coreGroup.scale.set(curS, curS, curS);
    coreGroup.visible = curS > 0.03;

    if (coreGroup.visible) {
      const gazeX = activeHands ? (handCenters[0].x / 8) : state.mousePos.x;
      const gazeY = activeHands ? (handCenters[0].y / 5) : state.mousePos.y;
      coreGroup.rotation.y += (gazeX * 0.36 - coreGroup.rotation.y) * 0.09;
      coreGroup.rotation.x += (-gazeY * 0.22 + Math.sin(t * 1.1) * 0.045 - coreGroup.rotation.x) * 0.09;
      coreGroup.position.y = 0.45 + Math.sin(t * 1.6) * 0.15;

      const spinMul = state.voiceActive ? 2.6 : 1.15;
      innerRing1.rotation.z = t * 0.72 * spinMul;
      innerRing2.rotation.z = -t * 0.56 * spinMul;
      tiltOrbit.rotation.z = -0.34 + t * 0.46 * spinMul;
      outerGyro.rotation.z = 0.40 - t * 0.32 * spinMul;
      nodeGroup.rotation.z = -t * 0.18 * spinMul;

      const orbPulse = 0.94 + (state.voiceActive ? (0.38 + state.audioLevel * 0.5) * Math.abs(Math.sin(t * 15)) : 0.14 * Math.sin(t * 3.0));
      centerOrb.scale.setScalar(orbPulse);
      coreSprite.scale.setScalar(4.6 + orbPulse * 1.1);
      coreLight.intensity = state.voiceActive ? 4.8 + state.audioLevel * 3.0 : 2.8 + Math.sin(t * 2.6) * 0.5;

      // Update swirling stardust orbit particles
      const op = orbitGeo.attributes.position.array;
      const oc = orbitGeo.attributes.color.array;
      const r1 = pal.r1, r2 = pal.r2;
      for (let i = 0; i < CONFIG.ORBIT_SPARKS; i++) {
        const m = orbitMeta[i];
        m.a += 0.008 * m.spd * spinMul;
        const x = Math.cos(m.a) * m.r;
        const y = Math.sin(m.a) * m.r * 0.44 + m.yj * Math.sin(t * 2 + i);
        const z = Math.sin(m.a) * m.r * 0.76;
        op[i * 3] = x; op[i * 3 + 1] = y; op[i * 3 + 2] = z;
        const mix = Math.max(0, Math.min(1, (x + 4.5) / 9.0));
        oc[i * 3] = (r1[0] * (1 - mix) + r2[0] * mix) / 255;
        oc[i * 3 + 1] = (r1[1] * (1 - mix) + r2[1] * mix) / 255;
        oc[i * 3 + 2] = (r1[2] * (1 - mix) + r2[2] * mix) / 255;
      }
      orbitGeo.attributes.position.needsUpdate = true;
      orbitGeo.attributes.color.needsUpdate = true;
    }

    const formationFn = Formations[mode] || Formations.CORE;
    const r1 = pal.r1, r2 = pal.r2;
    for (let i = 0; i < CONFIG.SHARD_COUNT; i++) {
      const s = shards[i];
      if (mode === "ENERGY_FLOW") {
        s.vel.x += Math.cos(s.pos.y * 0.6 + t * 2.4) * 0.026;
        s.vel.y += Math.sin(s.pos.x * 0.5 - t * 2.8) * 0.028;
        for (let h = 0; h < activeHands; h++) {
          const hc = handCenters[h], hv = handVelocities[h];
          const dx = s.pos.x - hc.x, dy = s.pos.y - hc.y, d2 = dx * dx + dy * dy;
          if (d2 < 80) {
            const dist = Math.sqrt(d2) + 0.01, inf = 1 - dist / 8.9;
            s.vel.x += hv.x * inf * 0.48 + (-dy / dist) * (h === 0 ? 1 : -1) * inf * 0.075;
            s.vel.y += hv.y * inf * 0.48 + (dx / dist) * (h === 0 ? 1 : -1) * inf * 0.075;
          }
        }
        if (s.pos.x > 8.6) s.vel.x -= (s.pos.x - 8.6) * 0.03; else if (s.pos.x < -8.6) s.vel.x -= (s.pos.x + 8.6) * 0.03;
        if (s.pos.y > 5.1) s.vel.y -= (s.pos.y - 5.1) * 0.03; else if (s.pos.y < -5.1) s.vel.y -= (s.pos.y + 5.1) * 0.03;
        s.vel.multiplyScalar(0.945); s.pos.add(s.vel);
        if (s.vel.lengthSq() > 0.0001) { velNorm.copy(s.vel).normalize(); s.dir.lerp(velNorm, 0.30).normalize(); }
      } else {
        const hasDir = formationFn(i, t, state);
        const lerp = (mode.startsWith("TWO_HAND") || mode === "HAND_MIMIC") ? 0.30 : 0.14;
        s.vel.subVectors(tempPos, s.pos).multiplyScalar(lerp);
        s.pos.add(s.vel);
        if (hasDir) s.dir.lerp(tempDir, 0.30).normalize();
        else if (s.vel.lengthSq() > 0.0001) { velNorm.copy(s.vel).normalize(); s.dir.lerp(velNorm, 0.20).normalize(); }
      }

      const scale = mode === "CORE" ? 0.50 + s.randA * 0.24 : (mode === "TWO_HAND_SQUARE" && i >= 168 && state.facePoints.length ? 0.40 : 0.60 + s.randA * 0.26);
      dummy.position.copy(s.pos); dummy.quaternion.setFromUnitVectors(upVec, s.dir);
      dummy.scale.set(scale, scale, scale); dummy.updateMatrix();
      shardMesh.setMatrixAt(i, dummy.matrix);

      const mix = Math.max(0, Math.min(1, (s.pos.x + 6.5) / 13.0));
      const b = 0.72 + 0.28 * Math.sin(t * 2.8 + s.phase);
      tmpColor.setRGB(
        ((r1[0] * (1 - mix) + r2[0] * mix) / 255) * b,
        ((r1[1] * (1 - mix) + r2[1] * mix) / 255) * b,
        ((r1[2] * (1 - mix) + r2[2] * mix) / 255) * b
      );
      shardMesh.setColorAt(i, tmpColor);
    }
    shardMesh.instanceMatrix.needsUpdate = true;
    if (shardMesh.instanceColor) shardMesh.instanceColor.needsUpdate = true;
    renderer.render(scene, camera);
  }
  animate();

  window.XovixGraphics = {
    state,
    getActiveMode,
    pulse: triggerPulse,
    setTheme(name) {
      activeThemeKey = THEME_PALETTES[name] ? name : "xovix";
      pal = THEME_PALETTES[activeThemeKey];
      cyanNeonMat.color.setHex(pal.c1);
      violetNeonMat.color.setHex(pal.c2);
      cyanGlassMat.color.setHex(pal.c1);
      violetGlassMat.color.setHex(pal.c2);
      webMat.color.setHex(pal.c1);
      metalMat.color.setHex(pal.metal);
      leftLight.color.setHex(pal.c1);
      rightLight.color.setHex(pal.c2);
      coreLight.color.setHex(pal.c1);
      triggerPulse(1.0);
    },
    setShape(name) { if (CONFIG.IDLE_SHAPES.includes(name)) { state.shape = name; triggerPulse(1.1); } },
    setAudio(active, level = 0) {
      state.voiceActive = !!active; state.audioLevel = Math.min(1, Math.max(0, level));
      const eq = document.getElementById("top-eq");
      if (eq) eq.classList.toggle("active", !!active);
    },
    setHands(lm, closed, gestureName, facePoints) {
      state.handsLandmarks = lm || []; state.handsClosed = !!closed;
      state.gestureName = gestureName || "STANDBY"; state.facePoints = facePoints || [];
    },
  };
})();

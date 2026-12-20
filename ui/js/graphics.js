(() => {
  const THEME_PALETTES = {
    abyss:    { main: 0xff1a35, soft: [255, 112, 130], bgDrop: "rgba(195,12,30,", bone: 0x3b3330 },
    cyber:    { main: 0x00e5ff, soft: [179, 136, 255], bgDrop: "rgba(0,210,255,", bone: 0x2d3842 },
    obsidian: { main: 0xffd166, soft: [255, 232, 163], bgDrop: "rgba(255,215,110,", bone: 0x3c372c },
    emerald:  { main: 0x00ff88, soft: [128, 255, 190], bgDrop: "rgba(0,255,140,", bone: 0x2c3a32 },
    inferno:  { main: 0xff6d00, soft: [255, 209, 128], bgDrop: "rgba(255,120,20,", bone: 0x3f3028 },
  };

  let activeThemeKey = "abyss";
  let activePalette = THEME_PALETTES.abyss;

  const CONFIG = {
    SWORD_COUNT: 380,
    IDLE_SHAPES: ["DEVIL_FACE", "DIABLO_TEXT", "VORTEX", "SPHERE", "WINGS", "DNA_HELIX", "CROWN_HALO", "INFERNO_SIGIL", "MANDALA_SHIELD"],
    HAND_SCALE_X: 16,
    HAND_SCALE_Y: 11,
    HAND_SCALE_Z: 10,
    PARTICLES: 28,
  };

  const HAND_BONES = [
    [0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8],
    [5, 9], [9, 10], [10, 11], [11, 12], [9, 13], [13, 14], [14, 15], [15, 16],
    [13, 17], [17, 18], [18, 19], [19, 20], [0, 17], [0, 9], [0, 13], [5, 13], [9, 17], [1, 9],
  ];

  // --- SUBTLE AMBIENT EMBER BACKGROUND ---
  const bloodCanvas = document.getElementById("blood-canvas");
  const bCtx = bloodCanvas.getContext("2d");
  function resizeBg() {
    bloodCanvas.width = window.innerWidth;
    bloodCanvas.height = window.innerHeight;
  }
  resizeBg();

  const embers = Array.from({ length: CONFIG.PARTICLES }, () => ({
    x: Math.random() * window.innerWidth,
    y: Math.random() * window.innerHeight,
    r: 1.2 + Math.random() * 2.4,
    vy: 0.6 + Math.random() * 1.5,
    alpha: 0.14 + Math.random() * 0.30,
    ph: Math.random() * 6.28,
  }));

  let bgTick = 0;
  function renderBackground() {
    if (++bgTick % 2 !== 0) return;
    const w = bloodCanvas.width, h = bloodCanvas.height;
    bCtx.clearRect(0, 0, w, h);
    for (let i = 0; i < embers.length; i++) {
      const e = embers[i];
      e.y -= e.vy;
      e.x += Math.sin(bgTick * 0.02 + e.ph) * 0.45;
      if (e.y < -12) { e.y = h + 12; e.x = Math.random() * w; }
      bCtx.fillStyle = `${activePalette.bgDrop}${e.alpha})`;
      bCtx.beginPath();
      bCtx.arc(e.x, e.y, e.r, 0, Math.PI * 2);
      bCtx.fill();
    }
  }

  // --- THREE.JS SCENE ---
  const canvas = document.getElementById("diablo-canvas");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "high-performance" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.setSize(window.innerWidth, window.innerHeight);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(46, window.innerWidth / window.innerHeight, 0.1, 200);
  camera.position.set(0, 0.3, 18.5);

  // Moody low-key cinematic lighting (zero blown-out cartoon white!)
  scene.add(new THREE.AmbientLight(0x281e22, 0.72));
  const keyLight = new THREE.DirectionalLight(0xf2e4d8, 0.92);
  keyLight.position.set(5, 8, 12);
  scene.add(keyLight);
  const fillLight = new THREE.DirectionalLight(0x667799, 0.36);
  fillLight.position.set(-9, 2, 5);
  scene.add(fillLight);
  const rimLight = new THREE.DirectionalLight(activePalette.main, 2.15);
  rimLight.position.set(-4, -5, -8);
  scene.add(rimLight);
  const backRim = new THREE.DirectionalLight(activePalette.main, 1.35);
  backRim.position.set(6, 5, -9);
  scene.add(backRim);
  const eyeGlowLight = new THREE.PointLight(activePalette.main, 1.4, 9);
  eyeGlowLight.position.set(0, 0.65, 3.8);
  scene.add(eyeGlowLight);

  // =========================================================
  // DARK, THICK, SCULPTED ANATOMICAL 3D HUMAN + DEMON SKULL
  // =========================================================
  const skullGroup = new THREE.Group();
  const boneMat = new THREE.MeshStandardMaterial({
    color: activePalette.bone,
    roughness: 0.56,
    metalness: 0.24,
  });
  const cavityMat = new THREE.MeshStandardMaterial({
    color: 0x030102,
    roughness: 0.98,
    metalness: 0.0,
  });
  const hornMat = new THREE.MeshStandardMaterial({
    color: 0x1a1312,
    roughness: 0.38,
    metalness: 0.34,
  });
  const teethMat = new THREE.MeshStandardMaterial({
    color: 0x867a6e,
    roughness: 0.48,
    metalness: 0.12,
  });
  const eyeMat = new THREE.MeshStandardMaterial({
    color: activePalette.main,
    emissive: activePalette.main,
    emissiveIntensity: 3.0,
    roughness: 0.12,
  });

  // 1. Anatomically sculpted solid human cranium (thick full 3D volume!)
  const cranGeo = new THREE.SphereGeometry(3.15, 56, 44);
  const pos = cranGeo.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    let x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    const nx = x / 3.15, ny = y / 3.15, nz = z / 3.15;

    // Human skull proportion: taller dome, fuller back cranium, narrower face front
    x *= 0.92;
    y *= 1.12;
    z *= 1.16;

    // Occipital fullness at back
    if (nz < -0.2) z -= 0.48 * Math.exp(-Math.pow(ny - 0.15, 2) * 3.0);

    // Flatten side temples for realistic human shape
    if (Math.abs(nx) > 0.65 && ny > -0.15 && ny < 0.65 && nz > -0.15) {
      x *= 0.91;
    }

    // Pull lower face (maxilla / cheek) forward & taper gently
    if (ny < 0.05 && nz > 0.1) {
      const faceDrop = Math.min(1.0, (0.05 - ny) * 1.4);
      x *= (1.0 - faceDrop * 0.24);
      z += faceDrop * 0.32 * Math.max(0, nz);
    }

    // Heavy menacing supraorbital brow ridge
    if (nz > 0.45 && ny > 0.08 && ny < 0.44) {
      const brow = Math.exp(-Math.pow((ny - 0.26) / 0.11, 2)) * Math.exp(-Math.pow(Math.abs(nx) / 0.65, 2));
      const furrow = 1.0 - 0.35 * Math.exp(-Math.pow(nx / 0.14, 2));
      z += brow * furrow * 0.72;
    }

    // Deep recessed anatomical eye sockets (LEFT & RIGHT)
    if (nz > 0.35) {
      for (const side of [-1, 1]) {
        const dx = (nx - side * 0.36) / 0.23;
        const dy = (ny - (-0.02)) / 0.21;
        const d2 = dx * dx + dy * dy;
        if (d2 < 1.25) {
          const depth = Math.pow(Math.max(0, 1.0 - d2 / 1.25), 1.35);
          z -= depth * 1.55;
        }
      }
    }

    // Prominent flaring zygomatic cheekbones
    if (nz > 0.15 && ny > -0.45 && ny < 0.0) {
      for (const side of [-1, 1]) {
        const cx = (nx - side * 0.56) / 0.26;
        const cy = (ny - (-0.24)) / 0.18;
        const bump = Math.exp(-(cx * cx + cy * cy));
        x += side * bump * 0.58;
        z += bump * 0.55;
      }
    }

    // Hollowed cheek sides under zygomatic arch
    if (nz > 0.05 && ny < -0.35 && ny > -0.82 && Math.abs(nx) > 0.36) {
      x *= 0.86;
      z -= 0.28;
    }

    // Nose bridge ridge + deep piriform nasal cavity
    if (nz > 0.55 && ny > -0.58 && ny < 0.22 && Math.abs(nx) < 0.26) {
      const bridge = Math.exp(-Math.pow(nx / 0.11, 2)) * Math.exp(-Math.pow((ny - 0.02) / 0.16, 2));
      z += bridge * 0.48;
      if (ny < -0.14 && ny > -0.55) {
        const nw = 0.08 + ((-0.14 - ny) / 0.41) * 0.11;
        const nd = Math.pow(nx / nw, 2) + Math.pow((ny + 0.35) / 0.21, 2);
        if (nd < 1.0) z -= (1.0 - nd) * 1.15;
      }
    }

    // Trim cranium bottom under jaw cleanly
    if (ny < -0.66) y = -0.66 * 3.15 * 1.12 + (ny + 0.66) * 0.65;

    pos.setXYZ(i, x, y, z);
  }
  cranGeo.computeVertexNormals();
  const craniumMesh = new THREE.Mesh(cranGeo, boneMat);
  craniumMesh.position.set(0, 0.75, 0);
  skullGroup.add(craniumMesh);

  // Deep recessed eye sockets + FIERCE VISIBLE GLOWING DEMON EYES (in front of cup!)
  const eyeBalls = [];
  const eyeRings = [];
  const eyeGlowMat = new THREE.MeshBasicMaterial({ color: activePalette.main, transparent: true, opacity: 0.42 });
  for (const side of [-1, 1]) {
    const cup = new THREE.Mesh(new THREE.SphereGeometry(0.60, 22, 16), cavityMat);
    cup.scale.set(1.14, 0.84, 0.45);
    cup.position.set(side * 1.08, 0.66, 2.48);
    cup.rotation.set(0.08, side * 0.16, side * -0.18);
    skullGroup.add(cup);

    // Outer fiery iris halo clearly visible in front of the black cavity (z=2.92 > cup front 2.75!)
    const halo = new THREE.Mesh(new THREE.SphereGeometry(0.28, 16, 16), eyeGlowMat);
    halo.scale.set(1.22, 0.86, 0.45);
    halo.position.set(side * 1.08, 0.66, 2.86);
    skullGroup.add(halo);
    eyeRings.push({ mesh: halo, baseX: side * 1.08, baseY: 0.66 });

    // Bright fierce glowing demon iris core
    const orb = new THREE.Mesh(new THREE.SphereGeometry(0.165, 16, 16), eyeMat);
    orb.scale.set(1.15, 0.92, 0.72);
    orb.position.set(side * 1.08, 0.66, 2.94);
    skullGroup.add(orb);
    eyeBalls.push({ mesh: orb, baseX: side * 1.08, baseY: 0.66 });

    // Razor-sharp inner white-hot glint
    const glint = new THREE.Mesh(new THREE.SphereGeometry(0.068, 12, 12), new THREE.MeshBasicMaterial({ color: 0xffffff }));
    glint.position.set(side * 1.08, 0.68, 3.06);
    skullGroup.add(glint);
    eyeBalls.push({ mesh: glint, baseX: side * 1.08, baseY: 0.68 });
  }

  // Dark nasal hollow triangle insert
  const noseHole = new THREE.Mesh(new THREE.ConeGeometry(0.36, 0.88, 3), cavityMat);
  noseHole.position.set(0, -0.34, 3.16);
  noseHole.scale.set(0.92, 1.0, 0.65);
  skullGroup.add(noseHole);

  // Solid Maxilla / Upper Jaw Arch + realistic aged-ivory teeth seated flush
  const maxilla = new THREE.Mesh(new THREE.CylinderGeometry(1.36, 1.26, 1.05, 24, 1, false, -Math.PI * 0.52, Math.PI * 1.04), boneMat);
  maxilla.position.set(0, -1.16, 1.94);
  skullGroup.add(maxilla);

  for (let t = -4; t <= 4; t += 1) {
    const ang = t * 0.19;
    const w = t === 0 || Math.abs(t) === 1 ? 0.17 : 0.15;
    const h = Math.abs(t) === 2 ? 0.36 : 0.31; // Slightly sharper canines!
    const tooth = new THREE.Mesh(new THREE.BoxGeometry(w, h, 0.14), teethMat);
    tooth.position.set(Math.sin(ang) * 1.18, -1.66, 1.92 + Math.cos(ang) * 1.18);
    tooth.rotation.y = ang;
    skullGroup.add(tooth);
  }

  // Thick Zygomatic cheekbone side arches
  for (const side of [-1, 1]) {
    const archCurve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(side * 1.72, -0.18, 2.30),
      new THREE.Vector3(side * 2.52, -0.08, 1.18),
      new THREE.Vector3(side * 2.42, 0.14, -0.45),
    ]);
    skullGroup.add(new THREE.Mesh(new THREE.TubeGeometry(archCurve, 16, 0.32, 10, false), boneMat));
  }

  // 2. Sculpted FLUSH Connected Lower Mandible (NO dangling gap, NO box chin!)
  const jawGroup = new THREE.Group();
  jawGroup.position.set(0, -0.42, 0.42); // Real TMJ hinge right under the cheekbone arch!
  const jawCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(-1.95, 0.18, 0.02),
    new THREE.Vector3(-1.82, -0.95, 0.45),
    new THREE.Vector3(-1.26, -1.68, 1.95),
    new THREE.Vector3(0.0, -1.82, 2.68),
    new THREE.Vector3(1.26, -1.68, 1.95),
    new THREE.Vector3(1.82, -0.95, 0.45),
    new THREE.Vector3(1.95, 0.18, 0.02),
  ]);
  const jawTube = new THREE.Mesh(new THREE.TubeGeometry(jawCurve, 36, 0.42, 14, false), boneMat);
  jawGroup.add(jawTube);

  // Smooth anatomical chin mass blended cleanly into jaw curve
  const chin = new THREE.Mesh(new THREE.SphereGeometry(0.68, 18, 14), boneMat);
  chin.scale.set(1.22, 0.85, 0.92);
  chin.position.set(0, -1.88, 2.46);
  jawGroup.add(chin);

  // Flush jaw side ramus plates connecting seamlessly straight up into skull temples
  for (const side of [-1, 1]) {
    const ramus = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.50, 1.25, 10), boneMat);
    ramus.scale.set(0.55, 1.0, 1.25);
    ramus.position.set(side * 1.88, -0.35, 0.25);
    ramus.rotation.z = side * -0.14;
    jawGroup.add(ramus);
  }

  // Lower teeth row tucked tightly under upper teeth when closed
  for (let t = -3.5; t <= 3.5; t += 1) {
    const ang = t * 0.19;
    const tooth = new THREE.Mesh(new THREE.BoxGeometry(0.15, 0.27, 0.13), teethMat);
    tooth.position.set(Math.sin(ang) * 1.12, -1.46, 1.54 + Math.cos(ang) * 1.12);
    tooth.rotation.y = ang;
    jawGroup.add(tooth);
  }
  skullGroup.add(jawGroup);

  // 3. Massive Thick Sweeping Ridged Demon Horns
  function buildHorn(side) {
    const pts = [
      new THREE.Vector3(side * 1.55, 2.55, 1.65),
      new THREE.Vector3(side * 2.75, 3.35, 1.05),
      new THREE.Vector3(side * 3.85, 4.15, -0.25),
      new THREE.Vector3(side * 4.25, 5.45, -1.15),
      new THREE.Vector3(side * 3.65, 6.75, -0.55),
    ];
    const curve = new THREE.CatmullRomCurve3(pts);
    const geo = new THREE.TubeGeometry(curve, 32, 0.62, 14, false);
    // Taper horn thickness organically from thick base to sharp tip + ridged rings!
    const hp = geo.attributes.position;
    const radialSegs = 14;
    const tubSegs = 32;
    for (let i = 0; i <= tubSegs; i++) {
      const u = i / tubSegs;
      const center = curve.getPointAt(u);
      const taper = Math.max(0.08, Math.pow(1.0 - u, 0.92)) * (1.0 + 0.08 * Math.sin(u * Math.PI * 16));
      for (let j = 0; j <= radialSegs; j++) {
        const idx = i * (radialSegs + 1) + j;
        if (idx >= hp.count) continue;
        const vx = hp.getX(idx) - center.x;
        const vy = hp.getY(idx) - center.y;
        const vz = hp.getZ(idx) - center.z;
        hp.setXYZ(idx, center.x + vx * taper, center.y + vy * taper, center.z + vz * taper);
      }
    }
    geo.computeVertexNormals();
    return new THREE.Mesh(geo, hornMat);
  }
  skullGroup.add(buildHorn(-1));
  skullGroup.add(buildHorn(1));

  skullGroup.scale.set(0.92, 0.92, 0.92);
  skullGroup.position.set(0, 0.15, 0.8);
  scene.add(skullGroup);

  // Rotating occult sigil halo behind the skull
  const sigilVerts = [];
  const pushSeg = (x1, y1, z1, x2, y2, z2) => sigilVerts.push(x1, y1, z1, x2, y2, z2);
  for (let k = 0; k < 48; k++) {
    const a1 = (k / 48) * Math.PI * 2, a2 = ((k + 1) / 48) * Math.PI * 2;
    pushSeg(Math.cos(a1) * 6.8, Math.sin(a1) * 6.8, -3.8, Math.cos(a2) * 6.8, Math.sin(a2) * 6.8, -3.8);
    if (k % 2 === 0) pushSeg(Math.cos(a1) * 6.0, Math.sin(a1) * 6.0, -3.8, Math.cos(a1) * 7.2, Math.sin(a1) * 7.2, -3.8);
  }
  for (let p = 0; p < 5; p++) {
    const a1 = (p * 2 / 5) * Math.PI * 2 - Math.PI * 0.5;
    const a2 = (((p + 2) % 5) * 2 / 5) * Math.PI * 2 - Math.PI * 0.5;
    pushSeg(Math.cos(a1) * 5.95, Math.sin(a1) * 5.95, -3.9, Math.cos(a2) * 5.95, Math.sin(a2) * 5.95, -3.9);
  }
  const sigilGeo = new THREE.BufferGeometry();
  sigilGeo.setAttribute("position", new THREE.Float32BufferAttribute(sigilVerts, 3));
  const sigilMat = new THREE.LineBasicMaterial({ color: activePalette.main, transparent: true, opacity: 0.28 });
  const sigilRing = new THREE.LineSegments(sigilGeo, sigilMat);
  scene.add(sigilRing);

  // =========================================================
  // ORBITING & MORPHING SWORD BLADES (Hand Gestures + Effects!)
  // =========================================================
  function createSwordGeometry() {
    const verts = [];
    const pushTri = (a, b, c) => verts.push(...a, ...b, ...c);
    pushTri([-0.072, 0.05, 0], [0, 0.05, 0.036], [0, 1.18, 0]);
    pushTri([0, 0.05, 0.036], [0.072, 0.05, 0], [0, 1.18, 0]);
    pushTri([0.072, 0.05, 0], [0, 0.05, -0.036], [0, 1.18, 0]);
    pushTri([0, 0.05, -0.036], [-0.072, 0.05, 0], [0, 1.18, 0]);
    pushTri([-0.21, 0.03, 0], [0, -0.03, 0.025], [0, 0.09, 0.025]);
    pushTri([0.21, 0.03, 0], [0, 0.09, 0.025], [0, -0.03, 0.025]);
    pushTri([-0.032, 0, 0], [0, -0.32, 0], [0, 0, 0.022]);
    pushTri([0, 0, 0.022], [0, -0.32, 0], [0.032, 0, 0]);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(verts, 3));
    geo.computeVertexNormals();
    return geo;
  }
  const swordMesh = new THREE.InstancedMesh(createSwordGeometry(), new THREE.MeshLambertMaterial({ color: 0xffffff, side: THREE.DoubleSide }), CONFIG.SWORD_COUNT);
  swordMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  const tmpColor = new THREE.Color(0xffffff);
  for (let i = 0; i < CONFIG.SWORD_COUNT; i++) swordMesh.setColorAt(i, tmpColor);
  scene.add(swordMesh);

  function generateTextPoints(text, count) {
    const c = document.createElement("canvas"); c.width = 600; c.height = 140;
    const ctx = c.getContext("2d"); ctx.fillStyle = "#000"; ctx.fillRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#fff"; ctx.font = "900 84px 'Cinzel Decorative', Georgia, serif";
    ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(text, c.width / 2, c.height / 2);
    const img = ctx.getImageData(0, 0, c.width, c.height).data;
    const valid = [];
    for (let y = 0; y < c.height; y += 2)
      for (let x = 0; x < c.width; x += 2)
        if (img[(y * c.width + x) * 4] > 128) valid.push([((x / c.width) - 0.5) * 18.0, (0.5 - (y / c.height)) * 4.4]);
    return Array.from({ length: count }, (_, i) => {
      const p = valid[Math.floor((i / count) * valid.length)] || [0, 0];
      return new THREE.Vector3(p[0], p[1], (Math.random() - 0.5) * 0.4);
    });
  }
  const diabloTextPoints = generateTextPoints("DIABLO AI", CONFIG.SWORD_COUNT);

  const swords = Array.from({ length: CONFIG.SWORD_COUNT }, (_, i) => ({
    pos: new THREE.Vector3(Math.cos(i) * 7, Math.sin(i) * 5, (Math.random() - 0.5) * 4),
    vel: new THREE.Vector3(), dir: new THREE.Vector3(0, 1, 0),
    phase: Math.random() * Math.PI * 2, speed: 0.6 + Math.random() * 1.1,
    baseScale: 0.34 + Math.random() * 0.32, scaleAmp: 0.1 + Math.random() * 0.16,
    randA: Math.random(), randB: Math.random(), randC: Math.random(),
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
    DEVIL_FACE(i, t) {
      // Orbiting sentinel blade ring framing the thick sculpted 3D skull!
      const s = swords[i], ratio = i / CONFIG.SWORD_COUNT;
      const angle = ratio * Math.PI * 2 + t * 0.32;
      const layer = i % 2;
      const r = layer === 0 ? 5.9 + Math.sin(t * 1.8 + s.phase) * 0.35 : 7.4 + Math.cos(t * 1.4 + s.phase) * 0.4;
      tempPos.set(Math.cos(angle) * r, Math.sin(angle) * r * 0.92 + Math.sin(t + s.phase) * 0.2, -1.6 + (layer ? -1.4 : 0.6) + Math.sin(angle * 3 + t) * 0.6);
      tempDir.set(-Math.sin(angle), Math.cos(angle), 0.15).normalize();
      return true;
    },
    DIABLO_TEXT(i, t) {
      const tp = diabloTextPoints[i], s = swords[i];
      tempPos.set(tp.x + Math.sin(t * 1.5 + s.phase) * 0.04, tp.y + Math.cos(t * 1.4 + s.phase) * 0.04, tp.z);
      tempDir.set(0, 1, 0); return true;
    },
    HAND_MIMIC(i, t, state) {
      const hands = state.handsLandmarks, half = CONFIG.SWORD_COUNT >> 1;
      const lm = hands[hands.length === 2 ? (i < half ? 0 : 1) : 0];
      const boneIdx = (hands.length === 2 ? i % half : i) % HAND_BONES.length;
      const bone = HAND_BONES[boneIdx], s = swords[i];
      landmarkToWorld(lm[bone[0]], ptA); landmarkToWorld(lm[bone[1]], ptB);
      tempPos.lerpVectors(ptA, ptB, s.randA);
      const sp = boneIdx >= 21 ? 0.22 : 0.1;
      tempPos.x += (s.randB - 0.5) * sp; tempPos.y += (s.randC - 0.5) * sp;
      tempDir.subVectors(ptB, ptA);
      if (tempDir.lengthSq() > 0.0001) tempDir.normalize(); else tempDir.set(0, 1, 0);
      return true;
    },
    VORTEX(i, t, state) {
      const s = swords[i], ratio = i / CONFIG.SWORD_COUNT;
      const angle = ratio * Math.PI * 10 + t * (0.5 + s.randA * 0.35) + ((i % 5) * Math.PI * 2) / 5;
      const r = 2.1 + ratio * 7.4;
      tempPos.set(state.mousePos.x * 0.4 + Math.cos(angle) * r, state.mousePos.y * 0.4 + Math.sin(angle * 2 + t) * 2.0, Math.sin(angle) * r * 0.72);
      return false;
    },
    SPHERE(i, t) {
      const s = swords[i], ratio = i / CONFIG.SWORD_COUNT;
      const phi = Math.acos(1 - 2 * ratio), theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 0.5;
      const r = 3.8 + Math.sin(t * 2.2 + s.phase) * 0.45;
      tempPos.set(r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
      return false;
    },
    WINGS(i, t) {
      const s = swords[i], side = i % 2 === 0 ? 1 : -1, half = CONFIG.SWORD_COUNT >> 1;
      const u = (i % half) / half, flap = Math.sin(t * 2.2 - u * 2.5) * 1.25;
      tempPos.set(side * (1.6 + u * 8.2), Math.sin(u * Math.PI) * 5.0 - (1 - u) * 1.2 + flap * u, -u * 2.0);
      return false;
    },
    DNA_HELIX(i, t) {
      const ratio = i / CONFIG.SWORD_COUNT, y = (ratio - 0.5) * 10.5, angle = ratio * Math.PI * 5 + t * 1.8;
      if (i % 6 === 0) { const u = (swords[i].randA - 0.5) * 2; tempPos.set(Math.cos(angle) * 2.7 * u, y, Math.sin(angle) * 2.7 * u); tempDir.set(Math.cos(angle), 0, Math.sin(angle)).normalize(); }
      else { const st = i % 2 ? 0 : Math.PI; tempPos.set(Math.cos(angle + st) * 2.8, y, Math.sin(angle + st) * 2.8); tempDir.set(-Math.sin(angle + st), 0.7, Math.cos(angle + st)).normalize(); }
      return true;
    },
    CROWN_HALO(i, t) {
      const angle = (i / CONFIG.SWORD_COUNT) * Math.PI * 2 + t * 0.75;
      if (i % 4 === 0) { tempPos.set(Math.cos(angle) * 4.4, Math.abs(Math.sin(angle * 4)) * 2.6 - 0.2, Math.sin(angle) * 2.2); tempDir.set(0, 1, 0); }
      else { const r = 4.6 + (i % 2) * 0.55; tempPos.set(Math.cos(angle) * r, Math.sin(angle * 2 + t) * 0.25 - 0.5, Math.sin(angle) * 2.4); tempDir.set(-Math.sin(angle), 0.15, Math.cos(angle)).normalize(); }
      return true;
    },
    INFERNO_SIGIL(i, t) {
      const s = swords[i], ratio = i / CONFIG.SWORD_COUNT;
      if (i < CONFIG.SWORD_COUNT * 0.45) {
        const e = i % 5, a1 = (e * 2 / 5) * Math.PI * 2 - Math.PI * 0.5 + t * 0.65, a2 = (((e + 2) % 5) * 2 / 5) * Math.PI * 2 - Math.PI * 0.5 + t * 0.65;
        tempPos.set((Math.cos(a1) + (Math.cos(a2) - Math.cos(a1)) * s.randA) * 5.2, (Math.sin(a1) + (Math.sin(a2) - Math.sin(a1)) * s.randA) * 5.2, 0);
        tempDir.set(Math.cos(a2) - Math.cos(a1), Math.sin(a2) - Math.sin(a1), 0).normalize();
      } else {
        const a = ratio * Math.PI * 12 - t * 2.4, r = 5.0 + Math.sin(t * 3 + s.phase) * 0.8;
        tempPos.set(Math.cos(a) * r, Math.sin(a) * r, Math.cos(a * 2 + t) * 1.4); tempDir.set(-Math.sin(a), Math.cos(a), 0.3).normalize();
      }
      return true;
    },
    MANDALA_SHIELD(i, t) {
      const ring = i % 3, angle = (i / CONFIG.SWORD_COUNT) * Math.PI * 2 + t * (ring === 1 ? -0.9 : 0.7);
      const r = (ring === 0 ? 2.1 : ring === 1 ? 3.8 : 5.4) + Math.sin(angle * 6 + t) * 0.42;
      tempPos.set(Math.cos(angle) * r, Math.sin(angle) * r, (ring - 1) * 0.9);
      tempDir.set(Math.cos(angle), Math.sin(angle), 0.2).normalize(); return true;
    },
    TWO_HAND_SQUARE(i, t, state) {
      const h0 = handCenters[0], h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5, cy = (h0.y + h1.y) * 0.5;
      const span = Math.max(2.8, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.88);
      const hw = span * 0.52, hh = Math.max(1.7, span * 0.48), hz = Math.max(1.3, span * 0.36);
      const s = swords[i];
      if (i < 160) {
        const edges = [[[-1,-1,1],[1,-1,1]],[[1,-1,1],[1,1,1]],[[1,1,1],[-1,1,1]],[[-1,1,1],[-1,-1,1]],[[-1,-1,-1],[1,-1,-1]],[[1,-1,-1],[1,1,-1]],[[1,1,-1],[-1,1,-1]],[[-1,1,-1],[-1,-1,-1]],[[-1,-1,1],[-1,-1,-1]],[[1,-1,1],[1,-1,-1]],[[1,1,1],[1,1,-1]],[[-1,1,1],[-1,1,-1]]];
        const e = edges[i % 12], u = s.randA;
        tempPos.set(cx + (e[0][0] + (e[1][0] - e[0][0]) * u) * hw, cy + (e[0][1] + (e[1][1] - e[0][1]) * u) * hh, (e[0][2] + (e[1][2] - e[0][2]) * u) * hz);
        tempDir.set(e[1][0] - e[0][0], e[1][1] - e[0][1], e[1][2] - e[0][2]).normalize(); return true;
      }
      const fPts = state.facePoints;
      if (fPts && fPts.length > 0) {
        const fp = fPts[(i - 160) % fPts.length], sc = Math.min(hw, hh) * 1.4;
        tempPos.set(cx + fp[0] * sc, cy + fp[1] * sc, fp[2] * sc * 1.3);
        tempDir.set(fp[0] * 0.35, fp[1] * 0.35, 1.0).normalize(); return true;
      }
      const ratio = (i - 160) / Math.max(1, CONFIG.SWORD_COUNT - 160), phi = Math.acos(1 - 2 * ratio), theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 1.4;
      const r = Math.min(hw, hh) * 0.58;
      tempPos.set(cx + r * Math.sin(phi) * Math.cos(theta), cy + r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
      tempDir.set(-Math.sin(theta), 0.25, Math.cos(theta)).normalize(); return true;
    },
    TWO_HAND_SPHERE(i, t) {
      const h0 = handCenters[0], h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5, cy = (h0.y + h1.y) * 0.5;
      const r = Math.max(1.5, Math.min(5.0, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.48));
      const ratio = i / CONFIG.SWORD_COUNT, phi = Math.acos(1 - 2 * ratio), theta = Math.PI * (1 + Math.sqrt(5)) * i + t * 1.1;
      tempPos.set(cx + r * Math.sin(phi) * Math.cos(theta), cy + r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
      tempDir.set(-Math.sin(theta), 0.3, Math.cos(theta)).normalize(); return true;
    },
    TWO_HAND_VORTEX(i, t) {
      const h0 = handCenters[0], h1 = handCenters[1];
      const cx = (h0.x + h1.x) * 0.5, cy = (h0.y + h1.y) * 0.5;
      const span = Math.max(2.2, Math.hypot(h1.x - h0.x, h1.y - h0.y) * 0.72);
      const ratio = i / CONFIG.SWORD_COUNT, angle = ratio * Math.PI * 14 + t * 2.8 + (i % 4) * Math.PI * 0.5;
      const r = 0.6 + ratio * span * 0.65;
      tempPos.set(cx + Math.cos(angle) * r, cy + (ratio - 0.5) * span, Math.sin(angle) * r * 0.85);
      tempDir.set(-Math.sin(angle), 0.45, Math.cos(angle)).normalize(); return true;
    },
  };

  const state = {
    shape: "DEVIL_FACE",
    forceFace: false,
    audioLevel: 0,
    voiceActive: false,
    handsLandmarks: [],
    handsClosed: false,
    gestureName: "STANDBY",
    facePoints: [],
    mousePos: new THREE.Vector3(0, 0, 0),
  };

  window.addEventListener("mousemove", (e) => {
    state.mousePos.set(((e.clientX / window.innerWidth) * 2 - 1), -(e.clientY / window.innerHeight) * 2 + 1, 0);
  });
  window.addEventListener("resize", () => {
    resizeBg();
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  const dummy = new THREE.Object3D(), upVec = new THREE.Vector3(0, 1, 0), clock = new THREE.Clock();
  let prevHands = 0, smoothJaw = 0;

  function getActiveMode() {
    if (state.handsLandmarks && state.handsLandmarks.length > 0) {
      if (state.handsClosed) return "DEVIL_FACE";
      const g = state.gestureName;
      if (["TWO HAND SQUARE", "TWO HAND SPHERE", "TWO HAND VORTEX", "DNA HELIX", "CROWN HALO", "INFERNO SIGIL", "MANDALA SHIELD"].includes(g)) return g.replace(/ /g, "_");
      if (state.handsLandmarks.length >= 2 || g === "WATER FLOW") return "WATER_FLOW";
      return "HAND_MIMIC";
    }
    if (state.voiceActive || state.forceFace) return "DEVIL_FACE";
    return state.shape;
  }

  function animate() {
    requestAnimationFrame(animate);
    if (document.hidden) return;
    const t = clock.getElapsedTime();
    renderBackground();

    const activeHands = state.handsLandmarks.length;
    for (let h = 0; h < activeHands; h++) {
      landmarkToWorld(state.handsLandmarks[h][9], handCenters[h]);
      if (h >= prevHands) { prevHandCenters[h].copy(handCenters[h]); handVelocities[h].set(0, 0, 0); }
      else { handVelocities[h].subVectors(handCenters[h], prevHandCenters[h]).clampLength(0, 1.5); prevHandCenters[h].copy(handCenters[h]); }
    }
    prevHands = activeHands;

    const mode = getActiveMode();
    const showSkull = mode === "DEVIL_FACE";
    // Smooth scale pop-in/out for the thick 3D skull!
    const targetSkullScale = showSkull ? 0.94 : 0.001;
    const curS = skullGroup.scale.x + (targetSkullScale - skullGroup.scale.x) * 0.14;
    skullGroup.scale.set(curS, curS, curS);
    skullGroup.visible = curS > 0.03;

    if (skullGroup.visible) {
      // Natural head breathing + subtle mouse gaze tracking!
      skullGroup.rotation.y += (state.mousePos.x * 0.34 - skullGroup.rotation.y) * 0.08;
      skullGroup.rotation.x += (-state.mousePos.y * 0.18 + Math.sin(t * 0.9) * 0.04 - skullGroup.rotation.x) * 0.08;
      skullGroup.position.y = 0.2 + Math.sin(t * 1.4) * 0.16;

      // Tight natural jaw bite when idle; subtle realistic talking articulation!
      const targetJaw = state.voiceActive ? (0.04 + Math.abs(Math.sin(t * 11.0)) * 0.14 * (0.6 + state.audioLevel)) : 0.0;
      smoothJaw += (targetJaw - smoothJaw) * 0.28;
      jawGroup.rotation.x = smoothJaw;

      // Intense pinpoint demon eyes track gaze & pulse when speaking
      eyeMat.emissiveIntensity = state.voiceActive ? 3.8 + Math.sin(t * 16) * 0.9 : 2.6 + Math.sin(t * 2.4) * 0.4;
      eyeGlowLight.intensity = state.voiceActive ? 2.4 : 1.3;
      for (const eb of eyeBalls) {
        eb.mesh.position.x = eb.baseX + state.mousePos.x * 0.10;
        eb.mesh.position.y = eb.baseY + state.mousePos.y * 0.07;
      }
      for (const er of eyeRings) {
        er.mesh.position.x = er.baseX + state.mousePos.x * 0.09;
        er.mesh.position.y = er.baseY + state.mousePos.y * 0.06;
        const p = 1.0 + (state.voiceActive ? 0.25 * Math.sin(t * 14) : 0.08 * Math.sin(t * 2.5));
        er.mesh.scale.set(1.22 * p, 0.86 * p, 0.45);
      }
    }

    sigilRing.rotation.z = t * (state.voiceActive ? 0.38 : 0.11);
    sigilMat.opacity = state.voiceActive ? 0.38 : 0.18 + Math.sin(t * 1.3) * 0.05;

    const formationFn = Formations[mode] || Formations.DEVIL_FACE;
    const soft = activePalette.soft;
    for (let i = 0; i < CONFIG.SWORD_COUNT; i++) {
      const s = swords[i];
      if (mode === "WATER_FLOW") {
        s.vel.x += Math.cos(s.pos.y * 0.6 + t * 2.1) * 0.022;
        s.vel.y += Math.sin(s.pos.x * 0.5 - t * 2.6) * 0.024;
        for (let h = 0; h < activeHands; h++) {
          const hc = handCenters[h], hv = handVelocities[h];
          const dx = s.pos.x - hc.x, dy = s.pos.y - hc.y, d2 = dx * dx + dy * dy;
          if (d2 < 75) {
            const dist = Math.sqrt(d2) + 0.01, inf = 1 - dist / 8.7;
            s.vel.x += hv.x * inf * 0.45 + (-dy / dist) * (h === 0 ? 1 : -1) * inf * 0.07;
            s.vel.y += hv.y * inf * 0.45 + (dx / dist) * (h === 0 ? 1 : -1) * inf * 0.07;
          }
        }
        if (s.pos.x > 8.5) s.vel.x -= (s.pos.x - 8.5) * 0.03; else if (s.pos.x < -8.5) s.vel.x -= (s.pos.x + 8.5) * 0.03;
        if (s.pos.y > 5.0) s.vel.y -= (s.pos.y - 5.0) * 0.03; else if (s.pos.y < -5.0) s.vel.y -= (s.pos.y + 5.0) * 0.03;
        s.vel.multiplyScalar(0.945); s.pos.add(s.vel);
        if (s.vel.lengthSq() > 0.0001) { velNorm.copy(s.vel).normalize(); s.dir.lerp(velNorm, 0.28).normalize(); }
      } else {
        const hasDir = formationFn(i, t, state);
        const lerp = mode.startsWith("TWO_HAND") || mode === "HAND_MIMIC" ? 0.28 : 0.12;
        s.vel.subVectors(tempPos, s.pos).multiplyScalar(lerp);
        s.pos.add(s.vel);
        if (hasDir) s.dir.lerp(tempDir, 0.28).normalize();
        else if (s.vel.lengthSq() > 0.0001) { velNorm.copy(s.vel).normalize(); s.dir.lerp(velNorm, 0.16).normalize(); }
      }

      const scale = mode === "DEVIL_FACE" ? 0.30 : (mode === "TWO_HAND_SQUARE" && i >= 160 && state.facePoints.length ? 0.24 : 0.34 + s.randA * 0.12);
      dummy.position.copy(s.pos); dummy.quaternion.setFromUnitVectors(upVec, s.dir);
      dummy.scale.set(scale, scale * 1.15, scale); dummy.updateMatrix();
      swordMesh.setMatrixAt(i, dummy.matrix);

      const b = 0.55 + 0.45 * Math.sin(t * 2.2 + s.phase);
      tmpColor.setRGB(b * (soft[0] / 255 * 0.4 + 0.6), b * (soft[1] / 255 * 0.4 + 0.6), b * (soft[2] / 255 * 0.4 + 0.6));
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
    setTheme(name) {
      activeThemeKey = THEME_PALETTES[name] ? name : "abyss";
      activePalette = THEME_PALETTES[activeThemeKey];
      sigilMat.color.setHex(activePalette.main);
      rimLight.color.setHex(activePalette.main);
      backRim.color.setHex(activePalette.main);
      eyeGlowLight.color.setHex(activePalette.main);
      eyeMat.color.setHex(activePalette.main);
      eyeMat.emissive.setHex(activePalette.main);
      eyeGlowMat.color.setHex(activePalette.main);
      boneMat.color.setHex(activePalette.bone);
    },
    setShape(name) { if (CONFIG.IDLE_SHAPES.includes(name)) state.shape = name; },
    setForceFace(enabled) { state.forceFace = !!enabled; },
    setAudio(active, level = 0) { state.voiceActive = !!active; state.audioLevel = Math.min(1, Math.max(0, level)); },
    setHands(lm, closed, gestureName, facePoints) {
      state.handsLandmarks = lm || []; state.handsClosed = !!closed;
      state.gestureName = gestureName || "STANDBY"; state.facePoints = facePoints || [];
    },
  };
})();

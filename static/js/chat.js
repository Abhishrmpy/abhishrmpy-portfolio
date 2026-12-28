(function () {
  "use strict";

  var root = document.documentElement;
  var stage = document.querySelector("[data-ai-root]");
  if (!stage) {
    return;
  }

  var visual = stage.querySelector("[data-ai-visual]");
  var canvas = document.getElementById("particle-canvas");
  var cssFallback = stage.querySelector("[data-particle-fallback]");
  var stateLabel = stage.querySelector("[data-ai-state-label]");
  var conversation = stage.querySelector("[data-conversation]");
  var messages = stage.querySelector("[data-messages]");
  var suggestions = stage.querySelector("[data-suggestions]");
  var composer = stage.querySelector("[data-composer]");
  var input = stage.querySelector("[data-ai-input]");
  var micButton = stage.querySelector("[data-mic]");
  var pendingEl = stage.querySelector(".ai-pending");
  var glyphCanvas = stage.querySelector("[data-glyph-canvas]");

  var TAU = Math.PI * 2;
  var MAX_MESSAGE_LENGTH = 500;
  var paused = root.dataset.motion === "paused";

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function smoothstep(edge0, edge1, x) {
    var t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
    return t * t * (3 - 2 * t);
  }

  function gauss(value, center, sigma) {
    var d = (value - center) / sigma;
    return Math.exp(-d * d);
  }

  function createRng(seed) {
    var value = seed >>> 0;
    return function () {
      value = (value + 0x6d2b79f5) >>> 0;
      var t = value;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function prefersCoarsePointer() {
    return Boolean(window.matchMedia && window.matchMedia("(pointer: coarse)").matches);
  }

  /* ==========================================================================
     AI visual states (preview only; no live AI or microphone access in M2)
     ========================================================================== */

  var STATE_CONFIG = {
    idle: { energy: 0.3, spread: 0, size: 1, mouth: 0, listen: 0, think: 0 },
    cursor_tracking: { energy: 0.44, spread: 0.003, size: 1.01, mouth: 0, listen: 0, think: 0 },
    listening: { energy: 0.6, spread: 0.02, size: 1.03, mouth: 0, listen: 1, think: 0 },
    thinking: { energy: 0.82, spread: -0.014, size: 1, mouth: 0, listen: 0, think: 1 },
    streaming: { energy: 0.56, spread: 0.006, size: 1.01, mouth: 0, listen: 0.3, think: 0 },
    speaking: { energy: 0.76, spread: 0.018, size: 1.03, mouth: 1, listen: 0, think: 0 },
    error: { energy: 0.2, spread: 0.01, size: 0.97, mouth: 0, listen: 0, think: 0 },
    sleeping: { energy: 0.08, spread: -0.014, size: 0.95, mouth: 0, listen: 0, think: 0 },
  };

  var state = "idle";
  var mood = {
    energy: STATE_CONFIG.idle.energy,
    spread: STATE_CONFIG.idle.spread,
    size: STATE_CONFIG.idle.size,
    mouth: STATE_CONFIG.idle.mouth,
    listen: STATE_CONFIG.idle.listen,
    think: STATE_CONFIG.idle.think,
  };

  var pointerTarget = { x: 0, y: 0 };
  var pointerCur = { x: 0, y: 0 };
  var pointerVel = { x: 0, y: 0 };
  var pointerActive = false;

  function desiredMood() {
    if (state === "idle" && pointerActive) {
      return STATE_CONFIG.cursor_tracking;
    }
    return STATE_CONFIG[state] || STATE_CONFIG.idle;
  }

  function snapMood() {
    var target = desiredMood();
    mood.energy = target.energy;
    mood.spread = target.spread;
    mood.size = target.size;
    mood.mouth = target.mouth;
    mood.listen = target.listen;
    mood.think = target.think;
  }

  function updateMood(dt) {
    var target = desiredMood();
    var k = 1 - Math.exp(-dt * 4.2);
    mood.energy += (target.energy - mood.energy) * k;
    mood.spread += (target.spread - mood.spread) * k;
    mood.size += (target.size - mood.size) * k;
    mood.mouth += (target.mouth - mood.mouth) * k;
    mood.listen += (target.listen - mood.listen) * k;
    mood.think += (target.think - mood.think) * k;
  }

  /* Critically damped spring for smooth head look */
  function updatePointer(dt) {
    var stiffness = 58;
    var damping = 10.5;
    var decay = Math.exp(-damping * dt);
    pointerVel.x = (pointerVel.x + (pointerTarget.x - pointerCur.x) * stiffness * dt) * decay;
    pointerVel.y = (pointerVel.y + (pointerTarget.y - pointerCur.y) * stiffness * dt) * decay;
    pointerCur.x += pointerVel.x * dt;
    pointerCur.y += pointerVel.y * dt;
  }

  function setState(next, options) {
    if (!STATE_CONFIG[next]) {
      next = "idle";
    }
    state = next;
    if (next !== "cursor_tracking") {
      pointerActive = false;
    }
    syncVisualState();
    var glyphMode =
      next === "listening"
        ? "listening"
        : next === "thinking" || next === "streaming"
          ? "processing"
          : next === "speaking"
            ? "speaking"
            : "idle";
    if (glyph && glyph.ctx) {
      glyphSetMode(glyphMode);
    }
    if (paused) {
      snapMood();
      drawParticles(particleTime);
    } else {
      startParticles();
    }
  }

  /* ==========================================================================
     Particle bust: seeded 3D head, neck and shoulders rendered with WebGL,
     with a 2D canvas fallback and a CSS fallback last.
     ========================================================================== */

  var HEAD_CENTER_Y = 0.24;
  var HEAD_RX = 0.5;
  var HEAD_RY = 0.66;
  var HEAD_RZ = 0.58;
  var GEOMETRY_SHIFT_Y = 0.13;
  var CAMERA_Z = 4.0;
  var FOCAL = 3.6;
  var EYE_X = 0.205;
  var EYE_Y = 0.315;
  var MOUTH_Y = -0.225;

  var renderer = null;
  var particleTime = 1.4;
  var particleRaf = 0;
  var particleLastTs = 0;
  var particlesVisible = true;
  var canvasCssWidth = 560;
  var canvasCssHeight = 560;
  var canvasDpr = 1;
  var particleFallbackShown = false;

  function particleTarget(kind) {
    if (kind === "canvas2d") {
      return (window.innerWidth || 1024) < 600 ? 900 : 1500;
    }
    var width = window.innerWidth || 1024;
    var coarse = prefersCoarsePointer();
    var memory = navigator.deviceMemory || 8;
    var cores = navigator.hardwareConcurrency || 8;
    if (coarse || width < 600 || memory <= 4) {
      return 6000;
    }
    if (width < 1100 || cores <= 4) {
      return 10000;
    }
    return 16000;
  }

  function headZAt(x, y) {
    var qx = (x * x) / (HEAD_RX * HEAD_RX);
    var qy = ((y - HEAD_CENTER_Y) * (y - HEAD_CENTER_Y)) / (HEAD_RY * HEAD_RY);
    return HEAD_RZ * Math.sqrt(Math.max(0.02, 1 - qx - qy));
  }

  function headNormalAt(x, y, z) {
    return [
      x / (HEAD_RX * HEAD_RX),
      (y - HEAD_CENTER_Y) / (HEAD_RY * HEAD_RY),
      z / (HEAD_RZ * HEAD_RZ),
    ];
  }

  function buildParticles(count) {
    var rng = createRng(20260214);
    var positions = [];
    var normals = [];
    var seeds = [];
    var tints = [];
    var strengths = [];
    var total = Math.max(600, count | 0);
    var scale = total / 16000;

    function scaled(base, minimum) {
      return Math.max(minimum || 1, Math.round(base * scale));
    }

    function add(x, y, z, tint, strength, nx, ny, nz) {
      positions.push(x, y + GEOMETRY_SHIFT_Y, z);
      var len = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1;
      normals.push(nx / len, ny / len, nz / len);
      seeds.push(rng(), rng(), rng());
      tints.push(clamp(tint, 0, 1));
      strengths.push(strength === undefined ? 1 : strength);
    }

    function jitter(amount) {
      return (rng() * 2 - 1) * amount;
    }

    var i;
    var side;
    var t;
    var angle;
    var radius;

    /* Inner volume for depth without flattening the silhouette */
    var nInterior = scaled(900, 40);
    for (i = 0; i < nInterior; i += 1) {
      var ilat = Math.asin(rng() * 2 - 1);
      var ilon = (rng() * 2 - 1) * Math.PI;
      var irad = 0.78 + rng() * 0.17;
      var ix = HEAD_RX * Math.cos(ilat) * Math.sin(ilon) * irad;
      var iy = HEAD_CENTER_Y + HEAD_RY * Math.sin(ilat) * irad;
      var iz = HEAD_RZ * Math.cos(ilat) * Math.cos(ilon) * irad;
      var inorm = headNormalAt(ix, iy, iz);
      add(ix, iy, iz, 0.1 + rng() * 0.16, 0.4, inorm[0], inorm[1], inorm[2]);
    }

    /* Eyes: socket shadow, lids, iris and tiny corneal highlight */
    var nEyes = scaled(900, 80);
    var perEye = Math.max(30, Math.round(nEyes / 2));
    for (side = -1; side <= 1; side += 2) {
      var ex = side * EYE_X;
      var ey = EYE_Y;

      for (i = 0; i < perEye; i += 1) {
        var phase = i / perEye;
        if (phase < 0.25) {
          angle = rng() * TAU;
          radius = 0.82 + rng() * 0.34;
          var sx = ex + Math.cos(angle) * 0.145 * radius;
          var sy = ey + Math.sin(angle) * 0.08 * radius;
          var sz = headZAt(sx, sy) + 0.004;
          var sn = headNormalAt(sx, sy, sz);
          add(sx, sy, sz, 0.04 + rng() * 0.1, 0.62, sn[0], sn[1], sn[2]);
        } else if (phase < 0.55) {
          t = rng();
          var lx = side * (0.105 + t * 0.205) + jitter(0.003);
          var ly = ey + 0.054 * Math.sin(Math.PI * t) - 0.006 * t + jitter(0.003);
          add(lx, ly, headZAt(lx, ly) + 0.014, 0.72 + rng() * 0.22, 1, 0, 0, 1);
        } else if (phase < 0.76) {
          t = rng();
          var llx = side * (0.105 + t * 0.205) + jitter(0.003);
          var lly = ey - 0.038 * Math.sin(Math.PI * t) - 0.004 - 0.004 * t + jitter(0.003);
          add(llx, lly, headZAt(llx, lly) + 0.01, 0.42 + rng() * 0.2, 0.95, 0, 0, 1);
        } else if (phase < 0.96) {
          radius = Math.sqrt(rng()) * 0.034;
          angle = rng() * TAU;
          var rix = ex + Math.cos(angle) * radius;
          var riy = ey + Math.sin(angle) * radius;
          var riz = headZAt(ex, ey) + 0.008 + (radius < 0.012 ? 0.001 : 0.003);
          add(
            rix,
            riy,
            riz,
            radius < 0.012 ? 0.07 : 0.72 + rng() * 0.28,
            radius < 0.012 ? 0.8 : 1,
            0,
            0,
            1
          );
        } else {
          radius = Math.sqrt(rng()) * 0.008;
          angle = rng() * TAU;
          var hx = ex - 0.011 + Math.cos(angle) * radius;
          var hy = ey + 0.012 + Math.sin(angle) * radius;
          add(hx, hy, headZAt(ex, ey) + 0.017, 1, 1, 0, 0, 1);
        }
      }
    }

    /* Eyebrows */
    var nBrows = scaled(380, 24);
    var perBrow = Math.max(4, Math.round(nBrows / 2));
    for (side = -1; side <= 1; side += 2) {
      for (i = 0; i < perBrow; i += 1) {
        t = rng();
        var bx = side * (0.075 + t * 0.285) + jitter(0.004);
        var by = 0.425 + 0.035 * Math.sin(Math.PI * Math.pow(t, 0.75)) - 0.01 * t + jitter(0.013);
        var bz = headZAt(bx, by) + 0.014;
        var bn = headNormalAt(bx, by, bz);
        add(bx, by, bz, 0.34 + rng() * 0.3, 0.95, bn[0], bn[1], bn[2]);
      }
    }

    /* Nose: bridge, sides, tip, wings and nostril shadow */
    var noseTop = 0.375;
    var noseTip = -0.045;
    var nNoseRidge = scaled(300, 18);
    for (i = 0; i < nNoseRidge; i += 1) {
      t = rng();
      var halfW = 0.016 + 0.036 * t;
      var nrx = jitter(halfW);
      var nry = noseTop + (noseTip - noseTop) * t;
      var nrz = headZAt(nrx, nry) + 0.018 + 0.105 * Math.pow(t, 1.25);
      var nrn = headNormalAt(nrx, nry, nrz);
      var ridgeTone = 0.58 + 0.28 * (1 - Math.abs(nrx) / halfW) + rng() * 0.08;
      add(nrx, nry, nrz, ridgeTone, 1, nrn[0], nrn[1] * 0.5, nrn[2] + 0.35);
    }

    var nNoseSide = scaled(220, 16);
    for (i = 0; i < nNoseSide; i += 1) {
      t = rng();
      side = i % 2 === 0 ? -1 : 1;
      var nsx = side * (0.036 + 0.036 * t) + jitter(0.006);
      var nsy = 0.32 + (-0.07 - 0.32) * t;
      var nsz = headZAt(nsx, nsy) + 0.016 + 0.085 * Math.pow(t, 1.3);
      var nsn = headNormalAt(nsx, nsy, nsz);
      add(nsx, nsy, nsz, 0.32 + rng() * 0.22, 0.95, nsn[0] + side * 0.15, nsn[1] * 0.4, nsn[2] + 0.2);
    }

    var nNoseTip = scaled(140, 12);
    for (i = 0; i < nNoseTip; i += 1) {
      angle = rng() * TAU;
      radius = Math.sqrt(rng()) * 0.052;
      var ntx = Math.cos(angle) * radius;
      var nty = -0.055 + Math.sin(angle) * radius * 0.8;
      var ntz = headZAt(ntx, nty) + 0.108 - radius * 0.18;
      add(ntx, nty, ntz, 0.62 + rng() * 0.26, 1, Math.cos(angle) * 0.4, Math.sin(angle) * 0.4, 1);
    }

    var nWings = scaled(160, 12);
    for (i = 0; i < nWings; i += 1) {
      side = i % 2 === 0 ? -1 : 1;
      angle = rng() * TAU;
      radius = Math.sqrt(rng());
      var wgx = side * 0.075 + Math.cos(angle) * radius * 0.042;
      var wgy = -0.088 + Math.sin(angle) * radius * 0.032;
      var wgz = headZAt(wgx, wgy) + 0.056;
      add(wgx, wgy, wgz, 0.28 + rng() * 0.22, 0.9, 0, 0, 1);
    }

    var nNostril = scaled(80, 8);
    for (i = 0; i < nNostril; i += 1) {
      side = i % 2 === 0 ? -1 : 1;
      var nox = side * (0.042 + rng() * 0.022);
      var noy = -0.102 - rng() * 0.012;
      add(nox, noy, headZAt(nox, noy) + 0.05, 0.04 + rng() * 0.08, 0.8, 0, -0.4, 1);
    }

    /* Lips, Cupid's bow and mouth line */
    var lipW = 0.155;
    var nUpperLip = scaled(240, 16);
    for (i = 0; i < nUpperLip; i += 1) {
      var ux = (rng() * 2 - 1) * lipW;
      var ur = Math.abs(ux) / lipW;
      var uTop =
        MOUTH_Y +
        0.034 * (1 - 0.35 * Math.pow(ur, 1.6)) -
        0.01 * Math.exp(-Math.pow((Math.abs(ux) - 0.042) / 0.03, 2));
      var uy = MOUTH_Y + 0.004 + rng() * Math.max(0.004, uTop - MOUTH_Y - 0.004);
      var uz = headZAt(ux, uy) + 0.024 + 0.008 * (1 - ur * ur);
      add(ux + jitter(0.004), uy, uz, 0.3 + rng() * 0.22, 1, 0, 0, 1);
    }

    var nLowerLip = scaled(300, 18);
    for (i = 0; i < nLowerLip; i += 1) {
      var lpx = (rng() * 2 - 1) * lipW;
      var lpr = Math.abs(lpx) / lipW;
      var lBottom = MOUTH_Y - 0.062 * (1 - 0.55 * lpr * lpr);
      var lpy = MOUTH_Y - 0.004 - rng() * Math.max(0.004, Math.abs(lBottom - MOUTH_Y) - 0.004);
      var lpz = headZAt(lpx, lpy) + 0.026 + 0.014 * (1 - lpr * lpr);
      add(lpx + jitter(0.004), lpy, lpz, 0.36 + rng() * 0.22, 1, 0, 0, 1);
    }

    var nMouthLine = scaled(120, 8);
    for (i = 0; i < nMouthLine; i += 1) {
      var mcx = (rng() * 2 - 1) * lipW * 0.94;
      var mcr = Math.abs(mcx) / lipW;
      var mcy = MOUTH_Y + 0.002 - 0.005 * mcr * mcr + jitter(0.0025);
      add(mcx, mcy, headZAt(mcx, mcy) + 0.029, 0.04 + rng() * 0.08, 0.85, 0, 0, 1);
    }

    var nCorners = scaled(100, 8);
    for (i = 0; i < nCorners; i += 1) {
      side = i % 2 === 0 ? -1 : 1;
      var cox = side * (lipW * 0.94 + rng() * 0.018);
      var coy = MOUTH_Y + jitter(0.012);
      add(cox, coy, headZAt(cox, coy) + 0.024, 0.16 + rng() * 0.16, 0.9, 0, 0, 1);
    }

    /* Jawline and chin contour */
    var nContour = scaled(520, 30);
    var perJaw = Math.max(4, Math.round((nContour * 0.84) / 2));
    for (side = -1; side <= 1; side += 2) {
      for (i = 0; i < perJaw; i += 1) {
        t = rng();
        var jx = side * 0.455 * Math.pow(1 - t, 0.85) + jitter(0.006);
        var jy = 0.02 - 0.435 * Math.pow(t, 0.82) + jitter(0.007);
        var jz = headZAt(jx, jy) * 0.9 + 0.01 + jitter(0.012);
        var jn = headNormalAt(jx, jy, jz);
        add(jx, jy, jz, 0.44 + rng() * 0.28, 0.92, jn[0], jn[1] - 0.15, jn[2]);
      }
    }
    var nChin = Math.max(6, nContour - perJaw * 2);
    for (i = 0; i < nChin; i += 1) {
      angle = rng() * TAU;
      radius = Math.sqrt(rng());
      var chx = Math.cos(angle) * radius * 0.078;
      var chy = -0.405 + Math.sin(angle) * radius * 0.036;
      add(chx, chy, headZAt(chx, chy) * 0.94 + 0.035, 0.48 + rng() * 0.28, 1, chx * 0.5, -0.25, 1);
    }

    /* Ears, purely as subtle side volumes */
    var nEars = scaled(300, 16);
    var perEar = Math.max(4, Math.round(nEars / 2));
    for (side = -1; side <= 1; side += 2) {
      for (i = 0; i < perEar; i += 1) {
        angle = rng() * TAU;
        radius = Math.sqrt(rng());
        var erx = side * (0.468 + 0.034 * radius + 0.01 * Math.sin(angle));
        var ery = 0.195 + Math.cos(angle) * radius * 0.145;
        var erz = -0.03 + Math.sin(angle) * radius * 0.075;
        add(erx, ery, erz, 0.14 + rng() * 0.22, 0.7, side, 0.1, 0.18);
      }
    }

    /* Neck */
    var nNeck = scaled(1150, 60);
    for (i = 0; i < nNeck; i += 1) {
      t = rng();
      var niy = -0.36 - t * 0.27;
      angle = rng() * TAU;
      var nrxRad = 0.235 + t * 0.035;
      var nrzRad = 0.225 + t * 0.02;
      var nix = nrxRad * Math.sin(angle);
      var niz = -0.055 + nrzRad * Math.cos(angle);
      var frontNeck = Math.cos(angle) * 0.5 + 0.5;
      add(
        nix,
        niy,
        niz,
        0.18 + frontNeck * 0.22 + rng() * 0.14,
        1,
        Math.sin(angle) / nrxRad,
        0.18,
        Math.cos(angle) / nrzRad
      );
    }

    /* Shoulders and upper torso */
    var nShoulders = scaled(2800, 140);
    for (i = 0; i < nShoulders; i += 1) {
      t = rng();
      var shy = -0.56 - t * 0.62 + jitter(0.01);
      var shw = 0.25 + 0.72 * smoothstep(0, 0.34, t) + 0.05 * Math.pow(t, 1.5);
      var shd = 0.22 + 0.16 * smoothstep(0, 0.4, t) + 0.02 * t;
      angle = rng() * TAU;
      var shx = shw * Math.sin(angle);
      var shz = -0.065 + shd * Math.cos(angle);
      var frontChest = Math.cos(angle) * 0.5 + 0.5;
      add(
        shx,
        shy,
        shz,
        0.18 + frontChest * 0.3 + rng() * 0.12,
        1,
        Math.sin(angle) / shw,
        0.22 * smoothstep(0, 0.2, t),
        Math.cos(angle) / shd
      );
    }

    /* Peripheral floating motes */
    var nHalo = scaled(420, 24);
    for (i = 0; i < nHalo; i += 1) {
      var hz = rng() * 2 - 1;
      angle = rng() * TAU;
      var hrxy = Math.sqrt(1 - hz * hz);
      radius = 1.06 + rng() * 0.55;
      var hy2 = 0.08 + hrxy * Math.sin(angle) * radius * 0.8;
      if (hy2 < -0.72) {
        hy2 = -0.72 + rng() * 0.32;
      }
      var hx2 = hrxy * Math.cos(angle) * radius * 0.95;
      var hz2 = hz * radius * 0.55 + 0.08;
      add(hx2, hy2, hz2, 0.1 + rng() * 0.3, 0.4, hx2, hy2, hz2);
    }

    /* Head surface: skull, jaw taper, forehead, cheekbones and chin */
    var remaining = total - positions.length / 3;
    for (i = 0; i < remaining; i += 1) {
      var lat = Math.asin(rng() * 2 - 1);
      var lon = (rng() * 2 - 1) * Math.PI;
      var latT = lat / (Math.PI / 2);
      var cosLat = Math.cos(lat);
      var sinLon = Math.sin(lon);
      var cosLon = Math.cos(lon);
      var hpx = HEAD_RX * cosLat * sinLon;
      var hpy = HEAD_CENTER_Y + HEAD_RY * Math.sin(lat);
      var hpz = HEAD_RZ * cosLat * cosLon;
      var jawFactor = 0.7 + 0.3 * smoothstep(-1, -0.12, latT);
      hpx *= jawFactor;
      if (hpz < 0) {
        hpz *= 0.95;
      }
      var hfront = smoothstep(-0.1, 0.45, cosLon);
      hpz +=
        hfront *
        (0.022 * gauss(hpx, 0, 0.32) * gauss(hpy, HEAD_CENTER_Y + 0.38, 0.16) +
          0.018 * gauss(Math.abs(hpx), 0.29, 0.11) * gauss(hpy, HEAD_CENTER_Y + 0.01, 0.09) +
          0.028 * gauss(hpx, 0, 0.13) * gauss(hpy, HEAD_CENTER_Y - 0.44, 0.08));
      hpx +=
        Math.sign(hpx) *
        hfront *
        0.018 *
        gauss(hpy, HEAD_CENTER_Y + 0.06, 0.12) *
        Math.max(0, 1 - Math.pow(Math.abs(hpx) / HEAD_RX, 2));
      var radial = 0.984 + rng() * 0.024;
      hpx *= radial;
      hpy = HEAD_CENTER_Y + (hpy - HEAD_CENTER_Y) * radial;
      hpz *= radial;
      var htint = 0.2 + rng() * 0.24 + hfront * (0.1 + rng() * 0.14) + (hpz > 0.35 ? 0.08 : 0);
      var hn = headNormalAt(hpx, hpy, hpz);
      add(hpx, hpy, hpz, htint, 1, hn[0], hn[1], hn[2]);
    }

    return {
      positions: new Float32Array(positions),
      normals: new Float32Array(normals),
      seeds: new Float32Array(seeds),
      tints: new Float32Array(tints),
      strengths: new Float32Array(strengths),
      count: positions.length / 3,
    };
  }

  var VERTEX_SOURCE = [
    "attribute vec3 aPos;",
    "attribute vec3 aNormal;",
    "attribute vec3 aSeed;",
    "attribute float aTint;",
    "attribute float aStrength;",
    "uniform float uTime;",
    "uniform vec2 uPointer;",
    "uniform float uEnergy;",
    "uniform float uSpread;",
    "uniform float uSize;",
    "uniform float uDpr;",
    "uniform float uMouth;",
    "uniform float uListen;",
    "uniform float uThink;",
    "varying float vTint;",
    "varying float vAlpha;",
    "void main() {",
    "  vec3 p = aPos;",
    "  vec3 n = normalize(aNormal);",
    "  float phase = aSeed.x * 6.2831853;",
    "  float speed = 0.38 + uEnergy * 0.72;",
    "  float drift = (0.0022 + uEnergy * 0.0058) * (0.55 + aSeed.y * 0.85);",
    "  p.x += sin(uTime * speed + aSeed.y * 6.2831853) * drift;",
    "  p.y += cos(uTime * speed * 0.86 + aSeed.z * 6.2831853) * drift;",
    "  p.z += sin(uTime * speed * 0.7 + phase) * drift * 0.7;",
    "  p.y += sin(uTime * 0.78) * 0.0045 * smoothstep(-0.8, 0.55, p.y);",
    "  float listenWave = sin(uTime * 2.1 + p.y * 9.0 + phase * 0.35);",
    "  p += n * listenWave * 0.005 * uListen;",
    "  p.x += sin(uTime * 1.7 + p.y * 5.0 + phase) * 0.006 * uThink;",
    "  p.z += cos(uTime * 1.4 + p.y * 4.0 + phase) * 0.006 * uThink;",
    "  float mouthMask = (1.0 - smoothstep(0.035, 0.17, abs(p.x)))",
    "    * (1.0 - smoothstep(0.01, 0.085, abs(p.y + 0.095)))",
    "    * smoothstep(0.28, 0.42, p.z);",
    "  float lower = 1.0 - smoothstep(-0.12, -0.075, p.y);",
    "  p.y -= uMouth * mouthMask * lower * 0.038;",
    "  float spreadK = 1.0 + uSpread * (0.55 + aSeed.z * 0.9);",
    "  p *= spreadK;",
    "  float yaw = uPointer.x * 0.314 + sin(uTime * 0.23) * 0.03;",
    "  float pitch = uPointer.y * 0.1745 + sin(uTime * 0.17) * 0.008;",
    "  vec3 pivot = vec3(0.0, -0.12, 0.0);",
    "  vec3 q = p - pivot;",
    "  vec3 nq = n;",
    "  float cyaw = cos(yaw);",
    "  float syaw = sin(yaw);",
    "  q.xz = vec2(cyaw * q.x + syaw * q.z, -syaw * q.x + cyaw * q.z);",
    "  nq.xz = vec2(cyaw * nq.x + syaw * nq.z, -syaw * nq.x + cyaw * nq.z);",
    "  float cpitch = cos(pitch);",
    "  float spitch = sin(pitch);",
    "  q.yz = vec2(cpitch * q.y - spitch * q.z, spitch * q.y + cpitch * q.z);",
    "  nq.yz = vec2(cpitch * nq.y - spitch * nq.z, spitch * nq.y + cpitch * nq.z);",
    "  p = q + pivot;",
    "  p.x += uPointer.x * 0.012;",
    "  p.y -= uPointer.y * 0.01;",
    "  float denom = 4.0 - p.z;",
    "  gl_Position = vec4(p.x * 3.6 / denom, p.y * 3.6 / denom, 0.0, 1.0);",
    "  vec3 lightDir = normalize(vec3(-0.34, 0.5, 0.8));",
    "  float ndl = max(dot(nq, lightDir), 0.0);",
    "  float frontLight = smoothstep(-0.5, 0.55, p.z);",
    "  float shade = clamp(0.12 + 0.58 * ndl + 0.30 * frontLight, 0.0, 1.0);",
    "  float bottomFade = mix(0.02, 1.0, smoothstep(-0.9, -0.55, aPos.y));",
    "  float baseSize = mix(0.8, 2.0, pow(aSeed.y, 1.35));",
    "  gl_PointSize = clamp(baseSize * (4.0 / denom) * uSize * uDpr, 1.0, 2.1 * uSize * uDpr);",
    "  vTint = aTint;",
    "  vAlpha = mix(0.25, 0.95, shade) * aStrength * bottomFade;",
    "}",
  ].join("\n");

  var FRAGMENT_SOURCE = [
    "precision mediump float;",
    "varying float vTint;",
    "varying float vAlpha;",
    "void main() {",
    "  vec2 c = gl_PointCoord - vec2(0.5);",
    "  float d = length(c);",
    "  if (d > 0.5) discard;",
    "  float soft = 1.0 - smoothstep(0.28, 0.5, d);",
    "  float core = 1.0 - smoothstep(0.0, 0.28, d);",
    "  vec3 shadow = vec3(0.322, 0.408, 0.306);",
    "  vec3 sage = vec3(0.718, 0.816, 0.694);",
    "  vec3 highlight = vec3(0.867, 0.922, 0.839);",
    "  float tint = clamp(vTint, 0.0, 1.0);",
    "  vec3 col = tint < 0.5 ? mix(shadow, sage, tint * 2.0) : mix(sage, highlight, (tint - 0.5) * 2.0);",
    "  col += core * 0.08 * highlight;",
    "  float alpha = vAlpha * (0.55 * soft + 0.45 * core);",
    "  gl_FragColor = vec4(col, alpha);",
    "}",
  ].join("\n");

  function compileShader(gl, type, source) {
    var shader = gl.createShader(type);
    if (!shader) {
      throw new Error("shader allocation failed");
    }
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      var info = gl.getShaderInfoLog(shader) || "shader compile failed";
      gl.deleteShader(shader);
      throw new Error(info);
    }
    return shader;
  }

  function setupWebGL(targetCanvas) {
    var options = {
      alpha: true,
      antialias: false,
      depth: false,
      stencil: false,
      powerPreference: "low-power",
    };
    var gl = null;
    try {
      gl =
        targetCanvas.getContext("webgl", options) ||
        targetCanvas.getContext("experimental-webgl", options);
    } catch (error) {
      gl = null;
    }
    if (!gl) {
      return null;
    }

    var vertexShader = null;
    var fragmentShader = null;
    var program = null;
    var buffer = null;

    try {
      vertexShader = compileShader(gl, gl.VERTEX_SHADER, VERTEX_SOURCE);
      fragmentShader = compileShader(gl, gl.FRAGMENT_SHADER, FRAGMENT_SOURCE);
      program = gl.createProgram();
      if (!program) {
        throw new Error("program allocation failed");
      }
      gl.attachShader(program, vertexShader);
      gl.attachShader(program, fragmentShader);
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
        throw new Error(gl.getProgramInfoLog(program) || "program link failed");
      }

      var particles = buildParticles(particleTarget("webgl"));
      var strideFloats = 11;
      var stride = strideFloats * 4;
      var data = new Float32Array(particles.count * strideFloats);
      for (var i = 0; i < particles.count; i += 1) {
        var o = i * strideFloats;
        var p3 = i * 3;
        data[o] = particles.positions[p3];
        data[o + 1] = particles.positions[p3 + 1];
        data[o + 2] = particles.positions[p3 + 2];
        data[o + 3] = particles.normals[p3];
        data[o + 4] = particles.normals[p3 + 1];
        data[o + 5] = particles.normals[p3 + 2];
        data[o + 6] = particles.seeds[p3];
        data[o + 7] = particles.seeds[p3 + 1];
        data[o + 8] = particles.seeds[p3 + 2];
        data[o + 9] = particles.tints[i];
        data[o + 10] = particles.strengths[i];
      }

      buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);

      gl.useProgram(program);
      var aPos = gl.getAttribLocation(program, "aPos");
      var aNormal = gl.getAttribLocation(program, "aNormal");
      var aSeed = gl.getAttribLocation(program, "aSeed");
      var aTint = gl.getAttribLocation(program, "aTint");
      var aStrength = gl.getAttribLocation(program, "aStrength");
      if (aPos < 0 || aNormal < 0 || aSeed < 0 || aTint < 0 || aStrength < 0) {
        throw new Error("missing particle attributes");
      }
      gl.enableVertexAttribArray(aPos);
      gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, stride, 0);
      gl.enableVertexAttribArray(aNormal);
      gl.vertexAttribPointer(aNormal, 3, gl.FLOAT, false, stride, 3 * 4);
      gl.enableVertexAttribArray(aSeed);
      gl.vertexAttribPointer(aSeed, 3, gl.FLOAT, false, stride, 6 * 4);
      gl.enableVertexAttribArray(aTint);
      gl.vertexAttribPointer(aTint, 1, gl.FLOAT, false, stride, 9 * 4);
      gl.enableVertexAttribArray(aStrength);
      gl.vertexAttribPointer(aStrength, 1, gl.FLOAT, false, stride, 10 * 4);

      var uniforms = {
        time: gl.getUniformLocation(program, "uTime"),
        pointer: gl.getUniformLocation(program, "uPointer"),
        energy: gl.getUniformLocation(program, "uEnergy"),
        spread: gl.getUniformLocation(program, "uSpread"),
        size: gl.getUniformLocation(program, "uSize"),
        dpr: gl.getUniformLocation(program, "uDpr"),
        mouth: gl.getUniformLocation(program, "uMouth"),
        listen: gl.getUniformLocation(program, "uListen"),
        think: gl.getUniformLocation(program, "uThink"),
      };

      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.disable(gl.DEPTH_TEST);
      gl.clearColor(0, 0, 0, 0);

      var disposed = false;
      var webglRenderer = {
        kind: "webgl",
        count: particles.count,
        draw: function (time) {
          if (disposed || gl.isContextLost()) {
            return;
          }
          gl.viewport(0, 0, targetCanvas.width, targetCanvas.height);
          gl.clear(gl.COLOR_BUFFER_BIT);
          gl.useProgram(program);
          gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
          gl.uniform1f(uniforms.time, time);
          gl.uniform2f(uniforms.pointer, pointerCur.x, pointerCur.y);
          gl.uniform1f(uniforms.energy, mood.energy);
          gl.uniform1f(uniforms.spread, mood.spread);
          gl.uniform1f(uniforms.mouth, mood.mouth);
          gl.uniform1f(uniforms.listen, mood.listen);
          gl.uniform1f(uniforms.think, mood.think);
          gl.uniform1f(uniforms.size, clamp(canvasCssWidth / 590, 0.86, 1.08) * mood.size);
          gl.uniform1f(uniforms.dpr, canvasDpr);
          gl.drawArrays(gl.POINTS, 0, particles.count);
        },
        onResize: function () {
          if (!disposed && !gl.isContextLost()) {
            gl.viewport(0, 0, targetCanvas.width, targetCanvas.height);
          }
        },
        dispose: function () {
          if (disposed) {
            return;
          }
          disposed = true;
          try {
            if (buffer) {
              gl.deleteBuffer(buffer);
            }
            if (program) {
              gl.deleteProgram(program);
            }
            if (vertexShader) {
              gl.deleteShader(vertexShader);
            }
            if (fragmentShader) {
              gl.deleteShader(fragmentShader);
            }
            var lose = gl.getExtension("WEBGL_lose_context");
            if (lose) {
              lose.loseContext();
            }
          } catch (error) {
            /* context already gone */
          }
        },
      };

      targetCanvas.addEventListener(
        "webglcontextlost",
        function (event) {
          event.preventDefault();
          if (targetCanvas !== canvas || renderer !== webglRenderer) {
            return;
          }
          stopParticles();
          try {
            webglRenderer.dispose();
          } catch (error) {
            /* already lost */
          }
          renderer = null;
          initCanvas2D();
          if (renderer) {
            resizeCanvas();
            if (paused) {
              snapMood();
              drawParticles(particleTime);
            } else {
              startParticles();
            }
          }
        },
        false
      );

      return webglRenderer;
    } catch (error) {
      try {
        if (buffer) {
          gl.deleteBuffer(buffer);
        }
        if (program) {
          gl.deleteProgram(program);
        }
        if (vertexShader) {
          gl.deleteShader(vertexShader);
        }
        if (fragmentShader) {
          gl.deleteShader(fragmentShader);
        }
      } catch (cleanupError) {
        /* ignore cleanup failure */
      }
      return null;
    }
  }

  function replaceCanvas() {
    if (!canvas || !canvas.parentNode) {
      return canvas;
    }
    var fresh = canvas.cloneNode(false);
    canvas.parentNode.replaceChild(fresh, canvas);
    canvas = fresh;
    return fresh;
  }

  function showCssFallback() {
    particleFallbackShown = true;
    stopParticles();
    if (canvas) {
      canvas.hidden = true;
    }
    if (cssFallback) {
      cssFallback.hidden = false;
    }
    renderer = {
      kind: "css",
      draw: function () {},
      onResize: function () {},
      dispose: function () {},
    };
  }

  function initCanvas2D() {
    renderer = null;
    if (!canvas) {
      return;
    }
    try {
      canvas = replaceCanvas();
      var ctx = canvas.getContext("2d", { alpha: true });
      if (!ctx) {
        return;
      }
      var particles = buildParticles(particleTarget("canvas2d"));
      var count = particles.count;
      var order = new Uint32Array(count);
      var depth = new Float32Array(count);
      for (var i = 0; i < count; i += 1) {
        order[i] = i;
      }
      var screenX = new Float32Array(count);
      var screenY = new Float32Array(count);
      var screenR = new Float32Array(count);
      var screenAlpha = new Float32Array(count);
      var screenTint = new Float32Array(count);

      function sortByDepth() {
        Array.prototype.sort.call(order, function (a, b) {
          return depth[a] - depth[b];
        });
      }

      renderer = {
        kind: "canvas2d",
        count: count,
        draw: function (time) {
          if (!renderer || renderer.kind !== "canvas2d") {
            return;
          }
          var w = canvas ? canvas.width : 0;
          var h = canvas ? canvas.height : 0;
          if (!w || !h) {
            return;
          }
          ctx.clearRect(0, 0, w, h);
          var yaw = pointerCur.x * 0.314 + Math.sin(time * 0.23) * 0.03;
          var pitch = pointerCur.y * 0.1745 + Math.sin(time * 0.17) * 0.008;
          var cyaw = Math.cos(yaw);
          var syaw = Math.sin(yaw);
          var cpitch = Math.cos(pitch);
          var spitch = Math.sin(pitch);
          var spreadK = 1 + mood.spread * 0.72;
          var minSide = Math.min(w, h);

          for (var j = 0; j < count; j += 1) {
            var p3 = j * 3;
            var px = particles.positions[p3];
            var py = particles.positions[p3 + 1];
            var pz = particles.positions[p3 + 2];
            var sx0 = particles.seeds[p3];
            var sy0 = particles.seeds[p3 + 1];
            var sz0 = particles.seeds[p3 + 2];
            var speed = 0.38 + mood.energy * 0.72;
            var drift = (0.0022 + mood.energy * 0.0058) * (0.55 + sy0 * 0.85);
            px += Math.sin(time * speed + sy0 * TAU) * drift;
            py += Math.cos(time * speed * 0.86 + sz0 * TAU) * drift;
            pz += Math.sin(time * speed * 0.7 + sx0 * TAU) * drift * 0.7;
            py += Math.sin(time * 0.78) * 0.0045 * smoothstep(-0.8, 0.55, py);
            var nx = particles.normals[p3];
            var ny = particles.normals[p3 + 1];
            var nz = particles.normals[p3 + 2];
            var listenWave = Math.sin(time * 2.1 + py * 9 + sx0 * 2.2);
            px += nx * listenWave * 0.005 * mood.listen;
            py += ny * listenWave * 0.005 * mood.listen;
            px += Math.sin(time * 1.7 + py * 5 + sx0 * TAU) * 0.006 * mood.think;
            pz += Math.cos(time * 1.4 + py * 4 + sx0 * TAU) * 0.006 * mood.think;

            var mouthMask =
              (1 - smoothstep(0.035, 0.17, Math.abs(px))) *
              (1 - smoothstep(0.01, 0.085, Math.abs(py + 0.095))) *
              smoothstep(0.28, 0.42, pz);
            var lower = 1 - smoothstep(-0.12, -0.075, py);
            py -= mood.mouth * mouthMask * lower * 0.038;

            px *= spreadK;
            py = (py + 0.12) * spreadK - 0.12;
            pz *= spreadK;

            var qx = px;
            var qy = py + 0.12;
            var qz = pz;
            var rx = cyaw * qx + syaw * qz;
            var rz = -syaw * qx + cyaw * qz;
            var ry = cpitch * qy - spitch * rz;
            var rz2 = spitch * qy + cpitch * rz;
            py = ry - 0.12;
            pz = rz2;
            px = rx;
            px += pointerCur.x * 0.012;
            py -= pointerCur.y * 0.01;

            var nqx = cyaw * nx + syaw * nz;
            var nqz = -syaw * nx + cyaw * nz;
            var nqy = cpitch * ny - spitch * nqz;
            var nqz2 = spitch * ny + cpitch * nqz;
            var denom = CAMERA_Z - pz;
            var ndcX = (px * FOCAL) / denom;
            var ndcY = (py * FOCAL) / denom;
            screenX[j] = (ndcX * 0.5 + 0.5) * w;
            screenY[j] = (0.5 - ndcY * 0.5) * h;
            var frontLight = smoothstep(-0.5, 0.55, pz);
            var lightTerm = Math.max(0, nqx * -0.34 + nqy * 0.5 + nqz2 * 0.8);
            var shade = clamp(0.12 + 0.58 * lightTerm + 0.3 * frontLight, 0, 1);
            var bottomFade = 0.02 + 0.98 * smoothstep(-0.9, -0.55, particles.positions[p3 + 1]);
            var sizeBase = 0.8 + 1.2 * Math.pow(sy0, 1.35);
            var radius = clamp(sizeBase * (FOCAL / denom) * (minSide / 590) * 0.5 * mood.size, 0.4, 2.1 * canvasDpr);
            screenR[j] = radius;
            screenAlpha[j] = (0.25 + 0.7 * shade) * particles.strengths[j] * bottomFade;
            screenTint[j] = particles.tints[j];
            depth[j] = pz;
          }

          sortByDepth();
          for (var k = 0; k < count; k += 1) {
            var idx = order[k];
            var alpha = screenAlpha[idx];
            if (alpha <= 0.02) {
              continue;
            }
            var tint = screenTint[idx];
            var r, g, b;
            if (tint < 0.5) {
              var t1 = tint * 2;
              r = 0.322 + (0.718 - 0.322) * t1;
              g = 0.408 + (0.816 - 0.408) * t1;
              b = 0.306 + (0.694 - 0.306) * t1;
            } else {
              var t2 = (tint - 0.5) * 2;
              r = 0.718 + (0.867 - 0.718) * t2;
              g = 0.816 + (0.922 - 0.816) * t2;
              b = 0.694 + (0.839 - 0.694) * t2;
            }
            ctx.fillStyle =
              "rgba(" +
              Math.round(r * 255) +
              "," +
              Math.round(g * 255) +
              "," +
              Math.round(b * 255) +
              "," +
              clamp(alpha * 0.8, 0, 1).toFixed(3) +
              ")";
            ctx.beginPath();
            ctx.arc(screenX[idx], screenY[idx], Math.max(0.4, screenR[idx]), 0, TAU);
            ctx.fill();
          }
        },
        onResize: function () {},
        dispose: function () {
          ctx.clearRect(0, 0, canvas ? canvas.width : 0, canvas ? canvas.height : 0);
        },
      };
    } catch (error) {
      renderer = null;
    }
  }

  function resizeCanvas() {
    if (!visual) {
      return;
    }
    if (canvas && canvas.hidden) {
      return;
    }
    var rect = visual.getBoundingClientRect();
    var cssW = Math.max(280, Math.round(rect.width || 560));
    var cssH = Math.max(280, Math.round(rect.height || 560));
    canvasCssWidth = cssW;
    canvasCssHeight = cssH;
    canvasDpr = Math.min(window.devicePixelRatio || 1, 2);
    if (renderer && renderer.kind === "css") {
      return;
    }
    if (canvas) {
      var nextW = Math.max(1, Math.round(cssW * canvasDpr));
      var nextH = Math.max(1, Math.round(cssH * canvasDpr));
      if (canvas.width !== nextW || canvas.height !== nextH) {
        canvas.width = nextW;
        canvas.height = nextH;
      }
    }
  }

  function drawParticles(time) {
    if (renderer) {
      renderer.draw(time);
    }
  }

  function particleFrame(ts) {
    particleRaf = 0;
    if (paused || !renderer) {
      return;
    }
    if (document.visibilityState === "hidden") {
      particleLastTs = 0;
      return;
    }
    var dt = particleLastTs ? Math.min(0.05, Math.max(0, (ts - particleLastTs) / 1000)) : 0.016;
    particleLastTs = ts;
    if (!particlesVisible) {
      particleRaf = requestAnimationFrame(particleFrame);
      return;
    }
    particleTime += dt;
    updatePointer(dt);
    updateMood(dt);
    resizeCanvas();
    drawParticles(particleTime);
    particleRaf = requestAnimationFrame(particleFrame);
  }

  function startParticles() {
    if (particleRaf || paused || !renderer) {
      return;
    }
    if (document.visibilityState === "hidden") {
      return;
    }
    particleLastTs = 0;
    particleRaf = requestAnimationFrame(particleFrame);
  }

  function stopParticles() {
    if (particleRaf) {
      cancelAnimationFrame(particleRaf);
      particleRaf = 0;
    }
    particleLastTs = 0;
  }

  function initParticles() {
    stopParticles();
    if (renderer && renderer.dispose) {
      try {
        renderer.dispose();
      } catch (error) {
        /* ignore renderer disposal failure */
      }
    }
    renderer = null;

    if (!canvas) {
      showCssFallback();
      return;
    }

    canvas.hidden = false;
    if (cssFallback) {
      cssFallback.hidden = true;
    }
    canvas = replaceCanvas();

    var glRenderer = setupWebGL(canvas);
    if (glRenderer) {
      renderer = glRenderer;
      particleFallbackShown = false;
      resizeCanvas();
      return;
    }

    initCanvas2D();
    if (renderer) {
      particleFallbackShown = false;
      resizeCanvas();
      return;
    }

    showCssFallback();
  }

  /* ==========================================================================
     Glyph mound: an organic heap of glyphs rising inside the composer.
     ========================================================================== */

  var GLYPH_POOL = ["+", ".", ":", "*", "0", "1"];
  var GLYPH_PRIMARY = "#b7d0b1";
  var GLYPH_SECONDARY = "#758d70";
  var GLYPH_MODES = {
    idle: 1,
    typing: 1.45,
    listening: 1.75,
    processing: 1.95,
    speaking: 2.1,
  };

  var glyph = {
    ctx: null,
    grains: [],
    raf: 0,
    lastTs: 0,
    width: 0,
    height: 0,
    dpr: 1,
    time: 0,
    mode: "idle",
    amplitude: 0,
    amplitudeTarget: 0,
    pulse: 0,
    modeUntil: 0,
    visible: true,
    initialized: false,
  };

  function glyphTargetCount() {
    return (window.innerWidth || 1024) < 600 ? 150 : 350;
  }

  function buildGlyphMound() {
    var count = glyphTargetCount();
    var rng = createRng(31052026);
    var grains = [];
    for (var i = 0; i < count; i += 1) {
      var u = rng() + rng() - 1;
      var au = Math.abs(u);
      var profile = Math.pow(Math.max(0, 1 - Math.pow(au, 1.45)), 0.9);
      var v = Math.pow(rng(), 1.5);
      var xNorm = 0.5 + u * 0.36 * (0.68 + 0.32 * profile);
      var yNorm = 0.89 - profile * (0.12 + 0.62 * v);
      var z = clamp(0.45 - v * 0.75 + (rng() - 0.5) * 0.65, -1, 1);
      var charIndex = Math.floor(rng() * GLYPH_POOL.length);
      grains.push({
        u: u,
        v: v,
        profile: profile,
        z: z,
        xNorm: xNorm,
        yNorm: yNorm,
        char: GLYPH_POOL[charIndex],
        tone: rng() < 0.65 ? 0 : 1,
        sizeNorm: 0.82 + rng() * 0.52,
        opacity: 0.16 + rng() * 0.67,
        phase: rng() * TAU,
        speed: 0.65 + rng() * 0.95,
        sway: 0.6 + rng() * 1.1,
        fontScale: -1,
        fonts: ["", "", "", ""],
        x: 0,
        y: 0,
        vx: 0,
        vy: 0,
      });
    }
    grains.sort(function (a, b) {
      return a.z - b.z;
    });
    glyph.grains = grains;
    glyph.initialized = true;
    glyphMetrics();
    drawGlyphStatic();
  }

  function glyphMetrics() {
    if (!glyphCanvas) {
      return false;
    }
    var rect = glyphCanvas.getBoundingClientRect();
    var parentRect = glyphCanvas.parentNode
      ? glyphCanvas.parentNode.getBoundingClientRect()
      : rect;
    var w = Math.round(Math.max(rect.width, parentRect.width, 0));
    var h = Math.round(Math.max(rect.height, parentRect.height, 0));
    if (w < 2) {
      w = Math.max(260, Math.min(window.innerWidth - 32, 740));
    }
    if (h < 2) {
      h = (window.innerWidth || 1024) < 600 ? 52 : 60;
    }
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (w === glyph.width && h === glyph.height && dpr === glyph.dpr) {
      return false;
    }
    glyph.width = w;
    glyph.height = h;
    glyph.dpr = dpr;
    glyphCanvas.width = Math.max(1, Math.round(w * dpr));
    glyphCanvas.height = Math.max(1, Math.round(h * dpr));
    var baseSize = clamp(h * 0.19, 7, 12);
    for (var i = 0; i < glyph.grains.length; i += 1) {
      var g = glyph.grains[i];
      if (g.fontScale !== baseSize) {
        g.fontScale = baseSize;
        for (var s = 0; s < 4; s += 1) {
          var px = Math.max(5, Math.round(baseSize * g.sizeNorm * (0.82 + s * 0.1) * 10) / 10);
          g.fonts[s] = "600 " + px + "px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace";
        }
        if (!g.x && !g.y) {
          g.x = g.xNorm * w;
          g.y = g.yNorm * h;
        }
      }
    }
    return true;
  }

  function glyphFontFor(g) {
    var depthScale = (g.z + 1) * 0.5;
    var index = depthScale < 0.3 ? 0 : depthScale < 0.55 ? 1 : depthScale < 0.8 ? 2 : 3;
    return g.fonts[index];
  }

  function drawGlyphStatic() {
    if (!glyph.ctx || !glyph.width || !glyph.height) {
      return;
    }
    var ctx = glyph.ctx;
    ctx.setTransform(glyph.dpr, 0, 0, glyph.dpr, 0, 0);
    ctx.clearRect(0, 0, glyph.width, glyph.height);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (var i = 0; i < glyph.grains.length; i += 1) {
      var g = glyph.grains[i];
      var hx = g.xNorm * glyph.width;
      var hy = g.yNorm * glyph.height;
      g.x = hx;
      g.y = hy;
      var alpha = clamp(g.opacity * (0.82 + (g.z + 1) * 0.12), 0.15, 0.85);
      ctx.globalAlpha = alpha;
      ctx.fillStyle = g.tone === 0 ? GLYPH_PRIMARY : GLYPH_SECONDARY;
      ctx.font = glyphFontFor(g);
      ctx.fillText(g.char, g.x, g.y);
    }
    ctx.globalAlpha = 1;
  }

  function glyphSetMode(mode) {
    if (!GLYPH_MODES[mode]) {
      mode = "idle";
    }
    glyph.mode = mode;
    if (paused || !glyph.visible) {
      return;
    }
    startGlyphMound();
  }

  function glyphSetAmplitude(value) {
    var amount = clamp(Number(value) || 0, 0, 1);
    glyph.amplitudeTarget = amount;
    if (paused || !glyph.visible) {
      glyph.amplitude = amount;
      drawGlyphStatic();
      return;
    }
    startGlyphMound();
  }

  function glyphImpulse(strength, radial) {
    glyph.pulse = Math.min(1, glyph.pulse + strength);
    if (paused || !glyph.visible || !glyph.grains.length) {
      return;
    }
    var push = strength * 42;
    for (var i = 0; i < glyph.grains.length; i += 1) {
      var g = glyph.grains[i];
      var weight = 0.45 + g.sizeNorm * 0.55;
      var jitterK = 0.7 + 0.3 * Math.sin(g.phase * 2.3);
      g.vy -= push * weight * jitterK * (radial ? 1.2 : 0.75);
      if (radial) {
        g.vx += Math.sign(g.u || 0.01) * (0.35 + Math.abs(g.u)) * push * 0.55;
      }
    }
    startGlyphMound();
  }

  function glyphFrame(ts) {
    glyph.raf = 0;
    if (paused || !glyph.visible || !glyph.ctx) {
      return;
    }
    if (document.visibilityState === "hidden") {
      glyph.lastTs = 0;
      return;
    }
    var elapsed = glyph.lastTs ? ts - glyph.lastTs : 34;
    if (elapsed < 32) {
      glyph.raf = requestAnimationFrame(glyphFrame);
      return;
    }
    glyph.lastTs = ts;
    var dt = Math.min(0.06, elapsed / 1000);
    glyph.time += dt;
    glyph.amplitude += (glyph.amplitudeTarget - glyph.amplitude) * (1 - Math.exp(-dt * 6));
    glyph.pulse *= Math.exp(-dt * 2.6);
    if (glyph.mode === "typing" && ts > glyph.modeUntil) {
      glyph.mode = "idle";
    }

    var modeEnergy = GLYPH_MODES[glyph.mode] || 1;
    var energy = modeEnergy + glyph.pulse * 0.8 + glyph.amplitude * 1.4;
    var k = 44;
    var damp = Math.exp(-dt * 7.2);
    var w = glyph.width;
    var h = glyph.height;
    var time = glyph.time;
    var ctx = glyph.ctx;
    var i;
    var g;

    for (i = 0; i < glyph.grains.length; i += 1) {
      g = glyph.grains[i];
      var homeX = g.xNorm * w;
      var heave =
        glyph.amplitude * (4 + 8 * g.profile) +
        glyph.pulse * (1.2 + g.profile * 2.4);
      var homeY = g.yNorm * h - heave - Math.sin(time * 0.9 + g.phase) * glyph.amplitude * 2.2;
      var driftX =
        Math.sin(time * g.speed * (0.65 + energy * 0.35) + g.phase) *
        (0.45 + energy * 0.55) *
        g.sway;
      var driftY =
        Math.cos(time * g.speed * 0.82 + g.phase * 1.3) *
        (0.35 + energy * 0.35) *
        (0.6 + g.profile * 0.5);
      var targetX = homeX + driftX;
      var targetY = homeY + driftY;
      g.vx += ((targetX - g.x) * k + (homeX - g.x) * 5) * dt;
      g.vy += ((targetY - g.y) * k + (homeY - g.y) * 5 - g.profile * energy * 7) * dt;
      g.vx *= damp;
      g.vy *= damp;
      g.x += g.vx * dt;
      g.y += g.vy * dt;
    }

    ctx.setTransform(glyph.dpr, 0, 0, glyph.dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (i = 0; i < glyph.grains.length; i += 1) {
      g = glyph.grains[i];
      var depthK = 0.78 + ((g.z + 1) * 0.5) * 0.34;
      var energyLift = 0.86 + Math.min(0.14, (energy - 1) * 0.14);
      var alpha = clamp(g.opacity * depthK * energyLift, 0.15, 0.85);
      ctx.globalAlpha = alpha;
      ctx.fillStyle = g.tone === 0 ? GLYPH_PRIMARY : GLYPH_SECONDARY;
      ctx.font = glyphFontFor(g);
      ctx.fillText(g.char, g.x, g.y);
    }
    ctx.globalAlpha = 1;
    glyph.raf = requestAnimationFrame(glyphFrame);
  }

  function startGlyphMound() {
    if (glyph.raf || paused || !glyph.visible || !glyph.ctx) {
      return;
    }
    if (document.visibilityState === "hidden") {
      return;
    }
    glyph.lastTs = 0;
    glyph.raf = requestAnimationFrame(glyphFrame);
  }

  function stopGlyphMound() {
    if (glyph.raf) {
      cancelAnimationFrame(glyph.raf);
      glyph.raf = 0;
    }
    glyph.lastTs = 0;
  }

  function resizeGlyphMound() {
    var changed = glyphMetrics();
    if (changed) {
      if (paused) {
        drawGlyphStatic();
      } else {
        startGlyphMound();
      }
    }
  }

  function initGlyphMound() {
    if (!glyphCanvas) {
      return;
    }
    var ctx = glyphCanvas.getContext("2d", { alpha: true });
    if (!ctx) {
      if (glyphCanvas.parentNode) {
        glyphCanvas.parentNode.hidden = true;
      }
      return;
    }
    glyph.ctx = ctx;
    buildGlyphMound();
  }

  /* ==========================================================================
     Pointer tracking, motion preference, resizing and lifecycle
     ========================================================================== */

  function syncVisualState() {
    var shown = state === "idle" && pointerActive ? "cursor_tracking" : state;
    stage.dataset.aiState = shown;
    if (stateLabel) {
      stateLabel.textContent = "AI preview state: " + shown.replace(/_/g, " ");
    }
  }

  function resetPointer() {
    pointerActive = false;
    pointerTarget.x = 0;
    pointerTarget.y = 0;
    if (state === "idle") {
      syncVisualState();
    }
  }

  function snapPointer(x, y) {
    var nx = clamp(Number(x) || 0, -1, 1);
    var ny = clamp(Number(y) || 0, -1, 1);
    pointerTarget.x = nx;
    pointerTarget.y = ny;
    pointerCur.x = nx;
    pointerCur.y = ny;
    pointerVel.x = 0;
    pointerVel.y = 0;
    pointerActive = Math.abs(nx) > 0.0001 || Math.abs(ny) > 0.0001;
    if (state === "idle") {
      syncVisualState();
    }
    drawParticles(particleTime);
    return { x: pointerCur.x, y: pointerCur.y };
  }

  if (stage && visual) {
    stage.addEventListener("pointermove", function (event) {
      if (event.pointerType === "touch" || paused) {
        return;
      }
      var rect = visual.getBoundingClientRect();
      if (!rect.width || !rect.height) {
        return;
      }
      var nx = clamp((event.clientX - (rect.left + rect.width / 2)) / (rect.width * 0.5), -1, 1);
      var ny = clamp(-(event.clientY - (rect.top + rect.height / 2)) / (rect.height * 0.5), -1, 1);
      pointerTarget.x = nx;
      pointerTarget.y = ny;
      if (!pointerActive) {
        pointerActive = true;
        if (state === "idle") {
          syncVisualState();
        }
      }
    });

    stage.addEventListener("pointerleave", resetPointer);
  }

  window.addEventListener("blur", resetPointer);

  function handleMotionChange(event) {
    var nextPaused = Boolean(event && event.detail && event.detail.paused);
    paused = nextPaused;
    if (paused) {
      pointerActive = false;
      pointerTarget.x = 0;
      pointerTarget.y = 0;
      pointerCur.x = 0;
      pointerCur.y = 0;
      pointerVel.x = 0;
      pointerVel.y = 0;
      stopParticles();
      stopGlyphMound();
      snapMood();
      glyph.amplitude = glyph.amplitudeTarget;
      glyph.pulse = 0;
      drawParticles(particleTime);
      drawGlyphStatic();
      if (state === "idle") {
        syncVisualState();
      }
    } else {
      startParticles();
      startGlyphMound();
    }
  }

  document.addEventListener("portfolio:motionchange", handleMotionChange);

  function handleVisibilityChange() {
    if (document.visibilityState === "hidden") {
      stopParticles();
      stopGlyphMound();
    } else if (!paused) {
      startParticles();
      startGlyphMound();
    }
  }

  document.addEventListener("visibilitychange", handleVisibilityChange);

  function handleResize() {
    resizeCanvas();
    if (glyph.ctx) {
      if (glyph.grains.length !== glyphTargetCount()) {
        stopGlyphMound();
        buildGlyphMound();
      } else {
        resizeGlyphMound();
      }
    }
    if (renderer && (renderer.kind === "webgl" || renderer.kind === "canvas2d")) {
      if (renderer.count !== particleTarget(renderer.kind)) {
        initParticles();
      }
    }
    if (paused) {
      snapMood();
      drawParticles(particleTime);
      drawGlyphStatic();
    } else {
      startParticles();
      startGlyphMound();
    }
  }

  window.addEventListener("resize", handleResize, { passive: true });

  if ("ResizeObserver" in window) {
    var resizeTimer = 0;
    var resizeObserver = new ResizeObserver(function () {
      if (resizeTimer) {
        return;
      }
      resizeTimer = window.setTimeout(function () {
        resizeTimer = 0;
        handleResize();
      }, 80);
    });
    if (visual) {
      resizeObserver.observe(visual);
    }
    if (glyphCanvas && glyphCanvas.parentNode) {
      resizeObserver.observe(glyphCanvas.parentNode);
    }
  }

  /* ==========================================================================
     Preview composer interactions (no network request, no microphone access)
     ========================================================================== */

  function setPendingNotice(text, isNotice) {
    if (!pendingEl) {
      return;
    }
    pendingEl.textContent = text;
    pendingEl.classList.toggle("is-notice", Boolean(isNotice));
  }

  function resizeInput() {
    if (!input) {
      return;
    }
    input.style.height = "auto";
    input.style.height = Math.min(Math.max(input.scrollHeight, 44), 150) + "px";
  }

  function fillComposer(text) {
    if (!input) {
      return;
    }
    input.value = text;
    resizeInput();
    input.focus();
    if (glyph.ctx) {
      glyph.mode = "typing";
      glyph.modeUntil = performance.now() + 650;
      glyphImpulse(0.55, false);
    }
    var end = input.value.length;
    try {
      input.setSelectionRange(end, end);
    } catch (error) {
      /* not all input types support selection */
    }
  }

  function appendMessage(role, text, options) {
    if (!messages) {
      return;
    }
    var item = document.createElement("li");
    item.className = "ai-message ai-message--" + role;
    if (options && options.notice) {
      item.classList.add("ai-message--notice");
    }

    var roleEl = document.createElement("span");
    roleEl.className = "ai-message-role";
    roleEl.textContent = options && options.label ? options.label : role === "user" ? "You" : "Abhi AI";
    item.appendChild(roleEl);

    if (options && options.status) {
      var statusEl = document.createElement("span");
      statusEl.className = "ai-message-status";
      statusEl.textContent = options.status;
      item.appendChild(statusEl);
    }

    var bubble = document.createElement("div");
    bubble.className = "ai-message-bubble";
    var paragraph = document.createElement("p");
    paragraph.textContent = text;
    bubble.appendChild(paragraph);
    if (options && options.note) {
      var note = document.createElement("p");
      note.className = "ai-message-note";
      note.textContent = options.note;
      bubble.appendChild(note);
    }
    item.appendChild(bubble);
    messages.appendChild(item);

    while (messages.children.length > 16) {
      messages.removeChild(messages.firstElementChild);
    }
  }

  function showConversation() {
    if (conversation) {
      conversation.hidden = false;
    }
    stage.classList.add("is-chatting");
  }

  function scrollConversationToEnd() {
    if (!conversation) {
      return;
    }
    conversation.scrollTop = conversation.scrollHeight;
  }

  function submitMessage() {
    if (!input) {
      return;
    }
    var text = input.value.trim();
    if (!text) {
      setPendingNotice(
        "Write a question or choose a suggested prompt first. Live AI replies arrive in M3 and voice input in M4.",
        true
      );
      input.focus();
      return;
    }
    if (text.length > MAX_MESSAGE_LENGTH) {
      text = text.slice(0, MAX_MESSAGE_LENGTH);
    }

    showConversation();
    appendMessage("user", text, { label: "You" });
    appendMessage(
      "assistant",
      "Live AI replies are not connected in this M2 preview, so I cannot answer that question yet.",
      {
        notice: true,
        label: "Abhi AI",
        status: "Preview · M3",
        note: "Your question was not sent anywhere. Suggested prompts only fill the composer for now.",
      }
    );
    input.value = "";
    resizeInput();
    input.focus();
    scrollConversationToEnd();
    setPendingNotice(
      "Preview interface — live AI replies arrive in M3 and voice input in M4. No message was sent.",
      true
    );
    if (glyph.ctx) {
      glyph.mode = "processing";
      glyph.modeUntil = performance.now() + 800;
      glyphImpulse(1, true);
    }
    setState("thinking", { silent: true });
    window.setTimeout(function () {
      if (state === "thinking") {
        setState("idle", { silent: true });
        if (glyph.ctx) {
          glyphSetMode("idle");
        }
      }
    }, 700);
  }

  if (suggestions) {
    suggestions.addEventListener("click", function (event) {
      var button = event.target.closest("[data-suggestion]");
      if (!button) {
        return;
      }
      fillComposer(button.getAttribute("data-suggestion") || button.textContent || "");
    });
  }

  if (input) {
    input.addEventListener("input", function () {
      resizeInput();
      if (glyph.ctx && !paused) {
        glyph.mode = "typing";
        glyph.modeUntil = performance.now() + 650;
        glyphImpulse(0.28, false);
      }
    });

    input.addEventListener("keydown", function (event) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        submitMessage();
      }
    });
  }

  if (composer) {
    composer.addEventListener("submit", function (event) {
      event.preventDefault();
      submitMessage();
    });
  }

  if (micButton) {
    micButton.addEventListener("click", function () {
      setPendingNotice(
        "Voice input is planned for M4 and is not enabled in this preview. No microphone access was requested.",
        true
      );
      if (glyph.ctx) {
        glyphImpulse(0.45, false);
      }
    });
  }

  window.AbhiAI = {
    states: Object.keys(STATE_CONFIG),
    setState: setState,
    getState: function () {
      return state === "idle" && pointerActive ? "cursor_tracking" : state;
    },
    getRenderer: function () {
      return renderer ? renderer.kind : null;
    },
    isPaused: function () {
      return paused;
    },
    snapPointer: snapPointer,
  };

  window.AbhiGlyph = {
    setAmplitude: glyphSetAmplitude,
    getAmplitude: function () {
      return glyph.amplitudeTarget;
    },
    setMode: glyphSetMode,
    getMode: function () {
      return glyph.mode;
    },
    getCount: function () {
      return glyph.grains.length;
    },
  };

  /* ==========================================================================
     Boot
     ========================================================================== */

  initParticles();
  initGlyphMound();
  resizeCanvas();
  resizeGlyphMound();

  if (paused) {
    snapMood();
    glyph.amplitude = glyph.amplitudeTarget;
    drawParticles(particleTime);
    drawGlyphStatic();
  } else {
    syncVisualState();
    startParticles();
    startGlyphMound();
  }
})();

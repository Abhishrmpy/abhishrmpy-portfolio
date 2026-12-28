(function () {
  "use strict";

  var root = document.documentElement;
  var stage = document.querySelector("[data-ai-root]");
  if (!stage) {
    return;
  }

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

  /* ==========================================================================
     AI visual states (preview only; no live AI or microphone access in M2)
     ========================================================================== */

  var STATE_CONFIG = {
    idle: {},
    cursor_tracking: {},
    listening: {},
    thinking: {},
    streaming: {},
    speaking: {},
    error: {},
    sleeping: {},
  };

  var state = "idle";

  function setState(next) {
    if (!STATE_CONFIG[next]) {
      next = "idle";
    }
    state = next;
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
     Visual state, motion preference, resizing and lifecycle
     ========================================================================== */

  function syncVisualState() {
    stage.dataset.aiState = state;
    if (stateLabel) {
      stateLabel.textContent = "AI preview state: " + state.replace(/_/g, " ");
    }
  }

  function handleMotionChange(event) {
    paused = Boolean(event && event.detail && event.detail.paused);
    if (paused) {
      stopGlyphMound();
      glyph.amplitude = glyph.amplitudeTarget;
      glyph.pulse = 0;
      drawGlyphStatic();
    } else {
      startGlyphMound();
    }
  }

  document.addEventListener("portfolio:motionchange", handleMotionChange);

  function handleVisibilityChange() {
    if (document.visibilityState === "hidden") {
      stopGlyphMound();
    } else if (!paused) {
      startGlyphMound();
    }
  }

  document.addEventListener("visibilitychange", handleVisibilityChange);

  function handleResize() {
    if (glyph.ctx) {
      if (glyph.grains.length !== glyphTargetCount()) {
        stopGlyphMound();
        buildGlyphMound();
      } else {
        resizeGlyphMound();
      }
    }
    if (paused) {
      drawGlyphStatic();
    } else {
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
      return state;
    },
    getRenderer: function () {
      return "css";
    },
    isPaused: function () {
      return paused;
    },
    snapPointer: function (x, y) {
      return {
        x: clamp(Number(x) || 0, -1, 1),
        y: clamp(Number(y) || 0, -1, 1),
      };
    },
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

  initGlyphMound();
  resizeGlyphMound();
  syncVisualState();

  if (paused) {
    glyph.amplitude = glyph.amplitudeTarget;
    drawGlyphStatic();
  } else {
    startGlyphMound();
  }
})();

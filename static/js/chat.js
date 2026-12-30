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
  var sendButton = stage.querySelector(".ai-send");
  var stopButton = stage.querySelector("[data-stop]");
  var clearButton = document.querySelector("[data-clear-chat]");

  var TAU = Math.PI * 2;
  var MAX_MESSAGE_LENGTH = 500;
  var MAX_HISTORY_MESSAGES = 12;
  var MAX_HISTORY_CHARS = 8000;
  var MAX_CONVERSATION_MESSAGES = 12;
  var STORAGE_KEY = "abhi-ai-chat-v1";
  var IDLE_NOTE = "Answers are grounded in Abhishek's portfolio knowledge. Verify important details.";
  var paused = root.dataset.motion === "paused";

  function readVerifiedLinks() {
    var raw = stage.getAttribute("data-verified-links") || "[]";
    try {
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch (error) {
      return [];
    }
  }

  if (window.AbhiMarkdown && typeof window.AbhiMarkdown.setVerifiedLinks === "function") {
    window.AbhiMarkdown.setVerifiedLinks(readVerifiedLinks());
  }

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
     AI visual states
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
      stateLabel.textContent = "AI state: " + state.replace(/_/g, " ");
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
      if (voiceSession) {
        stopVoiceInput(
          true,
          "Voice input stopped when the page was hidden. Tap the microphone when you return."
        );
      }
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
     Chat controller: streaming responses, bounded history, retry/stop/clear
     ========================================================================== */

  var chatMessages = [];
  var messageSequence = 0;
  var activeRequest = null;
  var busy = false;
  var errorResetTimer = 0;

  function nextMessageId() {
    messageSequence += 1;
    return "msg-" + messageSequence;
  }

  function isConversationRole(role) {
    return role === "user" || role === "assistant";
  }

  function isUsableAssistant(message) {
    return Boolean(
      message &&
        message.role === "assistant" &&
        (message.status === "complete" ||
          (message.status === "stopped" && message.content && message.content.trim()))
    );
  }

  function fitHistory(pairs, maxMessages, maxChars) {
    var bounded = [];
    var totalChars = 0;
    for (var i = pairs.length - 1; i >= 0; i -= 1) {
      if (bounded.length + 2 > maxMessages) {
        break;
      }
      var pair = pairs[i];
      var userContent = String(pair.user.content == null ? "" : pair.user.content).trim();
      var assistantContent = String(pair.assistant.content == null ? "" : pair.assistant.content).trim();
      if (!userContent || !assistantContent) {
        continue;
      }
      var pairChars = userContent.length + assistantContent.length;
      if (totalChars + pairChars > maxChars) {
        break;
      }
      bounded.unshift(
        { role: "user", content: userContent },
        { role: "assistant", content: assistantContent }
      );
      totalChars += pairChars;
    }
    return bounded;
  }

  function collectConversationPairs(limit) {
    var end = typeof limit === "number" ? Math.min(limit, chatMessages.length) : chatMessages.length;
    var pairs = [];
    for (var i = 0; i + 1 < end; i += 1) {
      var user = chatMessages[i];
      var assistant = chatMessages[i + 1];
      if (
        user &&
        assistant &&
        user.role === "user" &&
        assistant.role === "assistant" &&
        isUsableAssistant(assistant)
      ) {
        pairs.push({ user: user, assistant: assistant });
        i += 1;
      }
    }
    return pairs;
  }

  function buildHistory(beforeIndex) {
    return fitHistory(collectConversationPairs(beforeIndex), MAX_HISTORY_MESSAGES, MAX_HISTORY_CHARS);
  }

  function readStoredConversation() {
    try {
      return window.sessionStorage.getItem(STORAGE_KEY);
    } catch (error) {
      return null;
    }
  }

  function writeStoredConversation(value) {
    try {
      if (value === null) {
        window.sessionStorage.removeItem(STORAGE_KEY);
      } else {
        window.sessionStorage.setItem(STORAGE_KEY, value);
      }
    } catch (error) {
      /* sessionStorage may be unavailable */
    }
  }

  function saveConversation() {
    var bounded = fitHistory(
      collectConversationPairs(),
      MAX_CONVERSATION_MESSAGES,
      MAX_HISTORY_CHARS
    );
    if (!bounded.length) {
      writeStoredConversation(null);
      return;
    }
    writeStoredConversation(JSON.stringify({ version: 1, messages: bounded }));
  }

  function restoreConversation() {
    var raw = readStoredConversation();
    if (!raw) {
      return;
    }
    var parsed;
    try {
      parsed = JSON.parse(raw);
    } catch (error) {
      writeStoredConversation(null);
      return;
    }
    var candidates = parsed && Array.isArray(parsed.messages) ? parsed.messages : null;
    if (!candidates) {
      writeStoredConversation(null);
      return;
    }

    var pairs = [];
    for (var i = 0; i + 1 < candidates.length; i += 1) {
      var user = candidates[i];
      var assistant = candidates[i + 1];
      if (
        user &&
        assistant &&
        user.role === "user" &&
        assistant.role === "assistant" &&
        typeof user.content === "string" &&
        typeof assistant.content === "string" &&
        user.content.trim() &&
        assistant.content.trim()
      ) {
        pairs.push({ user: user, assistant: assistant });
        i += 1;
      }
    }

    var bounded = fitHistory(pairs, MAX_CONVERSATION_MESSAGES, MAX_HISTORY_CHARS);
    chatMessages = bounded.map(function (item) {
      return {
        id: nextMessageId(),
        role: item.role,
        content: item.content,
        status: "complete",
        error: null,
      };
    });
    saveConversation();
  }

  function findMessage(id) {
    for (var i = 0; i < chatMessages.length; i += 1) {
      if (chatMessages[i].id === id) {
        return chatMessages[i];
      }
    }
    return null;
  }

  function findMessageIndex(id) {
    for (var i = 0; i < chatMessages.length; i += 1) {
      if (chatMessages[i].id === id) {
        return i;
      }
    }
    return -1;
  }

  function trimConversation() {
    while (chatMessages.length > MAX_CONVERSATION_MESSAGES) {
      chatMessages.shift();
    }
  }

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

  function syncControls() {
    if (sendButton) {
      sendButton.disabled = busy;
    }
    if (micButton) {
      micButton.disabled = busy;
    }
    if (stopButton) {
      stopButton.hidden = !busy;
      stopButton.disabled = !busy;
    }
    if (clearButton) {
      clearButton.disabled = chatMessages.length === 0 && !busy;
    }
    if (suggestions) {
      var suggestionButtons = suggestions.querySelectorAll("[data-suggestion]");
      for (var i = 0; i < suggestionButtons.length; i += 1) {
        suggestionButtons[i].disabled = busy;
      }
    }
    if (messages) {
      var actionButtons = messages.querySelectorAll("[data-message-action]");
      for (var j = 0; j < actionButtons.length; j += 1) {
        actionButtons[j].disabled = busy;
      }
    }
    if (conversation) {
      conversation.setAttribute("aria-busy", busy ? "true" : "false");
    }
  }

  function setBusy(next) {
    busy = Boolean(next);
    syncControls();
  }

  function statusTextFor(message) {
    if (message.role !== "assistant") {
      return "";
    }
    if (message.status === "streaming") {
      return message.content && message.content.trim() ? "Streaming…" : "Thinking…";
    }
    if (message.status === "stopped") {
      return "Stopped";
    }
    if (message.status === "error") {
      return "Error";
    }
    return "";
  }

  function renderBubbleContent(bubble, message) {
    if (message.role === "user") {
      var paragraph = document.createElement("p");
      paragraph.textContent = message.content;
      bubble.appendChild(paragraph);
      return;
    }

    if (message.content) {
      if (window.AbhiMarkdown && typeof window.AbhiMarkdown.renderTo === "function") {
        window.AbhiMarkdown.renderTo(bubble, message.content);
      } else {
        var fallback = document.createElement("p");
        fallback.textContent = message.content;
        bubble.appendChild(fallback);
      }
    } else if (message.status === "streaming") {
      var waiting = document.createElement("p");
      waiting.className = "ai-message-placeholder";
      waiting.textContent = "Thinking…";
      bubble.appendChild(waiting);
    }

    if (message.error) {
      var errorEl = document.createElement("p");
      errorEl.className = "ai-message-error";
      errorEl.textContent = message.error;
      bubble.appendChild(errorEl);
    }
  }

  function buildMessageItem(message) {
    var item = document.createElement("li");
    item.className = "ai-message ai-message--" + message.role;
    item.setAttribute("data-message-id", message.id);
    item.setAttribute("data-status", message.status || "complete");

    var head = document.createElement("div");
    head.className = "ai-message-head";

    var roleEl = document.createElement("span");
    roleEl.className = "ai-message-role";
    roleEl.textContent = message.role === "user" ? "You" : "Abhi AI";
    head.appendChild(roleEl);

    var statusText = statusTextFor(message);
    if (statusText) {
      var statusEl = document.createElement("span");
      statusEl.className = "ai-message-status";
      statusEl.textContent = statusText;
      head.appendChild(statusEl);
    }
    item.appendChild(head);

    var bubble = document.createElement("div");
    bubble.className = "ai-message-bubble";
    renderBubbleContent(bubble, message);
    item.appendChild(bubble);

    if (
      message.role === "assistant" &&
      (message.status === "complete" || message.status === "stopped" || message.status === "error")
    ) {
      var action = message.status === "error" ? "retry" : "regenerate";
      var actionLabel = message.status === "error" ? "Retry" : "Regenerate";
      var actions = document.createElement("div");
      actions.className = "ai-message-actions";
      var actionButton = document.createElement("button");
      actionButton.type = "button";
      actionButton.className = "ai-message-action";
      actionButton.setAttribute("data-message-action", action);
      actionButton.setAttribute("data-message-id", message.id);
      actionButton.setAttribute("aria-label", actionLabel + " response");
      actionButton.textContent = actionLabel;
      actionButton.disabled = busy;
      actions.appendChild(actionButton);
      item.appendChild(actions);
    }

    return item;
  }

  function renderAllMessages() {
    if (!messages) {
      return;
    }
    while (messages.firstChild) {
      messages.removeChild(messages.firstChild);
    }
    for (var i = 0; i < chatMessages.length; i += 1) {
      messages.appendChild(buildMessageItem(chatMessages[i]));
    }
    syncControls();
  }

  function updateMessage(id) {
    if (!messages) {
      return;
    }
    var message = findMessage(id);
    if (!message) {
      return;
    }
    var item = messages.querySelector('[data-message-id="' + id + '"]');
    var nextItem = buildMessageItem(message);
    if (item && item.parentNode === messages) {
      messages.replaceChild(nextItem, item);
    } else {
      messages.appendChild(nextItem);
    }
    syncControls();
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

  function createRequestError(message, retryable) {
    var error = new Error(message);
    error.userMessage = message;
    error.retryable = retryable !== false;
    return error;
  }

  function formatRetryAfter(seconds) {
    var total = Math.max(1, Math.floor(Number(seconds) || 0));
    var units = [
      [86400, "day"],
      [3600, "hour"],
      [60, "minute"],
      [1, "second"],
    ];
    var parts = [];
    for (var i = 0; i < units.length; i += 1) {
      var amount = Math.floor(total / units[i][0]);
      if (amount > 0) {
        total -= amount * units[i][0];
        parts.push(amount + " " + units[i][1] + (amount === 1 ? "" : "s"));
      }
    }
    return parts.join(" ");
  }

  async function readErrorResponse(response) {
    var result = {
      message: "The AI assistant is temporarily unavailable. Please try again.",
      retryable: response.status >= 500 || response.status === 429,
    };
    var retryAfter = 0;
    try {
      var retryHeader = response.headers.get("Retry-After");
      retryAfter = retryHeader ? parseInt(retryHeader, 10) : 0;
    } catch (error) {
      retryAfter = 0;
    }
    try {
      var payload = await response.json();
      if (payload && payload.error) {
        if (typeof payload.error.message === "string" && payload.error.message.trim()) {
          result.message = payload.error.message.trim();
        }
        if (typeof payload.error.retryable === "boolean") {
          result.retryable = payload.error.retryable;
        }
      }
    } catch (error) {
      /* keep the safe fallback message */
    }
    if (response.status === 429 && retryAfter > 0 && !/try again in/i.test(result.message)) {
      var prefix = /busy/i.test(result.message)
        ? "The AI assistant is busy right now."
        : "Too many requests.";
      result.message = prefix + " Please try again in " + formatRetryAfter(retryAfter) + ".";
    }
    return result;
  }

  function finishRequest(request) {
    if (activeRequest === request) {
      activeRequest = null;
    }
    busy = false;
    syncControls();
    if (state !== "error") {
      setState("idle");
    }
  }

  function finishWithError(request, messageText) {
    if (activeRequest === request) {
      activeRequest = null;
    }
    busy = false;
    syncControls();
    setState("error");
    setPendingNotice(messageText, true);
    window.clearTimeout(errorResetTimer);
    errorResetTimer = window.setTimeout(function () {
      errorResetTimer = 0;
      if (!activeRequest && state === "error") {
        setState("idle");
      }
    }, 2500);
  }

  async function streamResponse(request, messageText, history, assistantId) {
    var controller = request.controller;
    var response;
    try {
      try {
        response = await fetch("/api/chat", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Accept: "text/event-stream",
          },
          credentials: "same-origin",
          body: JSON.stringify({ message: messageText, history: history }),
          signal: controller.signal,
        });
      } catch (error) {
        if (error && error.name === "AbortError") {
          throw error;
        }
        throw createRequestError(
          "Could not reach the AI assistant. Check your connection and try again.",
          true
        );
      }

      if (!response.ok) {
        var info = await readErrorResponse(response);
        throw createRequestError(info.message, info.retryable);
      }
      if (!response.body || typeof response.body.getReader !== "function") {
        throw createRequestError("Streaming is not supported in this browser. Please try again.", true);
      }

      var reader = response.body.getReader();
      var decoder = new TextDecoder();
      var buffer = "";
      var eventName = "message";
      var dataLines = [];
      var sawDone = false;
      var finishReason = "stop";

      var handleLine = function (line) {
        if (line === "") {
          if (!dataLines.length) {
            eventName = "message";
            return;
          }
          var dataText = dataLines.join("\n");
          var payload = null;
          if (dataText && dataText !== "[DONE]") {
            try {
              payload = JSON.parse(dataText);
            } catch (error) {
              throw createRequestError("The AI response could not be read. Please try again.", true);
            }
          }
          var dispatchedEvent = eventName;
          eventName = "message";
          dataLines = [];

          if (dispatchedEvent === "token") {
            if (!payload || typeof payload.delta !== "string") {
              throw createRequestError("The AI response could not be read. Please try again.", true);
            }
            var assistant = findMessage(assistantId);
            if (!assistant || assistant.status !== "streaming") {
              return;
            }
            if (!assistant.content) {
              setState("streaming");
              setPendingNotice("Generating response…", false);
            }
            assistant.content += payload.delta;
            updateMessage(assistantId);
            scrollConversationToEnd();
          } else if (dispatchedEvent === "done") {
            sawDone = true;
            if (payload && typeof payload.finish_reason === "string") {
              finishReason = payload.finish_reason;
            }
          } else if (dispatchedEvent === "error") {
            var detail = payload && payload.error ? payload.error : {};
            throw createRequestError(
              typeof detail.message === "string" && detail.message.trim()
                ? detail.message.trim()
                : "The AI assistant was interrupted. Please try again.",
              detail.retryable !== false
            );
          }
          return;
        }

        if (line.charAt(0) === ":") {
          return;
        }
        var colon = line.indexOf(":");
        var field = colon === -1 ? line : line.slice(0, colon);
        var value = colon === -1 ? "" : line.slice(colon + 1);
        if (value.charAt(0) === " ") {
          value = value.slice(1);
        }
        if (field === "event") {
          eventName = value;
        } else if (field === "data") {
          dataLines.push(value);
        }
      };

      while (true) {
        var chunk = await reader.read();
        if (chunk.done) {
          break;
        }
        buffer += decoder.decode(chunk.value, { stream: true });
        var lines = buffer.split(/\r?\n/);
        buffer = lines.pop() || "";
        for (var i = 0; i < lines.length; i += 1) {
          handleLine(lines[i]);
        }
      }
      buffer += decoder.decode();
      if (buffer) {
        var tailLines = buffer.split(/\r?\n/);
        for (var j = 0; j < tailLines.length; j += 1) {
          handleLine(tailLines[j]);
        }
      }
      handleLine("");

      if (!sawDone) {
        throw createRequestError("The response was interrupted before it finished. Please try again.", true);
      }

      var finishedAssistant = findMessage(assistantId);
      if (!finishedAssistant) {
        return;
      }
      if (!finishedAssistant.content || !finishedAssistant.content.trim()) {
        finishedAssistant.status = "error";
        finishedAssistant.error = "The assistant returned an empty response. Please try again.";
        updateMessage(assistantId);
        finishWithError(request, finishedAssistant.error);
        return;
      }
      if (finishReason === "length") {
        finishedAssistant.status = "error";
        finishedAssistant.error =
          "The response reached the output limit before it finished. Please try again or ask a more specific question.";
        updateMessage(assistantId);
        finishWithError(request, finishedAssistant.error);
        return;
      }
      finishedAssistant.status = "complete";
      finishedAssistant.error = null;
      updateMessage(assistantId);
      saveConversation();
      finishRequest(request);
      setPendingNotice(IDLE_NOTE, false);
    } catch (error) {
      if (request.clearRequested) {
        return;
      }
      var current = findMessage(assistantId);
      if (request.stopRequested || (error && error.name === "AbortError")) {
        if (current) {
          current.status = "stopped";
          current.error =
            current.content && current.content.trim()
              ? "Generation stopped before completion."
              : "Generation stopped.";
          updateMessage(assistantId);
          saveConversation();
        }
        finishRequest(request);
        setPendingNotice("Generation stopped. You can regenerate the response.", false);
        return;
      }

      var message =
        error && typeof error.userMessage === "string" && error.userMessage
          ? error.userMessage
          : "The AI assistant is temporarily unavailable. Please try again.";
      if (current) {
        current.status = "error";
        current.error = message;
        updateMessage(assistantId);
      }
      finishWithError(request, message);
    }
  }

  function startRequest(messageText, history, assistantId) {
    if (activeRequest) {
      return;
    }
    var controller = new AbortController();
    var request = {
      controller: controller,
      assistantId: assistantId,
      stopRequested: false,
      clearRequested: false,
    };
    activeRequest = request;
    busy = true;
    syncControls();
    window.clearTimeout(errorResetTimer);
    errorResetTimer = 0;
    setState("thinking");
    setPendingNotice("Thinking…", false);
    if (glyph.ctx) {
      glyph.mode = "processing";
      glyph.modeUntil = performance.now() + 800;
      glyphImpulse(1, true);
    }
    streamResponse(request, messageText, history, assistantId).catch(function () {
      if (request.clearRequested) {
        return;
      }
      finishWithError(request, "The AI assistant is temporarily unavailable. Please try again.");
    });
  }

  function submitMessage(textOverride) {
    if (!input || busy) {
      return;
    }
    var text = typeof textOverride === "string" ? textOverride : input.value;
    text = text.trim();
    if (!text) {
      setPendingNotice("Write a question or choose a suggested prompt first.", true);
      input.focus();
      return;
    }
    if (text.length > MAX_MESSAGE_LENGTH) {
      text = text.slice(0, MAX_MESSAGE_LENGTH);
    }
    if (voiceSession) {
      stopVoiceInput(true);
    }

    var history = buildHistory(chatMessages.length);
    var userMessage = {
      id: nextMessageId(),
      role: "user",
      content: text,
      status: "complete",
      error: null,
    };
    var assistantMessage = {
      id: nextMessageId(),
      role: "assistant",
      content: "",
      status: "streaming",
      error: null,
    };
    chatMessages.push(userMessage, assistantMessage);
    trimConversation();

    renderAllMessages();
    showConversation();
    input.value = "";
    resizeInput();
    scrollConversationToEnd();
    input.focus();
    startRequest(text, history, assistantMessage.id);
  }

  function stopGeneration() {
    if (!activeRequest || activeRequest.stopRequested) {
      return;
    }
    activeRequest.stopRequested = true;
    if (stopButton) {
      stopButton.disabled = true;
    }
    setPendingNotice("Stopping…", false);
    activeRequest.controller.abort();
  }

  function regenerateAssistant(assistantId) {
    if (busy) {
      return;
    }
    var index = findMessageIndex(assistantId);
    if (index < 0) {
      return;
    }
    var assistant = chatMessages[index];
    if (!assistant || assistant.role !== "assistant") {
      return;
    }
    var userIndex = index - 1;
    while (userIndex >= 0 && chatMessages[userIndex].role !== "user") {
      userIndex -= 1;
    }
    if (userIndex < 0) {
      return;
    }
    var userMessage = chatMessages[userIndex];
    var history = buildHistory(userIndex);

    chatMessages.splice(index);
    var nextAssistant = {
      id: nextMessageId(),
      role: "assistant",
      content: "",
      status: "streaming",
      error: null,
    };
    chatMessages.push(nextAssistant);
    trimConversation();

    renderAllMessages();
    showConversation();
    scrollConversationToEnd();
    startRequest(userMessage.content, history, nextAssistant.id);
  }

  function clearConversation() {
    if (voiceSession) {
      stopVoiceInput(true);
    }
    var request = activeRequest;
    activeRequest = null;
    if (request) {
      request.clearRequested = true;
      request.stopRequested = false;
      request.controller.abort();
    }
    busy = false;
    window.clearTimeout(errorResetTimer);
    errorResetTimer = 0;
    chatMessages = [];
    saveConversation();
    renderAllMessages();
    if (conversation) {
      conversation.hidden = true;
      conversation.scrollTop = 0;
    }
    stage.classList.remove("is-chatting");
    setState("idle");
    setPendingNotice(IDLE_NOTE, false);
    if (input) {
      input.focus();
    }
  }

  /* ==========================================================================
     Voice input: browser speech recognition with editable transcript
     ========================================================================== */

  var SpeechRecognitionCtor =
    window.SpeechRecognition || window.webkitSpeechRecognition || null;
  var voiceSupported = typeof SpeechRecognitionCtor === "function";
  var voiceSession = null;
  var VOICE_DECAY_INTERVAL = 110;
  var VOICE_STOP_FALLBACK_MS = 4000;

  function voiceErrorMessage(code) {
    var messages = {
      "not-allowed":
        "Microphone permission was blocked. Allow microphone access in your browser, or type your question instead.",
      "service-not-allowed": "Voice input is blocked in this browser. Type your question instead.",
      "audio-capture": "No microphone was found. Check your device, or type your question instead.",
      "no-speech": "No speech was detected. Tap the microphone to try again, or type your question.",
      network:
        "Speech recognition is unavailable right now. Check your connection or type your question instead.",
      "language-not-supported": "Voice input does not support this language. Type your question instead.",
      aborted: "Voice input was interrupted. Tap the microphone to try again, or type your question.",
    };
    return messages[code] || "Voice input could not start. Check microphone access, or type your question instead.";
  }

  function voiceComposeText(base, speech) {
    var previous = typeof base === "string" ? base : "";
    var next = typeof speech === "string" ? speech.replace(/^\s+/, "") : "";
    if (!next) {
      return previous;
    }
    if (!previous) {
      return next;
    }
    if (/\s$/.test(previous)) {
      return previous + next;
    }
    return previous + " " + next;
  }

  function voiceStopDecay() {
    if (voiceSession && voiceSession.decayTimer) {
      window.clearInterval(voiceSession.decayTimer);
      voiceSession.decayTimer = 0;
    }
  }

  function voiceDecayTick() {
    if (!voiceSession || !voiceSession.active) {
      voiceStopDecay();
      return;
    }
    voiceSession.energy = Math.max(0, voiceSession.energy - 0.12);
    glyphSetAmplitude(voiceSession.energy);
    if (voiceSession.energy <= 0) {
      voiceStopDecay();
    }
  }

  function voicePulseEnergy(value, impulse, reset) {
    if (!voiceSession || !voiceSession.active) {
      return;
    }
    var amount = clamp(Number(value) || 0, 0, 1);
    voiceSession.energy = reset ? amount : Math.max(voiceSession.energy, amount);
    glyphSetAmplitude(voiceSession.energy);
    if (impulse) {
      glyphImpulse(impulse, true);
    }
    if (voiceSession.energy > 0 && !voiceSession.decayTimer) {
      voiceSession.decayTimer = window.setInterval(voiceDecayTick, VOICE_DECAY_INTERVAL);
    }
  }

  function voiceSyncUi(active) {
    var isActive = Boolean(active);
    if (micButton) {
      micButton.classList.toggle("is-listening", isActive);
      micButton.setAttribute("aria-pressed", isActive ? "true" : "false");
      var label = isActive
        ? "Stop voice input"
        : voiceSupported
          ? "Start voice input"
          : "Voice input unavailable in this browser; type your question instead";
      micButton.setAttribute("aria-label", label);
      micButton.title = isActive
        ? "Stop voice input"
        : voiceSupported
          ? "Start voice input"
          : "Voice input unavailable — type instead";
    }
    if (composer) {
      composer.classList.toggle("is-listening", isActive);
    }
    stage.dataset.voiceState = isActive
      ? voiceSession && voiceSession.starting
        ? "requesting"
        : "listening"
      : "idle";
  }

  function initVoiceSupport() {
    if (micButton) {
      micButton.setAttribute("data-voice-support", voiceSupported ? "supported" : "unsupported");
    }
    voiceSyncUi(false);
  }

  function voiceRelease(rec, options) {
    if (!rec) {
      return;
    }
    rec.active = false;
    if (rec.stopTimer) {
      window.clearTimeout(rec.stopTimer);
      rec.stopTimer = 0;
    }
    if (rec.decayTimer) {
      window.clearInterval(rec.decayTimer);
      rec.decayTimer = 0;
    }
    var instance = rec.instance;
    if (instance) {
      instance.onstart = null;
      instance.onresult = null;
      instance.onspeechstart = null;
      instance.onspeechend = null;
      instance.onsoundstart = null;
      instance.onsoundend = null;
      instance.onnomatch = null;
      instance.onerror = null;
      instance.onend = null;
      if (options && options.abort) {
        try {
          instance.abort();
        } catch (error) {
          /* The browser may already have released the microphone. */
        }
      }
    }
    if (voiceSession === rec) {
      voiceSession = null;
    }
    glyphSetAmplitude(0);
    if (!activeRequest) {
      setState("idle");
    }
    voiceSyncUi(false);
    if (options && options.notice) {
      setPendingNotice(options.notice, Boolean(options.isNotice));
    }
  }

  function stopVoiceInput(immediate, notice) {
    var rec = voiceSession;
    if (!rec || rec.active === false) {
      return;
    }
    if (immediate) {
      voiceRelease(rec, { abort: true, notice: notice, isNotice: false });
      return;
    }
    if (rec.stopping) {
      return;
    }
    rec.stopping = true;
    setPendingNotice("Finishing voice input…", false);
    try {
      rec.instance.stop();
    } catch (error) {
      voiceRelease(rec, {
        abort: true,
        notice: notice || "Voice input stopped. Edit or send your text.",
        isNotice: false,
      });
      return;
    }
    rec.stopTimer = window.setTimeout(function () {
      if (voiceSession !== rec) {
        return;
      }
      voiceRelease(rec, {
        abort: true,
        notice: "Voice input stopped. Edit or send your text.",
        isNotice: false,
      });
    }, VOICE_STOP_FALLBACK_MS);
  }

  function handleVoiceResult(rec, event) {
    if (voiceSession !== rec) {
      return;
    }
    var results = event && event.results ? event.results : [];
    var finalParts = [];
    var interimParts = [];
    for (var i = 0; i < results.length; i += 1) {
      var result = results[i];
      var alternative = result && result[0];
      var text =
        alternative && typeof alternative.transcript === "string"
          ? alternative.transcript.trim()
          : "";
      if (!text) {
        continue;
      }
      if (result.isFinal) {
        finalParts.push(text);
      } else {
        interimParts.push(text);
      }
    }
    var nextFinal = finalParts.join(" ");
    var nextInterim = interimParts.join(" ");
    var finalChanged = nextFinal !== rec.finalText;
    rec.finalText = nextFinal;
    rec.interimText = nextInterim;
    var speech = nextFinal && nextInterim ? nextFinal + " " + nextInterim : nextFinal || nextInterim;
    if (input) {
      var nextValue = voiceComposeText(rec.baseText, speech);
      if (nextValue.length > MAX_MESSAGE_LENGTH) {
        nextValue = nextValue.slice(0, MAX_MESSAGE_LENGTH);
        if (!rec.limitNotified) {
          rec.limitNotified = true;
          setPendingNotice("Voice transcript reached the 500-character limit. Edit before sending.", true);
        }
      }
      if (input.value !== nextValue) {
        input.value = nextValue;
        resizeInput();
      }
    }
    if (speech) {
      var strength = nextInterim ? clamp(0.42 + nextInterim.length / 80, 0.45, 0.92) : 0.95;
      voicePulseEnergy(strength, finalChanged ? 0.35 : 0, false);
    }
  }

  function handleVoiceError(rec, event) {
    if (voiceSession !== rec) {
      return;
    }
    var code = event && typeof event.error === "string" ? event.error : "unknown";
    var message = voiceErrorMessage(code);
    rec.errorMessage = message;
    voicePulseEnergy(0, 0, true);
    setPendingNotice(message, true);
    if (input) {
      input.focus();
    }
  }

  function handleVoiceEnd(rec) {
    if (voiceSession !== rec) {
      return;
    }
    var notice;
    var isNotice = false;
    if (rec.errorMessage) {
      notice = rec.errorMessage;
      isNotice = true;
    } else if (rec.stopping) {
      notice = "Voice input stopped. Edit or send your text.";
    } else if (input && input.value.trim()) {
      notice = "Voice input ended. Edit the text or send when ready.";
    } else {
      notice = "Voice input ended. Tap the microphone to try again, or type your question.";
    }
    voiceRelease(rec, { abort: false, notice: notice, isNotice: isNotice });
  }

  function startVoiceInput() {
    if (!input || busy || voiceSession) {
      return;
    }
    if (!voiceSupported) {
      setPendingNotice("Voice input isn't available in this browser. Type your question instead.", true);
      input.focus();
      return;
    }
    window.clearTimeout(errorResetTimer);
    errorResetTimer = 0;
    var recognition;
    try {
      recognition = new SpeechRecognitionCtor();
    } catch (error) {
      setPendingNotice("Voice input could not start. Type your question instead.", true);
      input.focus();
      return;
    }
    var rec = {
      instance: recognition,
      active: true,
      starting: true,
      stopping: false,
      speaking: false,
      baseText: input.value,
      finalText: "",
      interimText: "",
      energy: 0,
      decayTimer: 0,
      stopTimer: 0,
      limitNotified: false,
      errorMessage: "",
    };
    voiceSession = rec;
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.lang = root.lang || navigator.language || "en-US";
    recognition.onstart = function () {
      if (voiceSession !== rec) {
        return;
      }
      rec.starting = false;
      voiceSyncUi(true);
      setState("listening");
      setPendingNotice("Listening… Speak now. Tap the microphone to stop.", false);
      voicePulseEnergy(0.18, 0, false);
    };
    recognition.onspeechstart = function () {
      if (voiceSession !== rec) {
        return;
      }
      rec.speaking = true;
      voicePulseEnergy(0.95, 0.3, false);
    };
    recognition.onspeechend = function () {
      if (voiceSession !== rec) {
        return;
      }
      rec.speaking = false;
      voicePulseEnergy(0.12, 0, true);
    };
    recognition.onsoundstart = function () {
      if (voiceSession !== rec || rec.speaking) {
        return;
      }
      voicePulseEnergy(0.55, 0.12, false);
    };
    recognition.onsoundend = function () {
      if (voiceSession !== rec || rec.speaking) {
        return;
      }
      voicePulseEnergy(0.08, 0, true);
    };
    recognition.onresult = function (event) {
      handleVoiceResult(rec, event);
    };
    recognition.onnomatch = function () {
      if (voiceSession !== rec) {
        return;
      }
      voicePulseEnergy(0.1, 0, true);
      setPendingNotice("I didn't catch that. Try again or type your question.", true);
    };
    recognition.onerror = function (event) {
      handleVoiceError(rec, event);
    };
    recognition.onend = function () {
      handleVoiceEnd(rec);
    };

    voiceSyncUi(true);
    setPendingNotice("Requesting microphone access…", false);
    setState("listening");
    try {
      recognition.start();
    } catch (error) {
      voiceRelease(rec, {
        abort: true,
        notice: "Voice input could not start. Check microphone access or type your question instead.",
        isNotice: true,
      });
      if (input) {
        input.focus();
      }
    }
  }

  if (suggestions) {
    suggestions.addEventListener("click", function (event) {
      var button = event.target.closest("[data-suggestion]");
      if (!button || busy) {
        return;
      }
      var suggestion = button.getAttribute("data-suggestion") || button.textContent || "";
      if (input) {
        input.value = suggestion;
        resizeInput();
      }
      submitMessage(suggestion);
    });
  }

  if (messages) {
    messages.addEventListener("click", function (event) {
      var button = event.target.closest("[data-message-action]");
      if (!button || busy) {
        return;
      }
      var messageId = button.getAttribute("data-message-id");
      if (messageId) {
        regenerateAssistant(messageId);
      }
    });
  }

  if (input) {
    input.addEventListener("input", function () {
      if (voiceSession) {
        stopVoiceInput(true, "Voice input stopped. Edit or send your text.");
      }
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

  if (stopButton) {
    stopButton.addEventListener("click", stopGeneration);
  }

  if (clearButton) {
    clearButton.addEventListener("click", clearConversation);
  }

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") {
      return;
    }
    if (voiceSession) {
      stopVoiceInput(true, "Voice input stopped. Edit or send your text.");
      return;
    }
    if (activeRequest) {
      stopGeneration();
    }
  });

  window.addEventListener("pagehide", function () {
    if (voiceSession) {
      stopVoiceInput(true, "Voice input stopped. Edit or send your text.");
    }
    if (activeRequest) {
      activeRequest.clearRequested = true;
      activeRequest.controller.abort();
    }
  });

  if (micButton) {
    micButton.addEventListener("click", function () {
      if (busy) {
        return;
      }
      if (voiceSession) {
        stopVoiceInput(false);
        return;
      }
      startVoiceInput();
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

  restoreConversation();
  renderAllMessages();
  if (chatMessages.length) {
    showConversation();
  } else if (conversation) {
    conversation.hidden = true;
  }
  initVoiceSupport();
  syncControls();
  setPendingNotice(IDLE_NOTE, false);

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

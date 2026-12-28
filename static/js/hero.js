(function () {
  "use strict";

  var root = document.documentElement;

  function motionPaused() {
    return root.dataset.motion === "paused";
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  var resetCallbacks = [];

  /* Typing greeting */
  var typingEl = document.querySelector("[data-typing-text]");
  if (typingEl) {
    var greeting = typingEl.closest(".nb-greeting");
    var fullText = typingEl.textContent.trim();
    var chars = typeof Array.from === "function" ? Array.from(fullText) : fullText.split("");
    var typingTimer = null;
    var typingDone = false;
    var marker = document.querySelector("[data-marker]");
    var markerTimer = null;

    var markMarker = function () {
      if (!marker) {
        return;
      }
      if (motionPaused()) {
        marker.classList.add("is-marker-in");
        return;
      }
      window.clearTimeout(markerTimer);
      markerTimer = window.setTimeout(function () {
        marker.classList.add("is-marker-in");
      }, 90);
    };

    var completeTyping = function () {
      if (typingDone) {
        return;
      }
      typingDone = true;
      window.clearTimeout(typingTimer);
      typingEl.textContent = fullText;
      if (greeting) {
        greeting.classList.remove("is-typing");
      }
      markMarker();
    };

    var typeNext = function (index) {
      if (typingDone) {
        return;
      }
      if (index >= chars.length) {
        completeTyping();
        return;
      }
      typingEl.textContent = chars.slice(0, index + 1).join("");
      var ch = chars[index];
      var delay = ch === "," || ch === "." ? 170 : ch === " " ? 80 : 42 + (index % 3) * 7;
      typingTimer = window.setTimeout(function () {
        typeNext(index + 1);
      }, delay);
    };

    if (motionPaused()) {
      completeTyping();
    } else {
      typingEl.textContent = "";
      if (greeting) {
        greeting.classList.add("is-typing");
      }
      typingTimer = window.setTimeout(function () {
        typeNext(0);
      }, 320);
    }

    resetCallbacks.push(function () {
      if (!motionPaused()) {
        return;
      }
      window.clearTimeout(typingTimer);
      completeTyping();
    });
  }

  var finePointer = window.matchMedia
    ? window.matchMedia("(hover: hover) and (pointer: fine)")
    : { matches: false };

  /* Hero visual cursor parallax */
  var hero = document.querySelector("[data-hero]");
  var heroVisual = document.querySelector("[data-hero-visual]");
  if (hero && heroVisual && finePointer.matches) {
    var heroFrame = 0;
    var heroX = 0;
    var heroY = 0;

    var applyHeroParallax = function () {
      heroFrame = 0;
      if (motionPaused()) {
        heroVisual.style.transform = "";
        return;
      }
      heroVisual.style.transform =
        "translate3d(" + (heroX * 9).toFixed(2) + "px, " + (heroY * 7).toFixed(2) + "px, 0)";
    };

    var resetHeroParallax = function () {
      heroX = 0;
      heroY = 0;
      if (heroFrame) {
        window.cancelAnimationFrame(heroFrame);
        heroFrame = 0;
      }
      heroVisual.style.transform = "";
    };

    hero.addEventListener("pointermove", function (event) {
      if (motionPaused() || event.pointerType === "touch") {
        return;
      }
      var rect = hero.getBoundingClientRect();
      if (!rect.width || !rect.height) {
        return;
      }
      heroX = clamp(((event.clientX - rect.left) / rect.width) * 2 - 1, -1, 1);
      heroY = clamp(((event.clientY - rect.top) / rect.height) * 2 - 1, -1, 1);
      if (!heroFrame) {
        heroFrame = window.requestAnimationFrame(applyHeroParallax);
      }
    });

    hero.addEventListener("pointerleave", resetHeroParallax);
    resetCallbacks.push(resetHeroParallax);
  }

  /* Pointer tilt for the ID card and the pencil sketch */
  var bindTilt = function (target, trigger, transformFor) {
    if (!target || !trigger || !finePointer.matches) {
      return;
    }

    var frame = 0;
    var relX = 0;
    var relY = 0;

    var applyTilt = function () {
      frame = 0;
      if (motionPaused()) {
        target.classList.remove("is-tilting");
        target.style.transform = "";
        return;
      }
      target.style.transform = transformFor(relX, relY);
    };

    var resetTilt = function () {
      relX = 0;
      relY = 0;
      if (frame) {
        window.cancelAnimationFrame(frame);
        frame = 0;
      }
      target.classList.remove("is-tilting");
      target.style.transform = "";
    };

    trigger.addEventListener("pointermove", function (event) {
      if (motionPaused() || event.pointerType === "touch") {
        return;
      }
      var rect = trigger.getBoundingClientRect();
      if (!rect.width || !rect.height) {
        return;
      }
      relX = clamp(((event.clientX - rect.left) / rect.width) * 2 - 1, -1, 1);
      relY = clamp(((event.clientY - rect.top) / rect.height) * 2 - 1, -1, 1);
      target.classList.add("is-tilting");
      if (!frame) {
        frame = window.requestAnimationFrame(applyTilt);
      }
    });

    trigger.addEventListener("pointerleave", resetTilt);
    resetCallbacks.push(resetTilt);
  };

  bindTilt(
    document.querySelector("[data-id-card]"),
    document.querySelector("[data-card-stage]"),
    function (x, y) {
      return (
        "perspective(1000px) rotateX(" +
        (-y * 7).toFixed(2) +
        "deg) rotateY(" +
        (x * 9).toFixed(2) +
        "deg) rotate(-2deg)"
      );
    }
  );

  bindTilt(
    document.querySelector("[data-sketch]"),
    document.querySelector("[data-sketch]"),
    function (x, y) {
      return (
        "perspective(900px) rotateX(" +
        (-y * 5.5).toFixed(2) +
        "deg) rotateY(" +
        (x * 7.5).toFixed(2) +
        "deg) rotate(1.6deg)"
      );
    }
  );

  document.addEventListener("portfolio:motionchange", function (event) {
    if (event.detail && event.detail.paused) {
      resetCallbacks.forEach(function (callback) {
        callback();
      });
    }
  });
})();

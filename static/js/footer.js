(function () {
  "use strict";

  var footer = document.querySelector("[data-motion-footer]");
  if (!footer) {
    return;
  }

  var root = document.documentElement;
  var resetters = [];

  function motionPaused() {
    return root.dataset.motion === "paused";
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  var proximity = false;

  function syncOffscreen() {
    var hidden = !proximity || document.hidden;
    footer.classList.toggle("is-offscreen", hidden);
  }

  footer.classList.add("is-offscreen");
  syncOffscreen();

  if ("IntersectionObserver" in window) {
    var revealObserver = new IntersectionObserver(
      function (entries, observer) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting || entry.boundingClientRect.top < 0) {
            footer.classList.add("is-revealed");
            observer.unobserve(footer);
          }
        });
      },
      { threshold: 0.06 }
    );
    revealObserver.observe(footer);

    var proximityObserver = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          proximity = entry.isIntersecting;
          syncOffscreen();
        });
      },
      { rootMargin: "160px 0px 160px 0px", threshold: 0 }
    );
    proximityObserver.observe(footer);
  } else {
    footer.classList.add("is-revealed");
    proximity = true;
    syncOffscreen();
  }

  document.addEventListener("visibilitychange", syncOffscreen);

  var finePointer = window.matchMedia
    ? window.matchMedia("(hover: hover) and (pointer: fine)")
    : { matches: false };

  if (finePointer.matches) {
    Array.prototype.forEach.call(footer.querySelectorAll("[data-magnetic]"), function (button) {
      var frame = 0;
      var offsetX = 0;
      var offsetY = 0;

      var applyOffset = function () {
        frame = 0;
        if (motionPaused()) {
          button.style.transform = "";
          return;
        }
        button.style.transform =
          "translate3d(" + offsetX.toFixed(2) + "px, " + offsetY.toFixed(2) + "px, 0)";
      };

      var resetOffset = function () {
        offsetX = 0;
        offsetY = 0;
        if (frame) {
          window.cancelAnimationFrame(frame);
          frame = 0;
        }
        button.style.transform = "";
      };

      button.addEventListener("pointermove", function (event) {
        if (motionPaused() || event.pointerType === "touch") {
          return;
        }
        var rect = button.getBoundingClientRect();
        if (!rect.width || !rect.height) {
          return;
        }
        var relX = ((event.clientX - rect.left) / rect.width - 0.5) * 2;
        var relY = ((event.clientY - rect.top) / rect.height - 0.5) * 2;
        offsetX = clamp(relX, -1, 1) * 6;
        offsetY = clamp(relY, -1, 1) * 5;
        if (!frame) {
          frame = window.requestAnimationFrame(applyOffset);
        }
      });

      button.addEventListener("pointerleave", resetOffset);
      resetters.push(resetOffset);
    });
  }

  document.addEventListener("portfolio:motionchange", function (event) {
    if (event.detail && event.detail.paused) {
      resetters.forEach(function (reset) {
        reset();
      });
    }
  });
})();

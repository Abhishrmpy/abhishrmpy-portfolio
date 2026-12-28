(function () {
  "use strict";

  var timeline = document.querySelector("[data-timeline]");
  if (!timeline) {
    return;
  }

  var items = Array.prototype.slice.call(timeline.querySelectorAll(".pt-item"));
  var queued = false;

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function updateTimeline() {
    queued = false;
    var rect = timeline.getBoundingClientRect();
    var viewportHeight = window.innerHeight || document.documentElement.clientHeight;
    var focusLine = viewportHeight * 0.6;
    var usable = Math.max(1, rect.height - 72);
    var traveled = focusLine - rect.top - 32;
    var progress = clamp(traveled / usable, 0, 1);

    timeline.style.setProperty("--timeline-progress", progress.toFixed(3));

    items.forEach(function (item) {
      var marker = item.querySelector(".pt-marker") || item;
      var markerRect = marker.getBoundingClientRect();
      var passed = markerRect.top + markerRect.height * 0.5 <= focusLine;
      item.classList.toggle("is-passed", passed);
    });
  }

  function schedule() {
    if (!queued) {
      queued = true;
      window.requestAnimationFrame(updateTimeline);
    }
  }

  updateTimeline();

  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  window.addEventListener("load", schedule);

  if ("ResizeObserver" in window) {
    var observer = new ResizeObserver(schedule);
    observer.observe(timeline);
  }
})();

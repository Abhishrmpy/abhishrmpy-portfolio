(function () {
  "use strict";

  var stage = document.querySelector("[data-orbit]");
  if (!stage) {
    return;
  }

  var toggle = stage.querySelector("[data-orbit-toggle]");
  var pinned = false;

  Array.prototype.forEach.call(stage.querySelectorAll(".orbit-ring"), function (ring) {
    Array.prototype.forEach.call(ring.querySelectorAll(".orbit-item"), function (item, index) {
      item.style.setProperty("--i", String(index));
    });
  });

  function setExpanded(open) {
    var next = Boolean(open);
    stage.dataset.expanded = next ? "true" : "false";
    if (toggle) {
      toggle.setAttribute("aria-expanded", next ? "true" : "false");
    }
  }

  setExpanded(false);

  if (toggle) {
    toggle.addEventListener("click", function () {
      pinned = !pinned;
      setExpanded(pinned);
    });
  }

  stage.addEventListener("pointerenter", function (event) {
    if (event.pointerType === "touch") {
      return;
    }
    if (!pinned) {
      setExpanded(true);
    }
  });

  stage.addEventListener("pointerleave", function (event) {
    if (event.pointerType === "touch") {
      return;
    }
    if (!pinned) {
      setExpanded(false);
    }
  });

  stage.addEventListener("focusin", function () {
    if (!pinned) {
      setExpanded(true);
    }
  });

  stage.addEventListener("focusout", function (event) {
    if (pinned) {
      return;
    }
    if (!event.relatedTarget || !stage.contains(event.relatedTarget)) {
      setExpanded(false);
    }
  });

  stage.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && stage.dataset.expanded === "true") {
      pinned = false;
      setExpanded(false);
    }
  });
})();

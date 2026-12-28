(function () {
  "use strict";

  function initializeSkillsOrbit() {
    var orbit = document.querySelector("#skills-orbit") || document.querySelector("[data-orbit]");
    if (!orbit) {
      return;
    }

    Array.prototype.forEach.call(orbit.querySelectorAll(".orbit-ring"), function (ring) {
      Array.prototype.forEach.call(ring.querySelectorAll(".orbit-item"), function (item, index) {
        item.style.setProperty("--i", String(index));
      });
    });

    var toggle = orbit.querySelector("[data-orbit-toggle]");
    if (!toggle) {
      return;
    }
    if (toggle.dataset.orbitInitialized === "true") {
      return;
    }
    toggle.dataset.orbitInitialized = "true";

    var expanded = false;

    function setExpanded(open) {
      expanded = Boolean(open);
      orbit.dataset.expanded = expanded ? "true" : "false";
      orbit.classList.toggle("is-expanded", expanded);
      toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
      toggle.setAttribute("aria-label", expanded ? "Collapse technology skills" : "Expand technology skills");
    }

    setExpanded(false);

    toggle.addEventListener("click", function () {
      setExpanded(!expanded);
    });

    orbit.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && expanded) {
        setExpanded(false);
        toggle.focus();
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeSkillsOrbit, { once: true });
  } else {
    initializeSkillsOrbit();
  }
})();

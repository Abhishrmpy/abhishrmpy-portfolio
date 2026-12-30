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
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initializeSkillsOrbit, { once: true });
  } else {
    initializeSkillsOrbit();
  }
})();

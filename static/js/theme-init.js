(function () {
  "use strict";

  var root = document.documentElement;
  var theme = "light";
  var motion = "playing";

  root.classList.add("js");

  try {
    var storedTheme = localStorage.getItem("portfolio-theme");
    if (storedTheme === "light" || storedTheme === "dark") {
      theme = storedTheme;
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
      theme = "dark";
    }
  } catch (error) {
    theme = "light";
  }

  try {
    var storedMotion = localStorage.getItem("portfolio-motion");
    if (storedMotion === "paused" || storedMotion === "playing") {
      motion = storedMotion;
    } else if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      motion = "paused";
    }
  } catch (error) {
    motion = "playing";
  }

  root.dataset.theme = theme;
  root.dataset.motion = motion;
})();

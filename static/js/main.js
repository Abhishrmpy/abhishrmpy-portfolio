(function () {
  "use strict";

  var root = document.documentElement;
  var THEME_KEY = "portfolio-theme";
  var MOTION_KEY = "portfolio-motion";

  function storedTheme() {
    try {
      var value = localStorage.getItem(THEME_KEY);
      return value === "light" || value === "dark" ? value : null;
    } catch (error) {
      return null;
    }
  }

  var themeToggles = document.querySelectorAll("[data-theme-toggle]");

  function syncThemeToggles(theme) {
    var next = theme === "dark" ? "light" : "dark";
    var label = "Switch to " + next + " theme";
    themeToggles.forEach(function (button) {
      button.setAttribute("aria-label", label);
      button.setAttribute("title", label);
      button.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    });
  }

  function applyTheme(theme, persist) {
    var next = theme === "dark" ? "dark" : "light";
    root.dataset.theme = next;
    syncThemeToggles(next);
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch (error) {
        /* storage unavailable */
      }
    }
    document.dispatchEvent(new CustomEvent("portfolio:themechange", { detail: { theme: next } }));
  }

  syncThemeToggles(root.dataset.theme === "dark" ? "dark" : "light");

  themeToggles.forEach(function (button) {
    button.addEventListener("click", function () {
      applyTheme(root.dataset.theme === "dark" ? "light" : "dark", true);
    });
  });

  var colorMedia = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  if (colorMedia && typeof colorMedia.addEventListener === "function") {
    colorMedia.addEventListener("change", function (event) {
      if (!storedTheme()) {
        applyTheme(event.matches ? "dark" : "light", false);
      }
    });
  }

  function storedMotion() {
    try {
      var value = localStorage.getItem(MOTION_KEY);
      return value === "paused" || value === "playing" ? value : null;
    } catch (error) {
      return null;
    }
  }

  function motionMedia() {
    return window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  }

  var motionToggles = document.querySelectorAll("[data-motion-toggle]");

  function currentMotion() {
    return root.dataset.motion === "paused" ? "paused" : "playing";
  }

  function syncMotionToggles(state) {
    var paused = state === "paused";
    motionToggles.forEach(function (button) {
      var label = paused
        ? button.getAttribute("data-label-play") || "Resume motion"
        : button.getAttribute("data-label-pause") || "Pause motion";
      button.setAttribute("aria-pressed", paused ? "true" : "false");
      button.setAttribute("title", label);
      var labelEl = button.querySelector("[data-motion-label]");
      if (labelEl) {
        labelEl.textContent = label;
      }
    });
  }

  function applyMotion(state, persist) {
    var next = state === "paused" ? "paused" : "playing";
    var changed = root.dataset.motion !== next;
    root.dataset.motion = next;
    syncMotionToggles(next);
    if (persist) {
      try {
        localStorage.setItem(MOTION_KEY, next);
      } catch (error) {
        /* storage unavailable */
      }
    }
    if (changed) {
      document.dispatchEvent(
        new CustomEvent("portfolio:motionchange", {
          detail: { state: next, paused: next === "paused" },
        })
      );
    }
  }

  var reducedMotionMedia = motionMedia();
  var initialMotion = root.dataset.motion;
  if (initialMotion !== "paused" && initialMotion !== "playing") {
    initialMotion = reducedMotionMedia && reducedMotionMedia.matches ? "paused" : "playing";
    root.dataset.motion = initialMotion;
  }
  syncMotionToggles(initialMotion);

  motionToggles.forEach(function (button) {
    button.addEventListener("click", function () {
      applyMotion(currentMotion() === "paused" ? "playing" : "paused", true);
    });
  });

  if (reducedMotionMedia && typeof reducedMotionMedia.addEventListener === "function") {
    reducedMotionMedia.addEventListener("change", function (event) {
      if (!storedMotion()) {
        applyMotion(event.matches ? "paused" : "playing", false);
      }
    });
  }

  var topbar = document.querySelector("[data-topbar]");
  var scrollQueued = false;

  function syncTopbar() {
    scrollQueued = false;
    if (!topbar) {
      return;
    }
    topbar.classList.toggle("is-scrolled", window.scrollY > 12);
  }

  if (topbar) {
    syncTopbar();
    window.addEventListener(
      "scroll",
      function () {
        if (!scrollQueued) {
          scrollQueued = true;
          window.requestAnimationFrame(syncTopbar);
        }
      },
      { passive: true }
    );
  }

  /* Hanging hero greeting docks into the top bar once it scrolls away. */
  var heroGreeting = document.querySelector("[data-greeting-hero]");
  if (topbar && heroGreeting && "IntersectionObserver" in window) {
    var greetingObserver = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          var aboveBar = entry.boundingClientRect.bottom <= topbar.offsetHeight + 8;
          topbar.classList.toggle("is-docked", !entry.isIntersecting && aboveBar);
        });
      },
      { threshold: 0 }
    );
    greetingObserver.observe(heroGreeting);
  }

  /* Mobile navigation drawer */
  var navToggle = document.querySelector("[data-nav-toggle]");
  var nav = null;
  if (navToggle) {
    var navId = navToggle.getAttribute("aria-controls");
    nav = navId ? document.getElementById(navId) : document.querySelector(".topbar-nav");
  }

  function setMenu(open) {
    if (!navToggle || !nav) {
      return;
    }
    navToggle.setAttribute("aria-expanded", open ? "true" : "false");
    navToggle.setAttribute("aria-label", open ? "Close menu" : "Open menu");
    nav.classList.toggle("is-open", open);
    if (topbar) {
      topbar.classList.toggle("is-menu-open", open);
    }
  }

  if (navToggle && nav) {
    navToggle.addEventListener("click", function () {
      setMenu(navToggle.getAttribute("aria-expanded") !== "true");
    });

    nav.addEventListener("click", function (event) {
      if (event.target.closest("a")) {
        setMenu(false);
      }
    });

    document.addEventListener("click", function (event) {
      if (navToggle.getAttribute("aria-expanded") !== "true") {
        return;
      }
      if (topbar && topbar.contains(event.target)) {
        return;
      }
      setMenu(false);
    });

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape" && navToggle.getAttribute("aria-expanded") === "true") {
        setMenu(false);
        navToggle.focus();
      }
    });

    var wideMedia = window.matchMedia ? window.matchMedia("(min-width: 1021px)") : null;
    if (wideMedia) {
      var closeOnWide = function (event) {
        if (event.matches) {
          setMenu(false);
        }
      };
      if (typeof wideMedia.addEventListener === "function") {
        wideMedia.addEventListener("change", closeOnWide);
      } else if (typeof wideMedia.addListener === "function") {
        wideMedia.addListener(closeOnWide);
      }
    }
  }

  /* Scroll reveal */
  var revealEls = Array.prototype.slice.call(document.querySelectorAll("[data-reveal]"));

  revealEls.forEach(function (el) {
    var rawDelay = parseFloat(el.getAttribute("data-reveal-delay"));
    if (isFinite(rawDelay)) {
      el.style.setProperty("--reveal-delay", String(rawDelay));
    }
  });

  if (!("IntersectionObserver" in window)) {
    revealEls.forEach(function (el) {
      el.classList.add("is-visible");
    });
  } else if (revealEls.length) {
    var revealObserver = new IntersectionObserver(
      function (entries, observer) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting || entry.boundingClientRect.top < 0) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.06, rootMargin: "0px 0px -6% 0px" }
    );
    revealEls.forEach(function (el) {
      revealObserver.observe(el);
    });
  }

  /* Hand-drawn underline stroke */
  var underlineEls = Array.prototype.slice.call(document.querySelectorAll("[data-underline]"));

  underlineEls.forEach(function (el) {
    var paths = el.querySelectorAll(".doodle path");
    Array.prototype.forEach.call(paths, function (path) {
      var length = 0;
      try {
        length = path.getTotalLength();
      } catch (error) {
        length = 0;
      }
      path.style.setProperty("--dash", String(Math.ceil(length > 0 ? length : 420)));
    });

    var drawn = false;
    var draw = function () {
      if (drawn) {
        return;
      }
      drawn = true;
      if (currentMotion() === "paused") {
        el.classList.add("is-drawn");
      } else {
        window.setTimeout(function () {
          el.classList.add("is-drawn");
        }, 520);
      }
    };

    if (!("IntersectionObserver" in window)) {
      draw();
      return;
    }

    var underlineObserver = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting || entry.boundingClientRect.top < 0) {
            draw();
            underlineObserver.disconnect();
          }
        });
      },
      { threshold: 0.1 }
    );
    underlineObserver.observe(el);
  });

  /* Active section in nav */
  var navLinks = Array.prototype.slice.call(document.querySelectorAll("[data-nav-link]"));

  function setActiveNav(id) {
    navLinks.forEach(function (link) {
      var active = link.getAttribute("data-nav-link") === id;
      link.classList.toggle("is-active", active);
      if (active) {
        link.setAttribute("aria-current", "location");
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }

  var trackedSections = [];
  navLinks.forEach(function (link) {
    var id = link.getAttribute("data-nav-link");
    var section = id ? document.getElementById(id) : null;
    if (section) {
      trackedSections.push(section);
    }
    link.addEventListener("click", function () {
      setActiveNav(id);
    });
  });

  if (trackedSections.length && "IntersectionObserver" in window) {
    var sectionObserver = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            setActiveNav(entry.target.id);
          }
        });
      },
      { rootMargin: "-36% 0px -54% 0px", threshold: 0 }
    );
    trackedSections.forEach(function (section) {
      sectionObserver.observe(section);
    });
  }

  /* Contact letter: validates locally, then hands off to the visitor's mail app. */
  var contactForm = document.querySelector("[data-contact-form]");
  if (contactForm) {
    var directLink = document.querySelector(".letter-direct") || document.querySelector(".contact-email");
    var mailtoHref = directLink ? directLink.getAttribute("href") || "" : "";
    var emailAddress = mailtoHref.replace(/^mailto:/i, "").split("?")[0];
    try {
      emailAddress = decodeURIComponent(emailAddress);
    } catch (error) {
      /* keep raw address */
    }

    var statusEl = contactForm.querySelector("[data-contact-status]");
    var envelope = document.querySelector("[data-envelope]");
    var fields = Array.prototype.slice.call(
      contactForm.querySelectorAll("input, textarea")
    );

    function setFieldError(field, message) {
      var wrap = field.closest(".letter-field");
      var errorEl = contactForm.querySelector('[data-error-for="' + field.name + '"]');
      if (wrap) {
        wrap.classList.toggle("is-invalid", Boolean(message));
      }
      if (message) {
        field.setAttribute("aria-invalid", "true");
      } else {
        field.removeAttribute("aria-invalid");
      }
      if (errorEl) {
        errorEl.textContent = message || "";
        errorEl.hidden = !message;
      }
    }

    function fieldMessage(field) {
      var value = field.value.trim();
      if (!value) {
        if (field.name === "name") {
          return "Please tell me your name.";
        }
        if (field.name === "email") {
          return "Please add an email so I can reply.";
        }
        return "Please write a short message.";
      }
      if (field.name === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
        return "That email address does not look complete.";
      }
      return "";
    }

    fields.forEach(function (field) {
      field.addEventListener("input", function () {
        if (field.getAttribute("aria-invalid") === "true") {
          setFieldError(field, fieldMessage(field));
        }
      });
    });

    contactForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var firstInvalid = null;
      fields.forEach(function (field) {
        var message = fieldMessage(field);
        setFieldError(field, message);
        if (message && !firstInvalid) {
          firstInvalid = field;
        }
      });

      if (statusEl) {
        statusEl.classList.remove("is-error");
      }

      if (firstInvalid) {
        if (statusEl) {
          statusEl.classList.add("is-error");
          statusEl.textContent = "A couple of fields need attention before the letter can be opened.";
        }
        firstInvalid.focus();
        return;
      }

      if (!emailAddress) {
        if (statusEl) {
          statusEl.classList.add("is-error");
          statusEl.textContent = "The email address is not configured yet.";
        }
        return;
      }

      var nameField = contactForm.elements.namedItem("name");
      var emailField = contactForm.elements.namedItem("email");
      var messageField = contactForm.elements.namedItem("message");
      var visitorName = nameField ? nameField.value.trim() : "";
      var visitorEmail = emailField ? emailField.value.trim() : "";
      var visitorMessage = messageField ? messageField.value.trim() : "";
      var subject = "Portfolio letter from " + visitorName;
      var body = visitorMessage + "\n\n- " + visitorName + "\n" + visitorEmail;

      if (statusEl) {
        statusEl.textContent =
          "Opening your email app. This site does not send the message itself - please press send there.";
      }
      if (envelope) {
        envelope.classList.add("is-visible");
      }

      window.location.href =
        "mailto:" +
        encodeURIComponent(emailAddress) +
        "?subject=" +
        encodeURIComponent(subject) +
        "&body=" +
        encodeURIComponent(body);
    });
  }
})();

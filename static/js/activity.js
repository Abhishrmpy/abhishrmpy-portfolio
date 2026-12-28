(function () {
  "use strict";

  var STATES = ["unavailable", "loading", "data", "stale", "empty"];
  var PENDING_LABEL = {
    unavailable: "Live data pending",
    loading: "Loading live data",
    data: "Live data",
    stale: "Cached snapshot",
    empty: "No activity yet",
  };
  var UPDATED_LABEL = {
    unavailable: "Not connected yet",
    loading: "Refreshing\u2026",
    data: "Updated just now",
    stale: "Last saved snapshot",
    empty: "Checked just now",
  };

  var cards = {};
  var defaults = {};
  var hasData = {};

  Array.prototype.forEach.call(document.querySelectorAll("[data-activity-card]"), function (card) {
    var kind = card.getAttribute("data-activity-card");
    if (!kind) {
      return;
    }
    cards[kind] = card;
    var note = card.querySelector("[data-state-note]");
    var grid = card.querySelector("[data-heatmap-grid]");
    var ring = card.querySelector(".leet-ring-wrap");
    defaults[kind] = {
      note: note ? note.textContent : "",
      gridLabel: grid ? grid.getAttribute("aria-label") || "" : "",
      ringLabel: ring ? ring.getAttribute("aria-label") || "" : "",
    };
    hasData[kind] = false;
  });

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function read(source, keys) {
    if (!source || typeof source !== "object") {
      return null;
    }
    for (var i = 0; i < keys.length; i += 1) {
      var value = source[keys[i]];
      if (value !== undefined && value !== null) {
        return value;
      }
    }
    return null;
  }

  function formatValue(value) {
    if (value === null || value === undefined || value === "") {
      return "\u2014";
    }
    if (typeof value === "number") {
      return isFinite(value) ? String(value) : "\u2014";
    }
    if (typeof value === "string") {
      return value.trim() || "\u2014";
    }
    return "\u2014";
  }

  function toNumber(value) {
    if (value === null || value === undefined || value === "") {
      return null;
    }
    var num = typeof value === "number" ? value : Number(value);
    return isFinite(num) ? num : null;
  }

  function setField(card, field, value) {
    Array.prototype.forEach.call(card.querySelectorAll('[data-field="' + field + '"]'), function (el) {
      el.textContent = formatValue(value);
    });
  }

  function setHeatCells(card, contributions, state) {
    var grid = card.querySelector("[data-heatmap-grid]");
    if (!grid) {
      return;
    }
    var cells = grid.querySelectorAll(".heat-cell");
    var entries = Array.isArray(contributions) ? contributions : [];
    Array.prototype.forEach.call(cells, function (cell, index) {
      var entry = entries[index] || null;
      var level = 0;
      if (entry && typeof entry === "object") {
        var count = toNumber(read(entry, ["count", "contributions", "total"]));
        var rawLevel = toNumber(entry.level);
        if (rawLevel !== null) {
          level = clamp(Math.round(rawLevel), 0, 4);
        } else if (count !== null) {
          level = count <= 0 ? 0 : count <= 2 ? 1 : count <= 4 ? 2 : count <= 7 ? 3 : 4;
        }
        cell.setAttribute("data-level", String(level));
        cell.style.setProperty("--cell-delay", String(Math.min(index, 96)));
        var date = read(entry, ["date", "day"]);
        if (typeof date === "string" && date) {
          cell.setAttribute("data-date", date);
        } else {
          cell.removeAttribute("data-date");
        }
        if (count !== null) {
          cell.setAttribute("data-count", String(count));
        } else {
          cell.removeAttribute("data-count");
        }
      } else {
        cell.setAttribute("data-level", "0");
        cell.style.removeProperty("--cell-delay");
        cell.removeAttribute("data-date");
        cell.removeAttribute("data-count");
      }
    });
    if (state === "data") {
      grid.setAttribute("aria-label", "GitHub contribution heatmap for the last 26 weeks");
    } else if (state === "stale") {
      grid.setAttribute(
        "aria-label",
        "GitHub contribution heatmap from the last saved snapshot for the last 26 weeks"
      );
    }
  }

  function setDifficulty(card, key, value) {
    var label = card.querySelector('[data-field="' + key + '-label"]');
    var bar = card.querySelector('[data-bar="' + key + '"]');
    var solved = null;
    var total = null;

    if (value && typeof value === "object") {
      solved = toNumber(read(value, ["solved", "count"]));
      total = toNumber(read(value, ["total", "available"]));
    } else {
      solved = toNumber(value);
    }

    if (label) {
      if (solved === null) {
        label.textContent = "\u2014";
      } else if (total !== null && total > 0) {
        label.textContent = String(solved) + " / " + String(total);
      } else {
        label.textContent = String(solved);
      }
    }

    if (bar) {
      var progress = solved !== null && total !== null && total > 0 ? clamp(solved / total, 0, 1) : 0;
      bar.style.setProperty("--bar-progress", progress.toFixed(3));
    }

    return { solved: solved, total: total };
  }

  function resetVisuals(kind) {
    var card = cards[kind];
    if (!card) {
      return;
    }
    hasData[kind] = false;

    if (kind === "github") {
      setField(card, "total-contributions", "\u2014");
      setField(card, "current-streak", "\u2014");
      setField(card, "longest-streak", "\u2014");
      setField(card, "repositories", "\u2014");
      var grid = card.querySelector("[data-heatmap-grid]");
      if (grid) {
        Array.prototype.forEach.call(grid.querySelectorAll(".heat-cell"), function (cell) {
          cell.setAttribute("data-level", "0");
          cell.style.removeProperty("--cell-delay");
          cell.removeAttribute("data-date");
          cell.removeAttribute("data-count");
        });
      }
      var tooltip = card.querySelector("[data-heatmap-tooltip]");
      if (tooltip) {
        tooltip.textContent = "";
      }
    } else if (kind === "leetcode") {
      setField(card, "solved-total", "\u2014");
      setField(card, "leetcode-streak", "\u2014");
      setField(card, "leetcode-active", "\u2014");
      ["easy", "medium", "hard"].forEach(function (key) {
        var label = card.querySelector('[data-field="' + key + '-label"]');
        if (label) {
          label.textContent = "\u2014";
        }
        var bar = card.querySelector('[data-bar="' + key + '"]');
        if (bar) {
          bar.style.setProperty("--bar-progress", "0");
        }
      });
      var ring = card.querySelector("[data-ring]");
      if (ring) {
        ring.style.setProperty("--ring-progress", "0");
      }
    }
  }

  function applyAria(kind, state, payload) {
    var card = cards[kind];
    if (!card) {
      return;
    }
    var grid = card.querySelector("[data-heatmap-grid]");
    var ringWrap = card.querySelector(".leet-ring-wrap");

    if (kind === "github" && grid) {
      if (state === "empty") {
        grid.setAttribute("aria-label", "GitHub contribution heatmap \u2014 no public activity recorded yet");
      } else if (state === "unavailable" || state === "loading") {
        grid.setAttribute("aria-label", defaults[kind].gridLabel);
      }
    }

    if (kind === "leetcode" && ringWrap) {
      if (state === "data" || state === "stale") {
        var solved = payload ? toNumber(read(payload, ["solvedTotal", "solved_total", "totalSolved"])) : null;
        var total = payload
          ? toNumber(read(payload, ["totalProblems", "total_problems", "total", "problemTotal"]))
          : null;
        if (total === null && payload) {
          ["easy", "medium", "hard"].forEach(function (key) {
            var item = payload[key];
            if (item && typeof item === "object") {
              var itemTotal = toNumber(read(item, ["total", "available"]));
              if (itemTotal !== null) {
                total = (total || 0) + itemTotal;
              }
            }
          });
        }
        if (solved !== null && total !== null) {
          var suffix = state === "stale" ? " from the last saved snapshot" : "";
          ringWrap.setAttribute(
            "aria-label",
            "LeetCode solved-problem ring: " + solved + " of " + total + " solved" + suffix
          );
        } else {
          ringWrap.setAttribute("aria-label", "LeetCode solved-problem ring");
        }
      } else if (state === "empty") {
        ringWrap.setAttribute(
          "aria-label",
          "LeetCode solved-problem ring \u2014 no public activity recorded yet"
        );
      } else {
        ringWrap.setAttribute("aria-label", defaults[kind].ringLabel);
      }
    }
  }

  function populateGithub(card, payload) {
    setField(
      card,
      "total-contributions",
      read(payload, ["totalContributions", "total_contributions", "contributionsTotal"])
    );
    setField(card, "current-streak", read(payload, ["currentStreak", "current_streak", "streak"]));
    setField(card, "longest-streak", read(payload, ["longestStreak", "longest_streak"]));
    setField(card, "repositories", read(payload, ["repositories", "publicRepos", "public_repos", "repoCount"]));

    var contributions = read(payload, ["contributions", "contributionCalendar", "calendar"]);
    setHeatCells(card, contributions, card.getAttribute("data-state") || "unavailable");
  }

  function populateLeetcode(card, payload) {
    var solvedTotal = read(payload, ["solvedTotal", "solved_total", "totalSolved"]);
    setField(card, "solved-total", solvedTotal);

    var easy = setDifficulty(card, "easy", payload.easy);
    var medium = setDifficulty(card, "medium", payload.medium);
    var hard = setDifficulty(card, "hard", payload.hard);

    var total = toNumber(read(payload, ["totalProblems", "total_problems", "total", "problemTotal"]));
    if (total === null) {
      var sumTotal = 0;
      var hasTotal = false;
      [easy, medium, hard].forEach(function (item) {
        if (item.total !== null) {
          sumTotal += item.total;
          hasTotal = true;
        }
      });
      if (hasTotal) {
        total = sumTotal;
      }
    }

    var solvedNumber = toNumber(solvedTotal);
    if (solvedNumber === null) {
      var sumSolved = 0;
      var hasSolved = false;
      [easy, medium, hard].forEach(function (item) {
        if (item.solved !== null) {
          sumSolved += item.solved;
          hasSolved = true;
        }
      });
      if (hasSolved) {
        solvedNumber = sumSolved;
      }
    }

    var ring = card.querySelector("[data-ring]");
    if (ring) {
      var progress = solvedNumber !== null && total !== null && total > 0 ? clamp(solvedNumber / total, 0, 1) : 0;
      ring.style.setProperty("--ring-progress", progress.toFixed(3));
    }

    setField(card, "leetcode-streak", read(payload, ["currentStreak", "current_streak", "streak"]));
    setField(card, "leetcode-active", read(payload, ["activeDays", "active_days"]));
  }

  function setState(kind, state, options) {
    var card = cards[kind];
    if (!card) {
      return "unavailable";
    }
    if (STATES.indexOf(state) === -1) {
      state = "unavailable";
    }
    options = options || {};

    if ((state === "data" || state === "stale") && options.payload) {
      return render(kind, options.payload, { stale: state === "stale", updated: options.updated, note: options.note });
    }

    if (state === "unavailable" || state === "empty") {
      resetVisuals(kind);
    }

    card.setAttribute("data-state", state);

    var note = card.querySelector("[data-state-note]");
    if (note) {
      if (typeof options.note === "string" && options.note) {
        note.textContent = options.note;
      } else if (state === "loading") {
        note.textContent = "Refreshing live activity data\u2026 Placeholders stay in place until the integration returns.";
      } else if (state === "empty") {
        note.textContent = "No public activity was found for this profile yet.";
      } else if (state === "stale") {
        note.textContent =
          "Showing the last saved snapshot. A fresh refresh could not be completed, so these values may be out of date.";
      } else {
        note.textContent = defaults[kind].note;
      }
    }

    var pending = card.querySelector(".activity-pending");
    if (pending) {
      pending.textContent = PENDING_LABEL[state];
    }

    if (state === "data") {
      setField(card, "updated", options.updated || UPDATED_LABEL.data);
    } else if (state === "stale") {
      setField(card, "updated", options.updated || UPDATED_LABEL.stale);
    } else {
      setField(card, "updated", UPDATED_LABEL[state]);
    }

    applyAria(kind, state, null);
    return state;
  }

  function render(kind, payload, options) {
    var card = cards[kind];
    if (!card) {
      return "unavailable";
    }
    if (!payload || typeof payload !== "object") {
      return setState(kind, "empty", options);
    }

    options = options || {};
    var stale = Boolean(options.stale || payload.stale);
    var state = stale ? "stale" : "data";

    resetVisuals(kind);
    hasData[kind] = true;

    if (kind === "github") {
      populateGithub(card, payload);
    } else if (kind === "leetcode") {
      populateLeetcode(card, payload);
    }

    card.setAttribute("data-state", state);

    var note = card.querySelector("[data-state-note]");
    if (note) {
      if (typeof options.note === "string" && options.note) {
        note.textContent = options.note;
      } else if (stale) {
        note.textContent =
          "Showing the last saved snapshot. A fresh refresh could not be completed, so these values may be out of date.";
      }
    }

    var pending = card.querySelector(".activity-pending");
    if (pending) {
      pending.textContent = PENDING_LABEL[state];
    }

    setField(card, "updated", options.updated || read(payload, ["updated", "updatedAt", "updated_at"]) || UPDATED_LABEL[state]);
    applyAria(kind, state, payload);

    if (kind === "github") {
      var grid = card.querySelector("[data-heatmap-grid]");
      if (grid) {
        grid.setAttribute(
          "aria-label",
          stale
            ? "GitHub contribution heatmap from the last saved snapshot for the last 26 weeks"
            : "GitHub contribution heatmap for the last 26 weeks"
        );
      }
    }

    return state;
  }

  function reset(kind) {
    if (kind) {
      return setState(kind, "unavailable");
    }
    Object.keys(cards).forEach(function (key) {
      setState(key, "unavailable");
    });
    return "unavailable";
  }

  Object.keys(cards).forEach(function (kind) {
    var card = cards[kind];
    var grid = card.querySelector("[data-heatmap-grid]");
    var tooltip = card.querySelector("[data-heatmap-tooltip]");

    if (grid && tooltip) {
      grid.addEventListener("pointerover", function (event) {
        var target = event.target && event.target.closest ? event.target.closest(".heat-cell") : null;
        if (!target) {
          return;
        }
        var state = card.getAttribute("data-state");
        if (state !== "data" && state !== "stale") {
          tooltip.textContent = "";
          return;
        }
        if (!target.hasAttribute("data-date") && !target.hasAttribute("data-count")) {
          tooltip.textContent = "";
          return;
        }
        var count = toNumber(target.getAttribute("data-count")) || 0;
        var date = target.getAttribute("data-date") || "date unavailable";
        tooltip.textContent =
          String(count) + " contribution" + (count === 1 ? "" : "s") + " \u00b7 " + date;
      });

      grid.addEventListener("pointerleave", function () {
        tooltip.textContent = "";
      });
    }

    var initial = card.getAttribute("data-state");
    setState(kind, STATES.indexOf(initial) === -1 ? "unavailable" : initial);
  });

  window.AbhiActivity = {
    states: STATES.slice(),
    setState: setState,
    render: render,
    reset: reset,
    getState: function (kind) {
      var card = cards[kind];
      return card ? card.getAttribute("data-state") || "unavailable" : null;
    },
  };
})();

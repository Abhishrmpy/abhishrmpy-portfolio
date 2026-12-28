(function () {
  "use strict";

  var STATES = ["unavailable", "loading", "data", "stale", "empty"];
  var PENDING_LABEL = {
    unavailable: "Live data unavailable",
    loading: "Loading live data",
    data: "Live data",
    stale: "Cached snapshot",
    empty: "No activity returned",
  };
  var UPDATED_LABEL = {
    unavailable: "Not connected yet",
    loading: "Refreshing\u2026",
    data: "Updated just now",
    stale: "Last saved snapshot",
    empty: "Checked just now",
  };
  var FETCH_TIMEOUT_MS = 15000;
  var HEATMAP_WEEKS = 26;
  var CARD_KIND = "github";

  var cards = {};
  var defaults = {};
  var card = document.querySelector('[data-activity-card="' + CARD_KIND + '"]');

  if (card) {
    cards[CARD_KIND] = card;
    var defaultNote = card.querySelector("[data-state-note]");
    var defaultGrid = card.querySelector("[data-heatmap-grid]");
    defaults[CARD_KIND] = {
      note: defaultNote ? defaultNote.textContent : "",
      gridLabel: defaultGrid ? defaultGrid.getAttribute("aria-label") || "" : "",
    };
  }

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

  function toNumber(value) {
    if (value === null || value === undefined || value === "") {
      return null;
    }
    var num = typeof value === "number" ? value : Number(value);
    return isFinite(num) ? num : null;
  }

  function formatCount(value) {
    if (value === null || value === undefined || value === "") {
      return "\u2014";
    }
    var num = toNumber(value);
    if (num === null) {
      return "\u2014";
    }
    return String(Math.max(0, Math.round(num)));
  }

  function setField(target, field, value) {
    var text = formatCount(value);
    Array.prototype.forEach.call(target.querySelectorAll('[data-field="' + field + '"]'), function (el) {
      el.textContent = text;
    });
  }

  function setTextField(target, field, value) {
    Array.prototype.forEach.call(target.querySelectorAll('[data-field="' + field + '"]'), function (el) {
      el.textContent = value === null || value === undefined || value === "" ? "\u2014" : String(value);
    });
  }

  function parseIsoDate(value) {
    if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
      return null;
    }
    var parsed = new Date(value + "T00:00:00Z");
    if (isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== value) {
      return null;
    }
    return parsed;
  }

  function isoDate(value) {
    return value.toISOString().slice(0, 10);
  }

  function addDays(value, days) {
    var next = new Date(value.getTime());
    next.setUTCDate(next.getUTCDate() + days);
    return next;
  }

  function formatDate(value, includeYear) {
    try {
      return value.toLocaleDateString(undefined, {
        month: "short",
        day: "numeric",
        year: includeYear ? "numeric" : undefined,
        timeZone: "UTC",
      });
    } catch (error) {
      return isoDate(value);
    }
  }

  function formatPeriod(start, end) {
    var sameYear = start.getUTCFullYear() === end.getUTCFullYear();
    return formatDate(start, !sameYear) + " \u2013 " + formatDate(end, true);
  }

  function formatUpdated(value) {
    if (typeof value !== "string" || !value.trim()) {
      return "";
    }
    var parsed = new Date(value);
    if (isNaN(parsed.getTime())) {
      return "";
    }
    try {
      return (
        "Updated " +
        parsed.toLocaleString(undefined, {
          year: "numeric",
          month: "short",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
          timeZone: "UTC",
        }) +
        " UTC"
      );
    } catch (error) {
      return "Updated " + parsed.toISOString().replace("T", " ").slice(0, 16) + " UTC";
    }
  }

  function normalizePeriod(payload) {
    var end = parseIsoDate(read(payload, ["period_end", "periodEnd"]));
    if (!end) {
      var now = new Date();
      end = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
    }
    var start = parseIsoDate(read(payload, ["period_start", "periodStart"]));
    if (!start) {
      var currentSunday = addDays(end, -end.getUTCDay());
      start = addDays(currentSunday, -(HEATMAP_WEEKS - 1) * 7);
    } else if (start.getUTCDay() !== 0) {
      var alignedSunday = addDays(end, -end.getUTCDay());
      start = addDays(alignedSunday, -(HEATMAP_WEEKS - 1) * 7);
    }
    return { start: start, end: end };
  }

  function normalizeContributions(payload, period) {
    var raw = read(payload, ["contributions", "contributionCalendar", "calendar"]);
    var byDate = {};
    var list = [];
    var entries = Array.isArray(raw) ? raw : [];
    entries.forEach(function (entry) {
      if (!entry || typeof entry !== "object") {
        return;
      }
      var parsedDate = parseIsoDate(read(entry, ["date", "day"]));
      if (!parsedDate) {
        return;
      }
      var dateKey = isoDate(parsedDate);
      if (dateKey < isoDate(period.start) || dateKey > isoDate(period.end)) {
        return;
      }
      var count = toNumber(read(entry, ["count", "contributions", "total"]));
      if (count === null) {
        return;
      }
      count = Math.max(0, Math.round(count));
      var rawLevel = toNumber(entry.level);
      var level =
        rawLevel === null
          ? count <= 0
            ? 0
            : count <= 2
              ? 1
              : count <= 4
                ? 2
                : count <= 7
                  ? 3
                  : 4
          : clamp(Math.round(rawLevel), 0, 4);
      var normalized = { date: dateKey, count: count, level: level };
      byDate[dateKey] = normalized;
      list.push(normalized);
    });
    list.sort(function (a, b) {
      return a.date < b.date ? -1 : a.date > b.date ? 1 : 0;
    });
    return { byDate: byDate, list: list };
  }

  function createCell(period, entry, dateKey, delayIndex) {
    var cell = document.createElement("span");
    cell.className = "heat-cell";
    if (dateKey > isoDate(period.end)) {
      cell.className += " heat-cell--future";
      cell.setAttribute("data-future", "true");
      cell.setAttribute("data-level", "0");
      return cell;
    }
    cell.setAttribute("data-date", dateKey);
    if (!entry) {
      cell.className += " heat-cell--missing";
      cell.setAttribute("data-missing", "true");
      cell.setAttribute("data-level", "0");
      return cell;
    }
    cell.setAttribute("data-level", String(entry.level));
    cell.setAttribute("data-count", String(entry.count));
    cell.style.setProperty("--cell-delay", String(Math.min(delayIndex, 96)));
    return cell;
  }

  function buildHeatmap(target, period, contributions) {
    var grid = target.querySelector("[data-heatmap-grid]");
    if (!grid) {
      return;
    }
    while (grid.firstChild) {
      grid.removeChild(grid.firstChild);
    }
    var fragment = document.createDocumentFragment();
    for (var week = 0; week < HEATMAP_WEEKS; week += 1) {
      for (var day = 0; day < 7; day += 1) {
        var date = addDays(period.start, week * 7 + day);
        var dateKey = isoDate(date);
        var entry = contributions.byDate[dateKey] || null;
        fragment.appendChild(createCell(period, entry, dateKey, week * 7 + day));
      }
    }
    grid.appendChild(fragment);
  }

  function clearHeatmap(target) {
    var grid = target.querySelector("[data-heatmap-grid]");
    if (!grid) {
      return;
    }
    while (grid.firstChild) {
      grid.removeChild(grid.firstChild);
    }
    var tooltip = target.querySelector("[data-heatmap-tooltip]");
    if (tooltip) {
      tooltip.textContent = "";
    }
  }

  function resetVisuals(target) {
    setField(target, "total-contributions", null);
    setField(target, "current-streak", null);
    setField(target, "longest-streak", null);
    setField(target, "repositories", null);
    setTextField(target, "period", "\u2014");
    clearHeatmap(target);
  }

  function applyState(kind, state, options) {
    var target = cards[kind];
    if (!target) {
      return "unavailable";
    }
    if (STATES.indexOf(state) === -1) {
      state = "unavailable";
    }
    options = options || {};
    target.setAttribute("data-state", state);

    var note = target.querySelector("[data-state-note]");
    if (note) {
      if (typeof options.note === "string" && options.note) {
        note.textContent = options.note;
      } else if (state === "loading") {
        note.textContent = "Refreshing GitHub activity from the server\u2026";
      } else if (state === "empty") {
        note.textContent = "GitHub returned no contribution days for this 26-week window.";
      } else if (state === "stale") {
        note.textContent =
          "Showing the last saved snapshot. A fresh refresh could not be completed, so these values may be out of date.";
      } else {
        note.textContent = defaults[kind] ? defaults[kind].note : "";
      }
    }

    var pending = target.querySelector(".activity-pending");
    if (pending) {
      pending.textContent = PENDING_LABEL[state];
    }
    setTextField(target, "updated", UPDATED_LABEL[state]);

    var grid = target.querySelector("[data-heatmap-grid]");
    if (grid) {
      if (state === "empty") {
        grid.setAttribute(
          "aria-label",
          "GitHub contribution calendar \u2014 no activity data returned for the last 26 weeks"
        );
      } else {
        grid.setAttribute("aria-label", defaults[kind] ? defaults[kind].gridLabel : "GitHub contribution heatmap");
      }
    }
    return state;
  }

  function setState(kind, state, options) {
    var target = cards[kind];
    if (!target) {
      return "unavailable";
    }
    options = options || {};
    if ((state === "data" || state === "stale") && options.payload) {
      return render(kind, options.payload, {
        stale: state === "stale",
        updated: options.updated,
        note: options.note,
      });
    }
    if (state === "unavailable" || state === "empty") {
      resetVisuals(target);
    }
    return applyState(kind, state, options);
  }

  function render(kind, payload, options) {
    var target = cards[kind];
    if (!target) {
      return "unavailable";
    }
    if (!payload || typeof payload !== "object") {
      return setState(kind, "unavailable", options);
    }
    options = options || {};
    var stale = Boolean(options.stale || payload.stale);
    var period = normalizePeriod(payload);
    var contributions = normalizeContributions(payload, period);
    var rawTotal = toNumber(read(payload, ["total_contributions", "totalContributions", "contributionsTotal"]));
    if (rawTotal === null) {
      rawTotal = contributions.list.reduce(function (sum, item) {
        return sum + item.count;
      }, 0);
    }

    if (contributions.list.length === 0 && rawTotal <= 0) {
      resetVisuals(target);
      var emptyState = applyState(kind, "empty", options);
      setTextField(target, "updated", UPDATED_LABEL.empty);
      return emptyState;
    }

    resetVisuals(target);
    var state = stale ? "stale" : "data";
    target.setAttribute("data-state", state);

    setField(target, "total-contributions", rawTotal);
    setField(target, "current-streak", read(payload, ["current_streak", "currentStreak", "streak"]));
    setField(target, "longest-streak", read(payload, ["longest_streak", "longestStreak"]));
    setField(target, "repositories", read(payload, ["repositories", "publicRepos", "public_repos", "repoCount"]));
    setTextField(target, "period", formatPeriod(period.start, period.end));

    buildHeatmap(target, period, contributions);

    var note = target.querySelector("[data-state-note]");
    if (note) {
      if (typeof options.note === "string" && options.note) {
        note.textContent = options.note;
      } else if (stale) {
        note.textContent =
          "Showing the last saved snapshot. A fresh refresh could not be completed, so these values may be out of date.";
      }
    }

    var pending = target.querySelector(".activity-pending");
    if (pending) {
      pending.textContent = PENDING_LABEL[state];
    }

    var updatedRaw = read(payload, ["updated_at", "updatedAt", "updated"]);
    var updatedText = formatUpdated(updatedRaw);
    if (!updatedText) {
      updatedText = options.updated || UPDATED_LABEL[state];
    }
    setTextField(target, "updated", updatedText);

    var grid = target.querySelector("[data-heatmap-grid]");
    if (grid) {
      grid.setAttribute(
        "aria-label",
        stale
          ? "GitHub contribution calendar from the last saved snapshot for the last 26 weeks"
          : "GitHub contribution calendar for the last 26 weeks"
      );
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

  function requestActivity() {
    var controller = typeof window.AbortController === "function" ? new window.AbortController() : null;
    var timer = controller
      ? window.setTimeout(function () {
          controller.abort();
        }, FETCH_TIMEOUT_MS)
      : 0;
    var options = {
      method: "GET",
      headers: { Accept: "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    };
    if (controller) {
      options.signal = controller.signal;
    }
    return window
      .fetch("/api/activity/github", options)
      .then(function (response) {
        return response.text().then(function (text) {
          var data = null;
          try {
            data = text ? JSON.parse(text) : null;
          } catch (error) {
            data = null;
          }
          if (!response.ok) {
            var failure = new Error("GitHub activity request failed");
            failure.status = response.status;
            failure.code = data && data.error ? data.error.code : null;
            throw failure;
          }
          if (!data || typeof data !== "object") {
            throw new Error("GitHub activity response was malformed");
          }
          return data;
        });
      })
      .then(function (payload) {
        return render(CARD_KIND, payload);
      })
      .catch(function (error) {
        var message = "GitHub activity could not be loaded. Check your connection and try again later.";
        if (error && error.name === "AbortError") {
          message = "GitHub activity took too long to load. Please try again later.";
        } else if (error && error.code === "github_not_configured") {
          message = "GitHub activity is not configured yet.";
        } else if (error && (error.status === 502 || error.status === 503)) {
          message = "Live GitHub activity is temporarily unavailable. Please try again later.";
        } else if (error && error.status === 404) {
          message = "GitHub activity endpoint was not found.";
        }
        setState(CARD_KIND, "unavailable", { note: message });
        return "unavailable";
      })
      .finally(function () {
        if (timer) {
          window.clearTimeout(timer);
        }
      });
  }

  function loadActivity() {
    if (!card) {
      return Promise.resolve("unavailable");
    }
    if (typeof window.fetch !== "function") {
      return Promise.resolve(
        setState(CARD_KIND, "unavailable", {
          note: "This browser cannot load live GitHub activity because fetch is unavailable.",
        })
      );
    }
    setState(CARD_KIND, "loading");
    return requestActivity();
  }

  if (card) {
    var heatmapGrid = card.querySelector("[data-heatmap-grid]");
    var tooltip = card.querySelector("[data-heatmap-tooltip]");
    if (heatmapGrid && tooltip) {
      heatmapGrid.addEventListener("pointerover", function (event) {
        var target = event.target && event.target.closest ? event.target.closest(".heat-cell") : null;
        if (!target) {
          return;
        }
        if (target.getAttribute("data-future") === "true") {
          tooltip.textContent = "";
          return;
        }
        var date = target.getAttribute("data-date");
        if (!date) {
          tooltip.textContent = "";
          return;
        }
        if (target.getAttribute("data-missing") === "true") {
          tooltip.textContent = "No data reported for " + date;
          return;
        }
        var count = toNumber(target.getAttribute("data-count")) || 0;
        tooltip.textContent = String(count) + " contribution" + (count === 1 ? "" : "s") + " \u00b7 " + date;
      });
      heatmapGrid.addEventListener("pointerleave", function () {
        tooltip.textContent = "";
      });
    }
  }

  window.AbhiActivity = {
    states: STATES.slice(),
    setState: setState,
    render: render,
    reset: reset,
    refresh: loadActivity,
    getState: function (kind) {
      var target = cards[kind];
      return target ? target.getAttribute("data-state") || "unavailable" : null;
    },
  };

  loadActivity();
})();

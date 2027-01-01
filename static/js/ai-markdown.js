(function (global) {
  "use strict";

  var verifiedLinks = null;

  function normalizeSource(source) {
    return String(source == null ? "" : source).replace(/\r\n?/g, "\n");
  }

  function setVerifiedLinks(links) {
    if (!Array.isArray(links)) {
      verifiedLinks = null;
      return;
    }
    verifiedLinks = links
      .filter(function (link) {
        return typeof link === "string" && link.trim();
      })
      .map(function (link) {
        return link.trim().replace(/\/+$/, "");
      });
  }

  function isVerifiedHref(href) {
    if (!verifiedLinks) {
      return true;
    }
    if (/^\/(?!\/)/.test(href)) {
      return true;
    }
    var normalized = String(href || "").trim().replace(/\/+$/, "");
    return verifiedLinks.indexOf(normalized) !== -1;
  }

  function safeHref(raw) {
    var value = String(raw == null ? "" : raw).trim();
    if (!value || /[\u0000-\u0020\u007f]/.test(value)) {
      return null;
    }

    var lower = value.toLowerCase();
    if (lower.indexOf("http://") === 0 || lower.indexOf("https://") === 0) {
      try {
        var parsed = new URL(value);
        if (parsed.protocol === "http:" || parsed.protocol === "https:") {
          return value;
        }
      } catch (error) {
        return null;
      }
      return null;
    }

    if (lower.indexOf("mailto:") === 0 && value.length > "mailto:".length) {
      return value;
    }

    if (/^tel:\+?[0-9]{7,15}$/.test(value)) {
      return value;
    }

    if (value.charAt(0) === "/" && value.charAt(1) !== "/" && value.charAt(1) !== "\\") {
      return value;
    }

    return null;
  }

  function createLink(label, rawUrl, doc) {
    var href = safeHref(rawUrl);
    if (!href || !isVerifiedHref(href)) {
      return null;
    }
    var anchor = doc.createElement("a");
    anchor.className = "ai-link";
    anchor.setAttribute("href", href);
    if (/^https?:/i.test(href)) {
      anchor.setAttribute("target", "_blank");
      anchor.setAttribute("rel", "noopener noreferrer");
    }
    appendInline(anchor, label, doc, false);
    return anchor;
  }

  function trimUrlPunctuation(value) {
    var result = value;
    while (result.length) {
      var last = result.charAt(result.length - 1);
      if (".,;:!?".indexOf(last) !== -1) {
        result = result.slice(0, -1);
        continue;
      }
      if (last === ")") {
        var opens = (result.match(/\(/g) || []).length;
        var closes = (result.match(/\)/g) || []).length;
        if (closes > opens) {
          result = result.slice(0, -1);
          continue;
        }
      }
      break;
    }
    return result;
  }

  function parseLinkAt(text, start) {
    var closeLabel = text.indexOf("]", start + 1);
    if (closeLabel === -1 || text.charAt(closeLabel + 1) !== "(") {
      return null;
    }
    var closeUrl = text.indexOf(")", closeLabel + 2);
    if (closeUrl === -1) {
      return null;
    }
    return {
      label: text.slice(start + 1, closeLabel),
      url: text.slice(closeLabel + 2, closeUrl),
      next: closeUrl + 1,
    };
  }

  function findClosingMarker(text, marker, from) {
    var index = text.indexOf(marker, from);
    while (index !== -1 && text.charAt(index - 1) === "\\") {
      index = text.indexOf(marker, index + 1);
    }
    return index;
  }

  function appendInline(parent, text, doc, allowLinks) {
    var value = String(text == null ? "" : text);
    var linkify = allowLinks !== false;
    var buffer = "";
    var i = 0;

    function flush() {
      if (buffer) {
        parent.appendChild(doc.createTextNode(buffer));
        buffer = "";
      }
    }

    while (i < value.length) {
      var ch = value.charAt(i);

      if (ch === "\\" && i + 1 < value.length && "\\`*_{}[]()#+-.!".indexOf(value.charAt(i + 1)) !== -1) {
        buffer += value.charAt(i + 1);
        i += 2;
        continue;
      }

      if (ch === "\n") {
        flush();
        parent.appendChild(doc.createElement("br"));
        i += 1;
        continue;
      }

      if (ch === "`") {
        var ticks = 1;
        while (value.charAt(i + ticks) === "`") {
          ticks += 1;
        }
        var fence = new Array(ticks + 1).join("`");
        var closeCode = value.indexOf(fence, i + ticks);
        if (closeCode !== -1 && closeCode > i + ticks) {
          flush();
          var code = doc.createElement("code");
          code.className = "ai-inline-code";
          code.textContent = value.slice(i + ticks, closeCode);
          parent.appendChild(code);
          i = closeCode + ticks;
          continue;
        }
        buffer += fence;
        i += ticks;
        continue;
      }

      if (linkify && ch === "[") {
        var link = parseLinkAt(value, i);
        if (link) {
          flush();
          var anchor = createLink(link.label, link.url, doc);
          if (anchor) {
            parent.appendChild(anchor);
            i = link.next;
            continue;
          }
        }
      }

      if (ch === "*" || ch === "_") {
        var doubled = value.charAt(i + 1) === ch;
        var marker = doubled ? ch + ch : ch;
        var contentStart = i + marker.length;
        var nextChar = value.charAt(contentStart);
        var prevChar = i > 0 ? value.charAt(i - 1) : " ";
        var canOpen = nextChar && !/\s/.test(nextChar);
        if (ch === "_" && /[A-Za-z0-9]/.test(prevChar)) {
          canOpen = false;
        }
        if (canOpen) {
          var close = findClosingMarker(value, marker, contentStart);
          if (close > contentStart) {
            var beforeClose = value.charAt(close - 1);
            var afterClose = value.charAt(close + marker.length);
            var canClose = beforeClose && !/\s/.test(beforeClose);
            if (ch === "_" && afterClose && /[A-Za-z0-9]/.test(afterClose)) {
              canClose = false;
            }
            if (canClose) {
              flush();
              var emphasis = doc.createElement(doubled ? "strong" : "em");
              appendInline(emphasis, value.slice(contentStart, close), doc, linkify);
              parent.appendChild(emphasis);
              i = close + marker.length;
              continue;
            }
          }
        }
      }

      if (linkify && ch === "h" && (value.indexOf("http://", i) === i || value.indexOf("https://", i) === i)) {
        var urlMatch = value.slice(i).match(/^https?:\/\/[^\s<>"']+/i);
        if (urlMatch) {
          var rawUrl = urlMatch[0];
          var trimmedUrl = trimUrlPunctuation(rawUrl);
          var urlAnchor = trimmedUrl ? createLink(trimmedUrl, trimmedUrl, doc) : null;
          if (urlAnchor) {
            flush();
            while (urlAnchor.firstChild) {
              urlAnchor.removeChild(urlAnchor.firstChild);
            }
            urlAnchor.textContent = trimmedUrl;
            parent.appendChild(urlAnchor);
            var remainder = rawUrl.slice(trimmedUrl.length);
            if (remainder) {
              buffer += remainder;
            }
            i += rawUrl.length;
            continue;
          }
        }
      }

      if (
        linkify &&
        /[A-Za-z0-9._%+-]/.test(ch) &&
        (i === 0 || !/[A-Za-z0-9._%+-]/.test(value.charAt(i - 1)))
      ) {
        var emailMatch = value
          .slice(i)
          .match(/^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+/);
        if (emailMatch) {
          var emailAnchor = createLink(emailMatch[0], "mailto:" + emailMatch[0], doc);
          if (emailAnchor) {
            flush();
            parent.appendChild(emailAnchor);
            i += emailMatch[0].length;
            continue;
          }
        }
      }

      buffer += ch;
      i += 1;
    }

    flush();
  }

  function isBlockStart(line) {
    return (
      /^\s{0,3}(```|~~~)/.test(line) ||
      /^\s{0,3}#{1,6}\s+/.test(line) ||
      /^\s{0,3}[-*+]\s+/.test(line) ||
      /^\s{0,3}\d+[.)]\s+/.test(line) ||
      /^\s{0,3}>\s?/.test(line) ||
      /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)
    );
  }

  function createCodeBlock(code, language, doc) {
    var block = doc.createElement("div");
    block.className = "ai-code-block";
    var head = doc.createElement("div");
    head.className = "ai-code-head";
    var label = doc.createElement("span");
    label.textContent = language || "code";
    head.appendChild(label);
    block.appendChild(head);

    var pre = doc.createElement("pre");
    pre.className = "ai-code";
    pre.setAttribute("tabindex", "0");
    var codeEl = doc.createElement("code");
    codeEl.textContent = code;
    pre.appendChild(codeEl);
    block.appendChild(pre);
    return block;
  }

  function escapeRegExp(value) {
    return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function renderMarkdown(source, doc) {
    doc = doc || global.document;
    var fragment = doc.createDocumentFragment();
    var lines = normalizeSource(source).split("\n");
    var i = 0;

    while (i < lines.length) {
      var line = lines[i];
      if (!line.trim()) {
        i += 1;
        continue;
      }

      var fence = line.match(/^\s*(`{3,}|~{3,})\s*([\w.+-]*)\s*$/);
      if (fence) {
        var fenceMarker = fence[1].charAt(0);
        var fenceLength = fence[1].length;
        var closePattern = new RegExp("^\\s*" + escapeRegExp(fenceMarker) + "{" + fenceLength + ",}\\s*$");
        var language = fence[2] || "";
        var codeLines = [];
        i += 1;
        while (i < lines.length && !closePattern.test(lines[i])) {
          codeLines.push(lines[i]);
          i += 1;
        }
        if (i < lines.length) {
          i += 1;
        }
        fragment.appendChild(createCodeBlock(codeLines.join("\n"), language, doc));
        continue;
      }

      var heading = line.match(/^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/);
      if (heading) {
        var headingEl = doc.createElement(heading[1].length <= 2 ? "h3" : "h4");
        headingEl.className = "ai-md-heading";
        appendInline(headingEl, heading[2], doc);
        fragment.appendChild(headingEl);
        i += 1;
        continue;
      }

      if (/^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
        fragment.appendChild(doc.createElement("hr"));
        i += 1;
        continue;
      }

      var unordered = line.match(/^\s{0,3}[-*+]\s+(.*)$/);
      var ordered = line.match(/^\s{0,3}\d+[.)]\s+(.*)$/);
      if (unordered || ordered) {
        var isOrdered = Boolean(ordered);
        var list = doc.createElement(isOrdered ? "ol" : "ul");
        list.className = isOrdered ? "ai-md-list ai-md-list--ordered" : "ai-md-list";
        var itemPattern = isOrdered ? /^\s{0,3}\d+[.)]\s+(.*)$/ : /^\s{0,3}[-*+]\s+(.*)$/;
        while (i < lines.length) {
          var item = lines[i].match(itemPattern);
          if (!item) {
            break;
          }
          var listItem = doc.createElement("li");
          appendInline(listItem, item[1], doc);
          list.appendChild(listItem);
          i += 1;
        }
        fragment.appendChild(list);
        continue;
      }

      if (/^\s{0,3}>\s?/.test(line)) {
        var quote = doc.createElement("blockquote");
        quote.className = "ai-md-quote";
        var quoteLines = [];
        while (i < lines.length && /^\s{0,3}>\s?/.test(lines[i])) {
          quoteLines.push(lines[i].replace(/^\s{0,3}>\s?/, ""));
          i += 1;
        }
        quote.appendChild(renderMarkdown(quoteLines.join("\n"), doc));
        fragment.appendChild(quote);
        continue;
      }

      var paragraphLines = [];
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) {
        paragraphLines.push(lines[i]);
        i += 1;
      }
      if (paragraphLines.length) {
        var paragraph = doc.createElement("p");
        appendInline(paragraph, paragraphLines.join("\n"), doc);
        fragment.appendChild(paragraph);
      } else {
        var literal = doc.createElement("p");
        appendInline(literal, line.trim(), doc);
        fragment.appendChild(literal);
        i += 1;
      }
    }

    return fragment;
  }

  function renderTo(container, source) {
    if (!container) {
      return;
    }
    while (container.firstChild) {
      container.removeChild(container.firstChild);
    }
    container.appendChild(renderMarkdown(source, container.ownerDocument || global.document));
  }

  global.AbhiMarkdown = {
    render: renderMarkdown,
    renderTo: renderTo,
    safeHref: safeHref,
    setVerifiedLinks: setVerifiedLinks,
  };
})(window);

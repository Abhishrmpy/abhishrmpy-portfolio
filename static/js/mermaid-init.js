(function () {
  "use strict";

  var nodes = Array.prototype.slice.call(document.querySelectorAll("pre.mermaid"));
  if (!nodes.length || typeof window.mermaid === "undefined") {
    return;
  }

  var rendered = false;

  function readTheme() {
    return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
  }

  function configuration(theme) {
    var dark = theme === "dark";
    return {
      startOnLoad: false,
      securityLevel: "strict",
      theme: "base",
      fontFamily: "'Instrument Sans', system-ui, sans-serif",
      themeVariables: dark
        ? {
            darkMode: true,
            background: "#121915",
            primaryColor: "#1b2a21",
            primaryTextColor: "#edf1e8",
            primaryBorderColor: "#4d6b57",
            lineColor: "#9bb3a0",
            secondaryColor: "#263529",
            tertiaryColor: "#18231c",
            clusterBkg: "#16211a",
            clusterBorder: "#3b4b40",
            edgeLabelBackground: "#121915",
            fontSize: "14px",
          }
        : {
            darkMode: false,
            background: "#faf7f0",
            primaryColor: "#e4ecdf",
            primaryTextColor: "#151915",
            primaryBorderColor: "#7b9a83",
            lineColor: "#4c6753",
            secondaryColor: "#f0e8d9",
            tertiaryColor: "#f6f1e6",
            clusterBkg: "#f6f1e6",
            clusterBorder: "#b6ab98",
            edgeLabelBackground: "#faf7f0",
            fontSize: "14px",
          },
    };
  }

  function rememberSources() {
    nodes.forEach(function (node) {
      if (typeof node.dataset.source !== "string") {
        node.dataset.source = node.textContent;
      }
    });
  }

  function render(theme) {
    rememberSources();
    nodes.forEach(function (node) {
      node.classList.remove("mermaid-error");
      node.removeAttribute("data-processed");
      node.textContent = node.dataset.source;
    });
    window.mermaid.initialize(configuration(theme));
    return window.mermaid.run({ nodes: nodes }).catch(function (error) {
      if (window.console && typeof window.console.error === "function") {
        window.console.error("Diagram rendering failed", error);
      }
      nodes.forEach(function (node) {
        node.classList.add("mermaid-error");
      });
    });
  }

  function start() {
    if (rendered) {
      return;
    }
    rendered = true;
    var fontsReady = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
    fontsReady.then(function () {
      render(readTheme());
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }

  document.addEventListener("portfolio:themechange", function (event) {
    if (!rendered) {
      return;
    }
    var theme = event.detail && event.detail.theme === "dark" ? "dark" : "light";
    render(theme);
  });
})();

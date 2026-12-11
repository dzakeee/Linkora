/* =====================================================================
   Linkora — 30-day click chart
   Chart.js is vendored locally so the strict CSP (script-src 'self') holds.
   Colours come from CSS custom properties, so the chart follows the theme
   and re-renders when the visitor switches it.
   ===================================================================== */
(function () {
  "use strict";

  var chartInstance = null;

  function readData() {
    var node = document.getElementById("chart-data");
    if (!node) return null;
    try {
      return JSON.parse(node.textContent);
    } catch (error) {
      return null;
    }
  }

  function token(name, fallback) {
    var value = getComputedStyle(document.documentElement).getPropertyValue(name);
    return (value || "").trim() || fallback;
  }

  function shortenLabel(isoDate) {
    var parts = String(isoDate).split("-");
    if (parts.length !== 3) return isoDate;
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    var month = months[parseInt(parts[1], 10) - 1] || parts[1];
    return parseInt(parts[2], 10) + " " + month;
  }

  function render() {
    var canvas = document.getElementById("clicksChart");
    if (!canvas || typeof window.Chart === "undefined") return;

    var data = readData();
    if (!data || !data.labels || !data.labels.length) return;

    if (chartInstance) {
      chartInstance.destroy();
      chartInstance = null;
    }

    var accent = token("--accent", "#0e6e5f");
    var rule = token("--rule", "#e4e0d9");
    var ink = token("--ink", "#14171a");
    var ink3 = token("--ink-3", "#6e767d");
    var surface = token("--surface", "#ffffff");
    var mono = token("--font-mono", "monospace");
    var uiFont = token("--font-ui", "sans-serif");

    var context = canvas.getContext("2d");
    var height = canvas.clientHeight || 240;
    var fill = context.createLinearGradient(0, 0, 0, height);
    fill.addColorStop(0, hexToRgba(accent, 0.16));
    fill.addColorStop(1, hexToRgba(accent, 0));

    chartInstance = new window.Chart(context, {
      type: "line",
      data: {
        labels: data.labels.map(shortenLabel),
        datasets: [
          {
            label: "Clicks",
            data: data.values,
            borderColor: accent,
            backgroundColor: fill,
            borderWidth: 1.75,
            fill: true,
            tension: 0.3,
            pointRadius: 0,
            pointHoverRadius: 4,
            pointHoverBorderWidth: 2,
            pointHoverBackgroundColor: accent,
            pointHoverBorderColor: surface
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: window.matchMedia("(prefers-reduced-motion: reduce)").matches
          ? false
          : { duration: 520, easing: "easeOutCubic" },
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: surface,
            borderColor: rule,
            borderWidth: 1,
            titleColor: ink3,
            bodyColor: ink,
            titleFont: { family: uiFont, size: 11, weight: "normal" },
            bodyFont: { family: mono, size: 12 },
            padding: 10,
            displayColors: false,
            callbacks: {
              label: function (item) {
                var n = item.parsed.y;
                return n + (n === 1 ? " click" : " clicks");
              }
            }
          }
        },
        scales: {
          x: {
            grid: { display: false },
            border: { color: rule },
            ticks: {
              color: ink3,
              font: { family: mono, size: 10 },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 8
            }
          },
          y: {
            beginAtZero: true,
            grid: { color: rule, drawTicks: false },
            border: { display: false },
            ticks: {
              color: ink3,
              font: { family: mono, size: 10 },
              precision: 0,
              padding: 8,
              maxTicksLimit: 5
            }
          }
        }
      }
    });
  }

  function hexToRgba(value, alpha) {
    var hex = String(value).replace("#", "").trim();
    if (hex.length === 3) {
      hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    }
    if (!/^[0-9a-f]{6}$/i.test(hex)) return "rgba(14,110,95," + alpha + ")";
    var r = parseInt(hex.slice(0, 2), 16);
    var g = parseInt(hex.slice(2, 4), 16);
    var b = parseInt(hex.slice(4, 6), 16);
    return "rgba(" + r + "," + g + "," + b + "," + alpha + ")";
  }

  document.addEventListener("linkora:theme", render);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", render);
  } else {
    render();
  }
})();
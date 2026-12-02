/* =====================================================================
   Linkora - Chart.js initialisation
   Reads the JSON payload embedded by the dashboard/detail templates from
   <script id="chart-data" type="application/json"> and renders the 30-day
   clicks line chart. Chart.js itself is served locally so the strict CSP
   (script-src 'self') holds.
   ===================================================================== */
(function () {
  "use strict";

  function readChartData() {
    var node = document.getElementById("chart-data");
    if (!node) return null;
    try {
      return JSON.parse(node.textContent);
    } catch (err) {
      return null;
    }
  }

  function cssVar(name, fallback) {
    var value = getComputedStyle(document.documentElement).getPropertyValue(name);
    return (value || "").trim() || fallback;
  }

  function shortenLabel(isoDate) {
    // "2026-01-31" -> "31 Jan"
    var parts = String(isoDate).split("-");
    if (parts.length !== 3) return isoDate;
    var months = [
      "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
      "Jul", "Agu", "Sep", "Okt", "Nov", "Des"
    ];
    var monthIndex = parseInt(parts[1], 10) - 1;
    var day = parseInt(parts[2], 10);
    return day + " " + (months[monthIndex] || parts[1]);
  }

  function render() {
    var canvas = document.getElementById("clicksChart");
    if (!canvas || typeof window.Chart === "undefined") return;

    var data = readChartData();
    if (!data || !data.labels || !data.labels.length) return;

    var accent = cssVar("--accent", "#4f8cff");
    var gridColor = cssVar("--border", "#223052");
    var textColor = cssVar("--text-muted", "#93a3c4");

    var context = canvas.getContext("2d");
    var gradient = context.createLinearGradient(0, 0, 0, canvas.clientHeight || 300);
    gradient.addColorStop(0, "rgba(79, 140, 255, 0.30)");
    gradient.addColorStop(1, "rgba(79, 140, 255, 0.00)");

    new window.Chart(context, {
      type: "line",
      data: {
        labels: data.labels.map(shortenLabel),
        datasets: [
          {
            label: "Klik",
            data: data.values,
            borderColor: accent,
            backgroundColor: gradient,
            borderWidth: 2,
            fill: true,
            tension: 0.34,
            pointRadius: 0,
            pointHoverRadius: 5,
            pointHoverBackgroundColor: accent,
            pointHoverBorderColor: "#fff",
            pointHoverBorderWidth: 2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: "rgba(13, 20, 36, 0.96)",
            borderColor: gridColor,
            borderWidth: 1,
            titleColor: textColor,
            bodyColor: cssVar("--text", "#e8eefc"),
            padding: 10,
            displayColors: false,
            callbacks: {
              label: function (item) {
                var n = item.parsed.y;
                return n + (n === 1 ? " klik" : " klik");
              }
            }
          }
        },
        scales: {
          x: {
            grid: { display: false },
            border: { color: gridColor },
            ticks: {
              color: textColor,
              font: { size: 11 },
              maxRotation: 0,
              autoSkip: true,
              maxTicksLimit: 8
            }
          },
          y: {
            beginAtZero: true,
            grid: { color: gridColor, drawTicks: false },
            border: { display: false },
            ticks: {
              color: textColor,
              font: { size: 11 },
              precision: 0,
              padding: 8,
              maxTicksLimit: 6
            }
          }
        }
      }
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", render);
  } else {
    render();
  }
})();

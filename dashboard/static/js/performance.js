/* Model performance: per-class grouped bars with an F1 / precision / recall switch.
   The same numbers are in the "Show as a table" block, so the page works without JS. */
(function () {
  "use strict";
  var NAMES = { f1: "F1", precision: "Precision", recall: "Recall" };

  function css(name) {
    return getComputedStyle(document.body).getPropertyValue(name).trim();
  }

  window.addEventListener("DOMContentLoaded", function () {
    var node = document.getElementById("perf-chart-data");
    var canvas = document.getElementById("perf-chart");
    if (!node || !canvas || typeof window.Chart === "undefined") return;
    var data;
    try { data = JSON.parse(node.textContent); } catch (e) { return; }
    if (!data.series || !data.series.length) return;

    var metric = "f1";
    var colors = [css("--series-1"), css("--series-2")];
    var surface = css("--surface");
    var labels = data.labels.map(function (label, i) {
      var n = data.support && data.support[i];
      return n ? [label, n.toLocaleString() + " reports"] : label;
    });

    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = css("--muted");

    function datasets() {
      return data.series.map(function (s, i) {
        return {
          label: s.name,
          data: s[metric],
          backgroundColor: colors[i % colors.length],
          borderColor: surface,
          borderWidth: { left: 1, right: 1 },  // the 2px surface gap between adjacent bars
          borderRadius: { topLeft: 4, topRight: 4 },
          borderSkipped: "bottom",
          barPercentage: 0.9,
          categoryPercentage: 0.62
        };
      });
    }

    var chart = new Chart(canvas, {
      type: "bar",
      data: { labels: labels, datasets: datasets() },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        scales: {
          y: {
            min: 0, max: 1,
            ticks: { stepSize: 0.25, callback: function (v) { return v.toFixed(2); } },
            grid: { color: css("--border") },
            border: { display: false },
            title: { display: true, text: NAMES[metric] }
          },
          x: { grid: { display: false }, ticks: { color: css("--text") } }
        },
        plugins: {
          legend: { position: "top", align: "start", labels: { boxWidth: 12, boxHeight: 12, useBorderRadius: true, borderRadius: 3, color: css("--text") } },
          tooltip: {
            callbacks: {
              title: function (items) { return data.labels[items[0].dataIndex]; },
              label: function (item) {
                var v = item.raw;
                return " " + item.dataset.label + ": " + (v == null ? "—" : v.toFixed(3));
              }
            }
          }
        }
      }
    });

    document.querySelectorAll(".segmented [data-metric]").forEach(function (button) {
      button.addEventListener("click", function () {
        metric = button.getAttribute("data-metric");
        document.querySelectorAll(".segmented [data-metric]").forEach(function (b) {
          var on = b === button;
          b.classList.toggle("is-active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
        document.querySelectorAll(".metric-help").forEach(function (p) {
          p.hidden = p.getAttribute("data-help") !== metric;
        });
        chart.data.datasets = datasets();
        chart.options.scales.y.title.text = NAMES[metric];
        chart.update();
      });
    });
  });
})();

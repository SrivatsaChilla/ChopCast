/* Offline-first Leaflet map. No external requests unless a tile URL is configured. */
(function () {
  "use strict";

  function heuristic(raw) {
    var text = String(raw || "").toUpperCase();
    if (text.indexOf("SEV") !== -1) return "Severe";
    if (text.indexOf("MOD") !== -1 || text.indexOf("CHOP") !== -1) return "Moderate";
    if (text.indexOf("LGT") !== -1 || text.indexOf("LIGHT") !== -1) return "Light";
    if (text.indexOf("NEG") !== -1 || text.indexOf("NONE") !== -1 || text.indexOf("NIL") !== -1) return "None";
    return "Unlabelled";
  }

  function labelFor(props, layer) {
    var raw;
    if (layer === "primary") raw = props.label_primary;
    else if (layer === "secondary") raw = props.label_secondary;
    else raw = props.label_combined;
    if (!raw) return "Unlabelled";
    return config.raw_labels[raw] || heuristic(raw);
  }

  var config = null;
  var MISTAKE_COLOR = "#db2777";
  var MATCH_COLOR = "#9aa4b2";

  // Severity colours come from the theme (--sev-* in dashboard.css), so dark mode gets
  // its own steps. Read once, refreshed when the colour scheme changes.
  var SEV_TOKENS = { None: "--sev-none", Light: "--sev-light", Moderate: "--sev-moderate", Severe: "--sev-severe", Unlabelled: "--sev-unknown" };
  var RANK = { Unlabelled: 0, None: 1, Light: 2, Moderate: 3, Severe: 4 };
  var palette = null;
  function sevColor(label) {
    if (!palette) {
      var style = getComputedStyle(document.documentElement);
      palette = {};
      Object.keys(SEV_TOKENS).forEach(function (key) {
        palette[key] = style.getPropertyValue(SEV_TOKENS[key]).trim() || config.colors[key];
      });
    }
    return palette[label] || palette.Unlabelled;
  }

  function colourMode() {
    var select = document.getElementById("colour-by");
    return select ? select.value : "actual";
  }

  // Draw order and size: the more severe a point, the later (on top) and bigger it is drawn.
  function rankFor(props, layer) {
    var mode = colourMode();
    if (mode === "mistakes") return props.predicted && props.predicted !== props.predicted_actual ? 4 : 1;
    return RANK[mode === "predicted" ? props.predicted : labelFor(props, layer)] || 0;
  }

  // Colour for the "Colour by" control; null means "don't draw this point".
  function colorFor(props, layer) {
    var mode = colourMode();
    if (mode === "predicted") return sevColor(props.predicted);
    if (mode === "mistakes") {
      if (!props.predicted) return null;  // the model never saw this report
      return props.predicted === props.predicted_actual ? MATCH_COLOR : MISTAKE_COLOR;
    }
    return sevColor(labelFor(props, layer));
  }

  window.addEventListener("DOMContentLoaded", function () {
    var node = document.getElementById("map");
    var configNode = document.getElementById("map-config");
    if (!node || !configNode || typeof window.L === "undefined") return;
    try { config = JSON.parse(configNode.textContent); } catch (e) { return; }

    var map = window.L.map(node, { minZoom: 2, worldCopyJump: true }).setView([25, 0], 2);
    window.L.control.scale({ imperial: false }).addTo(map);

    if (config.tile_url) {
      window.L.tileLayer(config.tile_url, {
        maxZoom: 18,
        attribution: "Configured tile source"
      }).addTo(map);
    }

    fetch(config.world_url)
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (world) {
        if (!world) return;
        window.L.geoJSON(world, {
          style: function () {
            var style = getComputedStyle(document.documentElement);
            return {
              color: style.getPropertyValue("--border").trim() || "#b8c2cc", weight: 0.5,
              fillColor: style.getPropertyValue("--surface-2").trim() || "#dfe5ea", fillOpacity: 1
            };
          }
        }).addTo(map);
      })
      .catch(function () { /* the map still works without the outline */ });

    var markers = window.L.layerGroup().addTo(map);
    var heat = null;
    var points = [];
    var layerName = "combined";
    var status = document.getElementById("map-status");

    function markerGroup() {
      var clustered = document.getElementById("show-clusters");
      if (clustered && clustered.checked && points.length > 500 && window.L.markerClusterGroup) {
        return window.L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: 45 });
      }
      return window.L.layerGroup();
    }

    var TITLES = {
      None: "No turbulence",
      Light: "Light turbulence",
      Moderate: "Moderate turbulence",
      Severe: "Severe turbulence",
      Unlabelled: "Turbulence not reported"
    };
    // Pilot shorthand spelled out, so "CONS LGT OCNL MOD" reads as words.
    var WORDS = {
      NEG: "none", SMTH: "smooth", SMOOTH: "smooth", LGT: "light", LT: "light",
      MOD: "moderate", MDT: "moderate", SEV: "severe", EXTM: "extreme", EXTRM: "extreme",
      CONS: "constant", CONT: "continuous", OCNL: "occasional", INTMT: "intermittent",
      CHOP: "chop", TURB: "turbulence", CAT: "clear-air turbulence"
    };

    function pilotSaid(raw) {
      var m = /\/TB\s*([^/]*)/i.exec(String(raw || ""));
      if (!m || !m[1].trim()) return null;
      var text = m[1].trim().split(/(\s+|-)/).map(function (w) {
        return WORDS[w.toUpperCase()] || w.toLowerCase();
      }).join("");
      return text.charAt(0).toUpperCase() + text.slice(1);
    }

    function when(iso) {
      var d = new Date(iso);
      if (!iso || isNaN(d.getTime())) return iso || null;
      return d.toLocaleString("en-US", {
        month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "UTC"
      }) + " UTC";
    }

    function where(coords) {
      var lon = coords[0], lat = coords[1];
      return Math.abs(lat).toFixed(2) + "\u00b0 " + (lat >= 0 ? "N" : "S") + ", " +
        Math.abs(lon).toFixed(2) + "\u00b0 " + (lon >= 0 ? "E" : "W");
    }

    function popup(feature) {
      var props = feature.properties || {};
      var cls = labelFor(props, layerName);
      var wrap = document.createElement("div");
      wrap.className = "popup";

      var title = document.createElement("div");
      title.className = "popup-title";
      var dot = document.createElement("span");
      dot.className = "legend-dot";
      dot.style.background = config.colors[cls] || config.colors.Unlabelled;
      title.appendChild(dot);
      title.appendChild(document.createTextNode(TITLES[cls] || cls));
      wrap.appendChild(title);

      var rows = document.createElement("dl");
      rows.className = "popup-rows";
      [
        ["Altitude", props.altitude ? Number(props.altitude).toLocaleString("en-US") + " ft" : null],
        ["Aircraft", props.aircraft],
        ["Time", when(props.obs_time)],
        ["Location", where(feature.geometry.coordinates)],
        ["Pilot said", pilotSaid(props.raw_text)],
        ["Model predicted", props.predicted ? (TITLES[props.predicted] || props.predicted) +
          (props.predicted_split === "test" ? " (not seen in training)" : " (seen in training)") : null],
        ["Note", /urgent/i.test(props.report_type || "") ? "Urgent pilot report" : null]
      ].forEach(function (row) {
        if (!row[1]) return;
        var dt = document.createElement("dt");
        dt.textContent = row[0];
        var dd = document.createElement("dd");
        dd.textContent = row[1];
        rows.appendChild(dt);
        rows.appendChild(dd);
      });
      wrap.appendChild(rows);

      var link = document.createElement("a");
      link.className = "popup-link";
      link.href = "/data/reports/" + encodeURIComponent(props.hash || "");
      link.textContent = "Full report \u2192";
      wrap.appendChild(link);
      return wrap;
    }

    function render() {
      if (markers) map.removeLayer(markers);
      var group = markerGroup();
      var ordered = points.slice().sort(function (a, b) {
        return rankFor(a.properties || {}, layerName) - rankFor(b.properties || {}, layerName);
      });
      ordered.forEach(function (feature) {
        var coords = feature.geometry.coordinates;
        var props = feature.properties || {};
        var color = colorFor(props, layerName);
        if (!color) return;
        var rank = rankFor(props, layerName);
        var options = {
          radius: rank === 4 ? 8 : rank === 0 ? 4 : 6,
          color: color,
          weight: 1,
          fillColor: color,
          fillOpacity: 0.78
        };
        if (props.suspicious) options.dashArray = "3 3";
        group.addLayer(window.L.circleMarker([coords[1], coords[0]], options).bindPopup(popup(feature)));
      });
      group.addTo(map);
      markers = group;
      var show = document.getElementById("show-markers");
      if (show && !show.checked) map.removeLayer(markers);

      if (heat) {
        map.removeLayer(heat);
        heat = null;
      }
      var heatToggle = document.getElementById("show-heat");
      if (heatToggle && heatToggle.checked && window.L.heatLayer) {
        heat = window.L.heatLayer(points.map(function (feature) {
          return [feature.geometry.coordinates[1], feature.geometry.coordinates[0], 0.65];
        }), { radius: 20, blur: 22, maxZoom: 9 });
        heat.addTo(map);
      }
    }

    function quantile(sorted, q) {
      return sorted[Math.min(sorted.length - 1, Math.max(0, Math.floor(q * (sorted.length - 1))))];
    }

    // Fit to where most reports are (2nd-98th percentile), so a few far-away reports
    // over the oceans don't zoom the map out to the whole world.
    function fitToPoints() {
      if (!points.length) return;
      var byNumber = function (a, b) { return a - b; };
      var lats = points.map(function (f) { return f.geometry.coordinates[1]; }).sort(byNumber);
      var lons = points.map(function (f) { return f.geometry.coordinates[0]; }).sort(byNumber);
      var bounds = window.L.latLngBounds(
        [quantile(lats, 0.02), quantile(lons, 0.02)],
        [quantile(lats, 0.98), quantile(lons, 0.98)]
      );
      map.fitBounds(bounds.pad(0.1), { maxZoom: 7 });
    }

    // Shared with map3d.js so both views use one fetch and one popup.
    window.ChopcastMap = {
      config: config,
      points: null,
      labelFor: function (props) { return labelFor(props, layerName); },
      colorFor: function (props) { return colorFor(props, layerName); },
      rankFor: function (props) { return rankFor(props, layerName); },
      popup: popup,
      // Leaflet measures its container on init; when it started hidden, re-measure on show.
      show2d: function () {
        window.requestAnimationFrame(function () { map.invalidateSize(); fitToPoints(); });
      }
    };

    function updateStatus(meta) {
      if (!status) return;
      var shown = (meta.returned || 0).toLocaleString();
      status.textContent = meta.truncated
        ? "the map shows the first " + shown + " of " + (meta.plottable || 0).toLocaleString() + "; narrow the filters to see the rest"
        : shown + " on the map";
    }

    fetch(config.data_url, { headers: { "Accept": "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        points = (data.features || []).slice(0, config.max_points || points.length);
        layerName = (data.meta && data.meta.filters && data.meta.filters.label_layer) || "combined";
        render();
        updateStatus(data.meta || {});
        fitToPoints();
        window.ChopcastMap.points = points;
        document.dispatchEvent(new CustomEvent("chopcast:map-points"));
      })
      .catch(function (error) {
        if (status) status.textContent = "Could not load map points: " + error.message;
      });

    document.querySelectorAll("#show-markers, #show-clusters, #show-heat, #colour-by").forEach(function (input) {
      input.addEventListener("change", render);
    });

    if (window.matchMedia) {
      window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
        palette = null;
        render();
        document.dispatchEvent(new CustomEvent("chopcast:theme"));
      });
    }

    // Switching model reloads with that model's predictions (kept in the filter form).
    var modelSelect = document.getElementById("prediction-model");
    var modelInput = document.getElementById("map-model");
    var filterForm = document.getElementById("map-filters");
    if (modelSelect && modelInput && filterForm) {
      modelSelect.addEventListener("change", function () {
        modelInput.value = modelSelect.value;
        filterForm.submit();
      });
    }

    var filterButton = document.getElementById("filter-view");
    var form = document.getElementById("map-filters");
    if (filterButton && form) {
      filterButton.addEventListener("click", function () {
        var bounds = map.getBounds();
        var input = form.querySelector("input[name='bbox']");
        if (!input) {
          input = document.createElement("input");
          input.type = "hidden";
          input.name = "bbox";
          form.appendChild(input);
        }
        input.value = [bounds.getSouth(), bounds.getWest(), bounds.getNorth(), bounds.getEast()]
          .map(function (value) { return value.toFixed(4); }).join(",");
        form.submit();
      });
    }
  });
})();

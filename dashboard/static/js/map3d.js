/* 3D globe for the maps page. Offline like map.js: a plain canvas and the
   vendored land outline, no libraries. Points come from map.js (window.ChopcastMap). */
(function () {
  "use strict";

  var DEG = Math.PI / 180;
  // Real flight levels are under 0.2% of the earth's radius, so height is
  // exaggerated: 45,000 ft is drawn at 12% of the radius.
  var LIFT_AT_45K_FT = 0.12;
  var MIN_ZOOM = 0.8;
  var MAX_ZOOM = 14;
  var PICK_RADIUS_PX = 9;
  var CLICK_SLOP_PX = 4;
  var KEY_STEP_DEG = 5;
  // Looking straight down hides altitude; tilting the camera makes it visible.
  var DEFAULT_TILT_DEG = 35;
  var MAX_TILT_DEG = 70;

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  // Orthographic projection onto a unit sphere seen from (view.lat, view.lon).
  // z > 0 faces the viewer.
  function project(lat, lon, r, view) {
    var dl = (lon - view.lon) * DEG;
    var la = lat * DEG;
    var t = view.lat * DEG;
    var cl = Math.cos(la);
    return {
      x: r * cl * Math.sin(dl),
      y: r * (Math.cos(t) * Math.sin(la) - Math.sin(t) * cl * Math.cos(dl)),
      z: r * (Math.sin(t) * Math.sin(la) + Math.cos(t) * cl * Math.cos(dl))
    };
  }

  // Behind the earth: on the far side and inside the disk's outline.
  function occluded(p) { return p.z < 0 && p.x * p.x + p.y * p.y < 1; }

  function lift(altitudeFt) {
    return 1 + Math.max(0, Number(altitudeFt) || 0) / 45000 * LIFT_AT_45K_FT;
  }

  function landRings(world) {
    var rings = [];
    (world.features || []).forEach(function (feature) {
      var g = feature.geometry || {};
      var polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
      polys.forEach(function (poly) {
        poly.forEach(function (ring) {
          rings.push(ring.map(function (c) { return [c[1], c[0]]; }));
        });
      });
    });
    return rings;
  }

  // Point the camera at the middle of the data; zoom is fitted on screen later.
  function initialView(points) {
    if (!points.length) return { lat: 25, lon: 0, tilt: DEFAULT_TILT_DEG };
    var sx = 0, sy = 0, sz = 0;
    points.forEach(function (f) {
      var lat = f.geometry.coordinates[1] * DEG, lon = f.geometry.coordinates[0] * DEG;
      sx += Math.cos(lat) * Math.cos(lon);
      sy += Math.cos(lat) * Math.sin(lon);
      sz += Math.sin(lat);
    });
    return {
      lat: Math.atan2(sz, Math.hypot(sx, sy)) / DEG,
      lon: Math.atan2(sy, sx) / DEG,
      tilt: DEFAULT_TILT_DEG
    };
  }

  window.addEventListener("DOMContentLoaded", function () {
    var root = document.getElementById("globe");
    var configNode = document.getElementById("map-config");
    if (!root || !configNode) return;
    var canvas = root.querySelector("canvas");
    var popupNode = root.querySelector(".globe-popup");
    var ctx = canvas.getContext("2d");
    var config;
    try { config = JSON.parse(configNode.textContent); } catch (e) { return; }

    // view.lat/lon is the point on the ground kept at the centre of the screen;
    // the camera sits view.tilt degrees south of it, looking at it obliquely.
    var view = { lat: 25, lon: 0, zoom: 1, tilt: DEFAULT_TILT_DEG };
    var cam = { lat: 25, lon: 0 };
    var focus = { x: 0, y: 0 };
    var offset = { x: 0, y: 0 };  // shifts the screen centre from view.lat/lon to the data's middle
    var needsFit = false;
    var rings = [];
    var points = [];
    var drawn = [];  // screen positions of visible points, for picking
    var size = { w: 0, h: 0, dpr: 1 };
    var queued = false;

    function css(name, fallback) {
      return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
    }

    function radiusPx() { return Math.min(size.w, size.h) / 2 * 0.9 * view.zoom; }

    function updateCamera() {
      cam = { lat: clamp(view.lat - view.tilt, -89, 89), lon: view.lon };
      focus = project(view.lat, view.lon, 1, cam);
    }

    function toScreen(p) {
      var r = radiusPx();
      return {
        x: size.w / 2 + (p.x - focus.x - offset.x) * r,
        y: size.h / 2 - (p.y - focus.y - offset.y) * r
      };
    }

    // Centre the points as the tilted camera actually sees them, and zoom so
    // they fill most of the frame (tilting squashes them toward the horizon).
    function fitToData() {
      needsFit = false;
      var minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
      points.forEach(function (f) {
        var lat = f.geometry.coordinates[1], lon = f.geometry.coordinates[0];
        [1, lift(f.properties && f.properties.altitude)].forEach(function (r) {
          var p = project(lat, lon, r, cam);
          if (occluded(p)) return;
          minX = Math.min(minX, p.x); maxX = Math.max(maxX, p.x);
          minY = Math.min(minY, p.y); maxY = Math.max(maxY, p.y);
        });
      });
      if (minX === Infinity) { offset = { x: 0, y: 0 }; return; }
      var base = Math.min(size.w, size.h) / 2 * 0.9;
      var spanX = Math.max(maxX - minX, 0.02), spanY = Math.max(maxY - minY, 0.02);
      view.zoom = clamp(Math.min(0.8 * size.w / (spanX * base), 0.8 * size.h / (spanY * base)), MIN_ZOOM, 8);
      offset = { x: (minX + maxX) / 2 - focus.x, y: (minY + maxY) / 2 - focus.y };
    }

    function traceRing(ring) {
      var anyFront = false;
      ring.forEach(function (ll, i) {
        var p = project(ll[0], ll[1], 1, cam);
        if (p.z >= 0) anyFront = true;
        else {  // pin hidden vertices to the outline so fills stay inside the disk
          var n = Math.hypot(p.x, p.y) || 1;
          p = { x: p.x / n, y: p.y / n };
        }
        var s = toScreen(p);
        if (i === 0) ctx.moveTo(s.x, s.y); else ctx.lineTo(s.x, s.y);
      });
      return anyFront;
    }

    function drawGraticule() {
      ctx.beginPath();
      var lat, lon, a, b, sa, sb;
      for (lon = -180; lon < 180; lon += 30) {
        for (lat = -90; lat < 90; lat += 5) {
          a = project(lat, lon, 1, cam); b = project(lat + 5, lon, 1, cam);
          if (a.z > 0 && b.z > 0) { sa = toScreen(a); sb = toScreen(b); ctx.moveTo(sa.x, sa.y); ctx.lineTo(sb.x, sb.y); }
        }
      }
      for (lat = -60; lat <= 60; lat += 30) {
        for (lon = -180; lon < 180; lon += 5) {
          a = project(lat, lon, 1, cam); b = project(lat, lon + 5, 1, cam);
          if (a.z > 0 && b.z > 0) { sa = toScreen(a); sb = toScreen(b); ctx.moveTo(sa.x, sa.y); ctx.lineTo(sb.x, sb.y); }
        }
      }
      ctx.stroke();
    }

    function draw() {
      queued = false;
      updateCamera();
      if (needsFit && size.w) fitToData();
      var w = size.w, h = size.h, r = radiusPx();
      var c = toScreen({ x: 0, y: 0 });  // the globe's centre on screen
      ctx.setTransform(size.dpr, 0, 0, size.dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      var accent = css("--accent", "#2f6fed");
      var muted = css("--muted", "#64707d");

      // Ocean with a soft light source up and to the left.
      var g = ctx.createRadialGradient(c.x - r * 0.35, c.y - r * 0.35, r * 0.1, c.x, c.y, r);
      g.addColorStop(0, css("--surface", "#ffffff"));
      g.addColorStop(1, css("--surface-2", "#eef1f4"));
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(c.x, c.y, r, 0, 2 * Math.PI); ctx.fill();

      ctx.save();
      ctx.beginPath(); ctx.arc(c.x, c.y, r, 0, 2 * Math.PI); ctx.clip();
      ctx.globalAlpha = 0.35; ctx.fillStyle = muted; ctx.strokeStyle = muted; ctx.lineWidth = 0.6;
      rings.forEach(function (ring) {
        ctx.beginPath();
        if (traceRing(ring)) { ctx.closePath(); ctx.fill(); ctx.globalAlpha = 0.6; ctx.stroke(); ctx.globalAlpha = 0.35; }
      });
      ctx.globalAlpha = 0.18; ctx.strokeStyle = muted; ctx.lineWidth = 0.5;
      drawGraticule();
      ctx.restore();

      ctx.globalAlpha = 1; ctx.strokeStyle = accent; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(c.x, c.y, r, 0, 2 * Math.PI); ctx.stroke();

      drawPoints();
    }

    function drawPoints() {
      drawn = [];
      var show = document.getElementById("show-markers");
      if (show && !show.checked) return;
      var dot = clamp(2.2 * Math.pow(view.zoom, 0.35), 2.2, 6);
      var items = [];
      points.forEach(function (f) {
        var lat = f.geometry.coordinates[1], lon = f.geometry.coordinates[0];
        var top = project(lat, lon, lift(f.properties && f.properties.altitude), cam);
        if (occluded(top)) return;
        var rank = window.ChopcastMap.rankFor ? window.ChopcastMap.rankFor(f.properties || {}) : 0;
        items.push({ f: f, top: top, base: project(lat, lon, 1, cam), rank: rank });
      });
      // Least severe first so Severe lands on top; far before near within a level.
      items.sort(function (a, b) { return (a.rank - b.rank) || (a.top.z - b.top.z); });
      var ring = css("--surface", "#ffffff");
      items.forEach(function (it) {
        var color = window.ChopcastMap.colorFor(it.f.properties || {});
        if (!color) return;
        var t = toScreen(it.top);
        var depth = clamp(0.45 + 0.55 * it.top.z, 0.35, 1);
        if (it.base.z >= 0) {  // stalk from the ground up to the report's altitude
          var b = toScreen(it.base);
          ctx.globalAlpha = depth * 0.45; ctx.strokeStyle = color; ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(b.x, b.y); ctx.lineTo(t.x, t.y); ctx.stroke();
        }
        var d = it.rank === 4 ? dot * 1.7 : it.rank === 0 ? dot * 0.7 : dot;
        ctx.globalAlpha = depth; ctx.fillStyle = color;
        ctx.beginPath(); ctx.arc(t.x, t.y, d, 0, 2 * Math.PI); ctx.fill();
        if (it.rank === 4) {  // a surface ring keeps Severe distinct where points overlap
          ctx.strokeStyle = ring; ctx.lineWidth = 1; ctx.stroke();
        }
        drawn.push({ x: t.x, y: t.y, f: it.f });
      });
      ctx.globalAlpha = 1;
    }

    function redraw() {
      if (!queued) { queued = true; window.requestAnimationFrame(draw); }
    }

    function resize() {
      var rect = root.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      size = { w: rect.width, h: rect.height, dpr: window.devicePixelRatio || 1 };
      canvas.width = Math.round(rect.width * size.dpr);
      canvas.height = Math.round(rect.height * size.dpr);
      redraw();
    }

    function pick(x, y) {
      var best = null, bestD = PICK_RADIUS_PX;
      for (var i = drawn.length - 1; i >= 0; i--) {  // nearest-to-viewer drawn last
        var d = Math.hypot(drawn[i].x - x, drawn[i].y - y);
        if (d < bestD) { best = drawn[i]; bestD = d; }
      }
      return best;
    }

    function hidePopup() { popupNode.hidden = true; popupNode.textContent = ""; }

    function showPopup(hit) {
      popupNode.textContent = "";
      popupNode.appendChild(window.ChopcastMap.popup(hit.f));
      popupNode.hidden = false;
      var left = clamp(hit.x + 12, 8, size.w - popupNode.offsetWidth - 8);
      var top = clamp(hit.y - popupNode.offsetHeight / 2, 8, size.h - popupNode.offsetHeight - 8);
      popupNode.style.left = left + "px";
      popupNode.style.top = top + "px";
    }

    // ---- interaction ----
    var drag = null;
    canvas.addEventListener("pointerdown", function (e) {
      drag = { x: e.clientX, y: e.clientY, lat: view.lat, lon: view.lon, tilt: view.tilt,
               tiltOnly: e.shiftKey, moved: false };
      canvas.setPointerCapture(e.pointerId);
    });
    canvas.addEventListener("pointermove", function (e) {
      var rect = canvas.getBoundingClientRect();
      if (!drag) {
        canvas.style.cursor = pick(e.clientX - rect.left, e.clientY - rect.top) ? "pointer" : "grab";
        return;
      }
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.hypot(dx, dy) > CLICK_SLOP_PX) drag.moved = true;
      if (drag.tiltOnly) {  // shift-drag: up tilts toward the horizon
        view.tilt = clamp(drag.tilt - dy * 0.3, 0, MAX_TILT_DEG);
      } else {
        var degPerPx = 180 / (Math.PI * radiusPx());
        view.lon = drag.lon - dx * degPerPx;
        view.lat = clamp(drag.lat + dy * degPerPx, -89, 89);
      }
      canvas.style.cursor = "grabbing";
      if (drag.moved) hidePopup();
      redraw();
    });
    canvas.addEventListener("pointerup", function (e) {
      if (drag && !drag.moved) {
        var rect = canvas.getBoundingClientRect();
        var hit = pick(e.clientX - rect.left, e.clientY - rect.top);
        if (hit) showPopup(hit); else hidePopup();
      }
      drag = null;
      canvas.style.cursor = "grab";
    });
    canvas.addEventListener("pointercancel", function () { drag = null; });
    canvas.addEventListener("wheel", function (e) {
      // Zoom only on purpose (Ctrl/Cmd+scroll, trackpad pinch, or after clicking the globe);
      // otherwise the wheel scrolls the page past the map.
      if (!(e.ctrlKey || e.metaKey || document.activeElement === canvas)) return;
      e.preventDefault();
      view.zoom = clamp(view.zoom * Math.exp(-e.deltaY * 0.0015), MIN_ZOOM, MAX_ZOOM);
      hidePopup();
      redraw();
    }, { passive: false });
    canvas.addEventListener("keydown", function (e) {
      var handled = true;
      if (e.key === "ArrowLeft") view.lon -= KEY_STEP_DEG;
      else if (e.key === "ArrowRight") view.lon += KEY_STEP_DEG;
      else if (e.key === "ArrowUp") view.lat = clamp(view.lat + KEY_STEP_DEG, -89, 89);
      else if (e.key === "ArrowDown") view.lat = clamp(view.lat - KEY_STEP_DEG, -89, 89);
      else if (e.key === "+" || e.key === "=") view.zoom = clamp(view.zoom * 1.25, MIN_ZOOM, MAX_ZOOM);
      else if (e.key === "-") view.zoom = clamp(view.zoom / 1.25, MIN_ZOOM, MAX_ZOOM);
      else if (e.key === "PageUp") view.tilt = clamp(view.tilt + KEY_STEP_DEG, 0, MAX_TILT_DEG);
      else if (e.key === "PageDown") view.tilt = clamp(view.tilt - KEY_STEP_DEG, 0, MAX_TILT_DEG);
      else if (e.key === "Escape") hidePopup();
      else handled = false;
      if (handled) { e.preventDefault(); redraw(); }
    });

    ["show-markers", "colour-by"].forEach(function (id) {
      var input = document.getElementById(id);
      if (input) input.addEventListener("change", redraw);
    });

    // ---- 2D / 3D switch ----
    var mapNode = document.getElementById("map");
    var hint = document.getElementById("globe-hint");
    var viewInput = document.getElementById("map-view");
    var filterView = document.getElementById("filter-view");
    var layers2d = document.getElementById("layers-2d");  // clusters and heatmap are 2D-only
    document.querySelectorAll(".view-toggle [data-view]").forEach(function (button) {
      button.addEventListener("click", function () {
        var is3d = button.getAttribute("data-view") === "3d";
        document.querySelectorAll(".view-toggle [data-view]").forEach(function (b) {
          b.setAttribute("aria-pressed", String(b === button));
        });
        root.hidden = !is3d;
        if (hint) hint.hidden = !is3d;
        if (mapNode) mapNode.hidden = is3d;
        if (filterView) filterView.hidden = is3d;  // bbox filtering is a 2D feature
        if (layers2d) layers2d.hidden = is3d;
        if (viewInput) viewInput.value = is3d ? "3d" : "2d";
        if (is3d) resize();
        else if (window.ChopcastMap) window.ChopcastMap.show2d();
      });
    });

    // ---- data ----
    function takePoints() {
      if (!window.ChopcastMap || !window.ChopcastMap.points) return;
      points = window.ChopcastMap.points;
      var start = initialView(points);
      view.lat = start.lat; view.lon = start.lon; view.tilt = start.tilt;
      needsFit = true;
      redraw();
    }
    document.addEventListener("chopcast:map-points", takePoints);
    document.addEventListener("chopcast:theme", redraw);
    takePoints();

    fetch(config.world_url)
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (world) { if (world) { rings = landRings(world); redraw(); } })
      .catch(function () { /* the globe still works without the outline */ });

    if (window.ResizeObserver) new ResizeObserver(resize).observe(root);
    window.addEventListener("resize", resize);
    resize();
  });
})();

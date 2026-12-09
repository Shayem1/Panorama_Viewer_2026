/* Panoviewer shared viewer. Loads sibling pano.json, boots Marzipano scene.
   Deep links (lon/lat of view center): ?yaw=<deg east +>&pitch=<deg north/up+>&fov=<deg>.
   NOTE: marzipano's native pitch sign is inverted vs its own docs (positive = look DOWN),
   so we negate at both URL boundaries to keep the intuitive lon/lat contract. */
(function () {
  'use strict';

  var DEG = Math.PI / 180;
  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }

  /* Owner round 23 (2026-12-09), amended round 24 (2026-12-09): base view + zoom law.
     BASE VIEW: opening the page with no parameters lands on the owner-picked
     default view of the showcase. The Home button returns here too.
     ZOOM LAW (owner's numbers): the readout is a multiplier, 1x = fov 50 (the
     standard view); multiplier = 50 / fov(deg), shown like "2.5x" - a multiplier,
     not a percentage (round 24). fov 90 is the widest view (about 0.6x).
     ROUND 24 CAP: deepest zoom is 12.5x = fov 4.0. The earlier 400%/fov-12.5 cap
     sat SHORTER than the old viewer could zoom (its density cap bottomed out near
     fov 4.3 on desktop), which the owner caught on the live site. fov 4.0 is deeper
     than that cap was on any device. The old traditional() density cap stays retired:
     its floor moved with each device's pixel count, so one stated zoom meant
     different things on different screens. */
  var BASE_YAW = 154.81;    // URL degrees (east +)
  var BASE_PITCH = -3.04;   // URL degrees (north/up +)
  var BASE_FOV = 20;        // degrees, vertical field of view
  var FOV_MIN = 4.0;        // fov at the 12.5x zoom cap (owner round 24)
  var FOV_MAX = 90;         // widest view
  var ZOOM_UNIT_FOV = 50;   // the fov that reads as 1x
  var WHEEL_STEP = 1.15;    // fov ratio per wheel event
  var BUTTON_STEP = 1.25;   // fov ratio per zoom button press

  var qs = new URLSearchParams(window.location.search);
  function qnum(name, dflt, lo, hi) {
    var raw = qs.get(name);
    if (raw === null || raw === '') return dflt;
    var v = parseFloat(raw);
    return isFinite(v) ? clamp(v, lo, hi) : dflt;
  }

  function fatal(msg) {
    var el = document.getElementById('loading');
    if (el) { el.textContent = msg; el.style.color = '#f77'; }
    console.error('[panoviewer]', msg);
  }

  /* Request watchdog (owner round 22, 2026-12-08).
     marzipano 0.10.2 has NO per-request timeout: the ImageUrlSource `timeout` option
     is not implemented in this version, and the library's retry loop only re-tries a
     tile after the browser reports an error. On a real-world link a dropped packet
     can leave an image request hanging with no completion and no error - the tile's
     load record then stays pending forever and that tile shows only its coarse blurry
     fallback, never sharpening. Witnessed on the live site: silently dropped first
     attempts froze 10 of 10 deep-zoom tiles for 120s and longer.
     This wrapper gives every tile image attempt its own deadline. On expiry it aborts
     that attempt exactly like the library's own cancel path (clear the image, settle
     its callback with an error), so the retry loop fires a fresh attempt. A lost
     request costs one timeout instead of the tile. */
  var LOAD_TIMEOUT_MS = 12000;
  function timedSource(base) {
    var timed = {
      loadAsset: function (stage, tile, done) {
        var guardedStage = {
          loadImage: function (url, rect, cb) {
            var settled = false;
            var cancelAttempt = null;
            var settle = function () {
              settled = true;
              clearTimeout(timer);
              return cb.apply(null, arguments);
            };
            var timer = setTimeout(function () {
              if (!settled && typeof cancelAttempt === 'function') {
                cancelAttempt(new Error('tile load timeout'));
              }
            }, LOAD_TIMEOUT_MS);
            cancelAttempt = stage.loadImage(url, rect, settle);
            return cancelAttempt;
          }
        };
        return base.loadAsset(guardedStage, tile, done);
      }
    };
    // Keep the underlying source's event surface (on/off/emit/listener methods).
    var events = ['on', 'off', 'emit', 'addEventListener', 'removeEventListener', 'removeAllListeners'];
    for (var i = 0; i < events.length; i++) {
      if (typeof base[events[i]] === 'function') {
        timed[events[i]] = base[events[i]].bind(base);
      }
    }
    return timed;
  }

  fetch('pano.json', { cache: 'no-store' })
    .then(function (r) { if (!r.ok) throw new Error('pano.json -> HTTP ' + r.status); return r.json(); })
    .then(bootstrap)
    .catch(function (err) { fatal('Failed to load panorama metadata: ' + err.message); });

  function bootstrap(meta) {
    var container = document.getElementById('pano');
    var loadingEl = document.getElementById('loading');

    // --- geometry: pano.json levels are coarsest->finest [{size,tileCount}] ; tileSize is constant ---
    var topLevel = meta.levels[meta.levels.length - 1];
    var geometry = new Marzipano.CubeGeometry(meta.levels.map(function (lv) {
      return { size: lv.size, tileSize: meta.tilePx };
    }));

    // --- source: z=0 tiles come from the preview strip; z>=1 from tile files ---
    // Round 22: the old `timeout: 30000` option is gone - 0.10.2 ignores it; the
    // timedSource wrapper above is what actually enforces a per-attempt deadline.
    var source = timedSource(Marzipano.ImageUrlSource.fromString('tiles/z{z}/{f}{y}_{x}.jpg', {
      cubeMapPreviewUrl: 'preview.jpg',
      cubeMapPreviewFaceOrder: meta.previewFaceOrder || 'bdflru',
      concurrency: 12,          // "load in packs": raise from default 4
      retryDelay: 500
    }));

    // --- view + limiter: base view per owner round 23; fov clamped 12.5..90 deg,
    //     pitch clamped +-90 deg (see the ZOOM LAW block at the top of this file) ---
    var initParams = {
      yaw: qnum('yaw', BASE_YAW, -180, 180) * DEG,
      pitch: -qnum('pitch', BASE_PITCH, -90, 90) * DEG,   // negate: URL pitch = lat (north +), marzipano native is inverted
      fov: qnum('fov', BASE_FOV, FOV_MIN, FOV_MAX) * DEG
    };
    var vfovLimit = Marzipano.RectilinearView.limit.vfov(FOV_MIN * DEG, FOV_MAX * DEG);
    var pitchLimit = Marzipano.RectilinearView.limit.pitch(-Math.PI / 2, Math.PI / 2);
    var limiter = function (params) { return pitchLimit(vfovLimit(params)); };
    var view = new Marzipano.RectilinearView(initParams, limiter);

    // --- viewer + scene (stage starts size 0 -> set it explicitly) ---
    // controls.scrollZoom:false retires the library's wheel zoom (it always zooms
    // about the stage centre). The anchored wheel handler below replaces it.
    var viewer = new Marzipano.Viewer(container, {
      stage: { progressive: true },
      controls: { scrollZoom: false }
    });
    function syncStageSize() {
      var w = container.clientWidth || window.innerWidth;
      var h = container.clientHeight || window.innerHeight;
      viewer.stage().setSize({ width: w, height: h });
      // View keeps its own aspect; feed it so the projection math matches the
      // stage (screenToCoordinates anchoring below uses these dimensions).
      view.setSize({ width: w, height: h });
    }
    syncStageSize();
    window.addEventListener('resize', syncStageSize);

    // Round 22: bound the GPU texture cushion. The default previouslyVisible cache
    // holds 512 decoded tile textures (a few hundred MB on phone GPUs); phones evict
    // under that pressure, which amplifies deep-zoom re-load churn. 128 keeps a
    // re-pan cushion that fits comfortably under mobile GPU memory budgets.
    var scene = viewer.createScene({
      source: source,
      geometry: geometry,
      view: view,
      pinFirstLevel: true,
      textureStoreOpts: { previouslyVisibleCacheSize: 128 }
    });
    scene.switchTo();   // REQUIRED - createScene does not switch to the new scene

    // --- hide loading overlay once first frames are on screen (progressive stage) ---
    var hidden = false;
    function hideLoading() {
      if (!hidden && loadingEl) { hidden = true; loadingEl.classList.add('hidden'); }
    }
    setTimeout(hideLoading, 1200);   // preview strip renders immediately; do not block on tiles

    // --- anchored zoom (owner round 23): the content under the pointer stays
    //     under the pointer while the view zooms. The library's own wheel zoom
    //     is disabled above; pinch keeps the library behaviour (clamped by the
    //     same limiter, so the 400% cap applies on touch devices too). ---
    function zoomAt(clientX, clientY, factor) {
      var rect = container.getBoundingClientRect();
      var sx = clientX - rect.left;
      var sy = clientY - rect.top;
      var before = view.screenToCoordinates({ x: sx, y: sy });
      var p = view.parameters();
      var target = clamp(p.fov * factor, FOV_MIN * DEG, FOV_MAX * DEG);
      if (target === p.fov) return;
      view.setFov(target);
      // With the new fov, whatever now sits under the pointer has drifted off
      // `before`; shift the centre by exactly that drift to pin the content.
      var after = view.screenToCoordinates({ x: sx, y: sy });
      view.offsetYaw(before.yaw - after.yaw);
      view.offsetPitch(before.pitch - after.pitch);
    }
    function zoomCentre(factor) {
      var rect = container.getBoundingClientRect();
      zoomAt(rect.left + rect.width / 2, rect.top + rect.height / 2, factor);
    }
    container.addEventListener('wheel', function (e) {
      e.preventDefault();
      // Wheel up = zoom in = smaller fov.
      zoomAt(e.clientX, e.clientY, e.deltaY < 0 ? 1 / WHEEL_STEP : WHEEL_STEP);
    }, { passive: false });

    // --- zoom readout (owner round 23, round-24 wording): multiplier =
    //     ZOOM_UNIT_FOV / fov(deg), shown as e.g. "1.0x" / "2.5x" / "12.5x".
    //     The 1e-6 nudge keeps binary rounding noise (a button step lands on
    //     40.000000000000002 deg, i.e. multiplier 1.249999999...) from showing
    //     "1.2x" where the owner's law says 1.3x. ---
    function zoomReadout() {
      var m = ZOOM_UNIT_FOV / (view.parameters().fov / DEG);
      return (Math.round(m * 10 + 1e-6) / 10).toFixed(1) + 'x';
    }

    // --- controls toolbar (owner round 23): built here because the pano stub
    //     page is generated by the publish pipeline; only this script and
    //     style.css are shared. Order: info, fullscreen, home, zoom out,
    //     counter, zoom in. 44px targets, labels for readers, focus rings. ---
    var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    function svgIcon(inner) {
      return '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">' +
        '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
        inner + '</g></svg>';
    }
    function toolButton(label, iconHtml) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'pv-btn';
      b.setAttribute('aria-label', label);
      b.title = label;
      b.innerHTML = iconHtml;
      return b;
    }

    var bar = document.createElement('div');
    bar.className = 'pv-bar';
    bar.setAttribute('role', 'toolbar');
    bar.setAttribute('aria-label', 'Panorama controls');

    var infoBtn = toolButton('About this panorama',
      svgIcon('<circle cx="12" cy="12" r="9"/><path d="M12 11v5"/><path d="M12 7.6h.01"/>'));
    var fullBtn = toolButton('Full screen',
      svgIcon('<path d="M4 9V4h5"/><path d="M15 4h5v5"/><path d="M20 15v5h-5"/><path d="M9 20H4v-5"/>'));
    var homeBtn = toolButton('Reset view',
      svgIcon('<path d="M4 11l8-7 8 7"/><path d="M6 9.5V19a1 1 0 0 0 1 1h4v-5.5h2V20h4a1 1 0 0 0 1-1V9.5"/>'));
    var outBtn = toolButton('Zoom out',
      svgIcon('<path d="M6 12h12"/>'));
    var zoomEl = document.createElement('span');
    zoomEl.className = 'pv-zoom';
    zoomEl.setAttribute('role', 'status');
    zoomEl.textContent = zoomReadout();
    var inBtn = toolButton('Zoom in',
      svgIcon('<path d="M12 6v12"/><path d="M6 12h12"/>'));

    bar.appendChild(infoBtn);
    bar.appendChild(fullBtn);
    bar.appendChild(homeBtn);
    bar.appendChild(outBtn);
    bar.appendChild(zoomEl);
    bar.appendChild(inBtn);
    container.appendChild(bar);

    // Keep the toolbar itself out of the library's control pipeline: buttons
    // must not start a drag, and a wheel over the bar must not zoom.
    ['pointerdown', 'mousedown', 'touchstart', 'wheel'].forEach(function (ev) {
      bar.addEventListener(ev, function (e) {
        e.stopPropagation();
        if (ev === 'wheel') e.preventDefault();
      });
    });

    // Zoom IN shrinks the fov (bigger view); zoom OUT widens it. Wheel mapping above
    // follows the same rule.
    outBtn.addEventListener('click', function () { zoomCentre(BUTTON_STEP); });
    inBtn.addEventListener('click', function () { zoomCentre(1 / BUTTON_STEP); });

    // --- Home: tween back to the base view with an S-curve ease (cubic-bezier
    //     equivalent easeInOutCubic). Reduced motion jumps straight there. ---
    var tweenId = null;
    function easeInOutCubic(t) {
      return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    }
    function goHome() {
      if (tweenId) { cancelAnimationFrame(tweenId); tweenId = null; }
      var from = view.parameters();
      var toYaw = BASE_YAW * DEG;
      var toPitch = -BASE_PITCH * DEG;   // negate: URL lat -> marzipano native
      var toFov = BASE_FOV * DEG;
      var dYaw = ((toYaw - from.yaw + Math.PI * 3) % (Math.PI * 2)) - Math.PI; // shortest way round
      var dPitch = toPitch - from.pitch;
      var dFov = toFov - from.fov;
      if (reduceMotion) {
        view.setYaw(toYaw); view.setPitch(toPitch); view.setFov(toFov);
        return;
      }
      var durMs = 800;
      var t0 = performance.now();
      function step(now) {
        var t = clamp((now - t0) / durMs, 0, 1);
        var k = easeInOutCubic(t);
        view.setYaw(from.yaw + dYaw * k);
        view.setPitch(from.pitch + dPitch * k);
        view.setFov(from.fov + dFov * k);
        if (t < 1) { tweenId = requestAnimationFrame(step); } else { tweenId = null; }
      }
      tweenId = requestAnimationFrame(step);
    }
    homeBtn.addEventListener('click', goHome);

    // --- Full screen: request fullscreen on the stage. Inside the site's iframe
    //     the browser promotes the iframe itself (the host page sets
    //     allow="fullscreen" on it). The stage plays an S-curve ease in/out. ---
    function fullscreenElement() {
      return document.fullscreenElement || document.webkitFullscreenElement || null;
    }
    function playStageAnim(cls) {
      container.classList.remove('pv-fs-in', 'pv-fs-out');
      container.classList.add(cls);
      // Sticky marker for tooling/tests: the animation class itself is cleared on
      // animationend, but which transition last played stays readable here.
      container.dataset.pvFs = cls;
    }
    container.addEventListener('animationend', function () {
      container.classList.remove('pv-fs-in', 'pv-fs-out');
    });
    fullBtn.addEventListener('click', function () {
      var el = fullscreenElement();
      if (el) {
        var exit = document.exitFullscreen || document.webkitExitFullscreen;
        if (exit) exit.call(document);
        return;
      }
      var req = container.requestFullscreen || container.webkitRequestFullscreen;
      if (!req) { return; }  // engine without fullscreen support: button stays inert
      req.call(container);
    });
    function onFullscreenChange() {
      var on = !!fullscreenElement();
      fullBtn.setAttribute('aria-label', on ? 'Exit full screen' : 'Full screen');
      fullBtn.title = fullBtn.getAttribute('aria-label');
      fullBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
      playStageAnim(on ? 'pv-fs-in' : 'pv-fs-out');
    }
    document.addEventListener('fullscreenchange', onFullscreenChange);
    document.addEventListener('webkitfullscreenchange', onFullscreenChange);

    // --- info panel (owner round 23): replaces the intro text that used to sit
    //     between the page heading and the panorama. Plain words, and honest
    //     about what the photo covers: 360 all the way around, 150 up-and-down,
    //     the overhead cap filled in by a computer as a separate step. ---
    var panel = document.createElement('div');
    panel.className = 'pv-panel';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'About this panorama');
    panel.hidden = true;
    panel.innerHTML =
      '<h2>About this panorama</h2>' +
      '<p>The photo covers 360 degrees all the way around you, but only 150 degrees up and down, ' +
      'not a full 180. The area straight overhead is not part of the photo: a computer filled it ' +
      'in as a separate step.</p>' +
      '<p>Zoom is a multiplier: 1x is the standard view, 12.5x is the closest you can get. Scroll ' +
      'the wheel over the spot you want to move into, drag to look around, or use the buttons. The ' +
      'address bar always holds the exact view you are in - copy it to share it.</p>';
    var closeBtn = document.createElement('button');
    closeBtn.type = 'button';
    closeBtn.className = 'pv-btn pv-panel-close';
    closeBtn.setAttribute('aria-label', 'Close');
    closeBtn.title = 'Close';
    closeBtn.innerHTML = svgIcon('<path d="M7 7l10 10"/><path d="M17 7L7 17"/>');
    panel.appendChild(closeBtn);
    container.appendChild(panel);
    ['pointerdown', 'mousedown', 'touchstart', 'wheel'].forEach(function (ev) {
      panel.addEventListener(ev, function (e) {
        e.stopPropagation();
        if (ev === 'wheel') e.preventDefault();
      });
    });
    function setInfoOpen(open) {
      panel.hidden = !open;
      infoBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    infoBtn.addEventListener('click', function () {
      setInfoOpen(panel.hidden);
    });
    closeBtn.addEventListener('click', function () { setInfoOpen(false); });
    container.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !panel.hidden) setInfoOpen(false);
    });

    // --- deep-link state: debounced write-back of yaw/pitch/fov (degrees) ---
    // NOTE: marzipano uses DOM-style events (minimal-event-emitter): addEventListener, NOT Node's .on()
    var urlTimer = null;
    view.addEventListener('change', function () {
      zoomEl.textContent = zoomReadout();
      if (urlTimer) clearTimeout(urlTimer);
      urlTimer = setTimeout(function () {
        var p = view.parameters();
        var yd = (p.yaw / DEG).toFixed(2);
        var pd = (-(p.pitch / DEG)).toFixed(2);   // negate: emit URL pitch as lat (north +)
        var fd = (p.fov / DEG).toFixed(1);
        history.replaceState(null, '', location.pathname + '?yaw=' + yd + '&pitch=' + pd + '&fov=' + fd);
        // Embedded in another page: hand the host page the live view state (degrees) so
        // the HOST's address bar stays shareable too. Same-origin only.
        if (window.parent !== window) {
          window.parent.postMessage({ type: 'panoviewer:view',
                                      yaw: parseFloat(yd), pitch: parseFloat(pd), fov: parseFloat(fd) },
                                    location.origin);
        }
      }, 400);
    });

    console.info('[panoviewer] booted', meta.id, 'top face px =', topLevel.size);
  }
})();

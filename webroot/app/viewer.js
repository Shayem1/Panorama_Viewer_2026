/* Panoviewer shared viewer. Loads sibling pano.json, boots Marzipano scene.
   Deep links (lon/lat of view center): ?yaw=<deg east +>&pitch=<deg north/up +>&fov=<deg>.
   NOTE: marzipano's native pitch sign is inverted vs its own docs (positive = look DOWN),
   so we negate at both URL boundaries to keep the intuitive lon/lat contract. */
(function () {
  'use strict';

  var DEG = Math.PI / 180;
  function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }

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

    // --- view + limiter: max zoom = 1 source px per device px; pitch clamped +-90deg ---
    var initParams = {
      yaw: qnum('yaw', 0, -180, 180) * DEG,
      pitch: -qnum('pitch', 0, -90, 90) * DEG,   // negate: URL pitch = lat (north +), marzipano native is inverted
      fov: qnum('fov', 75, 20, 75) * DEG          // effective range [density floor, 75] (vfov cap in limiter)
    };
    var limiter = Marzipano.RectilinearView.limit.traditional(topLevel.size, 75 * DEG, 120 * DEG);
    var view = new Marzipano.RectilinearView(initParams, limiter);

    // --- viewer + scene (stage starts size 0 -> set it explicitly) ---
    var viewer = new Marzipano.Viewer(container, { stage: { progressive: true } });
    function syncStageSize() {
      var w = container.clientWidth || window.innerWidth;
      var h = container.clientHeight || window.innerHeight;
      viewer.stage().setSize({ width: w, height: h });
      // View keeps its own aspect; feed it so the resolution/hfov limiters (which
      // need real width/height) actually constrain max zoom to ~1 src px/device px.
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

    // --- deep-link state: debounced write-back of yaw/pitch/fov (degrees) ---
    // NOTE: marzipano uses DOM-style events (minimal-event-emitter): addEventListener, NOT Node's .on()
    var urlTimer = null;
    view.addEventListener('change', function () {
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

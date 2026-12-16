/* iPad Stream Deck: Anbindung an den Mac-Server (ES5, laeuft auf iOS 12 Safari).
   index.html ruft window.SD_BACKEND(api) auf und bekommt ein Objekt mit
   loadConfig, saveConfig, listPhotos, listAlbums, spotify*, ytm*, run zurueck.
   Echtzeit ueber WebSocket, bei Problemen automatisch Polling per XHR. */
(function () {
  'use strict';

  var CLIENT_ID = 'c' + new Date().getTime() + Math.floor(Math.random() * 1000);

  function xhr(method, url, body, cb, timeout) {
    var r = new XMLHttpRequest();
    r.open(method, url, true);
    r.timeout = timeout || 10000;
    if (body !== undefined) { r.setRequestHeader('Content-Type', 'application/json'); }
    r.onreadystatechange = function () {
      if (r.readyState !== 4) { return; }
      var data = null;
      try { data = JSON.parse(r.responseText); } catch (e) { data = null; }
      if (cb) { cb(r.status >= 200 && r.status < 300 ? null : (r.status || 'offline'), data); }
      cb = null;
    };
    r.ontimeout = function () { if (cb) { cb('timeout', null); cb = null; } };
    r.send(body === undefined ? null : JSON.stringify(body));
  }

  /* Verstaendliche Meldung statt "Mac nicht erreichbar" fuer jeden Fehler */
  function ytmErr(err) {
    if (err === 404) { return 'Der Server auf dem Mac ist noch die alte Version. Bitte im Terminal Ctrl+C drücken und start.command neu starten.'; }
    if (err === 'timeout') { return 'Der Mac antwortet nicht. Wartet dort eine Abfrage „Terminal möchte … steuern“? Dann auf OK klicken und erneut versuchen.'; }
    if (err === 500) { return 'Fehler im Server auf dem Mac. Bitte die Meldung im Terminalfenster ansehen.'; }
    return 'Mac nicht erreichbar';
  }

  window.SD_BACKEND = function (api) {
    var mac = api.mac;
    var ws = null, wsOk = false, wsFails = 0, pollTimer = null, retryTimer = null;
    var pending = {}, seq = 0;
    /* Ruhemodus oder Seite im Hintergrund: dem Mac Bescheid geben, dann fragt er nichts ab */
    var napping = false, idleSent = null;
    function isIdle() { return napping || !!document.hidden; }
    function sendIdle() {
      var idle = isIdle();
      if (!ws || !wsOk || idleSent === idle) { return; }
      try { ws.send(JSON.stringify({ type: 'idle', idle: idle })); idleSent = idle; } catch (e) { /* onclose folgt */ }
    }
    var photoCache = {};   // folder -> { list: [], at: ms, loading: bool }

    var build = null;
    function applyState(s) {
      if (!s) { return; }
      /* Neue Version auf dem Mac (git pull): Seite neu laden, auch in der Home-Bildschirm-App */
      if (s.build) {
        if (build && build !== s.build) { location.reload(); return; }
        build = s.build;
      }
      for (var k in s) { if (s.hasOwnProperty(k)) { mac[k] = s[k]; } }
      api.updateLive();
    }

    function showResult(res, label, quiet) {
      if (!res) { api.toast(label || 'Aktion', 'Keine Antwort vom Mac', ''); return; }
      if (res.ok) { if (quiet) { return; } api.toast(label || res.label || 'Erledigt', 'Auf dem Mac ausgeführt', ''); }
      else { api.toast(label || res.label || 'Fehler', 'Fehler auf dem Mac', res.error || ''); }
    }

    function onMessage(ev) {
      var m;
      try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.type === 'state') { applyState(m.state); }
      else if (m.type === 'config' && m.config && m.from !== CLIENT_ID) { api.setConfig(m.config); }
      else if (m.type === 'spotify' && m.status) { api.spotifyChanged(m.status); }
      else if (m.type === 'result') {
        var p = pending[m.id];
        if (p) { clearTimeout(p.timer); delete pending[m.id]; showResult(m, p.label, p.quiet); }
      }
    }

    /* --- Polling als Rueckfallebene --- */
    function startPolling() {
      if (pollTimer) { return; }
      pollTimer = setInterval(function () {
        if (isIdle()) { return; }  /* im Ruhemodus nichts abfragen */
        xhr('GET', '/api/state', undefined, function (err, s) { if (!err) { applyState(s); } });
      }, 4000);
    }
    function stopPolling() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }

    /* --- WebSocket mit automatischem Neuverbinden --- */
    function connect() {
      if (!window.WebSocket) { startPolling(); return; }
      try { ws = new WebSocket('ws://' + location.host + '/ws'); } catch (e) { wsFails++; schedule(); return; }
      ws.onopen = function () { wsOk = true; wsFails = 0; idleSent = null; stopPolling(); if (isIdle()) { sendIdle(); } else { idleSent = false; } };
      ws.onmessage = onMessage;
      ws.onclose = function () {
        if (wsOk) { api.toast('Verbindung getrennt', 'Verbinde neu …', ''); }
        wsOk = false; ws = null; wsFails++; schedule();
      };
      ws.onerror = function () { /* onclose folgt */ };
    }
    function schedule() {
      if (wsFails >= 2) { startPolling(); }
      clearTimeout(retryTimer);
      retryTimer = setTimeout(connect, Math.min(15000, 1000 * wsFails));
    }
    /* iPad wacht auf: Verbindung sofort pruefen */
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden && !wsOk) { wsFails = 0; clearTimeout(retryTimer); connect(); }
      sendIdle();
    }, false);
    connect();

    return {
      /* index.html meldet den Ruhemodus (true) bzw. das Aufwachen (false) */
      idle: function (on) { napping = !!on; sendIdle(); },
      loadConfig: function (cb) {
        xhr('GET', '/api/config', undefined, function (err, cfg) {
          if (err || !cfg || !cfg.tiles) {
            api.toast('Mac nicht erreichbar', 'Konfiguration konnte nicht geladen werden', String(err));
            cfg = { version: 1, settings: { columns: 5, columnsPortrait: 4 }, tiles: [] };
          }
          cb(cfg);
        });
      },
      saveConfig: function (cfg) {
        xhr('PUT', '/api/config?client=' + CLIENT_ID, cfg, function (err) {
          if (err) { api.toast('Nicht gespeichert', 'Mac nicht erreichbar', String(err)); }
        });
      },
      listPhotos: function (tile, cb) {
        /* Quelle: Album der Fotos-App (tile.source === 'album') oder Ordner auf dem Mac */
        if (tile && tile.source === 'album' && !tile.albumId) {
          cb([], { error: 'Noch kein Album gewählt: Bearbeiten, Fotokachel antippen, Album auswählen.' }); return;
        }
        var album = tile && tile.source === 'album' && tile.albumId;
        var folder = (tile && tile.folder) || '~/Pictures/StreamDeck';
        var key = album ? 'a:' + album : 'f:' + folder;
        var c = photoCache[key], now = new Date().getTime();
        if (c && c.list) { cb(c.list, c.info); }
        /* Waehrend die Fotos-App exportiert, oefter nachfragen, sonst jede Minute */
        if (!c || (!c.loading && now - c.at > (c.info && c.info.syncing ? 4000 : 60000))) {
          c = photoCache[key] = c || { list: null, info: {}, at: 0, loading: false };
          c.loading = true;
          var w = Math.min(2048, Math.round(Math.max(screen.width, screen.height) * (window.devicePixelRatio || 1)));
          var q = album ? 'album=' + encodeURIComponent(album) : 'folder=' + encodeURIComponent(folder);
          xhr('GET', '/api/photos?' + q + '&w=' + w, undefined, function (err, d) {
            c.loading = false; c.at = new Date().getTime();
            if (!err && d && d.photos) {
              var first = !c.list;
              c.list = d.photos; c.info = d;
              if (first) { cb(c.list, c.info); }
            } else if (!c.list) { c.list = []; c.info = { error: 'Mac nicht erreichbar' }; cb(c.list, c.info); }
          });
        }
      },
      listAlbums: function (cb) {
        xhr('GET', '/api/albums', undefined, function (err, d) {
          if (err || !d) { cb([], 'Mac nicht erreichbar'); return; }
          cb(d.albums || [], d.ok ? '' : (d.error || 'Fehler beim Lesen der Alben'));
        });
      },
      /* Spotify Web API: nur aktiv, wenn auf dem Mac eine Client-ID eingetragen ist */
      spotifyStatus: function (cb) {
        xhr('GET', '/api/spotify/status', undefined, function (err, d) { cb(err ? {} : d); });
      },
      spotifyPlaylists: function (force, cb) {
        xhr('GET', '/api/spotify/playlists' + (force ? '?refresh=1' : ''), undefined, function (err, d) {
          if (err || !d) { cb([], 'Mac nicht erreichbar'); return; }
          cb(d.playlists || [], d.ok ? '' : (d.error || 'Fehler'));
        });
      },
      spotifyConnect: function (cb) {
        xhr('POST', '/api/spotify/connect', {}, function (err, d) {
          cb(err ? 'Mac nicht erreichbar' : (d && d.ok ? '' : ((d && d.error) || 'Fehler')));
        });
      },
      /* YouTube Music: liest Playlists, Suche und Warteschlange aus dem Browser-Tab auf dem Mac.
         Das kann dauern (AppleScript + Anfrage im Tab), darum laengere Zeitgrenze. */
      ytmLibrary: function (force, cb) {
        xhr('GET', '/api/ytmusic/library' + (force ? '?refresh=1' : ''), undefined, function (err, d) {
          if (err || !d) { cb([], ytmErr(err)); return; }
          cb(d.playlists || [], d.ok ? '' : (d.error || 'Fehler'), !!d.notab);
        }, 40000);
      },
      ytmSearch: function (q, cb) {
        xhr('GET', '/api/ytmusic/search?q=' + encodeURIComponent(q), undefined, function (err, d) {
          if (err || !d) { cb([], ytmErr(err)); return; }
          cb(d.results || [], d.ok ? '' : (d.error || 'Fehler'), !!d.notab);
        }, 40000);
      },
      ytmQueue: function (cb) {
        xhr('GET', '/api/ytmusic/queue', undefined, function (err, d) {
          if (err || !d) { cb([], ytmErr(err)); return; }
          cb(d.items || [], d.ok ? '' : (d.error || 'Fehler'), !!d.notab);
        }, 40000);
      },
      ytmPlayer: function (cb) {
        xhr('GET', '/api/ytmusic/player', undefined, function (err, d) { cb(err || !d ? null : d); }, 15000);
      },
      radioList: function (params, cb) {
        var q = params.q ? 'q=' + encodeURIComponent(params.q) : 'country=' + encodeURIComponent(params.country || 'DE');
        xhr('GET', '/api/radio?' + q, undefined, function (err, d) {
          if (err || !d) { cb([], err === 404 ? 'Der Server auf dem Mac ist noch die alte Version. Bitte start.command neu starten.' : 'Mac nicht erreichbar'); return; }
          cb(d.stations || [], d.ok ? '' : (d.error || 'Fehler'));
        }, 20000);
      },
      tvPair: function (code, cb) {
        xhr('POST', '/api/tv/pair', { code: code }, function (err, d) {
          cb(err || !d ? ytmErr(err) : (d.ok ? '' : (d.error || 'Fehler')), d && d.name);
        }, 40000);
      },
      tvUnpair: function (cb) { xhr('POST', '/api/tv/unpair', {}, function () { cb(); }); },
      ytmLogin: function (cb) {
        xhr('POST', '/api/ytmusic/player/login', {}, function (err, d) {
          cb(err || !d ? ytmErr(err) : (d.ok ? '' : (d.error || 'Fehler')));
        }, 30000);
      },
      ytmQueuePlay: function (i, cb) {
        xhr('POST', '/api/ytmusic/queue/' + i, {}, function (err, d) {
          cb(err || !d ? ytmErr(err) : (d.ok ? '' : (d.error || 'Fehler')));
        }, 40000);
      },
      run: function (action, label) {
        if (!action || !action.type) { return; }
        /* Lautstaerke/Medien sieht man an den Live-Kacheln, dafuer keine Meldung */
        var quiet = action.type === 'volume' || action.type === 'media' || action.type === 'spotify_play' || action.type === 'ytmusic';
        if (ws && wsOk) {
          var id = ++seq;
          pending[id] = { label: label, quiet: quiet, timer: setTimeout(function () { delete pending[id]; showResult(null, label); }, 15000) };
          ws.send(JSON.stringify({ type: 'run', id: id, action: action, label: label }));
        } else {
          xhr('POST', '/api/run', { action: action, label: label }, function (err, res) { showResult(err ? null : res, label, quiet); });
        }
      }
    };
  };
})();

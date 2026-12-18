/* iPad Stream Deck: Anbindung an den Mac-Server (ES5, laeuft auf iOS 12 Safari).
   index.html ruft window.SD_BACKEND(api) auf und bekommt ein Objekt mit
   loadConfig, saveConfig, listPhotos, listAlbums, spotify*, ytm*, run zurueck.
   Echtzeit ueber WebSocket, bei Problemen automatisch Polling per XHR. */
(function () {
  'use strict';

  var CLIENT_ID = 'c' + new Date().getTime() + Math.floor(Math.random() * 1000);

  /* --- Kopplung: Das iPad gibt einmal den PIN vom Mac ein und bekommt ein Token.
     Es liegt in localStorage und als Cookie (Bilder, Live-Werte, WebSocket schicken es mit).
     Die Home-Bildschirm-App auf iOS 12 vergisst Cookies manchmal, darum wird es bei
     jedem Start aus localStorage wieder gesetzt. */
  var TOKEN_KEY = 'streamdeck.token';
  var token = '';
  try { token = localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { token = ''; }
  function setCookie(t) {
    document.cookie = 'sd_token=' + (t || '') + '; path=/; max-age=' + (t ? 315360000 : 0) + '; samesite=lax';
  }
  if (token && document.cookie.indexOf('sd_token=' + token) < 0) { setCookie(token); }

  var pairShown = false;
  function showPairing(msg) {
    if (pairShown) { return; }
    if (!document.body) { setTimeout(function () { showPairing(msg); }, 200); return; }
    pairShown = true;
    var box = document.createElement('div');
    box.id = 'sdPair';
    box.setAttribute('style', 'position:fixed;top:0;left:0;right:0;bottom:0;z-index:99999;background:#0d0e12;' +
      'color:#e9ebf0;font:17px -apple-system,Helvetica,sans-serif;text-align:center;padding:60px 20px;overflow:auto;-webkit-overflow-scrolling:touch');
    box.innerHTML =
      '<div style="font-size:28px;font-weight:600;margin-bottom:14px">iPad mit dem Mac koppeln</div>' +
      '<div style="max-width:460px;margin:0 auto 24px;line-height:1.45;opacity:.8">Den 6-stelligen PIN zeigt das ' +
      'Terminal-Fenster auf dem Mac (start.command). Am Mac geht auch <b>http://localhost:' + (location.port || 80) + '/geraete</b>. ' +
      'Das ist nur einmal nötig.</div>' +
      '<input id="sdPin" type="tel" maxlength="6" autocomplete="off" placeholder="PIN" style="font-size:34px;width:200px;' +
      'text-align:center;letter-spacing:6px;padding:10px;border-radius:12px;border:1px solid #444;background:#1b1d24;color:#fff;-webkit-appearance:none">' +
      '<div><button id="sdPairBtn" style="margin-top:20px;font-size:20px;padding:12px 40px;border-radius:12px;border:0;' +
      'background:#3b82f6;color:#fff;-webkit-appearance:none">Koppeln</button></div>' +
      '<div id="sdPairMsg" style="margin-top:18px;color:#ff8a8a;min-height:24px">' + (msg || '') + '</div>';
    document.body.appendChild(box);
    var input = document.getElementById('sdPin'), btn = document.getElementById('sdPairBtn'), out = document.getElementById('sdPairMsg');
    function send() {
      var pin = (input.value || '').replace(/[^0-9]/g, '');
      if (pin.length !== 6) { out.textContent = 'Bitte die 6 Ziffern vom Mac eingeben.'; return; }
      btn.disabled = true; out.textContent = '';
      xhr('POST', '/api/pair', { pin: pin }, function (err, d) {
        btn.disabled = false;
        if (!err && d && d.ok && d.token) {
          try { localStorage.setItem(TOKEN_KEY, d.token); } catch (e) { /* Privatmodus: Cookie reicht */ }
          setCookie(d.token);
          location.reload();
          return;
        }
        input.value = '';
        out.textContent = (d && d.error) || 'Mac nicht erreichbar';
      });
    }
    btn.onclick = send;
    input.onkeyup = function (e) { if ((e.keyCode || e.which) === 13) { send(); } };
    setTimeout(function () { try { input.focus(); } catch (e) { /* egal */ } }, 300);
  }

  function xhr(method, url, body, cb, timeout) {
    var r = new XMLHttpRequest();
    r.open(method, url, true);
    r.timeout = timeout || 10000;
    if (body !== undefined) { r.setRequestHeader('Content-Type', 'application/json'); }
    if (token) { r.setRequestHeader('X-SD-Token', token); }
    r.onreadystatechange = function () {
      if (r.readyState !== 4) { return; }
      var data = null;
      try { data = JSON.parse(r.responseText); } catch (e) { data = null; }
      if (r.status === 401 && url !== '/api/pair') {
        /* Nicht (mehr) gekoppelt, z. B. am Mac entfernt: altes Token weg, PIN abfragen */
        if (token) { token = ''; try { localStorage.removeItem(TOKEN_KEY); } catch (e) { /* egal */ } setCookie(''); }
        showPairing();
      }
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
        if (build && build !== s.build) {
          /* Laeuft gerade das Radio auf dem iPad, erst danach neu laden (sonst verstummt es) */
          if (!(api.busy && api.busy())) { location.reload(); return; }
        } else {
          build = s.build;
        }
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
    /* Noch nicht gekoppelt? Dann gleich den PIN abfragen (der WebSocket wird sonst nur abgewiesen) */
    xhr('GET', '/api/pair/status', undefined, function (err, d) {
      if (!err && d && d.paired === false) { showPairing(); }
    });
    connect();

    return {
      /* index.html meldet den Ruhemodus (true) bzw. das Aufwachen (false) */
      idle: function (on) { napping = !!on; sendIdle(); },
      loadConfig: function (cb) {
        xhr('GET', '/api/config', undefined, function (err, cfg) {
          if (err === 401) { cb({ version: 1, settings: { columns: 5, columnsPortrait: 4 }, tiles: [] }); return; }
          if (err || !cfg || !cfg.tiles) {
            api.toast('Mac nicht erreichbar', 'Konfiguration konnte nicht geladen werden', String(err));
            cfg = { version: 1, settings: { columns: 5, columnsPortrait: 4 }, tiles: [] };
          }
          cb(cfg);
        });
      },
      saveConfig: function (cfg) {
        xhr('PUT', '/api/config?client=' + CLIENT_ID, cfg, function (err, d) {
          if (err === 403 && d && d.rejected) {
            /* Terminal-Befehl/AppleScript vom iPad: abgelehnt, gespeicherten Stand vom Mac zurueckholen */
            api.toast('Nicht gespeichert', 'Nur am Mac möglich', d.error || '');
            xhr('GET', '/api/config', undefined, function (e2, c2) { if (!e2 && c2 && c2.tiles) { api.setConfig(c2); } });
            return;
          }
          if (err && err !== 401) { api.toast('Nicht gespeichert', 'Mac nicht erreichbar', String(err)); }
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
      releaseSoundbar: function (cb) {
        xhr('POST', '/api/audio/release', {}, function (err, d) { cb(err || !d ? null : d); }, 30000);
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

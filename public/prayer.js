/* iPad Stream Deck: Gebetszeiten-Kachel (Diyanet). ES5, laeuft auf iOS 12 Safari.
   Kachel: Live-Info mit source "prayer" und place {country, state, city, name}.
   Zeiten kommen vom Mac (GET /api/prayer?place=ID), der sie pro Tag zwischenspeichert;
   das iPad merkt sich die letzte Antwort zusaetzlich in localStorage (offline).
   index.html ruft SD_PRAYER.init(api) auf und haengt sich an wenigen Stellen ein. */
(function () {
  'use strict';

  var NAMES = ['İmsak', 'Güneş', 'Öğle', 'İkindi', 'Akşam', 'Yatsı'];
  var DEMO = ['06:24', '08:15', '12:29', '14:13', '16:31', '18:15'];
  var STORE = 'streamdeck.prayer.';
  var api = { esc: function (s) { return String(s); }, openSheet: function () {}, toast: function () {}, live: false };
  var data = {};      // ort -> { days: [], at: ms, loading: bool, err: '' , source: '' }
  var lists = {};     // 'countries' | 'states:ID' | 'cities:ID' -> [{id, name}] (oder 'loading')
  var draft = null;   // Kachel, die gerade im Editor bearbeitet wird
  var sheetTile = null;

  function $(id) { return document.getElementById(id); }
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function now() { return new Date(); }
  function dayKey(d) { return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }

  function xhr(url, cb) {
    var r = new XMLHttpRequest();
    r.open('GET', url, true);
    r.timeout = 20000;
    r.onreadystatechange = function () {
      if (r.readyState !== 4) { return; }
      var d = null;
      try { d = JSON.parse(r.responseText); } catch (e) { d = null; }
      if (cb) { cb(d && r.status >= 200 && r.status < 300 ? null : ((d && d.error) || r.status || 'offline'), d); }
      cb = null;
    };
    r.ontimeout = function () { if (cb) { cb('timeout', null); cb = null; } };
    r.send(null);
  }

  /* ---------- Stil (eigener Block, damit index.html unberuehrt bleibt) ---------- */
  var css = '.pr .prn{font-size:1.05em;font-weight:700;margin-top:.55em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}' +
    '.pr .big{font-size:2.1em;margin-top:.1em}' +
    '.pr .cap b{font-weight:700;opacity:1}' +
    /* letzte Minuten: pulsierender heller Rand ueber der Kachel (nur opacity, schont das alte iPad) */
    '.prglow{position:absolute;top:0;left:0;right:0;bottom:0;border:.22em solid #fff;border-radius:inherit;opacity:0;pointer-events:none}' +
    '.pr.soon .prglow{-webkit-animation:prb .9s ease-in-out infinite alternate;animation:prb .9s ease-in-out infinite alternate}' +
    '.pr.soon .sub{opacity:1;font-weight:700}' +
    '@-webkit-keyframes prb{from{opacity:0}to{opacity:.95}}@keyframes prb{from{opacity:0}to{opacity:.95}}' +
    '.napping .pr.soon .prglow{-webkit-animation:none;animation:none}' +
    '.prt{width:100%;border-collapse:collapse;margin-top:14px;font-size:20px}' +
    '.prt td{padding:10px 14px;border-bottom:1px solid #262a34}.prt td.t{text-align:right;font-weight:700;font-family:Menlo,Courier,monospace}' +
    '.prt tr.past td{color:#6b7280}.prt tr.nx td{background:#1d3a2a;color:#fff}.prt tr.nx td.t{color:#4ade80}' +
    '.prt small{font-size:13px;font-weight:600;color:#4ade80;margin-left:8px}';
  var st = document.createElement('style');
  st.appendChild(document.createTextNode(css));
  document.getElementsByTagName('head')[0].appendChild(st);

  /* ---------- Daten ---------- */
  function placeId(t) { return t && t.place && t.place.city ? String(t.place.city) : ''; }

  function entry(id) {
    var e = data[id];
    if (!e) {
      e = data[id] = { days: [], at: 0, loading: false, err: '', source: '' };
      try {
        var s = JSON.parse(window.localStorage.getItem(STORE + id));
        if (s && s.days) { e.days = s.days; e.source = s.source || ''; }
      } catch (er) { /* privater Modus */ }
    }
    return e;
  }

  function hasDay(e, d) {
    for (var i = 0; i < e.days.length; i++) { if (e.days[i].date === dayKey(d)) { return e.days[i]; } }
    return null;
  }

  function load(id, force) {
    if (!api.live || !id) { return; }
    var e = entry(id), t = now(), tomorrow = new Date(t.getFullYear(), t.getMonth(), t.getDate() + 1);
    var fresh = hasDay(e, tomorrow) && t.getTime() - e.at < 6 * 3600000;
    if (e.loading || (!force && fresh) || (!force && e.err && t.getTime() - e.at < 300000)) { return; }
    e.loading = true;
    xhr('/api/prayer?place=' + encodeURIComponent(id) + (force ? '&refresh=1' : ''), function (err, d) {
      e.loading = false; e.at = now().getTime();
      if (!err && d && d.days && d.days.length) {
        e.days = d.days; e.source = d.source || ''; e.err = d.stale ? (d.error || 'veraltet') : '';
        try { window.localStorage.setItem(STORE + id, JSON.stringify({ days: d.days, source: e.source })); } catch (er) {}
      } else {
        e.err = String(err || 'keine Daten');
      }
      update();
      if (sheetTile && placeId(sheetTile) === id && $('prSheet')) { drawSheet(); }
    });
  }

  /* Tage als Liste von {date, hijri, times:[Date x6], str:[...]} fuer gestern, heute, morgen */
  function daysFor(t) {
    var id = placeId(t), e = id ? entry(id) : null, out = [], n = now(), k, src, d, i, p;
    for (k = -1; k <= 1; k++) {
      d = new Date(n.getFullYear(), n.getMonth(), n.getDate() + k);
      src = e ? hasDay(e, d) : null;
      if (!src && !api.live) { src = { date: dayKey(d), hijri: '', times: DEMO }; }
      if (!src) { continue; }
      var times = [];
      for (i = 0; i < 6; i++) {
        p = String(src.times[i]).split(':');
        times.push(new Date(d.getFullYear(), d.getMonth(), d.getDate(), parseInt(p[0], 10), parseInt(p[1], 10)));
      }
      out.push({ offset: k, hijri: src.hijri, times: times, str: src.times });
    }
    return out;
  }

  /* naechste und aktuelle Gebetszeit */
  function nextOf(t) {
    var days = daysFor(t), n = now().getTime(), i, j, prev = null;
    for (i = 0; i < days.length; i++) {
      for (j = 0; j < 6; j++) {
        if (days[i].times[j].getTime() > n) {
          return { day: days[i], idx: j, at: days[i].times[j], prev: prev, after: j < 5 ? { idx: j + 1, str: days[i].str[j + 1] } : null };
        }
        prev = { idx: j, at: days[i].times[j] };
      }
    }
    return null;
  }

  function countdown(ms) {
    var s = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
    return h + ':' + pad(m) + ':' + pad(s % 60);
  }

  function placeName(t) { return (t.place && t.place.name) || ''; }

  /* ---------- Kachel ---------- */
  function tileInner(t) {
    var esc = api.esc, id = placeId(t);
    return '<div class="in pr" data-pr="tile" data-place="' + esc(id) + '" data-name="' + esc(placeName(t)) + '" data-base="' + esc(t.color || '#2b2f3a') + '">' +
      '<div class="prglow"></div><div class="cap"><b data-live="time"></b> · ' + esc(t.label) + '</div>' +
      '<div class="prn" data-pr="name"></div><div class="big" data-pr="cd"></div>' +
      '<div class="sub" data-pr="sub"></div><div class="prx" data-pr="all"></div></div>';
  }

  function update() {
    var els = document.querySelectorAll('[data-pr="tile"]'), i;
    for (i = 0; i < els.length; i++) { updateTile(els[i]); }
    if (sheetTile && $('prSheet')) { updateSheet(); }
  }

  function set(root, key, text) {
    var el = root.querySelector('[data-pr="' + key + '"]');
    if (el && el.textContent !== text) { el.textContent = text; }
  }

  function updateTile(el) {
    var id = el.getAttribute('data-place'), name = el.getAttribute('data-name') || '';
    var t = { place: { city: id, name: name } };
    if (api.live && !id) { set(el, 'name', 'Ort wählen'); set(el, 'cd', '–'); set(el, 'sub', 'im Bearbeiten-Modus'); return; }
    load(id, false);
    var nx = nextOf(t), e = id ? entry(id) : null;
    if (!nx) {
      set(el, 'name', e && e.loading ? 'Lädt …' : 'Keine Daten');
      set(el, 'cd', '–');
      set(el, 'sub', e && e.err ? 'Mac offline?' : name);
      return;
    }
    var left = nx.at.getTime() - now().getTime();
    set(el, 'name', NAMES[nx.idx] + ' ' + nx.day.str[nx.idx]);
    set(el, 'cd', countdown(left));
    set(el, 'sub', (api.live ? name : 'Beispielzeiten') || NAMES[nx.idx]);
    allTimes(el, nx);
    warn(el, left, nx.idx);
  }

  /* Alle sechs Zeiten des Tages als Leiste, die naechste hervorgehoben (nur sichtbar, wo das Layout .prx zeigt) */
  function allTimes(el, nx) {
    var box = el.querySelector('[data-pr="all"]'), key = nx.day.str.join(',') + '|' + nx.idx, h = [], i;
    if (!box || box.getAttribute('data-k') === key) { return; }
    for (i = 0; i < 6; i++) {
      h.push('<span' + (i === nx.idx ? ' class="nx"' : '') + '><b><i>' + NAMES[i] + '</i>' + api.esc(nx.day.str[i]) + '</b></span>');
    }
    box.setAttribute('data-k', key);
    box.innerHTML = h.join('');
  }

  /* Warnhinweis: ab WARN_MIN Minuten vorher faerbt sich die Kachel stufenlos rot,
     in den letzten SOON_MIN Minuten pulsiert zusaetzlich ein heller Rand. */
  var WARN_MIN = 60, SOON_MIN = 15, RED = [214, 40, 57];
  function rgb(hex) {
    var h = String(hex || '').replace('#', '');
    if (h.length === 3) { h = h.charAt(0) + h.charAt(0) + h.charAt(1) + h.charAt(1) + h.charAt(2) + h.charAt(2); }
    var n = parseInt(h, 16);
    return isNaN(n) || h.length !== 6 ? [43, 47, 58] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function warn(el, left, idx) {
    var tile = el.parentNode, f = 1 - left / (WARN_MIN * 60000), base = rgb(el.getAttribute('data-base')), c, i, bg;
    f = Math.max(0, Math.min(1, f));
    f = f * f * (3 - 2 * f); /* weich ein- und auslaufen */
    if (f <= 0) { bg = el.getAttribute('data-base') || '#2b2f3a'; }
    else {
      c = [];
      for (i = 0; i < 3; i++) { c.push(Math.round(base[i] + (RED[i] - base[i]) * f)); }
      bg = 'rgb(' + c.join(',') + ')';
    }
    if (tile && tile.getAttribute('data-bg') !== bg) {
      tile.setAttribute('data-bg', bg); tile.style.background = bg;
      if (f > 0) { tile.style.color = '#fff'; }
    }
    var soon = left < SOON_MIN * 60000;
    if (soon) { set(el, 'sub', 'Noch ' + Math.max(1, Math.ceil(left / 60000)) + ' Min.!'); }
    if (soon !== (el.className.indexOf(' soon') > -1)) { el.className = 'in pr' + (soon ? ' soon' : ''); }
  }

  /* ---------- Tagesansicht beim Antippen ---------- */
  function open(t) {
    sheetTile = t;
    load(placeId(t), false);
    drawSheet();
  }

  function drawSheet() {
    var esc = api.esc, t = sheetTile, e = placeId(t) ? entry(placeId(t)) : null;
    var h = ['<div id="prSheet"><h2>' + esc(t.label) + (placeName(t) ? ' · ' + esc(placeName(t)) : '') + '</h2>'];
    h.push('<p class="hint" data-pr="date"></p>');
    h.push('<table class="prt" id="prTable"></table>');
    var src = !api.live ? 'Beispielzeiten (ohne Mac-Server)' :
      'Quelle: Diyanet' + (e && e.source === 'ezanvakti' ? ' (über ezanvakti)' : '') + (e && e.err ? ' · ' + esc(e.err) : '');
    h.push('<p class="hint">' + src + '</p>');
    h.push('<div class="row cf"><span class="right">' + (api.live ? '<button class="btn ghost" data-pr-do="refresh">Neu laden</button>' : '') +
      '<button class="btn pri" data-do="close">Schließen</button></span></div></div>');
    api.openSheet(h.join(''));
    updateSheet();
  }

  function updateSheet() {
    var tb = $('prTable'), nx = nextOf(sheetTile), days = daysFor(sheetTile), today = null, i;
    for (i = 0; i < days.length; i++) { if (days[i].offset === 0) { today = days[i]; } }
    if (!tb) { return; }
    var d = now(), dateEl = document.querySelector('#prSheet [data-pr="date"]');
    if (dateEl) {
      var txt = pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + '.' + d.getFullYear() + (today && today.hijri ? ' · ' + today.hijri : '');
      if (dateEl.textContent !== txt) { dateEl.textContent = txt; }
    }
    if (!today) { tb.innerHTML = '<tr><td>Noch keine Zeiten für heute.</td></tr>'; return; }
    var rows = [];
    for (i = 0; i < 6; i++) {
      var isNext = nx && nx.day.offset === 0 && nx.idx === i;
      var cls = isNext ? 'nx' : (today.times[i].getTime() <= d.getTime() ? 'past' : '');
      rows.push('<tr class="' + cls + '"><td>' + NAMES[i] + (isNext ? '<small>in ' + countdown(nx.at.getTime() - d.getTime()) + '</small>' : '') +
        '</td><td class="t">' + today.str[i] + '</td></tr>');
    }
    if (nx && nx.day.offset !== 0) {
      rows.push('<tr class="nx"><td>Morgen ' + NAMES[nx.idx] + '<small>in ' + countdown(nx.at.getTime() - d.getTime()) +
        '</small></td><td class="t">' + nx.day.str[nx.idx] + '</td></tr>');
    }
    tb.innerHTML = rows.join('');
  }

  /* ---------- Ortswahl im Editor ---------- */
  function listKey(kind, parent) { return kind === 'countries' ? 'countries' : kind + ':' + parent; }

  function loadList(kind, parent) {
    var key = listKey(kind, parent);
    if (!api.live || lists[key] || (kind !== 'countries' && !parent)) { return; }
    lists[key] = 'loading';
    xhr('/api/prayer/places?kind=' + kind + (parent ? '&parent=' + encodeURIComponent(parent) : ''), function (err, d) {
      if (err || !d || !d.list) {
        delete lists[key];
        api.toast('Ortsliste nicht geladen', String(err || ''), '');
        return;
      }
      lists[key] = d.list;
      redrawPicker();
    });
  }

  function select(id, list, sel, empty) {
    var esc = api.esc, h = '<select class="inp" id="' + id + '"' + (list === 'loading' || !list ? ' disabled' : '') + '>';
    h += '<option value="">' + esc(list === 'loading' ? 'Lädt …' : empty) + '</option>';
    if (list && list !== 'loading') {
      for (var i = 0; i < list.length; i++) {
        h += '<option value="' + esc(list[i].id) + '"' + (String(list[i].id) === String(sel) ? ' selected' : '') + '>' + esc(list[i].name) + '</option>';
      }
    }
    return h + '</select>';
  }

  function pickerInner(d) {
    var p = d.place || {};
    if (!api.live) {
      return '<p class="hint">Den Ort wählst du, sobald das iPad mit dem Mac-Server verbunden ist. Bis dahin zeigt die Kachel Beispielzeiten.</p>';
    }
    loadList('countries');
    loadList('states', p.country);
    loadList('cities', p.state);
    return '<div class="cf"><div class="half"><label class="lab" for="pfCountry">Land</label>' +
      select('pfCountry', lists.countries, p.country, 'Land wählen') + '</div>' +
      '<div class="half"><label class="lab" for="pfState">Stadt / Region</label>' +
      select('pfState', p.country ? lists[listKey('states', p.country)] : null, p.state, 'Stadt wählen') + '</div></div>' +
      '<div class="cf"><div class="half"><label class="lab" for="pfCity">Bezirk</label>' +
      select('pfCity', p.state ? lists[listKey('cities', p.state)] : null, p.city, 'Bezirk wählen') + '</div>' +
      '<div class="half"><label class="lab" for="pfId">Diyanet-Orts-ID</label>' +
      '<input class="inp" id="pfId" inputmode="numeric" pattern="[0-9]*" value="' + api.esc(p.city || '') + '"></div></div>' +
      '<div class="row cf"><button class="btn ghost" data-pr-do="suggest">Standort vorschlagen</button></div>' +
      '<p class="hint">Zeiten von Diyanet für diesen Ort. „Standort vorschlagen“ schätzt den Ort über die Internetverbindung des Mac. ' +
      'Die ID steht auch in der Adresse auf namazvakitleri.diyanet.gov.tr.</p>';
  }

  function editorHtml(d) {
    draft = d;
    if (!d.place) { d.place = { country: '', state: '', city: '', name: '' }; }
    return '<div id="pfBox">' + pickerInner(d) + '</div>';
  }

  function redrawPicker() {
    var box = $('pfBox');
    if (box && draft) { box.innerHTML = pickerInner(draft); }
  }

  function nameIn(key, id) {
    var l = lists[key], i;
    if (!l || l === 'loading') { return ''; }
    for (i = 0; i < l.length; i++) { if (String(l[i].id) === String(id)) { return l[i].name; } }
    return '';
  }

  function nice(s) {
    /* Diyanet liefert GROSSBUCHSTABEN; fuer die Kachel lesbarer machen */
    return String(s || '').toLowerCase().replace(/(^|[\s\-\/(])(\S)/g, function (a, b, c) { return b + c.toUpperCase(); });
  }

  function readForm(d) {
    if (!d || d.kind !== 'info' || d.source !== 'prayer' || !$('pfBox')) { return; }
    draft = d;
    var p = d.place || (d.place = {}), c = $('pfCountry'), s = $('pfState'), ci = $('pfCity'), idf = $('pfId'), redraw = false;
    if (c && !c.disabled && c.value !== String(p.country || '')) { p.country = c.value; p.state = ''; p.city = ''; p.name = ''; redraw = true; }
    else if (s && !s.disabled && s.value !== String(p.state || '')) {
      p.state = s.value; p.city = ''; p.name = '';
      redraw = true;
    } else if (ci && !ci.disabled && ci.value && ci.value !== String(p.city || '')) {
      p.city = ci.value;
      p.name = nice(nameIn(listKey('cities', p.state), p.city) || nameIn(listKey('states', p.country), p.state));
      if (idf) { idf.value = p.city; }
    } else if (idf && /^\d+$/.test(idf.value) && idf.value !== String(p.city || '')) {
      p.city = idf.value; p.name = '';
    }
    if (redraw) { redrawPicker(); }
    /* gibt es im gewaehlten Bezirk nur einen Eintrag, direkt nehmen */
    var cl = lists[listKey('cities', p.state)];
    if (p.state && !p.city && cl && cl !== 'loading' && cl.length === 1) {
      p.city = cl[0].id; p.name = nice(cl[0].name); redrawPicker();
    }
  }

  function suggest() {
    api.toast('Standort', 'Wird über den Mac ermittelt …', '');
    xhr('/api/prayer/suggest', function (err, r) {
      if (err || !r || !r.ok || !r.country) { api.toast('Kein Vorschlag', (r && r.error) || 'Bitte Ort selbst wählen.', ''); return; }
      if (!draft) { return; }
      var g = r.geo || {};
      draft.place = { country: r.country, state: r.state || '', city: r.city || '', name: r.name ? nice(r.name) : '' };
      redrawPicker();
      api.toast('Vorschlag', [g.city, g.country].join(', ') + (r.city ? '' : ' · Bezirk bitte wählen'), '');
      if (api.onChange) { api.onChange(); }
    });
  }

  function clean(d, t) {
    var p = d.place || {};
    t.place = { country: String(p.country || ''), state: String(p.state || ''), city: String(p.city || ''), name: p.name || '' };
    return t;
  }

  /* eigene Knoepfe im Dialog */
  document.addEventListener('click', function (e) {
    var el = e.target;
    while (el && el !== document && !(el.getAttribute && el.getAttribute('data-pr-do'))) { el = el.parentNode; }
    if (!el || el === document) { return; }
    var act = el.getAttribute('data-pr-do');
    if (act === 'suggest') { suggest(); }
    if (act === 'refresh' && sheetTile) { var id = placeId(sheetTile); if (id) { entry(id).at = 0; load(id, true); api.toast('Gebetszeiten', 'Werden neu geladen …', ''); } }
  }, false);

  window.SD_PRAYER = {
    init: function (a) { for (var k in a) { if (a.hasOwnProperty(k)) { api[k] = a[k]; } } },
    tileInner: tileInner,
    update: update,
    open: open,
    close: function () { sheetTile = null; },
    editorHtml: editorHtml,
    readForm: readForm,
    clean: clean,
    /* fuer den Ruhemodus: Minuten bis zur naechsten Gebetszeit (Güneş zaehlt nicht, ist kein Gebet)
       und Minuten seit der letzten; null ohne Zeiten */
    timing: function (t) {
      var nx = nextOf(t), n = now().getTime(), days, i, j, last = null;
      if (!nx) { return null; }
      if (nx.idx === 1) { /* naechste ist Güneş: dann zaehlt Öğle */
        days = daysFor(t);
        for (i = 0; i < days.length; i++) { if (days[i] === nx.day) { nx = { at: days[i].times[2], prev: nx.prev }; } }
      }
      days = daysFor(t);
      for (i = 0; i < days.length; i++) {
        for (j = 0; j < 6; j++) { if (j !== 1 && days[i].times[j].getTime() <= n) { last = days[i].times[j].getTime(); } }
      }
      return { left: (nx.at.getTime() - n) / 60000, since: last === null ? null : (n - last) / 60000 };
    },
    /* fuer den Ramazan-Modus: Tage (gestern/heute/morgen) eines Ortes, laedt bei Bedarf nach */
    days: function (t) { if (placeId(t)) { load(placeId(t), false); } return daysFor(t); }
  };
})();

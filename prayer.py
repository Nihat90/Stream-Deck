"""Gebetszeiten (Diyanet) fuer das iPad Stream Deck.

Liefert die Gebetszeiten eines Diyanet-Ortes (Ilce-ID) an das iPad und haelt sie
in .cache/prayer/ vor, damit die Kachel auch ohne Internet weiterlaeuft.

Quellen, der Reihe nach (alle liefern dieselben Diyanet-Zeiten und Orts-IDs):
  1. Offizielle Diyanet-API (awqatsalah.diyanet.gov.tr), nur wenn Zugangsdaten in
     diyanet_login.json oder in DIYANET_EMAIL / DIYANET_PASSWORD stehen.
  2. Die Diyanet-Webseite namazvakitleri.diyanet.gov.tr (Tabelle der Seite).
  3. Der Spiegel ezanvakti.emushaf.net (auch fuer die Ortslisten).
"""
import json
import os
import re
import ssl
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date, timedelta

from flask import Blueprint, jsonify, request

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, ".cache", "prayer")
LOGIN_FILE = os.path.join(BASE, "diyanet_login.json")

SITE = "https://namazvakitleri.diyanet.gov.tr/tr-TR/%s"
MIRROR = "https://ezanvakti.emushaf.net"
AWQAT = "https://awqatsalah.diyanet.gov.tr"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) ipad-stream-deck"
KEYS = ("imsak", "gunes", "ogle", "ikindi", "aksam", "yatsi")
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz",
         "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
RETRY_AFTER = 30 * 60      # nach einem Fehlschlag erst in 30 Minuten erneut versuchen
PLACES_MAX_AGE = 30 * 86400

bp = Blueprint("prayer", __name__)
_lock = threading.Lock()
_last_try = {}             # ort -> Zeitpunkt des letzten Abrufversuchs
_token = {"access": None, "until": 0}

try:  # python.org-Python auf dem Mac hat oft keine Zertifikate, certifi hilft
    import certifi
    _SSL = ssl.create_default_context(cafile=certifi.where())
except Exception:  # noqa: BLE001
    _SSL = ssl.create_default_context()


# ---------------------------------------------------------------- HTTP
def http(url, data=None, headers=None, timeout=15):
    h = {"User-Agent": UA, "Accept": "application/json, text/html;q=0.9"}
    h.update(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=h)
    with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
        return r.read().decode("utf-8", "replace")


def get_json(url, **kw):
    return json.loads(http(url, **kw))


# ---------------------------------------------------------------- Quellen
def _day_key(d):
    return d.strftime("%Y-%m-%d")


def _hhmm(s):
    m = re.search(r"(\d{1,2}):(\d{2})", str(s or ""))
    return "%02d:%s" % (int(m.group(1)), m.group(2)) if m else None


def _norm_day(iso, times, hijri=""):
    times = [_hhmm(t) for t in times]
    if not iso or None in times:
        return None
    return {"date": iso, "hijri": hijri or "", "times": times}


def _parse_dmy(s):
    m = re.match(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{4})", str(s or ""))
    return "%s-%02d-%02d" % (m.group(3), int(m.group(2)), int(m.group(1))) if m else None


def _strip(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", html).replace("&nbsp;", " ")).strip()


def from_site(place):
    """Tabelle der offiziellen Webseite lesen (Woche, Monat, Jahr)."""
    html = http(SITE % place)
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = [_strip(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 8:
            continue
        m = re.match(r"(\d{1,2}) (\S+) (\d{4})", cells[0])
        if not m or m.group(2) not in AYLAR:
            continue
        iso = "%s-%02d-%02d" % (m.group(3), AYLAR.index(m.group(2)) + 1, int(m.group(1)))
        d = _norm_day(iso, cells[2:8], cells[1])
        if d:
            out.append(d)
    return out


def from_mirror(place):
    out = []
    for x in get_json("%s/vakitler/%s" % (MIRROR, place)):
        d = _norm_day(_parse_dmy(x.get("MiladiTarihKisa")),
                      [x.get(k) for k in ("Imsak", "Gunes", "Ogle", "Ikindi", "Aksam", "Yatsi")],
                      x.get("HicriTarihUzun"))
        if d:
            out.append(d)
    return out


def _login():
    email, pw = os.environ.get("DIYANET_EMAIL"), os.environ.get("DIYANET_PASSWORD")
    if not email:
        try:
            with open(LOGIN_FILE, encoding="utf-8") as f:
                cfg = json.load(f)
            email, pw = cfg.get("email"), cfg.get("password")
        except (OSError, ValueError):
            return None
    return (email, pw) if email and pw else None


def _awqat(path):
    creds = _login()
    if not creds:
        return None
    if not _token["access"] or time.time() > _token["until"]:
        r = get_json(AWQAT + "/Auth/Login", data={"email": creds[0], "password": creds[1]})
        if not r.get("success"):
            raise RuntimeError("Diyanet-Login fehlgeschlagen")
        _token.update(access=r["data"]["accessToken"], until=time.time() + 25 * 60)
    r = get_json(AWQAT + path, headers={"Authorization": "Bearer " + _token["access"]})
    if not r.get("success"):
        raise RuntimeError(r.get("message") or "Diyanet-API-Fehler")
    return r.get("data")


def from_api(place):
    data = _awqat("/api/PrayerTime/Monthly/%s" % place)
    out = []
    for x in data or []:
        iso = (x.get("gregorianDateShortIso8601") or "")[:10] or None
        if not iso or not re.match(r"\d{4}-\d{2}-\d{2}$", iso):
            iso = _parse_dmy(x.get("gregorianDateShort"))
        # Diyanet nennt Imsak in der API "fajr"
        d = _norm_day(iso, [x.get(k) for k in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")],
                      x.get("hijriDateLong"))
        if d:
            out.append(d)
    return out


SOURCES = (("diyanet-api", from_api), ("diyanet", from_site), ("ezanvakti", from_mirror))


# ---------------------------------------------------------------- Cache
def _cache_file(name):
    os.makedirs(CACHE, exist_ok=True)
    return os.path.join(CACHE, re.sub(r"[^A-Za-z0-9_.-]", "_", name) + ".json")


def _read(name):
    try:
        with open(_cache_file(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(name, obj):
    path = _cache_file(name)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def times_for(place, force=False):
    """Zeiten von gestern bis in 7 Tagen, aus dem Cache oder frisch geladen."""
    with _lock:
        cache = _read("times_%s" % place) or {"days": {}, "source": "", "fetched": 0}
        today = date.today()
        need = [_day_key(today + timedelta(days=i)) for i in (0, 1, 2)]
        missing = any(k not in cache["days"] for k in need)
        error = None
        if (missing or force) and time.time() - _last_try.get(place, 0) > (5 if force else RETRY_AFTER):
            _last_try[place] = time.time()
            for name, fn in SOURCES:
                try:
                    got = fn(place)
                except Exception as e:  # noqa: BLE001 - naechste Quelle probieren
                    error = "%s: %s" % (name, e)
                    continue
                if got:
                    for d in got:
                        cache["days"][d["date"]] = d
                    # alte Tage wegwerfen, die Datei bleibt klein
                    old = _day_key(today - timedelta(days=3))
                    cache["days"] = {k: v for k, v in cache["days"].items() if k >= old}
                    cache.update(source=name, fetched=int(time.time()))
                    _write("times_%s" % place, cache)
                    error = None
                    if all(k in cache["days"] for k in need):
                        break
        keys = [_day_key(today + timedelta(days=i)) for i in range(-1, 8)]
        days = [cache["days"][k] for k in keys if k in cache["days"]]
        return {"ok": bool(days), "place": place, "days": days, "source": cache.get("source"),
                "fetched": cache.get("fetched"), "stale": any(k not in cache["days"] for k in need),
                "error": error}


# ---------------------------------------------------------------- Orte
def places(kind, parent=""):
    """Laender, Staedte/Bundeslaender oder Bezirke als [{id, name}] (30 Tage im Cache)."""
    name = "places_%s_%s" % (kind, parent or "all")
    cached = _read(name)
    if cached and time.time() - cached.get("at", 0) < PLACES_MAX_AGE:
        return cached["list"]
    try:
        if kind == "countries":
            raw, idk, nk = get_json(MIRROR + "/ulkeler"), "UlkeID", "UlkeAdi"
        elif kind == "states":
            raw, idk, nk = get_json("%s/sehirler/%s" % (MIRROR, parent)), "SehirID", "SehirAdi"
        else:
            raw, idk, nk = get_json("%s/ilceler/%s" % (MIRROR, parent)), "IlceID", "IlceAdi"
        lst = [{"id": str(x[idk]), "name": x.get(nk) or x.get(nk + "En") or "",
                "en": x.get(nk + "En") or ""} for x in raw if x.get(idk)]
    except Exception:  # noqa: BLE001
        lst = _places_api(kind, parent)
        if lst is None:
            if cached:
                return cached["list"]
            raise
    _write(name, {"at": time.time(), "list": lst})
    return lst


def _places_api(kind, parent):
    try:
        path = {"countries": "/api/Place/Countries", "states": "/api/Place/States/%s" % parent,
                "cities": "/api/Place/Cities/%s" % parent}[kind]
        data = _awqat(path)
    except Exception:  # noqa: BLE001
        return None
    if data is None:
        return None
    return [{"id": str(x["id"]), "name": x.get("name") or "", "en": x.get("name") or ""} for x in data]


def _fold(s):
    s = str(s or "").replace("ı", "i").replace("İ", "I").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z]", "", s)


def _find(lst, *names):
    want = [_fold(n) for n in names if n]
    for w in want:
        for x in lst:
            if w and w in (_fold(x["name"]), _fold(x.get("en"))):
                return x
    return None


def suggest():
    """Standort des Mac grob per IP bestimmen und auf Diyanet-Orte abbilden."""
    geo = {}
    try:
        g = get_json("https://ipapi.co/json/")
        geo = {"country": g.get("country_name"), "region": g.get("region"), "city": g.get("city")}
    except Exception:  # noqa: BLE001
        try:
            g = get_json("http://ip-api.com/json/?fields=country,regionName,city")
            geo = {"country": g.get("country"), "region": g.get("regionName"), "city": g.get("city")}
        except Exception:  # noqa: BLE001
            return {"ok": False, "error": "Standort per IP nicht ermittelbar"}
    res = {"ok": True, "geo": dict(geo)}
    alias = {"GERMANY": "ALMANYA", "TURKEY": "TURKIYE", "TURKIYE": "TURKIYE", "AUSTRIA": "AVUSTURYA",
             "NETHERLANDS": "HOLLANDA", "SWITZERLAND": "ISVICRE", "FRANCE": "FRANSA", "BELGIUM": "BELCIKA"}
    country = _find(places("countries"), geo.get("country"), alias.get(_fold(geo.get("country")), ""))
    if not country:
        return res
    res["country"] = country["id"]
    # IP-Dienste liefern englische Namen, Diyanet die einheimischen
    city_alias = {"COLOGNE": "KOLN", "MUNICH": "MUNCHEN", "NUREMBERG": "NURNBERG", "HANOVER": "HANNOVER",
                  "BRUNSWICK": "BRAUNSCHWEIG", "VIENNA": "WIEN", "ISTANBUL": "ISTANBUL"}
    geo["alias"] = city_alias.get(_fold(geo.get("city")), "")
    states = places("states", country["id"])
    state = _find(states, geo.get("city"), geo["alias"], geo.get("region"))
    if not state:
        return res
    res["state"] = state["id"]
    cities = places("cities", state["id"])
    city = _find(cities, geo.get("city"), geo["alias"], state["name"]) or (cities[0] if len(cities) == 1 else None)
    if city:
        res.update(city=city["id"], name=city["name"])
    return res


# ---------------------------------------------------------------- Routen
@bp.route("/api/prayer")
def api_prayer():
    place = request.args.get("place", "")
    if not place.isdigit():
        return jsonify({"ok": False, "error": "Kein Ort gewählt"}), 400
    return jsonify(times_for(place, force=request.args.get("refresh") == "1"))


@bp.route("/api/prayer/places")
def api_places():
    kind = request.args.get("kind", "countries")
    parent = request.args.get("parent", "")
    if kind not in ("countries", "states", "cities") or (kind != "countries" and not parent.isdigit()):
        return jsonify({"ok": False, "error": "Ungültige Anfrage"}), 400
    try:
        return jsonify({"ok": True, "list": places(kind, parent)})
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": "Ortsliste nicht erreichbar: %s" % e}), 502


@bp.route("/api/prayer/suggest")
def api_suggest():
    try:
        return jsonify(suggest())
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(e)})

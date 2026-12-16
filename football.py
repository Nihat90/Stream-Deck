"""Naechstes Spiel einer Fussballmannschaft fuer die Laufschrift unten am iPad.

Quellen (beide ohne Schluessel, Ergebnisse werden zusammengefuehrt):
  1. ESPN-Spielplan je Wettbewerb (Liga, Pokal, Europapokal), mit Stadion.
  2. Der Kalender von fixtur.es (ICS, alle Wettbewerbe inkl. Pokal und Super Kupa).
Pro Kalendertag zaehlt ein Spiel; ESPN hat Vorrang, fixtur.es ergaenzt, was fehlt.
Ergebnis wird in .cache/football/ zwischengespeichert (alle 3 Stunden neu), damit
die Leiste auch ohne Internet weiterlaeuft.

GET /api/football?team=432  ->  {"team": "Galatasaray", "games": [...], "stale": false}
Ein Spiel: {"at": ms seit 1970 (UTC), "home": "...", "away": "...", "league": "...",
            "venue": "...", "homeGame": true}
"""
import json
import os
import re
import threading
import time

from flask import Blueprint, jsonify, request

from prayer import get_json, http  # gleicher HTTP-Abruf (mit certifi) wie bei den Gebetszeiten

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, ".cache", "football")
ICS = "https://ics.fixtur.es/v2/%s.ics"
ICS_SLUGS = {"432": "galatasaray"}  # ESPN-Team-ID -> Name bei fixtur.es
ICS_TAGS = {"TC": "Türkiye Kupası", "SK": "Süper Kupa", "CL": "Champions League", "EL": "Europa League",
            "ECL": "Conference League", "CO": "Conference League", "UCL": "Champions League"}
URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/%s/teams/%s/schedule?fixture=true"
# Wettbewerbe, in denen Galatasaray spielen kann. Nicht passende liefern einfach nichts.
LEAGUES = ("tur.1", "tur.cup", "tur.super_cup", "uefa.champions", "uefa.europa", "uefa.europa.conf",
           "uefa.champions_qual", "uefa.europa_qual")
LEAGUE_NAMES = {"Turkish Super Lig": "Süper Lig", "Turkish Cup": "Türkiye Kupası",
                "UEFA Champions League": "Champions League", "UEFA Europa League": "Europa League",
                "UEFA Conference League": "Conference League", "UEFA Europa Conference League": "Conference League"}
MAX_AGE = 3 * 3600
RETRY_AFTER = 20 * 60

bp = Blueprint("football", __name__)
_lock = threading.Lock()
_last_try = {}


def _cache_file(team):
    os.makedirs(CACHE, exist_ok=True)
    return os.path.join(CACHE, "v2_" + re.sub(r"[^A-Za-z0-9_-]", "_", team) + ".json")


def _read(team):
    try:
        with open(_cache_file(team), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(team, data):
    path = _cache_file(team)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def _ms(iso):
    """'2026-12-19T16:00Z' oder mit Sekunden -> Millisekunden UTC."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?", iso or "")
    if not m:
        return None
    import calendar
    y, mo, d, h, mi, s = (int(x or 0) for x in m.groups())
    return calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)) * 1000


def parse(data, team_id):
    """Kommende Spiele aus einer ESPN-Antwort."""
    out = []
    team_name = ((data.get("team") or {}).get("displayName")) or ""
    for ev in data.get("events") or []:
        comp = (ev.get("competitions") or [{}])[0]
        status = ((comp.get("status") or {}).get("type") or {})
        if status.get("completed") or status.get("state") == "post":
            continue
        at = _ms(ev.get("date") or comp.get("date"))
        if not at:
            continue
        home = away = ""
        home_game = False
        for c in comp.get("competitors") or []:
            name = ((c.get("team") or {}).get("displayName")) or ""
            if c.get("homeAway") == "home":
                home = name
                home_game = str((c.get("team") or {}).get("id")) == str(team_id) or (c.get("id") == str(team_id))
            else:
                away = name
        league = ((ev.get("league") or {}).get("name")) or ((ev.get("season") or {}).get("displayName")) or ""
        out.append({"at": at, "home": home, "away": away, "homeGame": home_game,
                    "timeOpen": comp.get("timeValid") is False,
                    "league": LEAGUE_NAMES.get(league, league),
                    "venue": ((comp.get("venue") or {}).get("fullName")) or ""})
    return team_name, out


def parse_ics(text, team_name="Galatasaray"):
    """Kommende Spiele aus einem fixtur.es-Kalender. Gespielte haben '(2-1)' im Titel."""
    text = re.sub(r"\r?\n[ \t]", "", text)  # umgebrochene Zeilen zusammenfuegen
    out, now = [], time.time() * 1000
    for block in text.split("BEGIN:VEVENT")[1:]:
        summary, start, open_time = "", None, False
        for line in block.splitlines():
            key, _, val = line.partition(":")
            name = key.split(";")[0]
            if name == "SUMMARY":
                summary = val.replace("\\,", ",").strip()
            elif name == "DTSTART":
                m = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z?))?", val.strip())
                if m:
                    y, mo, d, h, mi = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
                    if h is None:  # nur Datum: Anstoss steht noch nicht fest
                        open_time, h, mi = True, "12", "00"
                    start = _ms("%s-%s-%sT%s:%s" % (y, mo, d, h, mi))
        m = re.match(r"^(.+?) - (.+?)(?: \[([^\]]+)\])?(?: \((\d+-\d+)[^)]*\))?\s*$", summary)
        if not m or not start or m.group(4) or start < now - 3 * 3600 * 1000:
            continue
        home, away, tag = m.group(1).strip(), m.group(2).strip(), m.group(3) or ""
        out.append({"at": start, "home": home, "away": away, "venue": "",
                    "homeGame": team_name.lower() in home.lower(),
                    "league": ICS_TAGS.get(tag, tag or "Süper Lig"), "timeOpen": open_time})
    return out


def _day(ms):
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def fetch(team):
    games, name, errors, sources = {}, "", [], []
    for lg in LEAGUES:
        try:
            n, lst = parse(get_json(URL % (lg, team), timeout=12), team)
        except Exception as e:  # noqa: BLE001 - Wettbewerb ohne das Team oder ESPN gerade weg
            errors.append("ESPN %s: %s" % (lg, e))
            continue
        name = name or n
        if lst and "espn" not in sources:
            sources.append("espn")
        for g in lst:
            games[_day(g["at"])] = g
    slug = ICS_SLUGS.get(str(team))
    if slug:
        try:
            for g in parse_ics(http(ICS % slug, timeout=15), name or slug):
                if _day(g["at"]) not in games:
                    games[_day(g["at"])] = g
                    if "fixtur.es" not in sources:
                        sources.append("fixtur.es")
        except Exception as e:  # noqa: BLE001
            errors.append("fixtur.es: %s" % e)
    lst = sorted(games.values(), key=lambda g: g["at"])
    if not lst and errors:
        raise RuntimeError("; ".join(errors[:3]))
    return {"team": name or "Galatasaray", "games": lst[:5], "fetched": int(time.time()), "sources": sources}


def get(team, force=False):
    with _lock:
        cached = _read(team)
        now = time.time()
        # leere Liste nur 20 Minuten behalten, damit neue Spiele schnell auftauchen
        fresh = cached and now - cached.get("fetched", 0) < (MAX_AGE if cached.get("games") else RETRY_AFTER)
        if fresh and not force:
            return cached, ""
        if not force and now - _last_try.get(team, 0) < RETRY_AFTER and cached:
            return cached, ""
        _last_try[team] = now
    try:
        data = fetch(team)
    except Exception as e:  # noqa: BLE001
        return cached, str(e)
    with _lock:
        _write(team, data)
    return data, ""


@bp.route("/api/football")
def api_football():
    team = re.sub(r"[^0-9]", "", request.args.get("team", "432")) or "432"
    data, err = get(team, force=request.args.get("refresh") == "1")
    if not data:
        return jsonify({"error": err or "keine Daten", "games": []}), 502
    now_ms = time.time() * 1000
    games = [g for g in data.get("games", []) if g["at"] > now_ms - 2 * 3600 * 1000]  # laufendes Spiel noch zeigen
    return jsonify({"team": data.get("team", ""), "games": games, "stale": bool(err), "error": err,
                    "sources": data.get("sources", [])})

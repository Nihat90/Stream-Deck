"""Naechstes Spiel einer Fussballmannschaft fuer die Laufschrift unten am iPad.

Quelle: die oeffentliche Spielplan-Schnittstelle von ESPN (ohne Schluessel). ESPN
fuehrt den Spielplan je Wettbewerb, daher fragt der Mac mehrere Wettbewerbe ab
(Liga, Pokal, Europapokal) und nimmt die kommenden Spiele aus allen zusammen.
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

from prayer import get_json  # gleicher HTTP-Abruf (mit certifi) wie bei den Gebetszeiten

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, ".cache", "football")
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
    return os.path.join(CACHE, re.sub(r"[^A-Za-z0-9_-]", "_", team) + ".json")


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
                    "league": LEAGUE_NAMES.get(league, league),
                    "venue": ((comp.get("venue") or {}).get("fullName")) or ""})
    return team_name, out


def fetch(team):
    games, name, errors = {}, "", []
    for lg in LEAGUES:
        try:
            n, lst = parse(get_json(URL % (lg, team), timeout=12), team)
        except Exception as e:  # noqa: BLE001 - Wettbewerb ohne das Team oder ESPN gerade weg
            errors.append("%s: %s" % (lg, e))
            continue
        name = name or n
        for g in lst:
            games[(g["at"], g["home"], g["away"])] = g
    lst = sorted(games.values(), key=lambda g: g["at"])
    if not lst and len(errors) == len(LEAGUES):
        raise RuntimeError(errors[0])
    return {"team": name, "games": lst[:5], "fetched": int(time.time())}


def get(team, force=False):
    with _lock:
        cached = _read(team)
        now = time.time()
        fresh = cached and now - cached.get("fetched", 0) < MAX_AGE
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
    return jsonify({"team": data.get("team", ""), "games": games, "stale": bool(err), "error": err})

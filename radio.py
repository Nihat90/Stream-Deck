"""Internetradio: Senderlisten aus dem freien Verzeichnis radio-browser.info.

Der Mac holt nur die Liste (Name, Logo, Stream-Adresse). Abgespielt wird der Sender
direkt auf dem iPad mit einem normalen <audio>-Element, ueber Bluetooth z. B. an der
Soundbar. Darum laeuft das Radio auch, wenn am Mac ein anderer Benutzer aktiv ist.
"""
import json
import threading
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MIRRORS = ["https://de1.api.radio-browser.info", "https://de2.api.radio-browser.info",
           "https://fi1.api.radio-browser.info", "https://at1.api.radio-browser.info"]
UA = "iPadStreamDeck/1.0 (+https://github.com/Nihat90/Stream-Deck)"
# Formate, die Safari 12 auf dem iPad sicher abspielt
PLAYABLE = {"MP3", "AAC", "AAC+", "HE-AAC", "AAC,H.264", "UNKNOWN", ""}
COUNTRIES = {"DE": "Deutschland", "TR": "Türkei"}


class RadioError(RuntimeError):
    pass


def _get(path, params, fetch=None):
    q = path + "?" + urlencode(params)
    if fetch:
        return fetch(q)
    last = None
    for base in MIRRORS:
        try:
            with urlopen(Request(base + q, headers={"User-Agent": UA}), timeout=8) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001 - naechsten Spiegel versuchen
            last = e
    raise RadioError("Senderverzeichnis nicht erreichbar (%s)" % last)


def clean(stations, limit=60):
    """Nur abspielbare Sender, doppelte Namen raus, kompaktes Format fuers iPad."""
    out, seen = [], set()
    for s in stations or []:
        url = (s.get("url_resolved") or s.get("url") or "").strip()
        codec = (s.get("codec") or "").upper()
        name = " ".join((s.get("name") or "").split())
        if not url.startswith(("http://", "https://")) or not name:
            continue
        if codec not in PLAYABLE and not s.get("hls"):
            continue
        if url.lower().split("?")[0].endswith((".pls", ".m3u")):  # Playlisten kann <audio> nicht
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        logo = (s.get("favicon") or "").strip()
        out.append({"id": s.get("stationuuid") or url, "name": name[:60], "url": url,
                    "logo": logo if logo.startswith(("http://", "https://")) else "",
                    "info": " · ".join(x for x in [(s.get("tags") or "").split(",")[0].strip(),
                                                   ("%d kbit/s" % s["bitrate"]) if s.get("bitrate") else ""] if x)})
        if len(out) >= limit:
            break
    return out


class Radio:
    def __init__(self, fetch=None):
        self._fetch = fetch
        self._cache = {}
        self._lock = threading.Lock()

    def _cached(self, key, loader, ttl=3600):
        with self._lock:
            hit = self._cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        data = loader()
        with self._lock:
            self._cache[key] = (time.time(), data)
        return data

    def country(self, code):
        code = (code or "").upper()[:2]
        if not code.isalpha():
            raise RadioError("Unbekanntes Land")
        return self._cached("c:" + code, lambda: clean(_get("/json/stations/search", {
            "countrycode": code, "hidebroken": "true", "order": "clickcount", "reverse": "true",
            "limit": 120}, self._fetch)))

    def search(self, query):
        q = (query or "").strip()[:80]
        if not q:
            return []
        return self._cached("s:" + q.lower(), lambda: clean(_get("/json/stations/search", {
            "name": q, "hidebroken": "true", "order": "clickcount", "reverse": "true",
            "limit": 100}, self._fetch)), ttl=600)

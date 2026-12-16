"""YouTube Music auf dem Fernseher abspielen (YouTube-App, z. B. Samsung Smart TV).

Der Mac koppelt sich einmalig mit der YouTube-App auf dem Fernseher, wie ein Handy beim
"Auf TV streamen" (YouTube "Lounge"-Schnittstelle, Bibliothek pyytlounge). Danach startet
der Server Songs und Playlists direkt auf dem Fernseher und steuert Play/Pause/Weiter.
Der Ton laeuft ueber den Fernseher (z. B. per HDMI ARC zur Soundbar) und ist damit
unabhaengig davon, welcher Benutzer am Mac angemeldet ist.

Kopplung: In der YouTube-App auf dem Fernseher Einstellungen > "Mit TV-Code verknuepfen",
den angezeigten Code auf dem iPad eingeben. Die Zugangsdaten liegen danach in tv.json.
"""
import asyncio
import json
import os
import re
import threading
import time
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

try:
    from pyytlounge import EventListener, YtLoungeApi
    from pyytlounge.models import State
except ImportError:  # ohne Bibliothek: Funktion einfach nicht verfuegbar
    YtLoungeApi = None
    EventListener = object
    State = None

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


class TvError(RuntimeError):
    pass


def split_url(url):
    """watch-Adresse -> (videoId, listId)."""
    q = parse_qs(urlparse(url).query)
    return (q.get("v") or [""])[0], (q.get("list") or [""])[0]


def first_video_of(list_id, fetch=None):
    """Erstes Video einer oeffentlichen Playlist (die TV-App braucht eine Start-Video-ID)."""
    fetch = fetch or _fetch
    html = fetch("https://www.youtube.com/playlist?list=" + quote(list_id))
    m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
    if not m:
        html = fetch("https://www.youtube.com/watch?list=" + quote(list_id))
        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', html)
    return m.group(1) if m else None


def _fetch(url):
    req = Request(url, headers={"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9",
                                "Cookie": "CONSENT=YES+1; SOCS=CAI"})
    with urlopen(req, timeout=10) as r:
        return r.read().decode("utf-8", "replace")


def video_info(video_id, fetch=None):
    """Titel und Kanal ueber oEmbed (ohne Anmeldung)."""
    fetch = fetch or _fetch
    try:
        d = json.loads(fetch("https://www.youtube.com/oembed?format=json&url=" +
                             quote("https://www.youtube.com/watch?v=" + video_id)))
        artist = re.sub(r"\s*-\s*Topic$", "", d.get("author_name") or "")
        return {"title": d.get("title") or "", "artist": artist}
    except Exception:  # noqa: BLE001
        return {"title": "", "artist": ""}


class _Listener(EventListener):
    def __init__(self, tv):
        super().__init__()
        self.tv = tv

    async def playback_state_changed(self, event):
        self.tv._update(state=event.state, pos=event.current_time, len=event.duration)

    async def now_playing_changed(self, event):
        self.tv._update(video=event.video_id, state=event.state,
                        pos=event.current_time, len=event.duration)

    async def disconnected(self, event):
        self.tv._update(connected=False)


class TvYouTube:
    def __init__(self, base_dir, log=print):
        self.file = os.path.join(base_dir, "tv.json")
        self.log = log
        self.now = {"video": None, "state": None, "pos": 0.0, "len": 0.0, "at": 0.0}
        self._info = {}
        self._loop = None
        self._api = None
        self._sub = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ Grundlagen
    def available(self):
        return YtLoungeApi is not None

    def paired(self):
        return os.path.isfile(self.file)

    def _run(self, coro, timeout=20):
        if not self.available():
            raise TvError("Die Bibliothek pyytlounge fehlt. Bitte start.command neu starten.")
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._loop.run_forever, daemon=True).start()
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    async def _ensure_api(self):
        if self._api is None:
            self._api = YtLoungeApi("iPad Stream Deck", _Listener(self))
            await self._api.__aenter__()
            if self.paired():
                with open(self.file, encoding="utf-8") as f:
                    self._api.load_auth_state(json.load(f).get("auth") or {})
        return self._api

    def _save(self, name):
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump({"auth": self._api.store_auth_state(), "name": name}, f)

    def screen_name(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                return json.load(f).get("name") or "Fernseher"
        except (OSError, ValueError):
            return ""

    # ------------------------------------------------------------ Verbinden
    def pair(self, code):
        code = re.sub(r"\D", "", str(code or ""))
        if len(code) < 8:
            raise TvError("Bitte den Code aus der YouTube-App am Fernseher eingeben (12 Ziffern).")

        async def go():
            api = await self._ensure_api()
            if not await api.pair(code):
                raise TvError("Kopplung fehlgeschlagen. Stimmt der Code?")
            self._save(api.screen_name or "Fernseher")
            await self._connect()
            return api.screen_name or "Fernseher"
        name = self._run(go())
        self.log("Fernseher gekoppelt:", name)
        return name

    def unpair(self):
        try:
            os.remove(self.file)
        except OSError:
            pass
        self._api = None

    async def _connect(self):
        api = await self._ensure_api()
        if not api.paired():
            raise TvError("Noch kein Fernseher gekoppelt.")
        if api.connected():
            return api
        if not api.linked():
            await api.refresh_auth()
        try:
            ok = await api.connect()
        except Exception:  # noqa: BLE001 - Token abgelaufen: einmal erneuern
            await api.refresh_auth()
            ok = await api.connect()
        if not ok:
            raise TvError("Der Fernseher ist nicht erreichbar. Ist er an und die YouTube-App offen?")
        self._save(self.screen_name() or api.screen_name or "Fernseher")
        if self._sub is None or self._sub.done():
            self._sub = asyncio.ensure_future(api.subscribe())
        return api

    # ------------------------------------------------------------ Aktionen
    def play(self, url, fetch=None):
        vid, lid = split_url(url)
        if lid and not vid:
            if lid in ("LM",) or lid.startswith("LL"):
                raise TvError("Deine Lieblingssongs sind privat und lassen sich nicht direkt auf dem "
                              "Fernseher starten. Wähle eine Playlist oder suche einen Song.")
            vid = first_video_of(lid, fetch)
            if not vid:
                raise TvError("Diese Playlist ist nicht öffentlich und lässt sich nicht auf dem Fernseher starten.")
        if not vid:
            raise TvError("Auf dem Fernseher lassen sich nur Songs und Playlists abspielen.")
        params = {"videoId": vid, "currentTime": "0"}
        if lid:
            params.update(listId=lid, currentIndex="0")

        async def go():
            api = await self._connect()
            return await api._command("setPlaylist", params)  # noqa: SLF001 - Playlist braucht listId
        if not self._run(go()):
            raise TvError("Der Fernseher hat den Befehl abgelehnt.")
        self._update(video=vid, state=None, pos=0, len=0)

    def control(self, cmd):
        async def go():
            api = await self._connect()
            if cmd == "playpause":
                return await (api.pause() if self.playing() else api.play())
            if cmd == "pause":
                return await api.pause()
            if cmd == "next":
                return await api.next()
            if cmd == "previous":
                return await api.previous()
            raise TvError("Fernseher: playpause, next, previous oder pause")
        self._run(go())

    # ------------------------------------------------------------ Zustand
    def _update(self, connected=None, video=None, state=None, pos=None, len=None):  # noqa: A002
        n = self.now
        if video:
            n["video"] = video
        if state is not None:
            n["state"] = state
        if pos is not None:
            n["pos"] = float(pos or 0)
            n["at"] = time.time()
        if len is not None:
            n["len"] = float(len or 0)

    def playing(self):
        return State is not None and self.now.get("state") == State.Playing

    def status(self, fetch=None):
        """Song-Infos im Format der Live-Werte oder None."""
        vid = self.now.get("video")
        if not vid:
            return None
        if vid not in self._info:
            self._info[vid] = video_info(vid, fetch)
        info = self._info[vid]
        pos = self.now["pos"] + ((time.time() - self.now["at"]) if self.playing() and self.now["at"] else 0)
        length = self.now["len"]
        return {"playing": self.playing(), "title": info["title"] or "YouTube auf dem Fernseher",
                "artist": info["artist"] or self.screen_name(), "pos": int(min(pos, length or pos)),
                "len": int(length), "art": "https://i.ytimg.com/vi/%s/hqdefault.jpg" % vid}

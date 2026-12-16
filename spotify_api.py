"""Spotify Web API (optional): liest deine Playlists fuer die Spotify-Seite.

Abspielen und der aktuelle Song laufen weiter ueber AppleScript mit der Spotify-App.
Nur die Playlist-Liste braucht die Web API, und dafuer eine eigene, kostenlose
Spotify-Developer-App (Client-ID). Ohne Client-ID bleibt alles hier ausgeschaltet.

Anmeldung: Authorization Code mit PKCE (kein Client-Secret noetig). Spotify erlaubt
fuer lokale Apps nur die Rueckleitung auf http://127.0.0.1:<Port>/..., deshalb laeuft
die Anmeldung im Browser auf dem Mac, nicht auf dem iPad.
"""
import base64
import hashlib
import json
import os
import secrets
import ssl
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "playlist-read-private playlist-read-collaborative"
CACHE_SECONDS = 300
MAX_PLAYLISTS = 200


def _ssl_context():
    # Python von python.org bringt auf dem Mac keine Zertifikate mit; certifi hilft.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


class SpotifyError(Exception):
    pass


class SpotifyWeb:
    def __init__(self, base_dir, port, log=print):
        self.cfg_file = os.path.join(base_dir, "spotify.json")
        self.token_file = os.path.join(base_dir, ".spotify_token.json")
        self.port = port
        self.log = log
        self.lock = threading.Lock()
        self.pending = {}        # state -> (code_verifier, zeit)
        self.cache = None        # (zeit, playlists)
        self.user = None
        self.ctx = _ssl_context()

    # ------------------------------------------------------------ Einstellungen
    def client_id(self):
        cid = os.environ.get("STREAMDECK_SPOTIFY_CLIENT_ID", "").strip()
        if cid:
            return cid
        try:
            with open(self.cfg_file, encoding="utf-8") as f:
                return str(json.load(f).get("client_id", "")).strip()
        except (OSError, ValueError, AttributeError):
            return ""

    def redirect_uri(self):
        return "http://127.0.0.1:%d/api/spotify/callback" % self.port

    def _token(self):
        try:
            with open(self.token_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _save_token(self, tok):
        tmp = self.token_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(tok, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.token_file)

    def status(self):
        configured = bool(self.client_id())
        connected = configured and bool((self._token() or {}).get("refresh_token"))
        return {"configured": configured, "connected": connected, "user": self.user if connected else None,
                "redirect": self.redirect_uri()}

    # ------------------------------------------------------------ Anmeldung
    def login_url(self):
        cid = self.client_id()
        if not cid:
            raise SpotifyError("Keine Client-ID eingetragen (spotify.json)")
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state = secrets.token_urlsafe(16)
        with self.lock:
            now = time.time()
            self.pending = {k: v for k, v in self.pending.items() if now - v[1] < 900}
            self.pending[state] = (verifier, now)
        return AUTH_URL + "?" + urlencode({
            "client_id": cid, "response_type": "code", "redirect_uri": self.redirect_uri(),
            "code_challenge_method": "S256", "code_challenge": challenge, "state": state, "scope": SCOPES})

    def callback(self, code, state):
        with self.lock:
            entry = self.pending.pop(state or "", None)
        if not entry:
            raise SpotifyError("Anmeldung abgelaufen. Bitte noch einmal auf 'Mit Spotify verbinden' tippen.")
        tok = self._post_token({"grant_type": "authorization_code", "code": code,
                                "redirect_uri": self.redirect_uri(), "client_id": self.client_id(),
                                "code_verifier": entry[0]})
        self._save_token(tok)
        self.cache = None
        try:
            self.user = self.get("/me").get("display_name")
        except SpotifyError:
            pass

    def logout(self):
        try:
            os.remove(self.token_file)
        except OSError:
            pass
        self.cache = None
        self.user = None

    def _post_token(self, form):
        req = Request(TOKEN_URL, data=urlencode(form).encode(),
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urlopen(req, timeout=15, context=self.ctx) as r:
                data = json.loads(r.read().decode())
        except HTTPError as e:
            raise SpotifyError("Spotify-Anmeldung fehlgeschlagen (%s): %s" % (e.code, e.read().decode(errors="replace")[:200]))
        except URLError as e:
            raise SpotifyError("Spotify nicht erreichbar: %s" % e.reason)
        data["expires_at"] = time.time() + int(data.get("expires_in", 3600)) - 60
        return data

    def _access_token(self):
        tok = self._token()
        if not tok or not tok.get("refresh_token"):
            raise SpotifyError("Nicht mit Spotify verbunden")
        if time.time() < tok.get("expires_at", 0):
            return tok["access_token"]
        new = self._post_token({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                "client_id": self.client_id()})
        if not new.get("refresh_token"):
            new["refresh_token"] = tok["refresh_token"]
        self._save_token(new)
        return new["access_token"]

    # ------------------------------------------------------------ Daten
    def get(self, path):
        url = path if path.startswith("http") else API + path
        req = Request(url, headers={"Authorization": "Bearer " + self._access_token()})
        try:
            with urlopen(req, timeout=15, context=self.ctx) as r:
                return json.loads(r.read().decode())
        except HTTPError as e:
            if e.code == 401:
                tok = self._token() or {}
                tok["expires_at"] = 0
                self._save_token(tok)
                raise SpotifyError("Spotify-Anmeldung abgelaufen, bitte erneut versuchen")
            if e.code == 403:
                raise SpotifyError("Spotify verweigert den Zugriff (403). Für Developer-Apps braucht der "
                                   "Besitzer Spotify Premium, und dein Konto muss in der App unter "
                                   "'User Management' eingetragen sein.")
            raise SpotifyError("Spotify-Fehler %s" % e.code)
        except URLError as e:
            raise SpotifyError("Spotify nicht erreichbar: %s" % e.reason)

    def playlists(self, force=False):
        cached = self.cache
        if cached and not force and time.time() - cached[0] < CACHE_SECONDS:
            return cached[1]
        out, url = [], "/me/playlists?limit=50"
        while url and len(out) < MAX_PLAYLISTS:
            page = self.get(url)
            for p in page.get("items") or []:
                if not p or not p.get("uri"):
                    continue
                imgs = p.get("images") or []
                # Kleinstes Bild ab 160 px reicht fuers iPad und laedt schnell
                img = None
                for im in sorted(imgs, key=lambda i: i.get("width") or 640):
                    img = im.get("url")
                    if (im.get("width") or 640) >= 160:
                        break
                # Feb. 2026: Spotify hat "tracks" in "items" umbenannt
                count = (p.get("items") or p.get("tracks") or {}).get("total")
                out.append({"id": p.get("id"), "name": p.get("name") or "", "uri": p["uri"], "image": img,
                            "count": count, "owner": (p.get("owner") or {}).get("display_name") or ""})
            url = page.get("next")
        if self.user is None:
            try:
                self.user = self.get("/me").get("display_name")
            except SpotifyError:
                pass
        self.cache = (time.time(), out)
        return out

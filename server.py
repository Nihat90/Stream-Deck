#!/usr/bin/env python3
"""iPad Stream Deck: kleiner Server fuer macOS.

Startet einen Webserver im WLAN, liefert die iPad-Oberflaeche aus (Ordner public/),
speichert die Kacheln in config.json, fuehrt Aktionen auf dem Mac aus und schickt
Live-Werte (CPU, Lautstaerke, Spotify/YouTube Music) per WebSocket an das iPad.
"""
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from html import escape as html_escape
from urllib.parse import quote

from flask import Flask, abort, g, jsonify, redirect, request, send_file, send_from_directory
from flask_sock import Sock

import football
import prayer
import security
from audio_output import AudioOutput
from photos_library import PhotosLibrary
from spotify_api import SpotifyError, SpotifyWeb
from player import Player
from radio import Radio, RadioError
from tv import TvError, TvYouTube
from ytmusic import NoTab, YouTubeMusic, normalize_url, search_direct

BASE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(BASE, "public")
CONFIG_FILE = os.path.join(BASE, "config.json")
DEFAULT_CONFIG_FILE = os.path.join(BASE, "default_config.json")
CACHE_DIR = os.path.join(BASE, ".cache", "photos")
PORT = int(os.environ.get("STREAMDECK_PORT", "8080"))
HOME = os.path.expanduser("~")
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".tif", ".tiff", ".webp")
DEFAULT_PHOTO_FOLDER = "~/Pictures/StreamDeck"

LIBRARY_CACHE = os.path.join(BASE, ".cache", "library")
PAIRING_FILE = os.path.join(BASE, "pairing.json")  # gekoppelte Geraete (nur Hashes der Tokens)

app = Flask(__name__, static_folder=None)
sock = Sock(app)
app.register_blueprint(prayer.bp)  # Gebetszeiten: /api/prayer...
app.register_blueprint(football.bp)  # Laufschrift naechstes Spiel: /api/football
lock = threading.Lock()
clients = set()        # offene WebSocket-Verbindungen
idle_clients = set()   # davon im Ruhemodus (schwarzer Bildschirm) oder im Hintergrund
poll_wake = threading.Event()  # weckt die Live-Abfrage sofort (neues iPad, Aufwachen)
xhr_seen = {"at": 0.0}  # letzte Abfrage per XHR (Rueckfall ohne WebSocket)
state = {"volume": 0, "muted": False, "cpu": 0, "playing": False,
         "title": "", "artist": "", "pos": 0, "len": 0, "spotify": False, "art": "", "shuffle": False,
         "source": "spotify", "output": ""}


# ---------------------------------------------------------------- Hilfen
def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def osascript(script, timeout=5):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript-Fehler")
    return r.stdout.strip()


player = Player(BASE, log)
tv = TvYouTube(BASE, log)


def ytm_target():
    """Wo YouTube Music laeuft: "mac" (Browser/Player) oder "tv" (YouTube-App am Fernseher)."""
    return (load_config().get("settings") or {}).get("ytmTarget", "mac")
ytm = YouTubeMusic(osascript, log, player=player,
                   player_mode=lambda: (load_config().get("settings") or {}).get("ytmPlayer", "browser"))
audio = AudioOutput()


def as_str(s):
    """Text sicher in ein AppleScript-String-Literal packen."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 9))  # es wird nichts gesendet
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------------------------------------------------------- Konfiguration
_cfg_cache = {"key": None, "cfg": None}


def load_config():
    """Liest config.json nur neu, wenn sich die Datei geaendert hat (wird oft gebraucht)."""
    for path in (CONFIG_FILE, DEFAULT_CONFIG_FILE):
        try:
            st = os.stat(path)
            key = (path, st.st_mtime_ns, st.st_size)
            if _cfg_cache["key"] == key:
                return copy.deepcopy(_cfg_cache["cfg"])
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict) and isinstance(cfg.get("tiles"), list):
                _cfg_cache.update(key=key, cfg=copy.deepcopy(cfg))
                return cfg
        except (OSError, ValueError):
            continue
    return {"version": 1, "settings": {"columns": 5, "columnsPortrait": 4}, "tiles": []}


BACKUP_LAYOUT_FILE = os.path.join(BASE, "config.vor-neuem-layout.json")


def layout_version(cfg):
    try:
        return int((cfg.get("settings") or {}).get("layoutVersion") or 1)
    except (TypeError, ValueError, AttributeError):
        return 1


def save_config(cfg):
    if not isinstance(cfg, dict) or not isinstance(cfg.get("tiles"), list):
        raise ValueError("Ungueltige Konfiguration")
    # Das iPad baut alte Konfigurationen einmalig auf das neue Layout um. Vorher die
    # bisherige config.json sichern (nur einmal, eine vorhandene Sicherung bleibt).
    if os.path.exists(CONFIG_FILE) and not os.path.exists(BACKUP_LAYOUT_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                old = json.load(f)
            if layout_version(old) < 2 <= layout_version(cfg):
                shutil.copyfile(CONFIG_FILE, BACKUP_LAYOUT_FILE)
                log("Sicherung vor dem neuen Layout:", BACKUP_LAYOUT_FILE)
        except (OSError, ValueError) as e:
            log("Sicherung fehlgeschlagen:", e)
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_FILE)  # atomar, keine halbe Datei bei Absturz


# ---------------------------------------------------------------- Aktionen
KEYCODES = {"space": 49, "return": 36, "enter": 36, "tab": 48, "esc": 53, "escape": 53,
            "left": 123, "right": 124, "down": 125, "up": 126, "delete": 51,
            "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
            "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111}
MODS = {"cmd": "command down", "command": "command down", "shift": "shift down",
        "alt": "option down", "opt": "option down", "option": "option down",
        "ctrl": "control down", "control": "control down"}


def shortcut_script(value):
    mods, key = [], ""
    for p in str(value).lower().split("+"):
        p = p.strip()
        if p in MODS:
            mods.append(MODS[p])
        elif p:
            key = p
    if not key:
        raise ValueError("Keine Taste angegeben")
    press = "key code %d" % KEYCODES[key] if key in KEYCODES else "keystroke " + as_str(key)
    using = " using {%s}" % ", ".join(mods) if mods else ""
    return 'tell application "System Events" to ' + press + using


def run_action(action):
    t = (action or {}).get("type")
    v = str((action or {}).get("value") or "").strip()
    if t == "shortcut":
        osascript(shortcut_script(v))
    elif t == "open_app":
        r = subprocess.run(["open", "-a", v], capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            raise RuntimeError("App nicht gefunden: " + v)
    elif t == "open_url":
        if "://" not in v:
            v = "https://" + v
        subprocess.run(["open", v], check=True, timeout=10)
    elif t == "volume":
        if v == "mute":
            osascript("set volume output muted not (output muted of (get volume settings))")
        elif v in ("up", "down"):
            step = 6 if v == "up" else -6
            osascript("set volume output muted false\n"
                      "set volume output volume ((output volume of (get volume settings)) + (%d))" % step)
        elif v.isdigit():
            osascript("set volume output volume %d" % max(0, min(100, int(v))))
        else:
            raise ValueError("Lautstaerke: up, down, mute oder 0-100")
    elif t == "media":
        cmd = {"playpause": "playpause", "next": "next track", "previous": "previous track",
               "shuffle": "set shuffling to not shuffling"}.get(v)
        if not cmd:
            raise ValueError("Medien: playpause, next, previous oder shuffle")
        with lock:
            src = state.get("source")
        if src == "tv" and v != "shuffle":
            tv.control(v)  # YouTube auf dem Fernseher
        elif src == "ytmusic" and v != "shuffle":
            ytm.control(v)  # YouTube Music im Browser ist gerade der Player
        else:
            osascript('tell application "Spotify" to ' + cmd)
    elif t == "spotify_play":
        ytm.pause_quietly()
        if tv.paired() and tv.playing():
            try:
                tv.control("pause")
            except Exception:  # noqa: BLE001
                pass
        music_output()
        osascript('tell application "Spotify" to play track ' + as_str(spotify_uri(v)), timeout=15)
        with lock:
            state["source"] = "spotify"
    elif t == "ytmusic":
        # Spotify anhalten, damit nicht zwei Sachen gleichzeitig laufen
        try:
            osascript('if application "Spotify" is running then tell application "Spotify" to pause')
        except Exception:  # noqa: BLE001
            pass
        if ytm_target() == "tv":
            tv.play(normalize_url(v))
            with lock:
                state["source"] = "tv"
        else:
            music_output()
            ytm.play(v)
            with lock:
                state["source"] = "ytmusic"
    elif t == "audio_output":
        name = audio.set(v)
        with lock:
            state["output"] = name
    elif t == "shell":
        # Laeuft im Hintergrund, damit lange Befehle das iPad nicht blockieren.
        subprocess.Popen(["/bin/zsh", "-lc", v], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    elif t == "applescript":
        osascript(v, timeout=30)
    else:
        raise ValueError("Unbekannte Aktion: %s" % t)
    poll_state()  # Anzeige sofort aktualisieren


def music_output():
    """Musik automatisch auf die Soundbar legen (Einstellung settings.musicOutput:
    "auto" = Standard, "off" = nicht umschalten). Laeuft im Hintergrund, weil das
    Verbinden per Bluetooth einige Sekunden dauern kann; der Ton wandert dann mit."""
    mode = (load_config().get("settings") or {}).get("musicOutput", "auto")
    if mode == "off":
        return

    def switch():
        try:
            if "soundbar" in audio.current().lower():
                return
            name = audio.set("Soundbar")
            with lock:
                state["output"] = name
            log("Ton auf", name)
        except Exception as e:  # noqa: BLE001 - Musik laeuft dann eben am Mac
            log("Soundbar:", e)
    threading.Thread(target=switch, daemon=True).start()


def spotify_uri(v):
    """spotify:playlist:ID oder https://open.spotify.com/playlist/ID?si=... -> spotify:playlist:ID"""
    m = re.match(r"^(?:spotify:|https?://open\.spotify\.com/(?:intl-[a-z]+/)?)"
                 r"(playlist|album|track|artist|show|episode)[:/]([A-Za-z0-9]+)", v.strip())
    if not m:
        raise ValueError("Spotify-Link oder -URI erwartet, z. B. spotify:playlist:37i9dQZF1DXcBWIGoYBM5M")
    return "spotify:%s:%s" % (m.group(1), m.group(2))


SCRIPT_ONLY_ON_MAC = ("Terminal-Befehle und AppleScripts lassen sich aus Sicherheitsgründen nur am Mac "
                      "anlegen und ändern: dort im Browser http://localhost:%d öffnen." % PORT)


def handle_run(msg, local=False):
    action = msg.get("action") or {}
    label = msg.get("label") or ""
    if not isinstance(action, dict):
        action = {}
    if not local and not security.allowed_to_run(action, load_config()):
        log("ABGELEHNT", label, action, "(nicht in der gespeicherten Konfiguration)")
        return {"type": "result", "ok": False, "label": label, "error": SCRIPT_ONLY_ON_MAC}
    try:
        run_action(action)
        log("OK  ", label, action)
        return {"type": "result", "ok": True, "label": label}
    except Exception as e:  # noqa: BLE001 - Fehler gehen als Meldung ans iPad
        log("FEHLER", label, action, e)
        return {"type": "result", "ok": False, "label": label, "error": str(e)}


# ---------------------------------------------------------------- Live-Werte
SPOTIFY_SCRIPT = '''
if application "Spotify" is running then
  tell application "Spotify"
    set s to (player state as string)
    if s is "stopped" then return "stopped"
    set t to current track
    set art to ""
    try
      set art to artwork url of t
    end try
    return s & tab & (name of t) & tab & (artist of t) & tab & (player position as integer) & tab & ((duration of t) div 1000) & tab & art & tab & (shuffling as string)
  end tell
end if
return "off"
'''


def read_cpu():
    r = subprocess.run(["ps", "-A", "-o", "%cpu="], capture_output=True, text=True, timeout=5)
    total = sum(float(x) for x in r.stdout.split() if x.replace(".", "", 1).isdigit())
    return round(min(100.0, total / (os.cpu_count() or 1)), 1)


# Sparsam abfragen: Jede Abfrage startet kleine Programme (osascript, ps, SwitchAudioSource).
# Frueher lief das alle 2 Sekunden rund um die Uhr, auch nachts ohne iPad, und hielt den Mac warm.
POLL_PLAYING = 3   # Sekunden, solange Musik laeuft (die Songzeit zaehlt das iPad selbst weiter)
POLL_QUIET = 8     # Sekunden, wenn nichts laeuft
SLOW_EVERY = 30    # Tonausgang nur alle 30 Sekunden pruefen (nach einem Umschalten sofort)
_slow = {"at": 0.0}


def wants_cpu():
    """CPU nur messen, wenn es eine CPU-Kachel gibt."""
    return any(t.get("source") == "cpu" for t in load_config().get("tiles", []) if isinstance(t, dict))


def poll_state():
    new = {}
    slow = time.time() - _slow["at"] >= SLOW_EVERY
    if slow:
        _slow["at"] = time.time()
    if wants_cpu():
        try:
            new["cpu"] = read_cpu()
        except Exception:
            pass
    try:
        vol, muted = osascript("set v to get volume settings\n"
                               "return ((output volume of v) as string) & \",\" & ((output muted of v) as string)").split(",")
        new["volume"] = int(vol) if vol.isdigit() else 0
        new["muted"] = muted.strip() == "true"
    except Exception:
        pass
    try:
        out = osascript(SPOTIFY_SCRIPT)
        if out in ("off", "stopped"):
            new.update(spotify=out != "off", playing=False, pos=0, len=0, artist="Spotify", art="",
                       title="Gestoppt" if out == "stopped" else "Nicht geöffnet")
        else:
            s, title, artist, pos, length, art, shuffle = (out.split("\t") + ["", ""])[:7]
            new.update(spotify=True, playing=s == "playing", title=title, artist=artist,
                       pos=int(pos or 0), len=int(length or 0),
                       art=art if art.startswith("https://") else "", shuffle=shuffle == "true")
    except Exception:
        pass
    # YouTube Music zeigen, wenn Spotify nicht spielt und im Browser ein YouTube-Music-Tab offen ist.
    # Ist beides pausiert, bleibt der Player aktiv, der zuletzt gespielt hat.
    with lock:
        prev = state.get("source")
    on_tv = ytm_target() == "tv" and tv.paired()
    yt = None if new.get("playing") else (tv.status() if on_tv else ytm.status())
    src = "tv" if on_tv else "ytmusic"
    if yt and (yt["playing"] or prev == src):
        new.update(yt)
        new["source"] = src
    else:
        new["source"] = "spotify"
    try:
        # Aendert sich die Oberflaeche (git pull), laden iPads sie selbst neu
        new["build"] = "%d-%d" % (os.path.getmtime(os.path.join(PUBLIC, "index.html")),
                                  os.path.getmtime(os.path.join(PUBLIC, "backend.js")))
    except OSError:
        pass
    if slow:
        try:
            new["output"] = audio.current()
        except Exception:
            pass
    with lock:
        state.update(new)
        snapshot = dict(state)
    broadcast({"type": "state", "state": snapshot})
    return snapshot


def broadcast(msg):
    data = json.dumps(msg, ensure_ascii=False)
    for ws in list(clients):
        try:
            ws.send(data)
        except Exception:
            clients.discard(ws)


def active_clients():
    """Schaut gerade ein iPad hin? (verbunden und nicht im Ruhemodus)"""
    return bool(clients - idle_clients) or time.time() - xhr_seen["at"] < 15


def state_loop():
    """Fragt Lautstaerke, Song usw. nur ab, solange ein iPad wach ist. Schlaeft das iPad
    (Ruhemodus) oder ist keins verbunden, macht der Server gar nichts, bis es aufwacht."""
    paused = False
    while True:
        if not active_clients():
            if not paused:
                log("Kein iPad wach: Live-Abfrage pausiert.")
                paused = True
            poll_wake.wait()
            poll_wake.clear()
            continue
        if paused:
            log("iPad wach: Live-Abfrage laeuft wieder.")
            paused = False
        snap = {}
        try:
            snap = poll_state()
        except Exception as e:  # noqa: BLE001
            log("Live-Werte:", e)
        poll_wake.wait(POLL_PLAYING if snap.get("playing") else POLL_QUIET)
        poll_wake.clear()


# Eigener YouTube-Music-Player (Chrome): laeuft ungedrosselt und kostet viel Strom.
# Nach PLAYER_IDLE_MIN Minuten ohne Musik wird er geschlossen; beim naechsten Abspielen
# startet er von selbst wieder (die Anmeldung bleibt erhalten).
PLAYER_IDLE_MIN = 20
JS_VIDEO_PLAYING = "(function(){var v=document.querySelector('video');return v&&!v.paused?'1':'0'})()"


def player_watch():
    last_play = time.time()
    while True:
        time.sleep(60)
        try:
            if not player.running():
                last_play = time.time()
                continue
            if not ytm.use_player():
                # Auf "Browser" umgestellt: eigenes Chrome-Fenster nicht weiterlaufen lassen.
                player.stop()
                continue
            try:
                playing = player.eval(JS_VIDEO_PLAYING, timeout=5) == "1"
            except Exception:  # noqa: BLE001 - keine YouTube-Music-Seite offen
                playing = False
            if playing:
                last_play = time.time()
            elif time.time() - last_play > PLAYER_IDLE_MIN * 60:
                player.stop()
                last_play = time.time()
                log("YouTube-Music-Player nach %d Min. ohne Musik geschlossen (spart Strom)." % PLAYER_IDLE_MIN)
        except Exception as e:  # noqa: BLE001
            log("Player-Pruefung:", e)


# ---------------------------------------------------------------- Fotos
def photo_folder(folder):
    path = os.path.realpath(os.path.expanduser(folder or DEFAULT_PHOTO_FOLDER))
    if not (path == HOME or path.startswith(HOME + os.sep)):
        abort(403, "Nur Ordner im eigenen Benutzerordner sind erlaubt")
    return path


def scaled_photo(src, width):
    st = os.stat(src)
    key = hashlib.sha1(("%s|%d|%d" % (src, st.st_mtime_ns, width)).encode()).hexdigest()
    out = os.path.join(CACHE_DIR, key + ".jpg")
    if not os.path.exists(out):
        os.makedirs(CACHE_DIR, exist_ok=True)
        # sips ist auf jedem Mac vorhanden, wandelt auch HEIC in JPEG um.
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "80",
                        "-Z", str(width), src, "--out", out],
                       capture_output=True, check=True, timeout=60)
    return out


library = PhotosLibrary(LIBRARY_CACHE, log=log)
spotify = SpotifyWeb(BASE, PORT, log=log)


# ---------------------------------------------------------------- Routen
@app.after_request
def no_cache(resp):
    if request.path.startswith("/api/") and not request.path.startswith("/api/photo"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- Schutz (siehe security.py)
pairing = security.Pairing(PAIRING_FILE, log=log)
_own_ips = {"at": 0.0, "ips": set()}
PUBLIC_API = ("/api/pair", "/api/pair/status")


def is_local(addr):
    """Anfrage kommt vom Mac selbst (localhost oder seine eigene WLAN-Adresse)."""
    ip = security.parse_ip(addr)
    if ip is None:
        return False
    if ip.is_loopback:
        return True
    if time.time() - _own_ips["at"] > 60:
        _own_ips.update(at=time.time(), ips={lan_ip()})
    return str(ip) in _own_ips["ips"]


def request_token():
    t = request.headers.get(security.HEADER)
    if t:
        return t
    # Das Cookie gilt nur fuers Lesen (Bilder, Live-Werte) und den WebSocket. Alles, was etwas
    # ausloest, braucht die Kopfzeile, die nur unsere eigene Seite setzen kann (Schutz vor CSRF).
    if request.method in ("GET", "HEAD") and (request.path != "/ws" or request.headers.get("Origin")):
        return request.cookies.get(security.COOKIE)
    return None


def deny(status, text):
    if request.path.startswith("/api/") or request.path == "/ws":
        return jsonify({"ok": False, "error": text, "pair": status == 401}), status
    return page("Kein Zugriff", text), status


@app.before_request
def guard():
    addr = request.remote_addr
    if not security.private_ip(addr):
        log("Abgewiesen (nicht aus dem Heimnetz):", addr, request.path)
        return deny(403, "Nur aus dem eigenen WLAN erreichbar.")
    if not security.host_allowed(request.host):
        log("Abgewiesen (fremder Hostname):", request.host, request.path)
        return deny(403, "Bitte den Mac über seine IP-Adresse aufrufen, z. B. http://%s:%d" % (lan_ip(), PORT))
    origin = request.headers.get("Origin")
    # Ein Link oder eine Weiterleitung (z. B. Spotify-Anmeldung zurueck auf 127.0.0.1) ist ok,
    # heimliche Anfragen einer fremden Webseite im Hintergrund nicht.
    navigation = request.method == "GET" and request.headers.get("Sec-Fetch-Mode") == "navigate"
    if (origin and origin != "null" and not security.same_origin(origin, request.host)) or \
            (request.headers.get("Sec-Fetch-Site") == "cross-site" and not navigation):
        log("Abgewiesen (fremde Webseite):", origin, request.path)
        return deny(403, "Anfrage von einer fremden Webseite abgelehnt.")
    if origin == "null" and request.method not in ("GET", "HEAD"):
        return deny(403, "Anfrage von einer fremden Webseite abgelehnt.")
    g.local = is_local(addr)
    g.device = None
    path = request.path
    needs_auth = (path.startswith("/api/") and path not in PUBLIC_API) or path == "/ws"
    if not needs_auth or g.local:
        return None
    g.device = pairing.check(request_token())
    if g.device is None:
        return deny(401, "Dieses Gerät ist nicht gekoppelt. Bitte den PIN vom Mac eingeben.")
    return None


@app.route("/api/pair/status")
def pair_status():
    paired = bool(g.local or pairing.check(request_token()))
    if not paired:
        log("Ein Gerät möchte sich koppeln (%s). PIN: %s" % (request.remote_addr, pairing.pin))
    return jsonify({"ok": True, "paired": paired, "local": bool(g.local)})


@app.route("/api/pair", methods=["POST"])
def pair():
    data = request.get_json(silent=True) or {}
    token, err = pairing.pair(data.get("pin"), security.device_name(request.headers.get("User-Agent")))
    if err:
        return jsonify({"ok": False, "error": err}), 403
    resp = jsonify({"ok": True, "token": token})
    resp.set_cookie(security.COOKIE, token, max_age=security.COOKIE_AGE, path="/", samesite="Lax")
    return resp


def local_only():
    if not g.get("local"):
        abort(403)


def fmt_time(ts):
    return time.strftime("%d.%m.%Y %H:%M", time.localtime(ts or 0)) if ts else "–"


@app.route("/geraete")
def devices_page():
    """Nur am Mac: PIN anzeigen, gekoppelte Geraete sehen und entfernen."""
    local_only()
    rows = "".join(
        "<tr><td>%s</td><td>%s</td><td>%s</td><td><form method='post' action='/geraete/entfernen'>"
        "<input type='hidden' name='id' value='%s'><button>Entfernen</button></form></td></tr>"
        % (html_escape(d["name"]), fmt_time(d["created"]), fmt_time(d["seen"]), html_escape(d["id"]))
        for d in pairing.listing()) or "<tr><td colspan='4'>Noch kein Gerät gekoppelt.</td></tr>"
    body = ("Auf dem iPad <b>http://%s:%d</b> öffnen und diesen PIN eingeben:"
            "<div style='font-size:56px;letter-spacing:8px;margin:18px 0'>%s</div>"
            "<form method='post' action='/geraete/pin'><button>Neuen PIN erzeugen</button></form>"
            "<h3>Gekoppelte Geräte</h3><table cellpadding='6'><tr><th align='left'>Gerät</th>"
            "<th align='left'>Gekoppelt</th><th align='left'>Zuletzt gesehen</th><th></th></tr>%s</table>"
            "<p style='opacity:.7'>Ein entferntes Gerät muss sich mit einem neuen PIN neu koppeln.</p>"
            % (lan_ip(), PORT, pairing.pin, rows))
    return page("Geräte koppeln", body)


@app.route("/geraete/entfernen", methods=["POST"])
def devices_remove():
    local_only()
    if pairing.revoke(request.form.get("id", "")):
        log("Geraet entfernt:", request.form.get("id"))
    return redirect("/geraete")


@app.route("/geraete/pin", methods=["POST"])
def devices_new_pin():
    local_only()
    pairing.new_pin()
    return redirect("/geraete")


@app.route("/")
def index():
    return send_from_directory(PUBLIC, "index.html", max_age=0)


@app.route("/<path:name>")
def static_file(name):
    return send_from_directory(PUBLIC, name, max_age=0)


@app.route("/api/config", methods=["GET"])
def get_config():
    return jsonify(load_config())


@app.route("/api/config", methods=["PUT", "POST"])
def put_config():
    cfg = request.get_json(silent=True)
    if not g.get("local"):
        added = security.new_dangerous(load_config(), cfg)
        if added:
            log("ABGELEHNT: Konfiguration vom iPad mit neuen Befehlen", [security._key(a) for a in added])
            return jsonify({"ok": False, "error": SCRIPT_ONLY_ON_MAC, "rejected": True}), 403
    try:
        save_config(cfg)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    broadcast({"type": "config", "config": load_config(), "from": request.args.get("client", "")})
    apply_keep_awake()
    return jsonify({"ok": True})


@app.route("/api/run", methods=["POST"])
def api_run():
    return jsonify(handle_run(request.get_json(silent=True) or {}, local=g.get("local", False)))


@app.route("/api/state")
def api_state():
    # Rueckfall ohne WebSocket: ?idle=1 heisst, das iPad ist im Ruhemodus
    if request.args.get("idle") != "1":
        if not active_clients():
            poll_wake.set()
        xhr_seen["at"] = time.time()
    with lock:
        return jsonify(dict(state))


@app.route("/api/albums")
def api_albums():
    """Alben der Fotos-App fuer die Auswahl im Bearbeiten-Dialog."""
    try:
        return jsonify({"ok": True, "albums": library.list_albums()})
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "albums": [], "error": str(e)})


@app.route("/api/photos")
def api_photos():
    width = request.args.get("w", "1024")
    album = request.args.get("album")
    if album:
        names, status = library.photos(album)
        urls = ["/api/photo?album=%s&name=%s&w=%s" % (quote(album), quote(n), quote(width)) for n in names]
        status.update({"album": album, "photos": urls})
        return jsonify(status)
    folder = request.args.get("folder") or DEFAULT_PHOTO_FOLDER
    path = photo_folder(folder)
    if folder == DEFAULT_PHOTO_FOLDER:
        os.makedirs(path, exist_ok=True)  # Standardordner beim ersten Mal anlegen
    try:
        names = sorted(n for n in os.listdir(path)
                       if n.lower().endswith(PHOTO_EXT) and not n.startswith("."))
    except OSError:
        names = []
    urls = ["/api/photo?folder=%s&name=%s&w=%s" % (quote(folder), quote(n), quote(width)) for n in names]
    return jsonify({"folder": folder, "photos": urls})


@app.route("/api/photo")
def api_photo():
    name = os.path.basename(request.args.get("name", ""))
    album = request.args.get("album")
    if album:
        src = library.file_for(album, name) if name else None
    else:
        src = os.path.join(photo_folder(request.args.get("folder")), name)
    if not name or not src or not os.path.isfile(src):
        abort(404)
    try:
        width = max(256, min(2048, int(request.args.get("w", "1024") or 1024)))
    except ValueError:
        width = 1024
    try:
        out = scaled_photo(src, width)
    except Exception:  # noqa: BLE001
        abort(415)
    return send_file(out, mimetype="image/jpeg", max_age=86400)


# ---------------------------------------------------------------- Spotify (Web API, optional)
def page(title, text):
    return ("<!DOCTYPE html><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            "<title>Stream Deck</title><body style='font:17px -apple-system,Helvetica,sans-serif;"
            "background:#0d0e12;color:#e9ebf0;padding:40px;max-width:560px;margin:auto'>"
            "<h2>%s</h2><p>%s</p></body>" % (title, text))


@app.route("/api/spotify/status")
def spotify_status():
    return jsonify(spotify.status())


@app.route("/api/spotify/playlists")
def spotify_playlists():
    try:
        return jsonify({"ok": True, "playlists": spotify.playlists(force=request.args.get("refresh") == "1")})
    except SpotifyError as e:
        return jsonify({"ok": False, "playlists": [], "error": str(e)})


@app.route("/api/spotify/connect", methods=["POST"])
def spotify_connect():
    """Vom iPad aus: oeffnet die Spotify-Anmeldung im Browser auf dem Mac."""
    if not spotify.client_id():
        return jsonify({"ok": False, "error": "Keine Client-ID eingetragen (spotify.json), siehe README"})
    try:
        subprocess.Popen(["open", "http://127.0.0.1:%d/api/spotify/login" % PORT])
    except OSError as e:
        return jsonify({"ok": False, "error": "Browser auf dem Mac nicht geöffnet: %s" % e})
    return jsonify({"ok": True})


@app.route("/api/spotify/logout", methods=["POST"])
def spotify_logout():
    spotify.logout()
    return jsonify({"ok": True})


@app.route("/api/spotify/login")
def spotify_login():
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return page("Bitte auf dem Mac anmelden",
                    "Spotify leitet nach der Anmeldung auf 127.0.0.1 zurück, also auf das Gerät selbst. "
                    "Öffne deshalb auf dem Mac <b>http://127.0.0.1:%d/api/spotify/login</b> oder tippe "
                    "auf dem iPad auf „Mit Spotify verbinden“." % PORT)
    try:
        return redirect(spotify.login_url())
    except SpotifyError as e:
        return page("Spotify ist nicht eingerichtet", str(e)), 400


@app.route("/api/spotify/callback")
def spotify_callback():
    if request.args.get("error"):
        return page("Abgebrochen", "Spotify meldet: %s" % request.args.get("error")), 400
    try:
        spotify.callback(request.args.get("code", ""), request.args.get("state", ""))
    except SpotifyError as e:
        return page("Das hat nicht geklappt", str(e)), 400
    broadcast({"type": "spotify", "status": spotify.status()})
    return page("Mit Spotify verbunden", "Deine Playlists erscheinen jetzt auf dem iPad. Du kannst dieses Fenster schließen.")


# ---------------------------------------------------------------- YouTube Music (Seite auf dem iPad)
ytm_cache = {"library": None, "at": 0.0}


def ytm_call(fn):
    try:
        return jsonify(dict(ok=True, **fn()))
    except NoTab:
        return jsonify({"ok": False, "notab": True, "error": "Am Mac ist kein YouTube-Music-Tab offen."})
    except TvError as e:
        return jsonify({"ok": False, "error": str(e)})
    except subprocess.TimeoutExpired:
        log("YouTube Music: AppleScript-Zeitueberschreitung")
        return jsonify({"ok": False, "error": "Der Browser auf dem Mac antwortet nicht. Wartet dort eine Abfrage "
                                              "„Terminal möchte … steuern“? Dann auf OK klicken und erneut versuchen."})
    except Exception as e:  # noqa: BLE001 - Meldung geht ans iPad
        log("YouTube Music:", e)
        return jsonify({"ok": False, "error": str(e)})


@app.route("/api/ytmusic/player")
def ytmusic_player():
    logged = None
    if ytm.use_player() and player.running():
        try:
            logged = player.eval("String(!!(window.ytcfg&&ytcfg.get('LOGGED_IN')))", timeout=5) == "true"
        except Exception:  # noqa: BLE001
            logged = None
    return jsonify({"ok": True, "target": ytm_target(), "tvPaired": tv.paired(), "tvName": tv.screen_name(),
                    "player": ytm.use_player(), "chrome": player.available(),
                    "running": player.running(), "loggedIn": logged})


@app.route("/api/ytmusic/player/login", methods=["POST"])
def ytmusic_player_login():
    def go():
        player.login_mode()
        return {}
    return ytm_call(go)


radio = Radio()


@app.route("/api/audio/release", methods=["POST"])
def audio_release():
    """Radio startet auf dem iPad: Mac-Musik anhalten und die Soundbar per Bluetooth freigeben,
    damit sie sich mit dem iPad verbinden kann (eine Soundbar spielt nur von einem Geraet)."""
    if (load_config().get("settings") or {}).get("radioRelease", "on") == "off":
        return jsonify({"ok": True, "released": None})
    try:
        name = audio.release("Soundbar")
    except Exception as e:  # noqa: BLE001 - Radio laeuft trotzdem
        log("Soundbar freigeben:", e)
        return jsonify({"ok": False, "error": str(e)})
    if name:
        ytm.pause_quietly()
        try:
            osascript('if application "Spotify" is running then tell application "Spotify" to pause')
        except Exception:  # noqa: BLE001
            pass
        log("Soundbar fuer das iPad freigegeben:", name)
    return jsonify({"ok": True, "released": name})


@app.route("/api/radio")
def radio_list():
    """Senderliste fuers iPad: ?country=DE bzw. ?q=Suchbegriff. Abgespielt wird auf dem iPad."""
    try:
        if request.args.get("q"):
            return jsonify({"ok": True, "stations": radio.search(request.args["q"])})
        return jsonify({"ok": True, "stations": radio.country(request.args.get("country", "DE"))})
    except RadioError as e:
        return jsonify({"ok": False, "error": str(e)})


@app.route("/api/tv/pair", methods=["POST"])
def tv_pair():
    code = (request.get_json(silent=True) or {}).get("code", "")
    return ytm_call(lambda: {"name": tv.pair(code)})


@app.route("/api/tv/unpair", methods=["POST"])
def tv_unpair():
    tv.unpair()
    return jsonify({"ok": True})


@app.route("/api/ytmusic/library")
def ytmusic_library():
    def load():
        if request.args.get("refresh") == "1" or not ytm_cache["library"] or time.time() - ytm_cache["at"] > 600:
            ytm_cache["library"] = ytm.library()
            ytm_cache["at"] = time.time()
        return {"playlists": ytm_cache["library"]}
    return ytm_call(load)


@app.route("/api/ytmusic/search")
def ytmusic_search():
    q = request.args.get("q", "")

    def find():
        if ytm_target() != "tv":
            try:
                return {"results": ytm.search(q)}
            except NoTab:
                pass
        return {"results": search_direct(q)}  # ohne Browser, z. B. wenn am Mac ein anderer Benutzer aktiv ist
    return ytm_call(find)


@app.route("/api/ytmusic/queue")
def ytmusic_queue():
    if ytm_target() == "tv":
        return jsonify({"ok": True, "items": [], "tv": True})
    return ytm_call(lambda: {"items": ytm.queue()})


@app.route("/api/ytmusic/queue/<int:index>", methods=["POST"])
def ytmusic_queue_play(index):
    def go():
        ytm.play_queue(index)
        return {}
    return ytm_call(go)


@sock.route("/ws")
def ws(conn):
    local = g.get("local", False)
    clients.add(conn)
    poll_wake.set()  # sofort frische Werte holen
    try:
        with lock:
            conn.send(json.dumps({"type": "state", "state": dict(state)}, ensure_ascii=False))
        while True:
            raw = conn.receive()
            if raw is None:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if msg.get("type") == "run":
                reply = handle_run(msg, local=local)
                reply["id"] = msg.get("id")
                conn.send(json.dumps(reply, ensure_ascii=False))
            elif msg.get("type") == "ping":
                conn.send('{"type":"pong"}')
            elif msg.get("type") == "idle":
                # iPad meldet Ruhemodus (idle=true) bzw. Aufwachen (idle=false)
                if msg.get("idle"):
                    idle_clients.add(conn)
                else:
                    idle_clients.discard(conn)
                    poll_wake.set()
    finally:
        clients.discard(conn)
        idle_clients.discard(conn)


_caffeinate = {"proc": None}


def keep_awake_wanted():
    """Einstellung settings.keepAwake (Standard an; Config: „Mac wach halten“).
    STREAMDECK_SLEEP=1 schaltet es immer ab."""
    if sys.platform != "darwin" or os.environ.get("STREAMDECK_SLEEP") == "1":
        return False
    return (load_config().get("settings") or {}).get("keepAwake", True) is not False


def apply_keep_awake():
    """Verhindert, dass der Mac einschlaeft, solange der Server laeuft (der Bildschirm darf
    trotzdem ausgehen). Sonst ist der Server nach einer Weile ohne Benutzer nicht erreichbar.
    caffeinate selbst kostet keinen Strom, es haelt den Mac nur wach."""
    want = keep_awake_wanted()
    p = _caffeinate["proc"]
    running = p is not None and p.poll() is None
    if want and not running:
        try:
            _caffeinate["proc"] = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log("Mac bleibt wach, solange der Server laeuft (caffeinate).")
        except OSError as e:
            log("caffeinate nicht gestartet:", e)
    elif not want and running:
        p.terminate()
        _caffeinate["proc"] = None
        log("Mac darf wieder schlafen (Einstellung „Mac wach halten“ aus).")


def main():
    if sys.platform != "darwin":
        log("Hinweis: Mac-Befehle funktionieren nur unter macOS.")
    threading.Thread(target=state_loop, daemon=True).start()
    threading.Thread(target=player_watch, daemon=True).start()
    apply_keep_awake()
    ip = lan_ip()
    print("\n  iPad Stream Deck laeuft.\n"
          "  Auf dem iPad in Safari oeffnen:  http://%s:%d\n"
          "  Auf diesem Mac:                  http://localhost:%d\n"
          "\n"
          "  iPad koppeln (nur einmal noetig):  PIN  %s\n"
          "  Gekoppelte Geraete: %d  (verwalten am Mac: http://localhost:%d/geraete)\n"
          "  Beenden mit Ctrl+C\n" % (ip, PORT, PORT, pairing.pin, len(pairing.devices), PORT), flush=True)
    app.run(host="0.0.0.0", port=PORT, threaded=True, debug=False)


if __name__ == "__main__":
    main()

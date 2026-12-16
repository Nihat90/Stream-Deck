#!/usr/bin/env python3
"""iPad Stream Deck: kleiner Server fuer macOS.

Startet einen Webserver im WLAN, liefert die iPad-Oberflaeche aus (Ordner public/),
speichert die Kacheln in config.json, fuehrt Aktionen auf dem Mac aus und schickt
Live-Werte (CPU, Lautstaerke, Spotify) per WebSocket an das iPad.
"""
import hashlib
import json
import os
import shlex
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import quote

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from flask_sock import Sock

from photos_library import PhotosLibrary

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

app = Flask(__name__, static_folder=None)
sock = Sock(app)
lock = threading.Lock()
clients = set()
state = {"volume": 0, "muted": False, "cpu": 0, "playing": False,
         "title": "", "artist": "", "pos": 0, "len": 0, "spotify": False}


# ---------------------------------------------------------------- Hilfen
def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def osascript(script, timeout=5):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "osascript-Fehler")
    return r.stdout.strip()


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
def load_config():
    for path in (CONFIG_FILE, DEFAULT_CONFIG_FILE):
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict) and isinstance(cfg.get("tiles"), list):
                return cfg
        except (OSError, ValueError):
            continue
    return {"version": 1, "settings": {"columns": 5, "columnsPortrait": 4}, "tiles": []}


def save_config(cfg):
    if not isinstance(cfg, dict) or not isinstance(cfg.get("tiles"), list):
        raise ValueError("Ungueltige Konfiguration")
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
        cmd = {"playpause": "playpause", "next": "next track", "previous": "previous track"}.get(v)
        if not cmd:
            raise ValueError("Medien: playpause, next oder previous")
        osascript('tell application "Spotify" to ' + cmd)
    elif t == "shell":
        # Laeuft im Hintergrund, damit lange Befehle das iPad nicht blockieren.
        subprocess.Popen(["/bin/zsh", "-lc", v], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    elif t == "applescript":
        osascript(v, timeout=30)
    else:
        raise ValueError("Unbekannte Aktion: %s" % t)
    poll_state()  # Anzeige sofort aktualisieren


def handle_run(msg):
    action = msg.get("action") or {}
    label = msg.get("label") or ""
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
    return s & tab & (name of t) & tab & (artist of t) & tab & (player position as integer) & tab & ((duration of t) div 1000)
  end tell
end if
return "off"
'''


def read_cpu():
    r = subprocess.run(["ps", "-A", "-o", "%cpu="], capture_output=True, text=True, timeout=5)
    total = sum(float(x) for x in r.stdout.split() if x.replace(".", "", 1).isdigit())
    return round(min(100.0, total / (os.cpu_count() or 1)), 1)


def poll_state():
    new = {}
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
            new.update(spotify=out != "off", playing=False, pos=0, len=0, artist="Spotify",
                       title="Gestoppt" if out == "stopped" else "Nicht geöffnet")
        else:
            s, title, artist, pos, length = out.split("\t")
            new.update(spotify=True, playing=s == "playing", title=title, artist=artist,
                       pos=int(pos or 0), len=int(length or 0))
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


def state_loop():
    while True:
        try:
            poll_state()
        except Exception as e:  # noqa: BLE001
            log("Live-Werte:", e)
        time.sleep(2)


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


# ---------------------------------------------------------------- Routen
@app.after_request
def no_cache(resp):
    if request.path.startswith("/api/") and not request.path.startswith("/api/photo"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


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
    try:
        save_config(request.get_json(force=True))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    broadcast({"type": "config", "config": load_config(), "from": request.args.get("client", "")})
    return jsonify({"ok": True})


@app.route("/api/run", methods=["POST"])
def api_run():
    return jsonify(handle_run(request.get_json(force=True) or {}))


@app.route("/api/state")
def api_state():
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


@sock.route("/ws")
def ws(conn):
    clients.add(conn)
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
                reply = handle_run(msg)
                reply["id"] = msg.get("id")
                conn.send(json.dumps(reply, ensure_ascii=False))
            elif msg.get("type") == "ping":
                conn.send('{"type":"pong"}')
    finally:
        clients.discard(conn)


def main():
    if sys.platform != "darwin":
        log("Hinweis: Mac-Befehle funktionieren nur unter macOS.")
    threading.Thread(target=state_loop, daemon=True).start()
    ip = lan_ip()
    print("\n  iPad Stream Deck laeuft.\n"
          "  Auf dem iPad in Safari oeffnen:  http://%s:%d\n"
          "  Auf diesem Mac:                  http://localhost:%d\n"
          "  Beenden mit Ctrl+C\n" % (ip, PORT, PORT), flush=True)
    app.run(host="0.0.0.0", port=PORT, threaded=True, debug=False)


if __name__ == "__main__":
    main()

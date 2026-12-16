"""Bilder aus der Fotos-App (Fotos-Mediathek) fuer die Diashow.

Die Fotos-App hat keine Datei-Schnittstelle, die man direkt lesen sollte. Deshalb
exportiert der Server die Bilder eines Albums per AppleScript in einen Zwischenordner
(.cache/library/) und verkleinert sie danach wie Bilder aus einem normalen Ordner.

- Export laeuft im Hintergrund; neue Bilder erscheinen nach und nach auf dem iPad.
- Fotos, die nur in iCloud liegen ("Mac-Speicher optimieren"), laedt die Fotos-App
  beim Export selbst herunter. Klappt das nicht (offline), wird das Bild uebersprungen
  und spaeter erneut versucht.
- Videos werden ausgelassen.
- macOS fragt beim ersten Mal, ob Terminal die App "Fotos" steuern darf (Automation).
"""
import hashlib
import os
import re
import shutil
import subprocess
import threading
import time

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".tif", ".tiff", ".webp")
VIDEO_EXT = (".mov", ".mp4", ".m4v", ".avi", ".3gp")
RESYNC_AFTER = 15 * 60      # Album hoechstens alle 15 Minuten neu abgleichen
RETRY_FAILED_AFTER = 60 * 60
BATCH = 8                   # Bilder pro osascript-Aufruf
DEFAULT_LIMIT = 300         # hoechstens so viele Bilder pro Album (die zuletzt hinzugefuegten)


def _as_str(s):
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _osascript(script, timeout):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        msg = r.stderr.strip() or "osascript-Fehler"
        if "-1743" in msg or "not allowed" in msg.lower() or "nicht erlaubt" in msg.lower():
            msg = ("Keine Erlaubnis fuer die Fotos-App. Systemeinstellungen > Datenschutz & Sicherheit > "
                   "Automation > Terminal > Fotos einschalten.")
        raise RuntimeError(msg)
    return r.stdout


# Handler, die Alben auch in Ordnern der Fotos-App finden.
_WALK = '''
on walk(cont, prefix)
  set out to {}
  tell application "Photos"
    repeat with a in (albums of cont)
      set end of out to (id of a) & tab & prefix & (name of a)
    end repeat
    repeat with f in (folders of cont)
      set out to out & my walk(contents of f, prefix & (name of f) & " / ")
    end repeat
  end tell
  return out
end walk

on findAlbum(cont, aid)
  tell application "Photos"
    repeat with a in (albums of cont)
      if (id of a) is aid then return contents of a
    end repeat
    repeat with f in (folders of cont)
      set r to my findAlbum(contents of f, aid)
      if r is not missing value then return r
    end repeat
  end tell
  return missing value
end findAlbum

on joinLines(l)
  set AppleScript's text item delimiters to linefeed
  set s to l as text
  set AppleScript's text item delimiters to ""
  return s
end joinLines
'''

LIST_ALBUMS = _WALK + '''
return joinLines(walk(application "Photos", ""))
'''

LIST_ITEMS = _WALK + '''
set alb to findAlbum(application "Photos", %s)
if alb is missing value then return "NOALBUM"
tell application "Photos"
  set ids to id of every media item of alb
  set fnames to filename of every media item of alb
end tell
set out to {}
repeat with i from 1 to count of ids
  set end of out to (item i of ids) & tab & (item i of fnames)
end repeat
return joinLines(out)
'''

EXPORT = '''
set jobs to {%s}
set res to {}
repeat with j in jobs
  set mid to item 1 of j
  try
    set dest to (POSIX file (item 2 of j)) as alias
    with timeout of 300 seconds
      tell application "Photos" to export {media item id mid} to dest
    end timeout
    set end of res to "OK" & tab & mid
  on error e
    set end of res to "ERR" & tab & mid & tab & e
  end try
end repeat
set AppleScript's text item delimiters to linefeed
set s to res as text
set AppleScript's text item delimiters to ""
return s
'''


def safe_name(media_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", media_id)[:120]


class PhotosLibrary:
    def __init__(self, cache_root, log=print, runner=None):
        self.root = cache_root
        self.log = log
        self.run = runner or _osascript  # im Test austauschbar
        self.lock = threading.Lock()
        self.albums = {}         # album_id -> Zustand
        self.album_list = None   # (zeit, [{id, name}])

    # ---------------------------------------------------------- Albenliste
    def list_albums(self, max_age=60):
        with self.lock:
            cached = self.album_list
        if cached and time.time() - cached[0] < max_age:
            return cached[1]
        out = self.run(LIST_ALBUMS, 60)
        albums = []
        for line in out.splitlines():
            if "\t" in line:
                aid, name = line.split("\t", 1)
                albums.append({"id": aid.strip(), "name": name.strip()})
        albums.sort(key=lambda a: a["name"].lower())
        with self.lock:
            self.album_list = (time.time(), albums)
        return albums

    # ---------------------------------------------------------- Ein Album
    def album_dir(self, album_id):
        return os.path.join(self.root, hashlib.sha1(album_id.encode()).hexdigest()[:16])

    def _state(self, album_id):
        st = self.albums.get(album_id)
        if st is None:
            st = self.albums[album_id] = {"syncing": False, "at": 0, "error": "", "order": [],
                                          "failed": {}, "total": 0}
        return st

    def photos(self, album_id, limit=DEFAULT_LIMIT):
        """Liefert (Liste der fertigen Bildnamen, Status) und stoesst den Abgleich an."""
        with self.lock:
            st = self._state(album_id)
            start = not st["syncing"] and time.time() - st["at"] > RESYNC_AFTER
            if start:
                st["syncing"] = True
        if start:
            threading.Thread(target=self._sync, args=(album_id, limit), daemon=True).start()
        base = self.album_dir(album_id)
        with self.lock:
            order = list(st["order"])
            status = {"syncing": st["syncing"], "error": st["error"], "total": st["total"]}
        if not order and os.path.isdir(base):
            # Nach einem Neustart: vorhandenen Zwischenspeicher sofort zeigen
            order = sorted(n for n in os.listdir(base) if not n.startswith("."))
        ready = [n for n in order if self.file_for(album_id, n)]
        status["ready"] = len(ready)
        return ready, status

    def file_for(self, album_id, name):
        d = os.path.join(self.album_dir(album_id), os.path.basename(name))
        try:
            for f in os.listdir(d):
                if f.lower().endswith(IMAGE_EXT) and not f.startswith("."):
                    return os.path.join(d, f)
        except OSError:
            pass
        return None

    def _sync(self, album_id, limit):
        st = self.albums[album_id]
        base = self.album_dir(album_id)
        try:
            out = self.run(LIST_ITEMS % _as_str(album_id), 120).strip()
            if out == "NOALBUM":
                raise RuntimeError("Album nicht gefunden (umbenannt oder geloescht?)")
            items = []
            for line in out.splitlines():
                if "\t" not in line:
                    continue
                mid, fname = line.split("\t", 1)
                if fname.strip().lower().endswith(VIDEO_EXT):
                    continue
                items.append(mid.strip())
            items = items[-limit:] if limit else items
            names = [safe_name(m) for m in items]
            with self.lock:
                st["order"] = names
                st["total"] = len(names)
                st["error"] = ""
            # Bilder, die nicht mehr im Album sind, aus dem Zwischenspeicher entfernen
            if os.path.isdir(base):
                keep = set(names)
                for n in os.listdir(base):
                    if n not in keep:
                        shutil.rmtree(os.path.join(base, n), ignore_errors=True)
            now = time.time()
            todo = []
            for mid, n in zip(items, names):
                if self.file_for(album_id, n):
                    continue
                if now - st["failed"].get(mid, 0) < RETRY_FAILED_AFTER:
                    continue
                todo.append((mid, n))
            if todo:
                self.log("Fotos: exportiere %d Bilder aus Album" % len(todo))
            for i in range(0, len(todo), BATCH):
                self._export(album_id, todo[i:i + BATCH])
        except Exception as e:  # noqa: BLE001 - Fehler landen als Hinweis auf dem iPad
            self.log("Fotos:", e)
            with self.lock:
                st["error"] = str(e)
        finally:
            with self.lock:
                st["syncing"] = False
                st["at"] = time.time()

    def _export(self, album_id, batch):
        st = self.albums[album_id]
        base = self.album_dir(album_id)
        jobs = []
        for mid, n in batch:
            d = os.path.join(base, n)
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d, exist_ok=True)
            jobs.append("{%s, %s}" % (_as_str(mid), _as_str(d)))
        out = self.run(EXPORT % ", ".join(jobs), 300 * len(batch) + 30)
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[0] == "ERR":
                st["failed"][parts[1]] = time.time()
                self.log("Fotos: Export fehlgeschlagen:", parts[1], parts[2] if len(parts) > 2 else "")
        for mid, n in batch:
            if not self.file_for(album_id, n):
                st["failed"].setdefault(mid, time.time())
                shutil.rmtree(os.path.join(base, n), ignore_errors=True)

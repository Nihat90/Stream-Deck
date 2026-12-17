"""Schutz fuer den Stream-Deck-Server im WLAN.

1. Kopplung: Ein Geraet (iPad) gibt einmal den PIN ein, den der Mac im Terminal zeigt,
   und bekommt dafuer ein Token. Ohne gueltiges Token wird jede Anfrage abgewiesen.
   Die Tokens liegen (nur als Hash) in pairing.json und ueberleben Neustarts.
2. Nur Heimnetz: Anfragen von oeffentlichen IP-Adressen werden abgewiesen, ebenso
   fremde Hostnamen (DNS-Rebinding) und Anfragen fremder Webseiten (Origin-Pruefung).
3. Gefaehrliche Aktionen (Terminal-Befehle, AppleScripts, Dateien/Programme per Pfad)
   lassen sich nur am Mac selbst anlegen. Uebers Netz laufen nur solche, die schon
   in der gespeicherten Konfiguration stehen.
"""
import hashlib
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
from urllib.parse import urlparse

COOKIE = "sd_token"
HEADER = "X-SD-Token"
COOKIE_AGE = 10 * 365 * 24 * 3600  # 10 Jahre: einmal koppeln reicht

PIN_TRIES = 5          # Fehlversuche pro PIN, danach neuer PIN und Pause
LOCK_FIRST = 60        # Sekunden Pause nach der ersten Runde Fehlversuche ...
LOCK_MAX = 3600        # ... jede weitere Runde doppelt so lang, hoechstens 1 Stunde
SEEN_EVERY = 600       # "zuletzt gesehen" hoechstens alle 10 Minuten speichern

DANGEROUS_TYPES = ("shell", "applescript")
SAFE_URL_SCHEMES = ("http", "https")


# ---------------------------------------------------------------- Netz
def parse_ip(addr):
    try:
        ip = ipaddress.ip_address((addr or "").split("%")[0])
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip


def private_ip(addr):
    """Heimnetz: 192.168.x.x, 10.x.x.x, 172.16-31.x.x, fe80::, fd00::, localhost."""
    ip = parse_ip(addr)
    if ip is None:
        return False
    return ip.is_loopback or ip.is_link_local or (ip.is_private and not ip.is_unspecified)


def split_host(host):
    """'192.168.1.5:8080' -> '192.168.1.5', '[fe80::1]:8080' -> 'fe80::1'."""
    h = (host or "").strip().lower()
    if h.startswith("["):
        return h[1:h.find("]")] if "]" in h else h[1:]
    if h.count(":") == 1:
        h = h.split(":")[0]
    return h.rstrip(".")


def own_names():
    names = {"localhost"}
    try:
        n = socket.gethostname().lower()
        names.add(n)
        names.add(n.split(".")[0] + ".local")
    except OSError:
        pass
    for extra in os.environ.get("STREAMDECK_HOSTS", "").split(","):
        if extra.strip():
            names.add(extra.strip().lower())
    return names


def host_allowed(host, names=None):
    """Nur IP-Adressen, localhost und der Bonjour-Name des Macs (*.local). Ein fremder
    Domainname, der per DNS-Rebinding auf den Mac zeigt, kommt so nicht durch."""
    h = split_host(host)
    if not h:
        return False
    if parse_ip(h) is not None:
        return True
    return h in (names if names is not None else own_names()) or h.endswith(".local")


def same_origin(origin, host):
    """Origin-Kopfzeile (z. B. http://192.168.1.5:8080) passt zur angefragten Adresse?"""
    try:
        u = urlparse(origin)
        oport = u.port or (443 if u.scheme == "https" else 80)
        h = urlparse("//" + (host or ""))
        hport = h.port
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.hostname or u.hostname != h.hostname:
        return False
    # Browser schicken den Port immer mit; manche Programme lassen ihn in Host weg.
    return hport is None or hport == oport


# ---------------------------------------------------------------- Aktionen
def dangerous(action):
    """Aktionen, mit denen sich beliebige Programme starten lassen."""
    if not isinstance(action, dict):
        return False
    t = action.get("type")
    v = str(action.get("value") or "").strip()
    if t in DANGEROUS_TYPES:
        return True
    if t == "open_url" and "://" in v:
        return v.split("://", 1)[0].lower() not in SAFE_URL_SCHEMES  # file://, ssh:// usw.
    if t == "open_app":
        return "/" in v  # Pfad statt App-Name, z. B. ein Skript
    return False


def _key(action):
    return (str(action.get("type")), str(action.get("value") or "").strip())


def config_actions(cfg):
    """Alle Aktionen in einer Konfiguration (auch verschachtelt)."""
    out = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("type"), str) and "value" in node:
                out.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(cfg)
    return out


def new_dangerous(old_cfg, new_cfg):
    """Gefaehrliche Aktionen, die in new_cfg neu sind oder geaendert wurden."""
    known = set(_key(a) for a in config_actions(old_cfg) if dangerous(a))
    return [a for a in config_actions(new_cfg) if dangerous(a) and _key(a) not in known]


def allowed_to_run(action, cfg):
    """Uebers Netz: harmlose Aktionen immer, gefaehrliche nur, wenn sie genau so gespeichert sind."""
    if not dangerous(action):
        return True
    return _key(action) in set(_key(a) for a in config_actions(cfg) if dangerous(a))


# ---------------------------------------------------------------- Kopplung
def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def device_name(user_agent):
    ua = user_agent or ""
    for n in ("iPad", "iPhone", "Android", "Macintosh", "Windows"):
        if n in ua:
            return "Mac" if n == "Macintosh" else n
    return "Gerät"


class Pairing:
    def __init__(self, path, log=print, clock=time.time):
        self.path = path
        self._log = log
        self._now = clock
        self._lock = threading.Lock()
        self.devices = self._load()
        self.pin = ""
        self._fails = 0
        self._rounds = 0
        self._locked_until = 0.0
        self.new_pin(quiet=True)

    # ---- Datei
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            return [d for d in data.get("devices", []) if isinstance(d, dict) and d.get("hash")]
        except (OSError, ValueError, AttributeError):
            return []

    def _save(self):
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # nur fuer den eigenen Benutzer
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"devices": self.devices}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    # ---- PIN
    def new_pin(self, quiet=False):
        self.pin = "%06d" % secrets.randbelow(1000000)
        self._fails = 0
        if not quiet:
            self._log("Neuer Kopplungs-PIN:", self.pin)
        return self.pin

    def locked_for(self):
        return max(0, int(self._locked_until - self._now() + 0.999))

    def pair(self, pin, name):
        """Liefert (token, None) oder (None, Fehlermeldung)."""
        with self._lock:
            wait = self.locked_for()
            if wait:
                return None, "Zu viele falsche Versuche. Bitte in %d Sekunden noch einmal." % wait
            pin = "".join(c for c in str(pin or "") if c.isdigit())
            if not pin or not secrets.compare_digest(pin, self.pin):
                self._fails += 1
                if self._fails >= PIN_TRIES:
                    self._locked_until = self._now() + min(LOCK_MAX, LOCK_FIRST * (2 ** self._rounds))
                    self._rounds += 1
                    self._log("Kopplung: %d falsche PINs, kurze Sperre." % PIN_TRIES)
                    self.new_pin()
                    return None, "PIN falsch. Am Mac gibt es jetzt einen neuen PIN (im Terminal)."
                return None, "PIN falsch. Bitte noch einmal (Terminal-Fenster am Mac)."
            token = secrets.token_urlsafe(32)
            now = int(self._now())
            dev = {"id": secrets.token_hex(4), "name": name or "Gerät", "hash": _hash(token),
                   "created": now, "seen": now}
            self.devices.append(dev)
            self._save()
            self._rounds = 0
            self.new_pin(quiet=True)  # jeder PIN gilt nur einmal
            self._log("Gekoppelt:", dev["name"], "(neuer PIN fuer das naechste Geraet: %s)" % self.pin)
            return token, None

    # ---- Pruefen / Verwalten
    def check(self, token):
        if not token:
            return None
        h = _hash(token)
        with self._lock:
            for d in self.devices:
                if secrets.compare_digest(d["hash"], h):
                    now = int(self._now())
                    if now - int(d.get("seen") or 0) > SEEN_EVERY:
                        d["seen"] = now
                        try:
                            self._save()
                        except OSError:
                            pass
                    return d
        return None

    def revoke(self, dev_id):
        with self._lock:
            before = len(self.devices)
            self.devices = [d for d in self.devices if d.get("id") != dev_id]
            if len(self.devices) != before:
                self._save()
                return True
        return False

    def listing(self):
        with self._lock:
            return [{k: d.get(k) for k in ("id", "name", "created", "seen")} for d in self.devices]

"""Tonausgang des Mac umschalten, z. B. auf eine Bluetooth-Soundbar.

Braucht zwei kleine Gratis-Tools aus Homebrew:
  brew install switchaudio-osx blueutil
- SwitchAudioSource: listet Ausgaenge und schaltet um.
- blueutil: verbindet ein gekoppeltes Bluetooth-Geraet, falls es gerade nicht verbunden ist.

Wert der Aktion:
  "Soundbar"                 -> auf das Geraet schalten, dessen Name "Soundbar" enthaelt
  "Soundbar|MacBook"         -> umschalten: ist gerade "Soundbar" aktiv, dann auf "MacBook", sonst auf "Soundbar"
Gross-/Kleinschreibung ist egal, ein Teil des Namens reicht.
"""
import json
import os
import shutil
import subprocess
import time

SEARCH_PATHS = ["/opt/homebrew/bin", "/usr/local/bin"]
INSTALL_HINT = "Im Terminal einmal ausfuehren: brew install switchaudio-osx blueutil (Anleitung im README)"


def find_tool(name):
    p = shutil.which(name)
    if p:
        return p
    for d in SEARCH_PATHS:
        c = os.path.join(d, name)
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def _run(args, timeout=10):
    r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or "%s fehlgeschlagen" % os.path.basename(args[0]))
    return r.stdout


def match(names, wanted):
    """Erster Name, der `wanted` enthaelt (ohne Gross-/Kleinschreibung). Exakter Treffer gewinnt."""
    w = wanted.strip().lower()
    for n in names:
        if n.lower() == w:
            return n
    for n in names:
        if w and w in n.lower():
            return n
    return None


def pick_target(value, current):
    """Welcher Wunschname ist dran? Bei "A|B" der naechste nach dem aktuell aktiven."""
    wants = [x.strip() for x in str(value).split("|") if x.strip()]
    if not wants:
        raise ValueError("Name des Tonausgangs fehlt, z. B. Soundbar oder Soundbar|MacBook")
    cur = (current or "").lower()
    for i, w in enumerate(wants):
        if w.lower() in cur:
            return wants[(i + 1) % len(wants)]
    return wants[0]


class AudioOutput:
    def __init__(self, run=_run, finder=find_tool, sleep=time.sleep):
        self._run = run
        self._find = finder
        self._sleep = sleep

    def _sas(self):
        p = self._find("SwitchAudioSource")
        if not p:
            raise RuntimeError("SwitchAudioSource fehlt. " + INSTALL_HINT)
        return p

    def outputs(self):
        out = self._run([self._sas(), "-a", "-t", "output"])
        return [line.strip() for line in out.splitlines() if line.strip()]

    def current(self):
        return self._run([self._sas(), "-c", "-t", "output"]).strip()

    def set(self, value):
        """Schaltet um und liefert den Namen des neuen Ausgangs."""
        sas = self._sas()
        want = pick_target(value, self.current())
        name = match(self.outputs(), want)
        if not name:
            name = self._connect_bluetooth(want)
        self._run([sas, "-t", "output", "-s", name])
        return name

    def release(self, want="Soundbar"):
        """Trennt den Mac per Bluetooth vom Geraet (z. B. der Soundbar), damit sich ein anderes
        Geraet wie das iPad verbinden kann. Liefert den Namen oder None (nicht verbunden/kein blueutil)."""
        bu = self._find("blueutil")
        if not bu:
            return None
        try:
            paired = json.loads(self._run([bu, "--paired", "--format", "json"]) or "[]")
        except ValueError:
            return None
        for d in paired:
            if want.lower() in str(d.get("name") or "").lower() and d.get("connected"):
                self._run([bu, "--disconnect", d["address"]], timeout=20)
                return d.get("name")
        return None

    def _connect_bluetooth(self, want):
        bu = self._find("blueutil")
        if not bu:
            raise RuntimeError("'%s' ist nicht verbunden. Am Mac per Bluetooth verbinden oder: %s"
                               % (want, INSTALL_HINT))
        try:
            paired = json.loads(self._run([bu, "--paired", "--format", "json"]) or "[]")
        except ValueError:
            paired = []
        dev = None
        for d in paired:
            if want.lower() in str(d.get("name") or "").lower():
                dev = d
                break
        if not dev:
            raise RuntimeError("Kein gekoppeltes Bluetooth-Geraet mit '%s' im Namen. "
                               "Soundbar einmal am Mac unter Bluetooth koppeln." % want)
        self._run([bu, "--power", "1"])
        try:
            self._run([bu, "--connect", dev["address"]], timeout=20)
        except RuntimeError:
            raise RuntimeError("Verbinden mit '%s' fehlgeschlagen. Ist die Soundbar an und auf BT?"
                               % dev.get("name"))
        # Nach dem Verbinden dauert es ein paar Sekunden, bis der Tonausgang erscheint.
        for _ in range(16):
            name = match(self.outputs(), want) or match(self.outputs(), dev.get("name") or "")
            if name:
                return name
            self._sleep(0.5)
        raise RuntimeError("'%s' ist verbunden, aber noch kein Tonausgang. Bitte nochmal tippen." % dev.get("name"))

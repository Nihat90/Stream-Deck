# iPad Stream Deck

Dein altes iPad als Bedienfeld für den Mac. Der Mac ist der Server, das iPad zeigt die Oberfläche in Safari.

## Ordnerstruktur

```
StreamDeck/
├── start.command        Doppelklick startet alles
├── server.py            Python/Flask-Server (Aktionen, Live-Werte, Fotos)
├── prayer.py            Gebetszeiten von Diyanet (mit Tagescache)
├── requirements.txt     flask, flask-sock, certifi
├── default_config.json  Beispielkacheln für den ersten Start
├── config.json          deine Kacheln (entsteht beim ersten Speichern, nicht im Repo)
└── public/
    ├── index.html       Oberfläche fürs iPad (ES5, läuft auf iOS 12)
    ├── backend.js       Verbindung zum Mac (WebSocket, sonst Polling)
    └── prayer.js        Gebetszeiten-Kachel
```

Fotos für die Diashow kommen in `~/Pictures/StreamDeck` (oder einen anderen Ordner, den du in der Fotokachel einträgst). JPG, PNG und HEIC gehen; der Mac verkleinert sie automatisch für das iPad.

## 1. Auf dem Mac starten

1. Projekt holen: im Terminal `git clone https://github.com/Nihat90/Stream-Deck.git ~/StreamDeck` (oder auf GitHub **Code → Download ZIP** und den entpackten Ordner als `StreamDeck` in deinen Benutzerordner legen).
2. Doppelklick auf `start.command`. Beim ersten Mal fragt macOS evtl. nach: Rechtsklick → **Öffnen** → **Öffnen**.
3. Im Terminalfenster steht danach z. B. `http://192.168.178.23:8080`. Fenster offen lassen, solange du das iPad nutzt.
4. Fragt macOS „Eingehende Verbindungen erlauben?“ → **Erlauben**.

Ohne Finder geht es auch im Terminal: `cd ~/StreamDeck && ./start.command`

## 2. macOS-Berechtigungen

Unter **Systemeinstellungen → Datenschutz & Sicherheit**:

| Bereich | Was eintragen | Wofür |
|---|---|---|
| **Bedienungshilfen** | Terminal (bzw. die App, aus der du startest) | Tastenkürzel senden |
| **Automation** | Terminal → System Events, Spotify, Finder | AppleScript-Steuerung; macOS fragt beim ersten Button-Druck selbst nach, dann **OK** klicken |
| **Dateien und Ordner** | Terminal → Bilder | Fotos lesen (Abfrage erscheint beim ersten Diashow-Aufruf) |

Klappt ein Tastenkürzel nicht: Terminal in **Bedienungshilfen** einmal aus- und wieder einschalten und den Server neu starten.

## 3. Auf dem iPad öffnen

1. iPad und Mac im selben WLAN.
2. Safari öffnen, die Adresse aus dem Terminal eingeben (z. B. `http://192.168.178.23:8080`).
3. **Teilen → Zum Home-Bildschirm**. Ab dann startet das Stream Deck im Vollbild ohne Adressleiste.
4. Tipp: Auf dem iPad unter **Einstellungen → Anzeige & Helligkeit → Automatische Sperre → Nie**, damit es wach bleibt.

Damit die Adresse gleich bleibt, im Router dem Mac eine feste IP zuweisen (bei der FRITZ!Box: Heimnetz → Netzwerk → Gerät → „Immer dieselbe IPv4-Adresse zuweisen“).

## Aktionen

| Typ | Beispiel-Wert |
|---|---|
| Tastenkürzel | `cmd+shift+4`, `ctrl+alt+left`, `f5` |
| App öffnen | `Spotify` |
| URL öffnen | `https://www.youtube.com` |
| Lautstärke | `up`, `down`, `mute` oder eine Zahl `0`–`100` |
| Medien (Spotify) | `playpause`, `next`, `previous` |
| Terminal-Befehl | `say "Hallo"` |
| AppleScript | `tell application "Finder" to make new Finder window` |

Kacheln bearbeitest du direkt auf dem iPad über **Bearbeiten**; gespeichert wird in `config.json` auf dem Mac.

## Gebetszeiten (Diyanet)

Neue Kachel → Typ **Live-Info** → Quelle **Gebetszeiten (Diyanet)**. Dann Land, Stadt und Bezirk wählen oder auf **Standort vorschlagen** tippen (der Mac schätzt den Ort über seine Internetverbindung). Die Kachel zeigt die nächste Gebetszeit mit Countdown; antippen zeigt alle Zeiten des Tages (İmsak, Güneş, Öğle, İkindi, Akşam, Yatsı).

Der Mac holt die Zeiten von der Diyanet-Webseite (namazvakitleri.diyanet.gov.tr), bei Problemen vom Spiegel ezanvakti.emushaf.net, und speichert sie für mehrere Wochen in `.cache/prayer/`. Ohne Internet läuft die Kachel mit diesem Vorrat weiter.

Optional: Wer Zugangsdaten für die offizielle Diyanet-API hat (awqatsalah.diyanet.gov.tr), legt neben `server.py` eine Datei `diyanet_login.json` an. Sie wird dann zuerst genutzt und bleibt außerhalb des Repos:

```json
{ "email": "du@example.com", "password": "dein-passwort" }
```

## Sicherheit

Jedes Gerät in deinem WLAN, das die Adresse kennt, kann Buttons auslösen, auch Terminal-Befehle. Nutze das nur im eigenen Heimnetz, nicht in öffentlichen WLANs.

## Probleme

- **iPad zeigt nichts:** Mac-IP prüfen, beide im selben WLAN? Firewall unter Systemeinstellungen → Netzwerk → Firewall: Python erlauben.
- **Port belegt:** `STREAMDECK_PORT=8090 ./start.command`
- **Song wird nicht angezeigt:** Spotify muss die Desktop-App sein, und Automation für Spotify muss erlaubt sein.

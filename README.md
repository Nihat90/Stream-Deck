# iPad Stream Deck

Dein altes iPad als Bedienfeld für den Mac. Der Mac ist der Server, das iPad zeigt die Oberfläche in Safari.

## Ordnerstruktur

```
StreamDeck/
├── start.command        Doppelklick startet alles
├── server.py            Python/Flask-Server (Aktionen, Live-Werte, Fotos)
├── photos_library.py    Bilder aus der Fotos-App (Export per AppleScript)
├── requirements.txt     flask, flask-sock
├── default_config.json  Beispielkacheln für den ersten Start
├── config.json          deine Kacheln (entsteht beim ersten Speichern, nicht im Repo)
└── public/
    ├── index.html       Oberfläche fürs iPad (ES5, läuft auf iOS 12)
    └── backend.js       Verbindung zum Mac (WebSocket, sonst Polling)
```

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
| **Automation** | Terminal → System Events, Spotify, Finder, **Fotos** | AppleScript-Steuerung; macOS fragt beim ersten Button-Druck selbst nach, dann **OK** klicken. „Fotos“ wird beim ersten Öffnen der Albumauswahl abgefragt |
| **Dateien und Ordner** | Terminal → Bilder | Fotos aus einem Ordner lesen (Abfrage erscheint beim ersten Diashow-Aufruf) |

Klappt ein Tastenkürzel nicht: Terminal in **Bedienungshilfen** einmal aus- und wieder einschalten und den Server neu starten.

## 3. Auf dem iPad öffnen

1. iPad und Mac im selben WLAN.
2. Safari öffnen, die Adresse aus dem Terminal eingeben (z. B. `http://192.168.178.23:8080`).
3. **Teilen → Zum Home-Bildschirm**. Ab dann startet das Stream Deck im Vollbild ohne Adressleiste.
4. Tipp: Auf dem iPad unter **Einstellungen → Anzeige & Helligkeit → Automatische Sperre → Nie**, damit es wach bleibt.

Damit die Adresse gleich bleibt, im Router dem Mac eine feste IP zuweisen (bei der FRITZ!Box: Heimnetz → Netzwerk → Gerät → „Immer dieselbe IPv4-Adresse zuweisen“).

## Fotoalbum

Die Fotokachel zeigt eine Diashow. Im Bearbeiten-Dialog wählst du unter **Bilder aus**:

- **Fotos-App (Album):** ein Album aus deiner Fotos-Mediathek, auch Alben in Ordnern. Tipp: Lege in der Fotos-App ein eigenes Album „Stream Deck“ an und ziehe die gewünschten Bilder hinein.
- **Ordner auf dem Mac:** z. B. `~/Pictures/StreamDeck`. JPG, PNG und HEIC gehen.

So funktioniert das Album: Der Mac exportiert die Bilder per AppleScript aus der Fotos-App in den Zwischenordner `.cache/library/` im Projekt und verkleinert sie für das iPad. Beim ersten Mal dauert das je nach Albumgröße ein paar Minuten; die Bilder erscheinen nach und nach. Danach gleicht der Mac das Album höchstens alle 15 Minuten ab (neue Bilder kommen dazu, entfernte verschwinden). Videos werden ausgelassen, pro Album werden höchstens die letzten 300 Bilder geholt.

- Die Fotos-App startet dafür im Hintergrund, das ist normal.
- **iCloud-Fotos:** Ist „Mac-Speicher optimieren“ eingeschaltet, liegen viele Bilder nur als Vorschau auf dem Mac. Die Fotos-App lädt sie beim Export selbst aus iCloud; das braucht Internet und dauert länger. Klappt es nicht, wird das Bild übersprungen und eine Stunde später erneut versucht.
- Den Zwischenordner `.cache/` kannst du jederzeit löschen, er wird neu aufgebaut.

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

Jede Kachel kann unter **Größe** auf Normal (1x1), Breit (2x1), Hoch (1x2) oder Groß (2x2) gestellt werden; in der `config.json` steht das als `"w": 2` und `"h": 2`. Die Kacheln werden der Reihe nach in das erste freie Feld gelegt, in das sie passen, so bleiben keine Lücken.

## Sicherheit

Jedes Gerät in deinem WLAN, das die Adresse kennt, kann Buttons auslösen, auch Terminal-Befehle. Nutze das nur im eigenen Heimnetz, nicht in öffentlichen WLANs.

## Probleme

- **iPad zeigt nichts:** Mac-IP prüfen, beide im selben WLAN? Firewall unter Systemeinstellungen → Netzwerk → Firewall: Python erlauben.
- **Port belegt:** `STREAMDECK_PORT=8090 ./start.command`
- **Albumauswahl meldet „Keine Erlaubnis für die Fotos-App“:** Systemeinstellungen → Datenschutz & Sicherheit → Automation → Terminal → **Fotos** einschalten, dann den Server neu starten. Steht der Eintrag dort nicht, im Terminal einmal `osascript -e 'tell application "Photos" to get name of albums'` ausführen, dann fragt macOS nach.
- **Song wird nicht angezeigt:** Spotify muss die Desktop-App sein, und Automation für Spotify muss erlaubt sein.

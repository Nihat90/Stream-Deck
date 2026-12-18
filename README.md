# iPad Stream Deck

Dein altes iPad als Bedienfeld für den Mac. Der Mac ist der Server, das iPad zeigt die Oberfläche in Safari.

## Ordnerstruktur

```
StreamDeck/
├── start.command        Doppelklick startet alles
├── server.py            Python/Flask-Server (Aktionen, Live-Werte, Fotos)
├── security.py          Schutz: Kopplung per PIN, nur Heimnetz, Befehle nur am Mac
├── pairing.json         gekoppelte Geräte (entsteht beim ersten Koppeln, nicht im Repo)
├── photos_library.py    Bilder aus der Fotos-App (Export per AppleScript)
├── spotify_api.py       Spotify-Playlists über die Web API (optional)
├── spotify.json         deine Spotify-Client-ID (optional, nicht im Repo)
├── prayer.py            Gebetszeiten von Diyanet (mit Tagescache)
├── requirements.txt     flask, flask-sock, certifi
├── default_config.json  Beispielkacheln für den ersten Start
├── config.json          deine Kacheln und Seiten (entsteht beim ersten Speichern, nicht im Repo)
└── public/
    ├── index.html       Oberfläche fürs iPad (ES5, läuft auf iOS 12)
    ├── backend.js       Verbindung zum Mac (WebSocket, sonst Polling)
    └── prayer.js        Gebetszeiten-Kachel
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
| **Automation** | Terminal → System Events, Spotify, Finder, **Fotos**, dein Browser (Chrome oder Safari, für YouTube Music) | AppleScript-Steuerung; macOS fragt beim ersten Button-Druck selbst nach, dann **OK** klicken. „Fotos“ wird beim ersten Öffnen der Albumauswahl abgefragt |
| **Dateien und Ordner** | Terminal → Bilder | Fotos aus einem Ordner lesen (Abfrage erscheint beim ersten Diashow-Aufruf) |

Klappt ein Tastenkürzel nicht: Terminal in **Bedienungshilfen** einmal aus- und wieder einschalten und den Server neu starten.

## 3. Auf dem iPad öffnen

1. iPad und Mac im selben WLAN.
2. Safari öffnen, die Adresse aus dem Terminal eingeben (z. B. `http://192.168.178.23:8080`).
3. Beim ersten Mal fragt das iPad nach einem **PIN**. Er steht im Terminalfenster auf dem Mac (`iPad koppeln (nur einmal noetig):  PIN  123456`). PIN eingeben, **Koppeln** tippen, fertig. Danach fragt das iPad nie wieder, auch nicht nach einem Neustart des Servers.
4. **Teilen → Zum Home-Bildschirm**. Ab dann startet das Stream Deck im Vollbild ohne Adressleiste. Die Home-Bildschirm-App hat auf iOS 12 einen eigenen Speicher und fragt deshalb evtl. noch einmal: dann den neuen PIN aus dem Terminal nehmen (jeder PIN gilt nur einmal).
5. Tipp: Auf dem iPad unter **Einstellungen → Anzeige & Helligkeit → Automatische Sperre → Nie**, damit es wach bleibt.

Damit die Adresse gleich bleibt, im Router dem Mac eine feste IP zuweisen (bei der FRITZ!Box: Heimnetz → Netzwerk → Gerät → „Immer dieselbe IPv4-Adresse zuweisen“).

## Fotoalbum

Die Fotokachel zeigt eine Diashow, standardmäßig aus der **Fotos-App**. Einmalig einrichten: **Bearbeiten** → Fotokachel antippen → unter **Album** dein Album wählen → **Speichern**. Einen Ordner brauchst du dafür nicht. Unter **Bilder aus** gibt es zwei Quellen:

- **Fotos-App (Album):** ein Album aus deiner Fotos-Mediathek, auch Alben in Ordnern. Tipp: Lege in der Fotos-App ein eigenes Album „Stream Deck“ an und ziehe die gewünschten Bilder hinein.
- **Ordner auf dem Mac:** z. B. `~/Pictures/StreamDeck`. JPG, PNG und HEIC gehen.

So funktioniert das Album: Der Mac exportiert die Bilder per AppleScript aus der Fotos-App in den Zwischenordner `.cache/library/` im Projekt und verkleinert sie für das iPad. Beim ersten Mal dauert das je nach Albumgröße ein paar Minuten; die Bilder erscheinen nach und nach. Danach gleicht der Mac das Album höchstens alle 15 Minuten ab (neue Bilder kommen dazu, entfernte verschwinden). Videos werden ausgelassen, pro Album werden höchstens die letzten 300 Bilder geholt.

- Die Fotos-App startet dafür im Hintergrund, das ist normal.
- **iCloud-Fotos:** Ist „Mac-Speicher optimieren“ eingeschaltet, liegen viele Bilder nur als Vorschau auf dem Mac. Die Fotos-App lädt sie beim Export selbst aus iCloud; das braucht Internet und dauert länger. Klappt es nicht, wird das Bild übersprungen und eine Stunde später erneut versucht.
- Den Zwischenordner `.cache/` kannst du jederzeit löschen, er wird neu aufgebaut.

## Seiten

Oben neben „Stream Deck“ stehen Tabs, sobald es mehr als eine Seite gibt; du kannst auch nach links oder rechts wischen. Unter **Config → Seiten** benennst du Seiten um, fügst weitere Kachelseiten hinzu oder entfernst sie. Im Bearbeiten-Dialog einer Kachel wählst du unter **Seite**, wo sie liegt.

In der `config.json` steht das so: `"pages": [{"id": "main", "title": "Start", "kind": "tiles"}, {"id": "spotify", "title": "Spotify", "kind": "spotify"}]`, und eine Kachel auf einer weiteren Seite hat `"page": "<id>"`.

## Spotify-Seite (optional)

Die Spotify-Seite zeigt den aktuellen Song mit Cover und Steuerung (Zufall, Zurück, Play/Pause, Weiter) und daneben deine Playlists. Ein Tipp auf eine Playlist spielt sie in der Spotify-App auf dem Mac.

Song und Steuerung kommen per AppleScript direkt aus der Spotify-App. **Die Playlists** gibt es nur über die Spotify Web API, und dafür brauchst du einmalig eine eigene Developer-App. Ohne sie bleibt die Spotify-Seite ausgeblendet, sonst ändert sich nichts.

Voraussetzung: Spotify verlangt seit Februar 2026 für solche privaten Developer-Apps ein **Spotify-Premium-Konto**.

1. Auf dem Mac <https://developer.spotify.com/dashboard> öffnen und mit deinem Spotify-Konto anmelden (beim ersten Mal die Bedingungen bestätigen).
2. **Create app** wählen und ausfüllen:
   - App name: `Stream Deck`, App description: `iPad Stream Deck`
   - Redirect URI: `http://127.0.0.1:8080/api/spotify/callback` eintragen und **Add** drücken (genau so, mit `127.0.0.1`, nicht `localhost`; bei anderem Port die Zahl anpassen)
   - Bei „Which API/SDKs are you planning to use?“ **Web API** ankreuzen, Bedingungen bestätigen, **Save**.
3. In der App auf **Settings** gehen und die **Client ID** kopieren. Ein Client Secret brauchst du nicht.
4. Im Terminal (die ID einsetzen):
   ```
   echo '{"client_id": "HIER_DEINE_CLIENT_ID"}' > ~/StreamDeck/spotify.json
   ```
5. Server neu starten (Terminalfenster schließen, `start.command` erneut öffnen). Auf dem iPad erscheint jetzt der Tab **Spotify**.
6. Dort auf **Mit Spotify verbinden** tippen. Auf dem Mac öffnet sich der Browser mit der Spotify-Anmeldung: anmelden und **Zustimmen**. Danach steht dort „Mit Spotify verbunden“, und die Playlists erscheinen auf dem iPad.

Die Anmeldung bleibt gespeichert (Datei `.spotify_token.json`, nicht im Repo). Zum Abmelden diese Datei löschen.

Meldet die Seite „Spotify verweigert den Zugriff (403)“: Im Developer-Dashboard in deiner App unter **User Management** deinen Namen und die E-Mail deines Spotify-Kontos eintragen, und prüfen, ob das Konto Premium hat.

Einzelne Playlists, Alben oder Songs kannst du auch auf normale Kacheln legen: Aktion **Spotify abspielen** und als Wert den Link aus Spotify (**Teilen → Link kopieren**). Das geht auch ohne Developer-App.

## Aktionen

| Typ | Beispiel-Wert |
|---|---|
| Tastenkürzel | `cmd+shift+4`, `ctrl+alt+left`, `f5` |
| App öffnen | `Spotify` |
| URL öffnen | `https://www.youtube.com` |
| Lautstärke | `up`, `down`, `mute` oder eine Zahl `0`–`100` |
| Medien | `playpause`, `next`, `previous`, `shuffle` (steuert Spotify oder YouTube Music, je nachdem was gerade läuft) |
| Spotify abspielen | `https://open.spotify.com/playlist/…` oder `spotify:album:…` |
| YouTube Music abspielen | `https://music.youtube.com/playlist?list=…`, ein Song- oder Mix-Link, oder leer für deine Lieblingssongs |
| Tonausgang wechseln | `Soundbar` oder `Soundbar\|MacBook` (jeder Tipp wechselt) |
| Terminal-Befehl | `say "Hallo"` |
| AppleScript | `tell application "Finder" to make new Finder window` |

Kacheln bearbeitest du direkt auf dem iPad über **Bearbeiten**; gespeichert wird in `config.json` auf dem Mac.

Jede Kachel kann unter **Größe** auf Normal (1x1), Breit (2x1), Hoch (1x2) oder Groß (2x2) gestellt werden; in der `config.json` steht das als `"w": 2` und `"h": 2`. Die Kacheln werden der Reihe nach in das erste freie Feld gelegt, in das sie passen, so bleiben keine Lücken.

## YouTube Music

Die Kachel **YouTube Music** (Aktion „YouTube Music abspielen“) öffnet YouTube Music im Browser des Mac und startet die Musik direkt. Ist schon ein YouTube-Music-Tab offen (Safari wird zuerst gefragt), wird er wiederverwendet. Sonst öffnet sie einen neuen Tab in dem Browser, der gerade läuft, also meist Safari, und erst wenn keiner läuft im Standardbrowser. Als Wert passt ein Link aus YouTube Music (**Teilen → Link kopieren**) zu einer Playlist, einem Album, Mix oder Song. Leer gelassen spielt sie deine Lieblingssongs („Mag ich“). Spotify wird dabei angehalten.

**YouTube-Music-Seite auf dem iPad:** Oben gibt es den Tab **YouTube Music**. Er zeigt Cover, Titel und Fortschritt mit Zurück/Play/Weiter, dazu drei Listen: **Warteschlange** (antippen springt zu dem Song), **Playlists** aus deiner Mediathek und **Suche** nach Songs, Künstlern, Alben und Playlists. Die Musik läuft im Browser auf dem Mac, das iPad ist nur die Fernbedienung; am Mac musst du nichts anfassen. Ist am Mac kein YouTube-Music-Tab offen, startet ein Tipp auf „Lieblingssongs abspielen“ ihn. Playlists und Suche brauchen die JavaScript-Erlaubnis unten und dass du im Browser bei YouTube Music angemeldet bist. Entfernst du die Seite unter **Konfiguration → Seiten**, kommt sie nicht wieder, du kannst sie dort aber neu hinzufügen.

Danach steuern die normalen Kacheln **Play/Pause**, **Weiter** und **Zurück** YouTube Music, und **Läuft gerade** zeigt Titel und Interpret. Sobald Spotify wieder spielt, gehen sie an Spotify.

Einmalig einrichten (im Browser, in dem du bei YouTube Music angemeldet bist):

- **Chrome:** Menü **Darstellung → Entwickler → JavaScript von Apple Events erlauben**.
- **Safari:** **Safari → Einstellungen → Erweitert → „Funktionen für Webentwickler anzeigen“**, dann Menü **Entwickler → JavaScript von Apple Events erlauben**. Außerdem auf music.youtube.com: **Safari → Einstellungen für music.youtube.com → Automatische Wiedergabe → Alle automatische Wiedergabe erlauben**.
- Beim ersten Tipp fragt macOS, ob Terminal den Browser steuern darf: **OK**.

Ohne die JavaScript-Erlaubnis öffnet die Kachel trotzdem die Musik, und Play/Pause/Weiter laufen dann über die Medientasten des Mac. Nur „Läuft gerade“ bleibt dann leer.

### Musik bei gesperrtem Mac (eigener Player, optional)

Ist der Mac gesperrt oder der Bildschirm aus, startet ein normaler Browser keine Musik in Tabs, die man nicht sieht. Wer das braucht, stellt **Konfiguration → YouTube Music abspielen in → Eigenem Chrome-Fenster** ein. Dann spielt der Server YouTube Music in einem **eigenen Chrome-Fenster** (dem „Player“). Standard ist das nicht mehr, weil man in dem frischen Chrome-Profil erst die Cookie-Abfrage von YouTube bestätigen und sich anmelden muss. Den startet er selbst mit Einstellungen, die das Anhalten im Hintergrund abschalten, und steuert ihn direkt. Dafür braucht es kein AppleScript und keine „JavaScript von Apple Events“-Erlaubnis. Google Chrome muss installiert sein.

Einmalig: Auf der YouTube-Music-Seite auf dem iPad auf **„Im Player bei YouTube Music anmelden“** tippen. Am Mac öffnet sich ein Chrome-Fenster: dort mit deinem Google-Konto anmelden und das Fenster offen lassen. Der Player hat ein eigenes Profil (Ordner `.player-profile`), dein normaler Chrome bleibt unverändert. Beim nächsten Abspielen startet der Player neu und bleibt angemeldet.

Solange der Server läuft, verhindert er außerdem, dass der Mac einschläft (`caffeinate`; der Bildschirm darf ausgehen). Abschalten unter **Config → Mac wach halten → Nein**. Bei zugeklapptem MacBook ohne externen Bildschirm schläft der Mac trotzdem, dann geht nichts. Zurück zum normalen Browser: **Konfiguration → YouTube Music abspielen in → Geöffnetem Browser**; ein noch offenes Player-Fenster schließt der Server dann innerhalb einer Minute.

### YouTube Music auf dem Fernseher

Ist am Mac gerade ein anderer Benutzer angemeldet, gibt macOS Programmen deines Benutzers keinen Ton aus. Dann hilft auch der Player nicht. Läuft der Fernseher per HDMI an der Soundbar, spielt YouTube Music besser direkt in der YouTube-App des Fernsehers. Das iPad steuert dann den Fernseher.

1. Fernseher an, YouTube-App öffnen, dort **Einstellungen → Mit TV-Code verknüpfen**.
2. Auf dem iPad **Config → YouTube Music abspielen auf → dem Fernseher**, den Code eingeben und auf **Koppeln** tippen.
3. Fertig. Playlists, Suchergebnisse und die YouTube-Music-Kachel starten jetzt auf dem Fernseher, und Play/Pause/Weiter steuern ihn.

Die Suche funktioniert ohne Mac-Browser. Deine eigenen Playlists liest der Mac aus YouTube Music am Mac (Player oder Browser). Deine Lieblingssongs („Mag ich“) und private Playlists lassen sich nicht direkt auf dem Fernseher starten, öffentliche Playlists, Alben und Songs schon. Der Fernseher muss an sein und die YouTube-App laufen.

## Internetradio auf dem iPad

Oben gibt es den Tab **Radio**. Unter **Deutschland** und **Türkei** stehen die beliebtesten Sender, unter **Suche** findest du jeden anderen Sender. Mit dem Stern ★ legst du Lieblingssender unter **Favoriten** ab. Gespeichert wird in `config.json`.

Die Musik spielt **direkt auf dem iPad**, der Mac liefert nur die Senderliste (aus dem freien Verzeichnis radio-browser.info). Darum läuft das Radio auch, wenn am Mac ein anderer Benutzer angemeldet ist. Für die Soundbar koppelst du das iPad einmal per Bluetooth: Soundbar auf **BT**, **Source** 5 Sekunden halten, dann am iPad unter **Einstellungen → Bluetooth** verbinden. Die Lautstärke regelst du mit den Tasten am iPad oder an der Soundbar.

**Warum spielt es manchmal am iPad statt an der Soundbar?** Die Soundbar spielt per Bluetooth immer nur von einem Gerät. Hängt sie noch am Mac (z. B. nach YouTube Music oder Spotify), bekommt das iPad sie nicht. Darum gibt der Mac die Soundbar beim Start eines Senders automatisch frei (`blueutil --disconnect`) und hält Spotify bzw. YouTube Music am Mac an. Ausschalten: `"radioRelease": "off"` unter `settings` in `config.json`. Verbinden kann eine Webseite Bluetooth nicht selbst, und iOS 12 lässt das auch nicht über das Kontrollzentrum zu. Darum einmal am iPad **Einstellungen → Bluetooth → Soundbar** antippen. Ist die Soundbar verbunden, wechselt der Knopf **Ausgabe** im Radio-Tab mit einem Tipp zwischen iPad und Soundbar (die iOS-Auswahl für AirPlay und Bluetooth). Tipp: War das iPad das zuletzt verbundene Gerät, verbindet sich die Soundbar beim Einschalten auf BT oft von selbst wieder.

Das Radio läuft, solange die Stream-Deck-Seite offen ist, auch im Ruhemodus (schwarze Uhr). Bricht die Verbindung ab (WLAN-Aussetzer, Sender trennt), verbindet sich das iPad selbst neu. Während das Radio läuft, lädt die Seite nach einem Update nicht neu, sondern erst nach dem Stoppen. Die Musik-Kachel auf der Startseite zeigt dann den Sender; Play/Pause stoppt das Radio, Weiter/Zurück blättert durch deine Lieblingssender.

**Wichtig:** Sperrt sich das iPad selbst (Einstellungen → Anzeige & Helligkeit → **Automatische Sperre**), hält iOS das Radio in der Home-Bildschirm-App an, und eine Webseite kann es danach nicht ohne Tipp wieder starten. Stell die automatische Sperre auf **Nie**, der Ruhemodus übernimmt das Abdunkeln.

## Soundbar (Bluetooth)

Die Kachel **Soundbar** (Aktion „Tonausgang wechseln“, Wert `Soundbar|MacBook`) schaltet den Ton des Mac auf die Soundbar und beim nächsten Tipp zurück auf die MacBook-Lautsprecher. Ist die Soundbar gerade nicht verbunden, verbindet der Mac sie selbst per Bluetooth.

Einmalig einrichten:

1. Homebrew installieren, falls noch nicht vorhanden (Anleitung auf https://brew.sh), dann im Terminal:
   `brew install switchaudio-osx blueutil`
2. Soundbar koppeln (Samsung HW-Q60T): mit **Source** auf **BT** stellen, **Source** etwa 5 Sekunden halten, bis „BT PAIRING“ erscheint, dann am Mac unter **Systemeinstellungen → Bluetooth** die Soundbar verbinden.
3. Server neu starten. Heißt die Soundbar im Bluetooth-Menü anders (z. B. „[AV] Samsung Soundbar Q60T“), reicht ein Teil des Namens als Wert, z. B. `Samsung|MacBook`.

Die HW-Q60T hat kein WLAN und kein AirPlay, deshalb läuft das über Bluetooth. Läuft der Fernseher per HDMI an der Soundbar, wechselt sie beim Verbinden auf BT; zurück zum Fernseher geht es mit **Source** an der Soundbar.

**Automatisch auf die Soundbar:** Startest du YouTube Music oder eine Spotify-Playlist vom iPad, schaltet der Mac den Ton selbst auf die Soundbar (und verbindet sie per Bluetooth, falls nötig). Abschalten unter **Konfiguration → Musik automatisch auf die Soundbar**. Auf der YouTube-Music-Seite zeigt der Knopf unter der Steuerung, wo der Ton gerade läuft; antippen wechselt zwischen Soundbar und MacBook.

## Startseite und Designs

Die Startseite zeigt das Fotoalbum groß rechts. Links stehen die Gebetszeiten (Countdown und alle sechs Zeiten des Tages) und darunter die Musik-Kachel. Deine Buttons (Screenshot, Mikro aus …) stehen als Kurzbefehle darunter, bei wenig Platz unter dem Foto. Hochkant steht das Foto oben, Gebetszeiten und Musik nebeneinander darunter. Weitere Layouts unter **Config → Startseite**: „Foto groß in der Mitte“ (die Bühne mit schwebenden Kacheln) und „Raster“.

Es gibt vier **Designs**. Du wechselst sie mit dem Design-Knopf oben rechts (jedes Antippen nimmt das nächste) oder unter **Config → Design**:

| Design | Aussehen |
|---|---|
| **Nacht** | dunkel und ruhig (Standard) |
| **Cimbom** | Gelb-Rot mit gestreifter Leiste und gelbem Fotorahmen |
| **Galerie** | das Foto füllt den ganzen Bildschirm, die Kacheln liegen halbdurchsichtig darüber |
| **Hilal** | hell, Creme und Petrol, Serifenschrift, Foto im weißen Bilderrahmen |

In „Foto rechts“ nehmen die Kacheln die Farben des Designs an. Ruhemodus, Gebetszeit-Wecken, Ramazan-Modus und Laufschrift gibt es in allen Designs; den Nachthimmel im Ramazan zeigt nur „Nacht“, die anderen Designs zeigen die Ramazan-Leiste in ihren Farben.

**Fotos ansehen:** Ein Tipp auf das Foto öffnet die Bilder im Vollbild, beginnend mit dem gerade gezeigten. Blättern mit den Pfeilen links/rechts, durch Wischen oder Tippen auf die Bildränder. „Pause“ hält die automatische Diashow an.

Beim ersten Öffnen nach diesem Update stellt das iPad eine Startseite mit „Foto groß in der Mitte“ einmalig auf „Foto rechts“ um (`settings.layoutVersion` 3). Zurück geht es unter **Config → Startseite**.

Beim ersten Öffnen nach dem Update baut das iPad eine ältere `config.json` einmalig um: Uhr- und CPU-Kachel fallen weg (die Uhrzeit steht jetzt in der Gebetszeiten-Kachel), Läuft gerade, Play/Pause, Zurück, Weiter, Lautstärke, Spotify, YouTube Music und Soundbar werden zu einer **Musik-Kachel**. Eigene Kacheln, Album, Gebetszeiten-Ort und Links bleiben. Die alte Datei sichert der Mac vorher als `config.vor-neuem-layout.json`; zurück geht es mit `cp config.vor-neuem-layout.json config.json` und Neustart (dann aber `"layoutVersion": 2` in settings ergänzen, sonst wird wieder umgebaut).

Gebetszeiten: Ab 60 Minuten vor der nächsten Zeit färbt sich die Kachel stufenlos rot, in den letzten 15 Minuten pulsiert zusätzlich ein heller Rand.

## Laufschrift: nächstes Galatasaray-Spiel

Unten läuft eine Leiste mit dem nächsten Spiel (Datum, Uhrzeit in deutscher Zeit, Gegner, Wettbewerb). Der Mac holt den Spielplan ohne Anmeldung bei ESPN (Süper Lig, Pokal, Europapokal) und ergänzt ihn aus dem Kalender von fixtur.es (auch Süper Kupa und Pokalspiele ohne feste Uhrzeit). Er speichert ihn in `.cache/football/` zwischen (alle 3 Stunden neu). Kommt nichts, zeigt die Leiste den Grund; zum Prüfen am Mac http://localhost:8080/api/football?refresh=1 öffnen. Ein/aus und Laufrichtung: **Config**. Anderes Team: `settings.ticker.team` (ESPN-Team-ID) und `name` in der Konfiguration.

## Ramazan-Modus

Im Ramazan zeigt das iPad einen Nachthimmel, goldene Kachelränder und oben eine Leiste mit Countdown: tagsüber bis İftar (Akşam), nachts bis zum Ende von Sahur (İmsak); nach İftar 30 Minuten „Hayırlı iftarlar!“. Die Zeiten kommen aus der Gebetszeiten-Kachel, den Monat erkennt der Modus am Hicri-Datum von Diyanet. Unter **Config → Ramazan-Modus**: Automatisch (Standard), Jetzt an (zum Testen) oder Aus.

## Ruhemodus

Nach einer Weile ohne Berührung wird das iPad schwarz und zeigt nur eine gedimmte Uhr. Ein Tipp holt die Kacheln zurück, ohne eine Kachel auszulösen. Die Zeit stellst du unter **Konfiguration → Ruhemodus** ein (Standard 5 Minuten, oder **Aus**). Beim Bearbeiten, in Dialogen und in der Diashow bleibt der Bildschirm an.

Ehrlich gesagt: Das iPad Air hat ein LCD, dessen Hintergrundbeleuchtung auch bei schwarzem Bild leuchtet. Der Ruhemodus spart deshalb nur etwas Strom (keine Animationen, weniger Rechenarbeit). Eine Webseite kann die Helligkeit nicht senken und keine Annäherung erkennen. Am meisten sparst du, wenn das iPad am Ladekabel bleibt, mit niedriger Helligkeit (Kontrollzentrum), oder mit **Einstellungen → Anzeige & Helligkeit → Automatische Sperre** und Aufwecken per Home-Taste.

Vor jeder Gebetszeit (außer Güneş) geht der Bildschirm von selbst an, standardmäßig 45 Minuten vorher, und bleibt bis 10 Minuten danach an. Einstellbar unter **Config → Vor Gebetszeit aufwecken** (Aus, 15–90 Min.). Das klappt nur, solange iOS das iPad nicht sperrt: Einstellungen > Anzeige & Helligkeit > Automatische Sperre auf „Nie“ und das iPad am Strom lassen.

## Gebetszeiten (Diyanet)

Neue Kachel → Typ **Live-Info** → Quelle **Gebetszeiten (Diyanet)**. Dann Land, Stadt und Bezirk wählen oder auf **Standort vorschlagen** tippen (der Mac schätzt den Ort über seine Internetverbindung). Die Kachel zeigt die nächste Gebetszeit mit Countdown; antippen zeigt alle Zeiten des Tages (İmsak, Güneş, Öğle, İkindi, Akşam, Yatsı).

Der Mac holt die Zeiten von der Diyanet-Webseite (namazvakitleri.diyanet.gov.tr), bei Problemen vom Spiegel ezanvakti.emushaf.net, und speichert sie für mehrere Wochen in `.cache/prayer/`. Ohne Internet läuft die Kachel mit diesem Vorrat weiter.

Optional: Wer Zugangsdaten für die offizielle Diyanet-API hat (awqatsalah.diyanet.gov.tr), legt neben `server.py` eine Datei `diyanet_login.json` an. Sie wird dann zuerst genutzt und bleibt außerhalb des Repos:

```json
{ "email": "du@example.com", "password": "dein-passwort" }
```

## Sicherheit

Aus dem Internet ist der Server nicht erreichbar, solange du im Router **keine Portfreigabe** für 8080 einrichtest (bitte auch nicht tun). Im eigenen WLAN schützen ihn drei Dinge:

1. **Kopplung per PIN.** Nur gekoppelte Geräte dürfen etwas abfragen oder auslösen. Der PIN steht beim Start im Terminal und gilt nur für ein Gerät; danach gibt es automatisch einen neuen. Nach 5 falschen Versuchen kommt ein neuer PIN und eine Sperre, die jedes Mal länger wird. Der Mac selbst (`http://localhost:8080`) braucht keinen PIN.
2. **Terminal-Befehle und AppleScripts nur am Mac.** Vom iPad aus lassen sich solche Kacheln benutzen, verschieben, umbenennen und löschen, aber nicht neu anlegen oder ändern. Das gilt auch für „URL öffnen“ mit anderen Adressen als `http(s)://` und „App öffnen“ mit einem Dateipfad. Zum Anlegen am Mac im Browser `http://localhost:8080` öffnen und dort bearbeiten; das iPad übernimmt die Kachel sofort.
3. **Nur Heimnetz, keine fremden Webseiten.** Der Server antwortet nur auf Adressen aus dem Heimnetz (192.168.x.x, 10.x.x.x usw.) und nur, wenn er über seine IP-Adresse, `localhost` oder `name.local` aufgerufen wird. Anfragen, die eine fremde Webseite im Browser heimlich an den Mac schickt, werden abgewiesen.

**Geräte verwalten:** Am Mac `http://localhost:8080/geraete` öffnen. Dort stehen der aktuelle PIN und alle gekoppelten Geräte; **Entfernen** sperrt ein Gerät sofort aus (es muss sich dann neu koppeln). Alles neu: Server beenden und `pairing.json` löschen.

Ruft man den Mac über einen eigenen Namen auf (nicht IP und nicht `.local`), diesen Namen beim Start erlauben: `STREAMDECK_HOSTS=meinmac.fritz.box ./start.command`.

## Probleme

- **iPad zeigt nichts:** Mac-IP prüfen, beide im selben WLAN? Firewall unter Systemeinstellungen → Netzwerk → Firewall: Python erlauben.
- **iPad fragt plötzlich wieder nach dem PIN:** Das Gerät wurde unter `/geraete` entfernt, `pairing.json` gelöscht, oder Safari-Daten wurden gelöscht. Einfach neu koppeln.
- **Kachel mit Terminal-Befehl lässt sich auf dem iPad nicht speichern:** Absicht, siehe „Sicherheit“. Am Mac unter `http://localhost:8080` anlegen.
- **Port belegt:** `STREAMDECK_PORT=8090 ./start.command`
- **Albumauswahl meldet „Keine Erlaubnis für die Fotos-App“:** Systemeinstellungen → Datenschutz & Sicherheit → Automation → Terminal → **Fotos** einschalten, dann den Server neu starten. Steht der Eintrag dort nicht, im Terminal einmal `osascript -e 'tell application "Photos" to get name of albums'` ausführen, dann fragt macOS nach.
- **Song wird nicht angezeigt:** Spotify muss die Desktop-App sein, und Automation für Spotify muss erlaubt sein. Bei YouTube Music: JavaScript von Apple Events im Browser erlauben (siehe oben).
- **YouTube Music öffnet, spielt aber nicht:** In Safari die automatische Wiedergabe für music.youtube.com erlauben (siehe oben) oder Chrome als Standardbrowser nutzen.
- **Soundbar-Kachel meldet „SwitchAudioSource fehlt“:** `brew install switchaudio-osx blueutil` ausführen und den Server neu starten.

## Stromsparen

Der Server fragt Lautstärke, Song und Tonausgang nur ab, solange ein iPad wach ist: alle 3 Sekunden, wenn Musik läuft, sonst alle 8 Sekunden. Im Ruhemodus des iPads (schwarzer Bildschirm mit Uhr) oder ohne verbundenes iPad macht er gar nichts und holt beim Aufwachen sofort frische Werte. Die CPU wird nur gemessen, wenn es eine CPU-Kachel gibt. Der eigene YouTube-Music-Player (Chrome) schließt sich nach 20 Minuten ohne Musik und startet beim nächsten Abspielen wieder.

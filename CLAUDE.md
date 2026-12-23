# goodnews-shorts

Pipeline vom Artikel-Link zum sendefertigen Short (1080×1920): Sprecherspur,
Bilder, eingebrannte Untertitel, Musikbett, Endcard. Fünf Stufen (1, 2, 4, 5,
6 — die Faktenprüfung, früher Stufe 3, ist entfallen), dazwischen ein
Zwischenstopp, an dem ein Mensch das Skript liest und freigibt.

> **Lies zuerst [`docs/projektstand.md`](docs/projektstand.md).** Dort steht,
> was läuft, was nie live gelaufen ist, was auf diesem Rechner eingerichtet ist
> und welche Entscheidung offen ist. Diese Datei hier ist nur die Kurzfassung.

## Sprache

Das Projekt ist durchgehend deutsch: Code-Bezeichner, Kommentare, Docstrings,
CLI-Ausgaben, Dokumentation, Commit-Nachrichten. Antworte dem Nutzer auf
Deutsch.

Quelltext benutzt ASCII-Ersatzschreibungen (`Woerter`, `laeuft`) — das ist
Absicht und betrifft nur Bezeichner und Kommentare. **Alles, was vorgelesen
oder angezeigt wird, braucht echte Umlaute.** Genau daran ist schon einmal
etwas schiefgegangen: Die Testvorlage schrieb `zurueck`, und die Sprachsynthese
las brav `zu-ru-eck`. `tests/test_models.py::test_testdaten_benutzen_echte_umlaute`
hält das jetzt fest.

## Befehle

```bash
uv run pytest                  # 494 Tests, muss grün sein
uv run ruff check src/ tests/
uv run shorts web              # Oberfläche auf http://127.0.0.1:8765 (läuft als Dienst, s. u.)
uv run shorts list
uv run shorts themen           # Themenvorschläge aus den Feeds
uv run shorts status latest
uv run shorts zahlen           # YouTube-Zahlen je Video, Median je Prompt-Fassung
```

Die Pipeline-Befehle stehen in [`docs/bedienung.md`](docs/bedienung.md).

## Zwei Regeln, die nicht verhandelbar sind

**Timecodes entstehen ausschließlich aus per `ffprobe` gemessenen Audiolängen.**
Das ist im Datenmodell erzwungen: `Segment` hat kein Zeitfeld, Zeiten gibt es
nur in `TimedSegment` und `Timeline`, und die erzeugt allein Stufe 4. Wer dort
ein Zeitfeld ergänzt, hebelt den Kern des Entwurfs aus.

**Kein Stilmerkmal gehört in den Code.** Farben, Schrift, Zoomfaktor,
Sicherheitszonen, Musikpegel, Wortbudget — alles steht in `style.yaml`. Ein
Literal im Code, das den Kanal betrifft, ist ein Fehler.

## Was leicht übersehen wird

- **Stufe 2 läuft über den eigenen vLLM-Server**, nicht über die Claude-API
  (`llm.anbieter: openai`, `basis_url` in `style.yaml`, Schlüssel `LLM_API_KEY`
  in `.env`). Seit 09.11.2026 eingebaut. **Skripte schreibt seit 11.12.2026
  `sw-coder-xhigh`** (Qwen4; `llm.skript_modell`, `skript_max_tokens: 100000`,
  `timeout_s: 900` — 34.000 bis 100.000 Tokens Denken, 3 bis 8 Minuten je
  Anlauf; mit 32.000 kam es nie aus dem Denken heraus. Läuft es bis zur
  Grenze, versucht Stufe 2 es neu. Abschnitt 53; Prompt v24 „Der rote
  Faden“), Faktenprüfung und Themensuche bleiben bei `sw-gemma`
  (`llm.model`). Skript vor Freigabe weiter lesen (`docs/projektstand.md`,
  Abschnitte 27 und 44).
  Prüfen mit `shorts llm-test`.
- **Der Autopilot** (seit 11.11.2026, `autopilot.py`, `autopilot` in
  `style.yaml`): Themensuche So/Mi 18 Uhr, Bilder nach der Freigabe (nur mit
  `quelle: server`), Rückblick Di/Do/So 10 Uhr (eigener YouTube-Platz 19 Uhr,
  zusätzlich zum Kurzvideo). **Hochgeladen wird nur, was
  Christian vorgemerkt hat** (seit 17.11.2026, `autopilot.nur_vorgemerkte`,
  Knopf „Vormerken"): YouTube geplant, eins je Tag, TikTok als Entwurf am selben Tag 8 Uhr —
  Direct Post bekommt ein Ein-Kanal-Werkzeug nicht (`docs/backlog.md`).
  Scheitert ein
  Upload, steht es rot oben auf jeder Seite. Nur in einem Prozess (Dateisperre); Prüfserver mit
  `--ohne-autopilot`. Tests schalten ihn in `conftest.py` ab.
- **Faktenprüfung ist eine Lesehilfe, keine Sperre** (seit 11.11.2026,
  `stages/fakten.py`): Gemma gleicht das Skript mit dem Artikel ab, die
  Befunde stehen auf der Projektseite. Für automatische Freigabe gemessen
  untauglich — Abschnitt 31 in `docs/projektstand.md`. Seit 13.11.2026 setzt
  sie ihre Vorschläge vor der Freigabe selbst ein (zurücknehmbar,
  Abschnitt 34).
- **Der Veröffentlichen-Knopf bedient nur YouTube.** TikTok bekommt das
  Video als **Entwurf in den Posteingang** (Scope `video.upload`); gepostet
  wird in der TikTok-App. Der Direct-Post-Audit wurde am 05.10.2026
  abgelehnt; die Direct-Post-Seite ist seit 23.11.2026 aus dem Code entfernt.
  Schlüssel in `.env`, Tokens unter `.zugang/`.
  Einzelheiten in [`docs/veroeffentlichen.md`](docs/veroeffentlichen.md).
- **Bilder rechnet wieder ComfyUI lokal** (`visual.quelle: comfyui`, seit
  13.11.2026). Vom 10. bis 13.11. kamen sie vom eigenen Server (FLUX 3 Klein,
  rund 8 s je Bild); das lässt sich mit `quelle: server` zurückschalten
  (Abschnitt 29 in `docs/projektstand.md`; Lizenz ungeprüft). Lokal gibt es
  keine Bilder direkt nach der Freigabe, nur nachts.
- **Lokales Bildmodell ist Z-Image Turbo** (seit 07.10.2026, vorher FLUX.2 Klein 4B):
  rund 12 Minuten je Bild. Deshalb startet das Einlesen eines Skripts nichts
  mehr; die Bilder rechnet der Nachtlauf, der um `nachtlauf.start` von selbst
  beginnt, solange `shorts web` läuft.
- **Die Oberfläche läuft als Hintergrunddienst** (seit 19.11.2026,
  LaunchAgent `local.goodnews-shorts.web`): Neu starten mit
  `launchctl kickstart -k gui/$(id -u)/local.goodnews-shorts.web`, Ausgabe in
  `~/Library/Logs/goodnews-shorts/web.log`. **Nie im Terminal der Claude-App
  starten** — deren nächtliches Update hat so am 19.11. den Nachtlauf
  beendet. Einzelheiten in `docs/bedienung.md`.
- **Vom Handy:** `shorts web --wlan` — zweiter Server im WLAN, HTTPS mit
  eigener Zertifizierungsstelle und Schlüssel unter `.zugang/wlan/`.
  Einsprechen im Browser, Video baut sich danach von selbst.
- **Die Stimme ist geklont** (seit 17.11.2026, `voice.engine: klon`):
  Qwen3-TTS spricht mit Christians Stimme, lokal über mlx-audio in eigenem
  Python (`~/stimmklon/.venv`, `werkzeuge/stimmklon.py`). Ablauf: Freigeben
  genügt, der Nachtlauf rechnet Bilder, gibt ComfyUI frei und baut dann jedes
  Projekt, dem nur das Video fehlt (`Nachtwache.zu_bauen`). 8,5 GB
  Speicherspitze — nicht neben ComfyUI. Einrichten in
  [`docs/stimmklon.md`](docs/stimmklon.md), Messwerte Abschnitt 36.
- **Zwei Formate.** Kurzvideos (sechs Segmente, rund 20 s) für Reichweite;
  der **Wochenrückblick** (`rueckblick.py`) setzt mehrere fertige zu einem
  über 60 s zusammen — TikTok zahlt nur dafür. Er hat eigene Grenzen
  (`notes.max_dauer_s`), der Nachtlauf lässt ihn aus.
- **Bilder brauchen ComfyUI** unter `~/ComfyUI`. Ohne läuft alles andere;
  `--platzhalter-bilder` erzeugt gekennzeichnete Platzhalter. Prüfen mit
  `shorts comfy-test`.
- **Der Nachtlauf prüft nur auf Hände ohne Körper.** Die Handregel
  (`werkzeuge/haende.py`) rechnet mit dem Python von ComfyUI, weil das Projekt
  kein torch hat. Motiv- und Anatomieprüfung per Sprachmodell sind gemessen,
  verworfen und aus dem Code entfernt — Zahlen in `docs/projektstand.md`,
  Abschnitt 12.
- **Das Wortbudget hängt an der Stimme.** Nach jedem Stimmen- oder
  Tempowechsel `shorts calibrate` laufen lassen und `structure.word_budget`
  nachziehen — sonst bricht Stufe 4 mit „zu lang" ab. Seit 25.11.2026 40 bis
  54 Wörter; die Pointe spricht der Klon nach eigener Referenz aus
  Christians Schlusssätzen (`voice.klon_pointe_referenz`), die Musik setzt
  aus, 1 s Pause davor — Abschnitt 50.
- **Der Rechner hat 16 GB.** Bildmodelle nur quantisiert (GGUF). bf16 passt
  nicht, fp8 rechnet auf Apple Silicon gar nicht. Einzelheiten in
  [`docs/comfyui.md`](docs/comfyui.md).
- **Vor dem Ändern von `style_suffix`** bedenken: Danach sehen ältere Videos
  anders aus als neue. Er ist der stärkste Hebel für Wiedererkennung.

## Geparkte Ideen

[`docs/backlog.md`](docs/backlog.md) sammelt Ideen, die noch nicht dran sind
(englischer Kanal, Open Source, TikTok-Direktpost, Bilder auf Server,
Videoclips, Prompt nach Zahlen). Jede nennt, **wann sie wieder auf den Tisch gehört**. Berührt eine
Aufgabe so einen Anlass, die passende Idee kurz vorschlagen — nicht ungefragt
umsetzen. Neue Ideen des Nutzers dort unter „Offen" eintragen.

## Arbeitsweise in diesem Projekt

Vermutungen über Laufzeitverhalten werden gemessen, nicht geschätzt — das hat
sechs Befunde ergeben, die vom ursprünglichen Plan abweichen (Abschnitt 4 in
[`docs/projektstand.md`](docs/projektstand.md)). Wenn eine Annahme nicht
belegbar ist, gehört sie als offener Punkt in die Dokumentation, nicht als
Behauptung in den Code.

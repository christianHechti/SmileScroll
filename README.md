# goodnews-shorts

> **English:** A local pipeline that turns a news article link into a
> broadcast-ready vertical short (1080×1920): script via your own LLM server,
> human review before anything is produced, images via ComfyUI, cloned or
> recorded voice, burned-in subtitles, music bed. Built for a German
> good-news channel; code, comments and docs are in German. Licensed under
> AGPL-3.0. Channel branding and the music track are not part of this repo.

Vom Artikel-Link zum sendefertigen Short: Sprecherspur, Bilder, eingebrannte
Untertitel, Musikbett, fertiges MP4 in 1080×1920. Dazwischen ein Zwischenstopp,
an dem ein Mensch das Skript liest und freigibt.

```
shorts make <url>
URL → [1] Extraktion → [2] Skript
                            ↓
                     ⏸ Zwischenstopp: Freigabe
                            ↓
shorts render <projekt>
    → [4] Sprachsynthese → [5] Bilder → [6] Montage → short.mp4
```

Stufe 3, die Faktenprüfung, ist am 29.09.2026 entfallen. Die übrigen Stufen
behalten ihre Nummern.

Alles läuft lokal, außer Stufe 2 — sie braucht ein Sprachmodell. Es gibt einen
Weg auch ohne, siehe [Ohne API-Schlüssel](#ohne-api-schlüssel).

---

## Inhalt

- [Schnellstart](#schnellstart)
- [Einrichten](#einrichten)
- [Bedienung](#bedienung)
  - [In der Oberfläche](#in-der-oberfläche)
  - [Auf der Kommandozeile](#auf-der-kommandozeile)
  - [Ohne API-Schlüssel](#ohne-api-schlüssel)
  - [Die Stimme](#die-stimme)
- [Wie es aufgebaut ist](#wie-es-aufgebaut-ist)
  - [Die Stufen](#die-stufen)
  - [Module](#module)
  - [Zwei Regeln, die nicht verhandelbar sind](#zwei-regeln-die-nicht-verhandelbar-sind)
  - [Ein Projekt auf der Platte](#ein-projekt-auf-der-platte)
- [Entwickeln](#entwickeln)
- [Fallstricke](#fallstricke)
- [Weiterlesen](#weiterlesen)

---

## Schnellstart

```bash
brew install ffmpeg uv
uv sync
uv run pytest        # muss grün sein
uv run shorts web    # http://127.0.0.1:8765
```

Ohne weitere Einrichtung läuft die Oberfläche, und mit
`--platzhalter-bilder` entsteht auch schon ein vollständiges Video — nur mit
gekennzeichneten Platzhaltern statt echter Bilder.

---

## Einrichten

**Voraussetzungen:** macOS oder Linux, Python 3.12, `ffmpeg`, `uv`.

```bash
uv sync
```

`uv sync` bringt `opentimelineio` mit — es steht in der
Entwicklergruppe von `pyproject.toml`. **Nicht** mit `uv pip install`
nachinstallieren: `uv run` gleicht das venv gegen die Lockdatei ab und wirft
alles wieder heraus, was dort nicht deklariert ist. Genau daran ist einmal ein
Test rot geworden und zwei weitere wurden stumm übersprungen.

Für eine schlanke Installation ohne Entwicklerwerkzeug gibt es das Extra
`schnitt` (Timeline-Export). Die geklonte Stimme läuft in eigenem Python,
siehe [`docs/stimmklon.md`](docs/stimmklon.md).

**Sprachmodell (optional).** Nur für Stufe 2 und 3:

```bash
cp .env.example .env    # LLM_API_KEY eintragen (eigener Server, siehe style.yaml llm)
uv run shorts llm-test  # Anbindung pruefen
```

**Bilder (optional).** Stufe 5 spricht mit einer lokalen ComfyUI-Instanz:

```bash
cd ~/ComfyUI && .venv/bin/python main.py --listen 127.0.0.1 --port 8188
uv run shorts comfy-test    # prüft Anbindung, Workflow und Modellnamen
```

Einrichtung in [`docs/comfyui.md`](docs/comfyui.md). Ohne ComfyUI läuft alles
außer Stufe 5.

**Sprechtempo messen.** Das Wortbudget hängt an der Stimme:

```bash
uv run shorts calibrate
```

---

## Bedienung

### In der Oberfläche

```bash
uv run shorts web
```

Auf **http://127.0.0.1:8765** liegt alles: Artikel-Link einsetzen, Skript als
Manuskript lesen und ändern, freigeben, Video bauen. Dazu

- ein **Längenlineal**, das beim Tippen die Sprechdauer gegen die
  32-Sekunden-Grenze zeigt, gerechnet mit dem gemessenen Tempo deiner Stimme,
- die **Stimmenwahl** (schreibt nach `style.yaml`),
- **Fertiges Skript einlesen** für den Weg ohne API,
- **eigene Aufnahmen ablegen**, je Segment eine Datei,
- am Ende Video, Uploadfelder zum Kopieren und alle Dateien zum Herunterladen.

Das Kanallogo liegt als `assets/marke/logo.png` — es erscheint die ersten
drei Sekunden über dem Bild und auf der Endcard. Einstellungen dazu unter
`branding` in `style.yaml`.

Projekte lassen sich aus der Liste wegräumen. Sie wandern in den Papierkorb,
nicht ins Nichts.

### Auf der Kommandozeile

```bash
uv run shorts make https://example.org/artikel   # Stufen 1–2
# jetzt output/<projekt>/script.md lesen und ggf. ändern
uv run shorts approve latest                     # Freigabe
uv run shorts render latest                      # Stufen 4–6
```

`latest` steht überall für das zuletzt bearbeitete Projekt.

| Befehl | Wozu |
|---|---|
| `make <url>` | Stufen 1–2, endet am Zwischenstopp |
| `approve [projekt]` | Freigabe erteilen, Änderungen aus `script.md` übernehmen |
| `render [projekt]` | Stufen 4–6, erzeugt `short.mp4` |
| `preview [projekt]` | Erste Sekunde je Segment mit Sicherheitszonen |
| `redo-script`, `redo-voice`, `redo-images`, `redo-render` | einzelne Stufen wiederholen |
| `calibrate` | Sprechtempo messen, Wortbudget ableiten |
| `status [projekt]`, `list` | Was ist fertig, welche Projekte gibt es |
| `comfy-test` | ComfyUI-Anbindung prüfen |
| `web` | Oberfläche starten |

Schalter und Fehlerbehebung: [`docs/bedienung.md`](docs/bedienung.md)

### Ohne API-Schlüssel

Stufe 2 braucht ein Sprachmodell. Es geht auch ohne — dann schreibst du
das Skript mit einer beliebigen KI und reichst es fertig herein.

1. [`prompts/manuell.md`](prompts/manuell.md) öffnen, alles ab „Ab hier
   kopieren" zusammen mit dem Artikel in eine KI deiner Wahl geben.
2. Das JSON aus der Antwort in der Oberfläche unter **Fertiges Skript einlesen**
   ablegen — als Datei oder eingefügt. Ein ```` ```json ````-Zaun stört nicht.
3. Das Video baut sich anschließend von selbst.

Geprüft wird gegen dasselbe Datenmodell wie eine API-Antwort: Rollen,
Reihenfolge, genau ein Schlusssegment am Ende, lückenlose Indizes. Ein handgemachtes
Skript ist also nicht nachlässiger validiert als ein erzeugtes.

### Die Stimme

Drei Wege, umstellbar in der Oberfläche oder unter `voice.engine`:

| | Lizenz | |
|---|---|---|
| `klon` | Qwen3-TTS, **Apache 2.0** | deine Stimme, geklont; lokal über mlx-audio, nur Apple Silicon ([`docs/stimmklon.md`](docs/stimmklon.md)) |
| `aufnahmen` | keine Lizenzfrage | du sprichst selbst, Dateien je Segment in `output/<projekt>/aufnahmen/` |
| `macos_say` | **ungeklärt** | Systemstimmen. Für einen monetarisierten Kanal nicht benutzen |

Piper ist seit 23.11.2026 nicht mehr dabei: `piper-tts` steht seit 1.3 unter
GPL-3.0 und hätte die Lizenz des ganzen Projekts festgelegt.

Bei eigenen Aufnahmen ändert sich an der Mechanik nichts: Timecodes entstehen so
oder so aus gemessenen Längen. Ist eine Aufnahme zu lang, sagt die Pipeline,
welches Segment neu eingesprochen gehört — am Skript zu kürzen hilft dann nicht.

---

## Wie es aufgebaut ist

### Die Stufen

Jede Stufe liest die Ergebnisse der vorigen aus dem Projektordner und schreibt
ihr eigenes dorthin. Danach vermerkt sie sich in `state.json`. Deshalb kostet
ein Fehlschlag in Stufe 5 nicht die Stufen 1–4 erneut, und jede Stufe lässt
sich einzeln wiederholen.

| Stufe | Modul | Ergebnis | Braucht |
|---|---|---|---|
| 1 Extraktion | `stages/extract.py` | `article.json` | trafilatura, Netz |
| 2 Skript | `stages/script.py` | `script.json`, `script.md` | Sprachmodell |
| ⏸ | | Freigabe in `state.json` | einen Menschen |
| 4 Sprachsynthese | `stages/voice.py` | `audio/`, `timeline.json`, `subtitles.srt` | Klon oder Aufnahmen, ffmpeg |
| 5 Bilder | `stages/images.py` | `images/` | ComfyUI |
| 6 Montage | `stages/render.py` | `short.mp4` | ffmpeg |

Der Zwischenstopp ist keine Bequemlichkeitsfrage. Sobald das Programm den
kompletten Weg von URL zu MP4 ohne Blick eines Menschen geht, ist es genau das
Muster, das die Plattformregeln als massenhaft produzierte, repetitive Inhalte
beschreiben. `--yes` überspringt ihn und ist ausdrücklich der Notausgang.

### Module

```
src/goodnews_shorts/
  cli.py            Kommandozeile, alle Befehle
  config.py         style.yaml einlesen (Style), Pfadauflösung
  models.py         Datenmodelle zwischen den Stufen (Pydantic)
  project.py        Projektordner, Zustand, Papierkorb
  errors.py         Fehlerklassen mit Hinweistext und Exit-Code
  log.py            strukturierte Ausgabe

  stages/           die Stufen, je eine Datei
  tts/              Sprachmaschinen hinter einem Protokoll
    klon.py           geklonte Stimme, ruft werkzeuge/stimmklon.py
    macos_say.py      Systemstimmen
    aufnahmen.py      eigene Aufnahmen einbinden
  web/
    app.py          Routen
    arbeit.py       was in den Hintergrundläufen passiert
    jobs.py         Fortschritt laufender Stufen
    templates/      Jinja-Vorlagen, bausteine.html hält Wiederholtes
    static/stil.css

  llm.py            Sprachmodell (eigener Server oder Claude-API), eine Funktion: structured()
  handbetrieb.py    fertiges Skript als JSON einlesen
  einstellungen.py  style.yaml ändern, ohne Kommentare zu verlieren
  calibrate.py      Sprechtempo messen
  subtitles.py      Text in Zeilen brechen, SRT/ASS schreiben
  render_text.py    Untertitel als PNG-Ebenen (ffmpeg hier ohne libass)
  ffmpeg_utils.py   ffmpeg/ffprobe aufrufen, Länge und Lautheit messen
  export.py         offene Timeline (OTIO, Kdenlive)
  umlaute.py        ASCII-Ersatzschreibungen im Sprechtext erkennen
```

Alle Sprachmaschinen erfüllen dasselbe Protokoll (`tts/__init__.py`):
`synthesize(text, pfad)` schreibt ein WAV, mehr weiß der Rest der Pipeline
nicht. Eine vierte Maschine einzuhängen heißt: Klasse schreiben, in `MASCHINEN`
eintragen, fertig.

### Zwei Regeln, die nicht verhandelbar sind

**Timecodes entstehen ausschließlich aus per `ffprobe` gemessenen Audiolängen.**
Das ist im Datenmodell erzwungen: `Segment` hat kein Zeitfeld, Zeiten gibt es
nur in `TimedSegment` und `Timeline`, und die erzeugt allein Stufe 4. Wer dort
ein Zeitfeld ergänzt, hebelt den Kern des Entwurfs aus.

**Kein Stilmerkmal gehört in den Code.** Farben, Schrift, Zoomfaktor,
Sicherheitszonen, Musikpegel, Wortbudget, Bildstil — alles steht in
`style.yaml`. Ein Literal im Code, das den Kanal betrifft, ist ein Fehler. Auch
die Oberfläche schreibt dorthin, statt einen zweiten Zustand zu führen.

### Ein Projekt auf der Platte

```
output/<datum>-<slug>/
  state.json         welche Stufen fertig sind, Freigabe, Notizen
  article.json       Stufe 1
  script.json        Stufe 2 — die Wahrheit
  script.md          dieselbe Fassung zum Lesen und Ändern
  timeline.json      Stufe 4 — die gemessenen Zeiten
  audio/             Sprecherspur, ein WAV je Segment
  aufnahmen/         eigene Aufnahmen, falls vorhanden
  images/            Stufe 5
  short.mp4          Stufe 6, sendefertig
  thumbnail.png      Vorschaubild mit Kanallogo, Stufe 5
  subtitles.srt      für die Uploadfelder
  metadata.yaml      Titel, Beschreibung, Kennzeichnungs-Checkliste
  project.otio       offene Timeline zum Nachjustieren
  project.kdenlive
  costs.jsonl        Tokens und Rechenzeit je Lauf
  .work/             Zwischendateien
```

`script.md` ist die Bearbeitungsfassung. `shorts approve` übernimmt Änderungen
daran zurück nach `script.json` — allerdings nur die **Segmenttexte**, nicht
Titel und Beschreibung.

---

## Entwickeln

```bash
uv run pytest                  # 250 Tests
uv run ruff check src/ tests/
```

Stufe 2 läuft gegen gemockte API-Antworten, Stufen 4–6 gegen echte
ffmpeg-Aufrufe auf kurzen Dateien. Kein Test braucht einen API-Schlüssel,
ComfyUI oder Netz.

**Sprache.** Das Projekt ist durchgehend deutsch: Bezeichner, Kommentare,
CLI-Ausgaben, Commit-Nachrichten. Quelltext benutzt ASCII-Ersatzschreibungen
(`Woerter`, `laeuft`) — das ist Absicht und betrifft nur Bezeichner und
Kommentare. **Alles, was vorgelesen oder angezeigt wird, braucht echte
Umlaute.** Daran ist schon zweimal etwas schiefgegangen; `umlaute.py` erkennt
die üblichen Ersatzformen, und Stufe 4 warnt beim Synthetisieren.

**Arbeitsweise.** Vermutungen über Laufzeitverhalten werden gemessen, nicht
geschätzt. Das hat mehrere Befunde ergeben, die vom ursprünglichen Plan
abweichen — sie stehen in [`docs/projektstand.md`](docs/projektstand.md).

---

## Fallstricke

Alle einmal erlebt, alle mit Messung belegt:

- **16 GB reichen für bf16 nicht.** Bildmodelle nur quantisiert (GGUF). fp8
  rechnet auf Apple Silicon gar nicht — PyTorch kann `Float8_e4m3fn` auf MPS
  nicht verarbeiten.
- **Homebrews ffmpeg hat kein libass.** Die Untertitel werden deshalb mit
  Pillow als PNG-Ebenen gerendert. Stufe 6 erkennt ein libass-fähiges ffmpeg
  automatisch.
- **Das Wortbudget hängt an der Stimme.** Nach jedem Stimmen- oder
  Tempowechsel `shorts calibrate` laufen lassen. Die Empfehlung ist eine
  rechnerische Obergrenze; echte Skripte sprechen sich langsamer, vor allem
  weil Ziffern als ein Wort zählen, aber wie vier klingen.
- **Vor dem Ändern von `visual.style_suffix`** bedenken: Danach sehen ältere
  Videos anders aus als neue. Er ist der stärkste Hebel für Wiedererkennung.
- **Bildprompts brauchen ein Hauptmotiv — und Bezug zum Segmenttext.** Der
  Kanalstil enthält eine Augenanweisung, und Bildmodelle hängen sie an das
  auffälligste Objekt: Bei einer leeren Landschaft entsteht eine leere Fläche,
  bei Knochen bekommen die Knochen Augen. Die Gegenmaßnahme war zunächst zu
  scharf formuliert und drängte in Tiermotive — ein Bericht über
  Trinkwasserleitungen bekam Wasserbüffel, Kuh und Reiher. Seit
  `script_system.md` v3 gilt: Menschen und Gegenstände sind erwünscht, Tiere
  nur bei Tierthemen, und jedes Bild zeigt, wovon *sein* Segment spricht.

Was noch fehlt: Kanalschrift und ein richtiges Musikbett. Die Pipeline
läuft auch ohne sie und weist bei jedem Lauf darauf hin. Siehe
[`assets/README.md`](assets/README.md).

---

## Weiterlesen

- [`docs/projektstand.md`](docs/projektstand.md) — **hier anfangen:** was läuft, was fehlt, welche Entscheidungen gefallen sind
- [`docs/bedienung.md`](docs/bedienung.md) — Befehle, Schalter, Fehlerbehebung
- [`docs/stil.md`](docs/stil.md) — jede Einstellung in `style.yaml`
- [`docs/entscheidungen.md`](docs/entscheidungen.md) — warum die Implementierung so aussieht
- [`docs/comfyui.md`](docs/comfyui.md) — ComfyUI einrichten und prüfen
- [`prompts/manuell.md`](prompts/manuell.md) — Skript ohne API erzeugen lassen
- [`prompts/script_system.md`](prompts/script_system.md) — der Systemprompt für Stufe 2
- [`assets/README.md`](assets/README.md) — welche Platzhalter zu ersetzen sind
- [`workflows/README.md`](workflows/README.md) — Aufbau der ComfyUI-Workflow-Vorlage

## Lizenz

Code und Dokumentation stehen unter der **GNU Affero General Public License
v3.0** ([`LICENSE`](LICENSE)). Wer das Werkzeug verändert und anderen als
Dienst über ein Netzwerk anbietet, muss den geänderten Quelltext offenlegen.

Nicht enthalten sind die Marke des Kanals (Logo, App-Icons, Endcard-Grafik) und
das Musikstück; beides steht nicht unter dieser Lizenz. `style.yaml` verweist
an diesen Stellen auf Platzhalter — die Pipeline läuft auch ohne.

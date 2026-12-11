# Bedienung

## Im Browser

```bash
uv run shorts web
```

### Hintergrunddienst (seit 19.11.2026)

Auf Christians Mac startet macOS die Oberfläche selbst — bei der Anmeldung
und nach jedem Absturz, mit `--wlan --nicht-oeffnen`. Grund: In der Nacht zum
19.11. hat ein automatisches Update der Claude-App den im App-Terminal
gestarteten Server beendet, mitten im Nachtlauf. `uv run shorts web` von Hand
ist deshalb nicht mehr nötig — und scheitert, solange der Dienst läuft (Port
belegt).

| Was | Befehl |
|---|---|
| Neu starten (nach Code-Änderungen, „Veralteter Serverprozess") | `launchctl kickstart -k gui/$(id -u)/local.goodnews-shorts.web` |
| Anhalten, bis zur nächsten Anmeldung | `launchctl bootout gui/$(id -u)/local.goodnews-shorts.web` |
| Wieder starten | `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.goodnews-shorts.web.plist` |
| Läuft er? | `launchctl print gui/$(id -u)/local.goodnews-shorts.web \| grep -E "state\|pid"` |
| Ausgabe (WLAN-Schlüssel, Fehler) | `tail -f ~/Library/Logs/goodnews-shorts/web.log` |

Die Dienstdatei liegt unter
`~/Library/LaunchAgents/local.goodnews-shorts.web.plist`, nicht im Git: Sie
enthält Pfade dieses Rechners. Vor dem Neustart prüfen, dass kein Nachtlauf
und kein Upload läuft — `kickstart -k` bricht sie ab wie Strg+C. Zum Prüfen
von Änderungen weiter den Prüfserver auf Port 8766 mit `--ohne-autopilot`.

Öffnet die Oberfläche auf `http://127.0.0.1:8765`. Sie kann alles, was die
Befehle unten können, und zeigt beim Schreiben mit, wie lang das gesprochene
Ergebnis wird — gerechnet mit dem Sprechtempo, das `calibrate` gemessen hat.

Die **Projektseite** ordnet sich nach dem Stand (seit 18.11.2026):

- **Wartet auf Freigabe:** nur Skript und Befunde der Faktenprüfung.
  **Freigeben** genügt — Bilder, Stimme und Video macht die Nacht.
  **Freigeben und Video bauen** baut sofort, rechnet fehlende Bilder aber
  lokal (Minuten je Bild).
- **Freigegeben, noch kein Video:** oben steht, was die Nacht tut; darunter
  Text, Bilder, Video bauen.
- **Fertig:** das Video ganz oben, daneben **Zum Hochladen vormerken** bzw.
  der Stand je Plattform (Termin, TikTok-Entwurf mit **Auf TikTok gepostet**)
  und der Text zum Kopieren. Darunter zugeklappt: Text, Bilder, Video bauen,
  Skript ersetzen, **Von Hand veröffentlichen**, **Live vermerken**,
  Dateien und Sicherheitszonen.
- **Die Stimme** (Aufnahmen ablegen, Zuschnitt) erscheint nur mit
  `voice.engine: aufnahmen`.

**Von Hand veröffentlichen** lädt `short.mp4` sofort oder zu einer gewählten
Zeit auf YouTube — mit Titel, Beschreibung und Hashtags aus
`metadata.yaml` — und schickt den TikTok-Entwurf. Vorher einmal verbinden;
wie, steht in [`veroeffentlichen.md`](veroeffentlichen.md). Was schon
hochgeladen ist, lässt ein zweiter Klick aus.

**Live vermerken**: ein Haken je Plattform und wahlweise der
Link zum Beitrag. Was der Knopf hochlädt, trägt sich dort selbst ein; von Hand
hochgeladene Beiträge vermerkt man hier. Sie stehen danach als Marke in der
Projektliste, damit man einem fertigen Video ansieht, ob es noch hochgeladen
werden muss. „Live" heißt öffentlich — ein privat gelandeter Upload ist
hochgeladen, aber nicht live. Ein entfernter Haken lässt den Link stehen.

### Heute und Archiv

Die Startseite **Heute** (seit 18.11.2026) zeigt zuerst, was du entscheidest,
leere Abschnitte fallen weg:

- **Skript lesen und freigeben** — mit dem ersten Satz und dem Stand der
  Faktenprüfung („2 Hinweise", rot „1 nicht gedeckt", grün „ohne Befund").
- **Einsprechen** — nur, wo Aufnahmen fehlen, etwa beim Wochenrückblick.
- **Ansehen und auswählen** — fertige Videos als Kacheln; antippen spielt
  ab. **Vormerken** schickt es zum Autopiloten, **Wegräumen** in den
  Papierkorb.
- **Geplant** — Vorgemerktes, YouTube-Termine und TikTok-Entwürfe. Nach dem
  Posten in der TikTok-App **Gepostet** drücken.
- **Läuft von selbst** — Nachtlauf (welche Projekte heute Nacht dran sind),
  Upload, nächste Themensuche und nächster Rückblick.

Ganz unten, eingeklappt: **Eigenen Artikel einreichen** (Link oder
JSON-Import). Die Themenvorschläge stehen unter **Themen**, Stimme,
Nachtlauf, WLAN und Prompt unter **Einstellungen** (Kopfzeile).

Was auf mindestens einer Plattform live ist, steht im **Archiv** (Kopfzeile).
Dort zeigen die Marken, wo — fehlt TikTok, ist das Video trotzdem im Archiv.

### Autopilot

Solange `uv run shorts web` läuft, passiert einiges von selbst (`autopilot` in
`style.yaml`; „Läuft von selbst" auf **Heute** sagt, was ansteht):

- **So und Mi um 18 Uhr** sucht er Themen und schreibt Skripte, samt
  Faktenprüfung. Du liest und gibst frei.
- **Nach der Freigabe** rechnet der Bildserver die Bilder, rund eine Minute —
  nur mit `visual.quelle: server`. Seit 13.11.2026 steht sie auf `comfyui`,
  dann rechnet der Nachtlauf.
- **Nach dem Einsprechen** baut sich das Video (wie bisher).
- **Vorgemerkte Videos** lädt er hoch: YouTube geplant, eins je Tag um
  17 Uhr; TikTok als Entwurf in den Posteingang, gepostet wird in der App.
  Nicht Vorgemerktes bleibt liegen (`autopilot.nur_vorgemerkte`).

- **Sonntags um 10 Uhr** stellt er den Wochenrückblick aus den drei besten
  fertigen Kurzvideos zusammen. Einstieg und Platz-Ansagen sind schon
  eingesprochen, also baut er sich und geht hoch wie ein Kurzvideo. Fehlt eine
  Aufnahme, steht er auf **Heute** unter **Wochenrückblick einsprechen**. Die
  Rangfolge lässt sich auf seiner Projektseite umstellen.

Scheitert ein Upload, steht oben auf jeder Seite ein roter Hinweis mit
**Neu verbinden**, und der Mac meldet sich. Nach dem Verbinden lädt der
Autopilot das Liegengebliebene in der nächsten Minute hoch.

Geplante YouTube-Videos lassen sich bis zum Termin in YouTube Studio
zurückhalten. `shorts web --ohne-autopilot` startet die Oberfläche ohne ihn.

### Vorschläge: Themen aus den Feeds

Die Seite **Themen** (Kopfzeile) zeigt die **Vorschläge** der letzten
Themensuche — Punkte des Sprachmodells, Titel (führt zum Artikel), eine
kurze Begründung, Quelle und Sprache. **Skript schreiben** legt daraus ein
Projekt an wie ein eingefügter Link; steht dort **Zum Projekt**, gibt es
schon eins. **Jetzt Themen suchen** liest alle Feeds neu und bewertet sie,
das dauert ein bis zwei Minuten. Welche Feeds, wie viele Vorschläge und ab
wie vielen Punkten: `themensuche` in `style.yaml`. Dasselbe im Terminal:
`uv run shorts themen`.

Die Punkte sind ein Vorschlag. Was Gemma schreibt, vor dem Freigeben gegen
den Artikel lesen — es übertreibt gern und lässt Einschränkungen weg.

### Faktenprüfung beim Freigeben

Über dem Skript steht, wie viele Stellen Gemma gegen den Artikel markiert hat;
unter dem jeweiligen Segment, was nicht passt — **ungedeckt** (rot: steht so
nicht im Artikel) oder **zugespitzt** (ocker) —, mit Belegstelle und
Vorschlag. Das ist eine Lesehilfe, kein Urteil: Die Einstufung schwankt, und
Fehlalarme kommen vor. Nach einer Textänderung **Erneut prüfen**.

Bei frisch geschriebenen Skripten sind die Vorschläge schon eingesetzt
(`fakten.vorschlaege_uebernehmen`). Unter einem geänderten Segment steht
**geändert** (grün) mit dem alten Text und **Zurücknehmen**. Offene Befunde
mit Vorschlag lassen sich mit **Übernehmen** einsetzen. Die Vorschläge machen
Sätze korrekter, aber oft flacher — Pointe und Satzbau vor dem Freigeben
lesen.

### Der Tagesablauf: tagsüber anlegen, nachts rechnen

Ein Bild braucht mit Z-Image rund zwölf Minuten, ein Projekt also rund zwei
Stunden. Deshalb:

1. **Tagsüber** zwei, drei Skripte anlegen — über einen Artikel-Link, einen
   der **Vorschläge** unter **Themen** oder **Skript als JSON einlesen**. Freigeben. Das startet nichts; auf
   **Heute** steht es dann unter „Läuft von selbst" bei der Nacht.
2. **Nachts** beginnt um `nachtlauf.start` (23:00) der Nachtlauf von selbst
   und rechnet alle fehlenden Bilder. Danach gibt er ComfyUI frei und baut
   jedes freigegebene Projekt, dem nur noch das Video fehlt — mit der
   geklonten Stimme (`voice.engine: klon`, seit 17.11.2026) ohne Einsprechen.
   Dafür muss `uv run shorts web` laufen und der Deckel offen bleiben;
   solange Arbeit wartet, hält die Oberfläche den Mac wach. Läuft ComfyUI
   nicht, startet er es selbst (`nachtlauf.comfy_start`).
3. **Morgens** die fertigen Videos ansehen und die guten **vormerken** —
   auf **Heute** unter „Ansehen und auswählen" oder auf der Projektseite. Den
   Rest erledigt der Autopilot innerhalb einer Minute: YouTube geplant,
   eins je Tag um `upload.youtube_planen_uhrzeit`, das zuerst vorgemerkte
   zuerst; TikTok als Entwurf in den Posteingang. Dort in der TikTok-App
   posten und danach **Gepostet** drücken (Heute → Geplant).
   Nicht Vorgemerktes bleibt liegen (`autopilot.nur_vorgemerkte: true`).
   **Von Hand veröffentlichen** geht weiter, etwa für eine andere Uhrzeit.

Wer nicht warten will: beim Einlesen **Bilder sofort rechnen** ankreuzen,
oder auf der Seite **Nachtlauf** von Hand starten.

### Vom Handy (im selben WLAN)

```bash
uv run shorts web --wlan
```

Startet zusätzlich einen zweiten Server, der im WLAN per HTTPS erreichbar ist
— Adresse und Schlüssel stehen in der Startmeldung und am Mac auf der Seite
**WLAN**. Vom Handy aus geht dann alles, was die Oberfläche kann: Skript
einlesen, freigeben, Bilder ansehen — und **einsprechen**: Auf der Projektseite
führt **Direkt einsprechen** zu einer Seite, auf der jeder Satz groß steht;
aufnehmen, anhören, behalten. Nach dem letzten Satz baut sich das Video von
selbst, wenn die Bilder schon da sind; sonst nach dem Nachtlauf.

Einmalig muss das Zertifikat aufs iPhone (ohne es warnt Safari, und das
Mikrofon bleibt zu) — Schritt für Schritt auf der Seite **WLAN**. Es liegt mit
dem Schlüssel unter `.zugang/wlan/`; ändert sich die Adresse des Macs, stellt
der nächste Start selbst ein neues Server-Zertifikat aus, ohne dass am iPhone
etwas nachzuinstallieren wäre.

Der Server auf `127.0.0.1:8765` bleibt, wie er war — ohne Schlüssel, und
dorthin leiten YouTube und TikTok nach der Anmeldung zurück. Verbinden mit den
Plattformen deshalb am Mac, nicht am Handy.

### Wochenrückblick

Menüpunkt **Rückblick**: zwei bis fünf fertige Kurzvideos je einem Platz
zuordnen, den Einstiegssatz prüfen, „Rückblick anlegen und einsprechen“.
Das Video zählt herunter: Einstieg, „Platz 3.“, Nachricht, „Platz 2.“,
Nachricht, „Platz 1.“, Nachricht — deren Pointe ist das Ende. Jede
Platz-Ansage ist ein eigener Satz mit Karte (das erste Bild der Nachricht,
unscharf, darauf „Platz n“).

Beim ersten Rückblick fehlen auf der Einsprechseite der Einstieg und die
Platz-Ansagen. Die Ansagen werden danach unter `assets/rueckblick/`
gemerkt und kommen in jeden weiteren Rückblick von selbst; dann fehlt nur
noch der Einstieg. Eine Ansage neu einsprechen ersetzt die gemerkte. Sobald
alles da ist, baut sich das Video. Bilder und Aufnahmen der Nachrichten
kommen aus den Kurzvideos, der Nachtlauf hat damit nichts zu tun.

Die fertigen Rückblicke stehen auf derselben Seite, nicht in der
Projektliste. Die Seite
zählt die Länge beim Ankreuzen mit; unter `rueckblick.mindest_s` (61 s) warnt
sie — TikTok zahlt erst für Videos über einer Minute. Texte und Grenzen stehen
unter `rueckblick:` in `style.yaml`.

### Nachtlauf

Oben rechts steht **Nachtlauf**: startet jede Nacht von selbst, von Hand
jederzeit. Er nimmt
alle freigegebenen Projekte ohne fertiges Video, die noch nirgends
hochgeladen sind, rechnet fehlende Bilder und sucht in jedem Bild **Hände
ohne Körper** — eine erkannte Hand, die in keiner erkannten Person liegt.
Solche Bilder rechnet er mit neuem Seed nach (der Prompt bleibt) und prüft
wieder, bis alles passt, jedes beanstandete Bild
`bildpruefung.max_versuche`-mal neu gerechnet ist oder die eingestellte
Uhrzeit erreicht ist.

**Was er nicht findet:** verschmolzene Körper, dritte Beine, falsch gebogene
Gelenke, ein Schwert statt der Müllzange. Morgens durchsehen bleibt. Warum
nur die Handregel entscheidet, steht in
[`projektstand.md`](projektstand.md), Abschnitt 12.

- Abgelehnte Bilder werden nicht gelöscht, sie liegen in
  `.work/bildpruefung/`. Die Urteile stehen in `.work/bildpruefung.json`.
- Auf der Projektseite trägt ein beanstandetes Bild ein rotes ✕, darunter
  steht der Grund. **Passt trotzdem** gibt es frei; der Nachtlauf lässt es
  dann stehen.
- Projekte, deren Bilder mit einem anderen Modell entstanden sind (SDXL,
  FLUX), sind nicht vorgewählt und laufen nachts nicht automatisch mit — ein
  nachgerechnetes Z-Image-Bild sähe anders aus als seine Nachbarn.
- Vorher: ComfyUI muss laufen. Die Handregel rechnet mit dem Python von
  ComfyUI; die Pfade stehen unter `bildpruefung:` in `style.yaml`. Der Mac
  bleibt per `caffeinate` wach — aber nur mit aufgeklapptem Deckel.
- Geprüft wird nur auf Hände ohne Körper. Die Motivprüfung über ein
  Bild-Sprachmodell lehnte jedes dritte gute Bild ab und ist am 23.11.2026
  aus dem Code entfernt worden (`docs/projektstand.md`, Abschnitt 12).

Dasselbe ohne Oberfläche: `uv run shorts nachtlauf`, nur urteilen ohne
nachzurechnen mit `--nur-pruefen`.

## Der Weg auf der Kommandozeile

```bash
uv run shorts make https://example.org/artikel
```

Läuft Stufe 1 und 2 und hält an. Im Terminal steht das Skript, im Projektordner
liegt `script.md`, die Freigabefassung.

Jetzt die zwei Minuten, um die es geht: `script.md` lesen. Trägt der Schluss?
Ist der Hook zu brav? Änderungen direkt in die Datei schreiben — nur den
Sprechtext, alles andere bleibt.

```bash
uv run shorts approve latest
```

Übernimmt die Änderungen zurück ins Skript und erteilt die Freigabe. Und
schließlich:

```bash
uv run shorts render latest
```

Stufe 4 bis 6. Am Ende liegt `short.mp4` im Projektordner, dazu `metadata.yaml`
mit den Uploadfeldern und der Kennzeichnungs-Checkliste.

## Befehle

| Befehl | Was er tut |
|---|---|
| `make <url>` | Stufen 1–2, endet beim Zwischenstopp |
| `make <url> --yes` | Ohne Freigabe durchlaufen. Der Notausgang, nicht der Normalfall |
| `approve <projekt>` | Änderungen aus `script.md` übernehmen, Freigabe erteilen |
| `render <projekt>` | Stufen 4–6, erzeugt `short.mp4` |
| `preview <projekt>` | Erste Sekunde jedes Segments mit Sicherheitszonen |
| `redo-script <projekt>` | Skript neu, aus dem schon extrahierten Artikel |
| `redo-voice <projekt>` | Nur die Sprecherspur neu |
| `redo-images <projekt>` | Bilder neu, ganz oder einzeln (`--segmente 2,5`) |
| `redo-render <projekt>` | Nur die Montage neu |
| `calibrate` | Sprechtempo messen, Wortbudget ableiten |
| `comfy-test` | ComfyUI-Anbindung prüfen, bevor ein Video daran hängt |
| `themen` | Themensuche: Feeds lesen, vom Sprachmodell bewerten lassen, die besten fünf vorschlagen (Liste unter `.themen/`). `--ohne-bewertung` nur lesen und aussortieren |
| `fakten <projekt>` | Skript gegen den Artikel prüfen lassen (sw-gemma), Bericht in `fakten.json`. Läuft nach jedem geschriebenen Skript ohnehin mit |
| `llm-test` | Sprachmodell-Anbindung prüfen: Schlüssel, Server, Modell, Probeanfrage |
| `nachtlauf [projekte]` | Bilder prüfen und beanstandete nachrechnen, bis alle passen (`--nur-pruefen`, `--bis 07:00`) |
| `veroeffentlichen <projekt>` | Auf die Plattformen aus `upload.plattformen` hochladen (derzeit YouTube). Verbinden geht nur über `web` |
| `web` | Oberfläche im Browser starten |
| `status <projekt>` | Welche Stufen sind fertig |
| `list` | Alle Projekte |

`<projekt>` akzeptiert den Ordnernamen, einen Teil des Slugs oder `latest`.

## Nützliche Schalter

`--platzhalter-bilder` erzeugt deutlich gekennzeichnete Platzhalter statt echter
Bilder. Damit lässt sich die Montage prüfen, ohne dass ComfyUI läuft.

`--debug-overlay` blendet die Sicherheitszonen als farbige Rahmen ins fertige
Video ein. Zusammen mit `preview` der schnellste Weg zu der Frage, ob Text unter
einem Bedienelement liegt.

`--verbose` zeigt jeden Prozessaufruf. Der vollständige Verlauf steht ohnehin
immer in `run.log` im Projektordner.

## Wenn etwas schiefgeht

Jede Stufe schreibt ihr Ergebnis in den Projektordner und vermerkt sich in
`state.json`. Ein Fehlschlag in Stufe 6 kostet die teuren Stufen davor nicht
erneut — `shorts render latest` setzt an der ersten offenen Stufe an.

| Meldung | Was zu tun ist |
|---|---|
| `Bezahlschranke erkannt` | Freie Quelle wählen. `--allow-paywall` nur, wenn du den Volltext geprüft hast |
| `robots.txt untersagt das Abrufen` | Diese Quelle scheidet aus |
| `Das Skript ist noch nicht freigegeben` | `approve` — das ist der Zwischenstopp, kein Fehler |
| `Das Skript ergibt X s Sprechdauer` | Text in `script.md` kürzen, dann `redo-voice` |
| `ComfyUI ist nicht erreichbar` | ComfyUI starten, oder `--platzhalter-bilder` zum Prüfen der Montage |
| `Kanalschrift fehlt` | Warnung, kein Fehler. Siehe [`assets/README.md`](../assets/README.md) |

## Kosten

Jeder Lauf schreibt `costs.jsonl` in den Projektordner: API-Tokens je Stufe mit
geschätztem Preis, GPU-Zeit je Bild. `shorts status` fasst zusammen.

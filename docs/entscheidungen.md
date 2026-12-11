# Technische Entscheidungen

Der Plan beschreibt Ziel und Architektur, nicht die Implementierung. Hier steht,
was beim Bauen entschieden wurde und warum — vor allem dort, wo die Umsetzung
vom Plan abweicht oder wo eine Messung eine Annahme widerlegt hat.

---

## 1. Timecodes: strukturell erzwungen statt nur eingehalten

**Entscheidung.** `Segment` hat kein Feld für Zeiten. Es *kann* keine erfundenen
Timecodes transportieren. Zeiten existieren ausschließlich in `TimedSegment` und
`Timeline`, und die werden nur von Stufe 4 erzeugt — aus `ffprobe`-Messungen.

**Warum.** Der Plan nennt in Abschnitt 2 den häufigsten Fehler solcher
Pipelines: Das Sprachmodell erfindet Timecodes, die TTS-Ausgabe ist länger,
alles verrutscht. Eine Konvention („wir nehmen die gemessene Länge") hält so
lange, bis jemand ein Feld ergänzt. Ein Datenmodell, das die falsche Variante
nicht ausdrücken kann, hält dauerhaft. Ein Test prüft das explizit:
`test_segment_kennt_keine_timecodes`.

## 2. Wortbudget: gemessen, nicht angenommen

**Befund.** Der Plan setzt 75–85 Wörter für 30 Sekunden an. Der erste echte
Durchlauf mit `de_DE-thorsten-high` ergab für 83 Wörter **33,75 s** — die
Pipeline brach korrekt ab, weil sie über `max_duration_s` lag.

**Messung.** Die Stimme spricht 2,56 Wörter/Sekunde (154 WPM), nicht die
implizit angenommenen ~2,8. Der Plan unterstellt ein Sprechtempo, das diese
Stimme nicht hat.

**Entscheidung.** `word_budget` steht auf `[66, 75]`, abgeleitet aus der
Messung abzüglich des Pausenbudgets bei sieben Segmenten. Damit der Wert nicht
wieder veraltet, gibt es `shorts calibrate`: misst die eingestellte Stimme an
drei Proben und rechnet das Budget aus. Bei jedem Stimmen- oder Tempowechsel
einmal laufen lassen.

Das ist der eigentliche Punkt: Der Wert gehört nicht in den Code und auch nicht
ins Briefing, sondern ist eine Eigenschaft der gewählten Stimme.

## 3. Untertitel ohne libass

**Problem.** Der Plan sieht `libass` vor. Homebrews ffmpeg 8.1.2 wird ohne
libass und ohne libfreetype ausgeliefert — die Filter `subtitles`, `ass` und
`drawtext` fehlen. Der Tap mit vollem Funktionsumfang bietet kein fertiges
Paket; ein Quellbau hätte den Fortschritt um eine Stunde blockiert.

**Entscheidung.** Untertitel werden mit Pillow als transparente PNG-Ebenen
gerendert und per `overlay` einkopiert. Das Ergebnis erfüllt die Anforderung
vollständig — eingebrannt, in der Kanalschrift, in den Sicherheitszonen — und
positioniert sogar genauer als eine ASS-Verankerung, weil die Position schon im
Bild steckt.

`subtitles.ass` wird trotzdem immer geschrieben: für den Kdenlive-Export und
für den Fall, dass später ein ffmpeg mit libass zur Verfügung steht. Stufe 6
erkennt das automatisch (`has_filter("subtitles")`).

## 4. Zeilenumbruch nach Pixeln, nicht nach Zeichen

**Befund.** Mit `max_chars_per_line: 30` und 64 px Schrift wären Zeilen bis zu
1000 px breit geworden — die Sicherheitszone gibt 752 px her. Ein Zeichenlimit
ist immer geraten, weil Zeichen verschieden breit sind.

**Entscheidung.** Der Umbruch misst die tatsächliche Breite in der Kanalschrift.
`max_chars_per_line` bleibt als Notbehelf für den Fall ohne Schriftmessung.

Zwei Maße, bewusst getrennt:

- **Ob** ein Stück in seine Zeilen passt → Pixelbreite.
- **Wie groß** ein Stück sein soll → Zeichenzahl. Ein Zeilenmaß sagt über ein
  zweizeiliges Stück nichts aus; die erste Fassung zerlegte den Text deshalb in
  einzelne Wörter.

## 5. Aufteilung langer Segmente: exakt statt heuristisch

Ein Segment ist 15–25 Wörter lang und passt nicht in zwei Zeilen. Die Aufteilung
in mehrere Einblendungen durchlief drei Fassungen:

1. **Gierig packen** — hinterließ Waisen: „Saigas." stand 0,42 s allein im Bild.
2. **Zielgröße** — zerschnitt den Text an unglücklichen Stellen, sobald ein
   langes Wort wie „Weltnaturschutzunion" dazwischenstand: „Die" stand 0,3 s
   allein.
3. **Exakte Optimierung** — bestimmt erst die kleinstmögliche Stückzahl, dann
   die gleichmäßigste Aufteilung darauf (dynamische Programmierung, minimiert
   die quadratische Abweichung von der Durchschnittslänge).

Die Aufgabe ist klein — ein paar Dutzend Wörter —, deshalb lohnt sich die exakte
Lösung. Ergebnis: 18 statt 33 Einblendungen, keine unter 0,8 s.

## 6. Montage in zwei Durchläufen

**Entscheidung.** Erst ein Ken-Burns-Clip je Segment als Zwischendatei, dann ein
Graph für Verkettung, Untertitel und Ton.

**Warum.** Ein einziger `filter_complex` mit sieben `zoompan`, sechs `xfade`,
achtzehn Overlays und der Tonkette ist praktisch nicht zu debuggen: Ein
Tippfehler liefert eine Fehlermeldung, die auf nichts zeigt. Mit Zwischendateien
schlägt der schuldige Schritt einzeln fehl und ist benannt.

**Die Arithmetik der Blenden.** Eine Kreuzblende verkürzt die Gesamtlänge um
ihre eigene Dauer. Damit die Bildspur nicht gegen den Ton driftet, liefert jeder
Clip die Überlappung mit: `Clip.length = Segmentdauer + Blende danach`, und der
xfade-Offset ist der Beginn des Folgesegments. Die Summe bleibt exakt die
Timeline-Länge. Vier Tests in `test_render_chain.py` sichern das ab.

`zoompan` läuft mit `d=1` — ein Ausgabebild je Eingabebild, `on` zählt sie.
Das Bild wird vorher verdoppelt, sonst zittert der Zoom sichtbar.

## 7. `music_gain_db` als Abstand, nicht als Gain

**Befund.** Der Plan sagt „Musik etwa 12 dB unter der Stimme". Als absoluter
Gain angewendet hängt der Wert am Pegel der Musikdatei. Gemessen lag die Musik
33 dB unter der Stimme statt 12 — praktisch unhörbar.

**Entscheidung.** Das Musikbett wird einmal gemessen und auf
`target_lufs + music_gain_db` gebracht. Damit bedeutet die Einstellung das, was
im Plan steht, unabhängig davon, wie laut die Datei ist. Gemessen nach der
Korrektur: Musik allein an der Endcard bei −24,9 dB, Gesamtmix bei −14,9 LUFS.

## 8. Zwischenstopp mit Rückübernahme

**Entscheidung.** `script.md` ist nicht nur Lesefassung. `shorts approve` liest
Änderungen am Sprechtext zurück nach `script.json`.

**Warum.** Ein Zwischenstopp, bei dem man Änderungen anschließend in eine
JSON-Datei übertragen muss, wird übersprungen. Der Plan begründet den
Zwischenstopp inhaltlich (Abschnitt 8) — dann muss er auch bequem sein. Gelesen
wird ausschließlich der Sprechtext; Rollen, Bildbeschreibungen und die
Pointen-Markierung bleiben, wie das Modell sie gesetzt hat.

## 9. Strukturierte Ausgabe über `messages.parse()`

Statt erzwungener Tool-Nutzung wird `client.messages.parse()` mit einem
Pydantic-Schema verwendet: Die Antwort kommt bereits geparst und validiert
zurück, statt als JSON-String, der später zerbricht.

Zwischen Modellausgabe und `Script` liegt bewusst ein zweites Modell:
`ScriptDraft` ist die lockere Form, `Script` die strenge mit allen
Struktur-Invarianten. Passt der Entwurf nicht, bekommt das Modell die
Beanstandungen wörtlich zurück und versucht es erneut — bis zu dreimal. Ein
halbgares Skript rutscht so nicht durch.

## 10. Was bewusst nicht gebaut wurde

**Chatterbox** (Qualitätsstufe mit GPU). Das TTS-Interface ist da und schmal;
die Anbindung fehlt und meldet sich mit einer klaren Fehlermeldung. Ohne GPU
zum Testen wäre es ungeprüfter Code.

**Upload-APIs.** Der Plan setzt sie bewusst nach hinten (Abschnitt 7).
`metadata.yaml` enthält stattdessen die Felder zum Kopieren und die
Kennzeichnungs-Checkliste je Plattform.

**Kdenlive gegen die echte Anwendung geprüft.** Die MLT-XML folgt der
Spezifikation, konnte hier aber nicht in Kdenlive geöffnet werden. Deshalb gibt
es zusätzlich `project.otio`, das mit der OpenTimelineIO-Bibliothek erzeugt und
damit schema-gültig ist. Im Zweifel ist die OTIO-Datei der verlässlichere Weg.

## 11. Faktenprüfung entfernt

**Entscheidung** vom 29.09.2026: Stufe 3, die maschinelle Prüfung des Skripts
gegen den Artikel, ist gestrichen — Modul, Prompt, `recheck`,
`--trotz-befunden`, die Befundliste in der Oberfläche. Die übrigen Stufen
behalten ihre Nummern; Doku und Code verweisen darauf („Timecodes erzeugt
allein Stufe 4").

**Stand davor.** Die Stufe lief nie live: Es gab keinen `ANTHROPIC_API_KEY`,
und im Handbetrieb — dem Weg, auf dem die Videos tatsächlich entstanden —
wurde sie ohnehin übersprungen.

**Was damit wegfällt.** Niemand prüft mehr maschinell, ob jede Zahl und jeder
Name im Skript so im Artikel steht. Diese Prüfung liegt jetzt allein beim
Zwischenstopp: Wer freigibt, hat Skript und Quelle nebeneinander gelesen.
Der Zwischenstopp selbst bleibt unverändert — in der Oberfläche hing er bis
dahin am Prüfbericht und hängt jetzt am vorliegenden Skript.

**Alte Projekte** führen in `state.json` noch `"factcheck"` unter den
erledigten Stufen. Der Eintrag wird beim Lesen verworfen; `factcheck.json`
und `factcheck.md` bleiben liegen, werden aber nicht mehr gelesen.

## 12. Faktenprüfung zurück, als Hilfe

**Entscheidung** vom 11.11.2026: Die Prüfung aus Abschnitt 11 ist zurück,
jetzt mit sw-gemma auf dem eigenen Server. Sie ist **keine Stufe** und hält
nichts an: Der Bericht steht auf der Projektseite neben dem Skript. Der
Zwischenstopp bleibt der Ort, an dem freigegeben wird.

**Warum nicht als Sperre:** gemessen, `projektstand.md` Abschnitt 31 — die
Einstufung schwankt von Lauf zu Lauf, und echte Fehler kamen teils nur als
Warnung. Eine Schwelle darauf wäre Zufall.

---

## Offene Punkte

| Punkt | Stand |
|---|---|
| Stufe 2 gegen die echte API | Nur mit gemockten Antworten geprüft — es lag kein `ANTHROPIC_API_KEY` vor. Der Prompt braucht die im Plan vorgesehene Iteration an drei Testartikeln. |
| Stufe 5 gegen ComfyUI | Client vollständig, aber ohne laufende ComfyUI-Instanz ungeprüft. Das Platzhalter-Backend ersetzt sie nur für die Montage. |
| Kanalschrift, Endcard, Musikbett | Platzhalter. Siehe [`assets/README.md`](../assets/README.md). |
| Renderdauer | Rund 110 s für 33 s Video. Der Großteil geht auf die achtzehn Untertitel-Ebenen als Einzeleingaben. Optimierbar, war aber nicht das Ziel. |

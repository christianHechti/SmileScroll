# Assets

Was hier liegt, bestimmt zusammen mit `style.yaml` den Kanalcharakter.
Drei Dateien sind Platzhalter und sollten vor dem ersten echten Video ersetzt
werden — die Pipeline läuft auch ohne sie, weist aber bei jedem Lauf darauf hin.

| Datei | Status | Wozu |
|---|---|---|
| `music/…` | **fehlt** | Musikbett unter der Sprecherspur, Pfad in `audio.music_bed` |
| `fonts/kanal.ttf` | **fehlt** | Die Kanalschrift für die Untertitel |
| `endcard.png` | **fehlt** | Endcard am Schluss |
| `sting.wav` | optional | Kurzer Intro-Ton vor dem ersten Segment |

## Musikbett

`music/bed_01.wav` ist ein synthetisch erzeugter Klangteppich aus drei
Sinustönen — von dieser Pipeline selbst generiert, damit die Ducking- und
Lautheitskette real getestet werden kann. Rechtlich unbedenklich, aber
musikalisch belanglos.

**Ersetze ihn.** Anforderungen:

- Lizenzfrei und kommerziell nutzbar, mit belegbarer Herkunft. Keine
  Musikbibliothek der Plattformen — die kollidiert mit der Monetarisierung.
- Mindestens 40 Sekunden, besser länger. Kürzeres Material wird geloopt, was
  man hört.
- Ohne Gesang und ohne markante Melodie. Die Musik läuft rund 12 dB unter der
  Stimme und wird zusätzlich weggeduckt; alles Auffällige stört dort nur.

## Schrift

`typography.font` in `style.yaml` zeigt auf `assets/fonts/kanal.ttf`. Solange
die Datei fehlt, greift die Pipeline auf eine Systemschrift zurück und warnt
bei jedem Lauf. Für einen wiedererkennbaren Kanal ist eine eigene Schrift das
billigste wirksame Mittel — die Wiedererkennung entsteht in Sekunden, bevor
irgendein Wort gelesen wurde.

Auf die Lizenz achten: Die Schrift wird in Videos eingebettet gerendert, das
erlauben nicht alle kostenlosen Schriften.

## Endcard

Fehlt `endcard.png`, erzeugt die Pipeline eine schlichte Fassung aus
`channel.name` und den Farben aus `style.yaml`. Das funktioniert, sieht aber
nach Notbehelf aus. Format: 1080×1920, alle Elemente innerhalb der
Sicherheitszonen aus `style.yaml`.

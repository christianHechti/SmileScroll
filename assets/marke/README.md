# Das Kanallogo

Hier gehört `logo.png` hin — am besten ein PNG mit **Transparenz**, damit es
über dem Bild steht statt in einem Kasten.

Es erscheint an zwei Stellen:

- **die ersten drei Sekunden** über dem ersten Bild, mit einer halben Sekunde
  Ausblende am Ende,
- **auf der Endcard**, zentriert über dem Quellenhinweis.

Beides steht in `style.yaml` unter `branding`. Dort lässt sich auch die Größe
(`logo_breite`, Anteil der Bildbreite) und die Höhe (`logo_hoehe`) ändern, oder
die Einblendung am Anfang mit `logo_intro_s: 0` abschalten.

**Warum keine eigene Logotafel vorweg?** Bei einem Short entscheidet die erste
Sekunde, ob jemand bleibt. Drei Sekunden Logo davor kosten ein Zehntel der
Laufzeit, bevor die Nachricht überhaupt anfängt. Wer es trotzdem will, sagt
Bescheid — als eigener Clip vor dem ersten Segment ist es ein kleiner Eingriff.

Solange hier keine Datei liegt, läuft alles wie vorher: keine Einblendung, und
die Endcard trägt den Kanalnamen als Text.

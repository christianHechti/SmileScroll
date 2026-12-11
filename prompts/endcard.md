# Prompt: Endcard erzeugen

Diese Datei enthält einen fertigen Prompt zum Kopieren. Das Ergebnis wird als
`assets/endcard.jpeg` abgelegt (`branding.endcard_template` in `style.yaml`)
und ersetzt die schlichte Notfassung, die der Renderer sonst selbst erzeugt.
Gezeigt wird sie nur mit `render.endcard_als_standbild: true`.

**Wichtig zum Verständnis:** Liegt `assets/endcard.jpeg` vor, übernimmt der
Renderer sie **unverändert** — er skaliert sie auf 1080×1920 und schneidet
mittig zu. Es wird nichts darübergelegt: kein Logo, kein Text, keine Quelle.
Die Datei muss also alles Sichtbare selbst enthalten. Siehe
`build_endcard_clip` in `src/goodnews_shorts/stages/render.py`.

**Zur Wahl des Werkzeugs:** Bildmodelle, die auf Bilder trainiert sind (SDXL,
und damit auch unsere lokale Pipeline), schreiben keine verlässliche Schrift —
aus „good news" wird „gooo nevs". Gib diesen Prompt an eine KI, die Text
beherrscht, oder an ein Gestaltungswerkzeug. Alternativ baue ich die Endcard
aus dem vorhandenen Logo und den Schriftwerten deterministisch zusammen; dann
sitzen Kanten und Schrift pixelgenau.

---

## Der Prompt

> Entwirf eine Endcard für einen vertikalen Kurzvideokanal. Liefere eine
> einzelne Bilddatei.
>
> **Format**
> Genau 1080 × 1920 Pixel, Seitenverhältnis 9:16, PNG. Halte das Format exakt
> ein — abweichende Seitenverhältnisse werden mittig beschnitten, dabei gehen
> Ränder verloren.
>
> **Sicherheitszonen**
> Alles Wichtige — Logo, Schrift — muss innerhalb dieses Rechtecks liegen:
> von x = 54 bis x = 886, von y = 192 bis y = 1440.
> Die rechten 18 Prozent bleiben frei, dort liegt bei TikTok die Buttonleiste.
> Das untere Viertel bleibt frei, dort steht die Videobeschreibung. Außerhalb
> des Rechtecks nur Hintergrund, keine Bildaussage.
>
> **Stil**
> Ligne claire: klare, gleichmäßig starke Tuschekonturen, flache Vollfarben,
> keine Verläufe, keine weiche Zeichnung, keine Tiefenunschärfe. Wenige große
> Formen statt vieler kleiner Details. Heller, freundlicher Grundton —
> Tageslicht, nichts Düsteres. Europäischer Comicstil. Die Endcard steht nur
> zwei Sekunden im Bild und muss auf einen Blick lesbar sein.
>
> **Farben**
> Gelb #FACB02, Dunkelgrün #0E5B2F, Orange #FA952D als Markenfarben.
> Warmes Cremeweiß #F2E8D5 für Schrift. Dunkelanthrazit #1A1A1A für Konturen
> und, falls ein dunkler Grund gewünscht ist, für den Hintergrund.
> Benutze diese fünf Werte und keine weiteren Grundfarben.
>
> **Inhalt**
> Obere Bildhälfte: das Kanallogo SmileScroll — ein gelbes Smartphone im
> Hochformat mit schwarzer Kontur, darin auf weißem Bildschirm ein gelbes
> zwinkerndes Smiley, davor ein oranger Pfeil, der von links unten nach rechts
> oben aufsteigt. Darunter der Schriftzug SMILESCROLL, „SMILE" in Gelb,
> „SCROLL" in Dunkelgrün, fette serifenlose Versalien.
>
> Darunter, deutlich kleiner und mit klarem Abstand, der Satz:
> **your daily dose of good news**
> In Cremeweiß, serifenlos, gut lesbar, korrekt geschrieben, in Kleinbuchstaben.
> Prüfe die Schreibweise Buchstabe für Buchstabe.
>
> **Was nicht hineingehört**
> Keine weiteren Wörter, keine Zahlen, keine Abonnier-Buttons, keine
> Plattformlogos, keine Fotos, keine 3D-Darstellung, keine Farbverläufe, kein
> Rahmen um das Bild, keine Wasserzeichen.

---

## Danach

1. Ergebnis auf Schreibweise prüfen — der häufigste Fehler.
2. Als `assets/endcard.jpeg` ablegen.
3. `uv run shorts render <projekt>` neu laufen lassen. Die Warnung
   „Keine Endcard hinterlegt" muss verschwinden.

Die Anzeigedauer steht in `style.yaml` unter `render.endcard_duration_s`.
`0` lässt die Endcard ganz weg — so ist es seit Prompt v7: Das Video endet auf
der Pointe und springt zurück an den Anfang.

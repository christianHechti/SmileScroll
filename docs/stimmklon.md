# Stimmklon einrichten

Die Sprachmaschine `klon` spricht mit deiner Stimme, gerechnet von
Qwen3-TTS über mlx-audio auf dem Mac. Sie läuft in einem eigenen Python,
getrennt vom Projekt. Messwerte und offene Punkte: Abschnitt 36 in
[`projektstand.md`](projektstand.md).

## Einmal einrichten

```bash
uv venv --python 3.12 ~/stimmklon/.venv
```

```bash
uv pip install --python ~/stimmklon/.venv/bin/python mlx-audio==0.6.6 soundfile
```

Das Modell (3,1 GB) lädt beim ersten Lauf von Hugging Face in
`~/.cache/huggingface/`; das dauerte am 16.11. gut sieben Minuten. Danach
lädt es in rund 5 s.

## Die Referenzaufnahme

`voice.klon_referenz` (Standard `assets/stimme/referenz.wav`, nicht im Git)
ist eine eigene Aufnahme von 10 bis 20 s, ruhig gesprochen, ohne Musik und
Hall. `voice.klon_referenz_text` ist ihr Wortlaut, Wort für Wort und mit
echten Umlauten — weicht er ab, stolpert der Klon.

Seit 23.11.2026 ist es `assets/stimme/referenz_lebhaft.wav`: die fünf
bewegtesten Einzelaufnahmen aus allen Projekten (Auswahl und Messung in
Abschnitt 45 von `projektstand.md`), vorn mit `stille_am_rand` beschnitten,
**hinten nicht** — beschneidet man die Schnipsel hinten knapp, ahmt der Klon
das harte Ende nach und schneidet Wörter ab. Davor: `referenz.wav` aus vier
Elch-Aufnahmen (ruhiger, 2,45 statt 2,68 Wörter/s).

**Eine zweite Referenz nur für die Pointe** (seit 25.11.2026):
`voice.klon_pointe_referenz` und `voice.klon_pointe_referenz_text`. Der
Schlusssatz spricht nach ihr, alle anderen Segmente nach der ersten. Heute
`assets/stimme/referenz_pointe.wav` aus fünf eigenen Schlusssätzen mit dem
meisten Gewicht (Abschnitt 50 in `projektstand.md`). Leer lassen schaltet
das ab.

Nach jedem Wechsel von Referenz oder Modell: `shorts calibrate`, dann
`structure.word_budget` prüfen.

## Ein- und ausschalten

Seit 17.11.2026 eingeschaltet (`voice.engine: klon`). Umschalten auf der
Seite **Einstellungen** unter „Die Stimme". Mit dem Klon baut der Nachtlauf jedes
freigegebene Projekt, sobald alle Bilder da sind — es wartet nicht mehr auf
Aufnahmen. Einzelne Projekte neu sprechen lassen: `shorts redo-voice <projekt>`.

## Wenn es nicht läuft

| Meldung | Abhilfe |
|---|---|
| `Für den Stimmklon fehlt der Interpreter` | Einrichten wie oben, oder `voice.klon_python` anpassen |
| `Die Referenzaufnahme für den Stimmklon fehlt` | Datei unter `voice.klon_referenz` ablegen |
| `Der Stimmklon ist beim Laden abgebrochen` | Hinweis zeigt die letzten Zeilen des Prozesses; meist ein fehlendes Paket |
| Sehr langsam, Mac stockt | Läuft gleichzeitig ComfyUI? Zusammen passen beide nicht in 16 GB |

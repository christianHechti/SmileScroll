# `style.yaml` — der Kanalcharakter

Eine Datei bestimmt, wie der Kanal aussieht und klingt. Kein Stilmerkmal steht
im Code. Wer den Kanal umbauen will, ändert diese Datei und rendert neu.

## `channel`

| Schlüssel | Wirkung |
|---|---|
| `name` | Erscheint auf der Endcard und in der Beschreibung |
| `language` | Sprache des Sprechtexts, geht in den Systemprompt |

## `voice`

| Schlüssel | Wirkung |
|---|---|
| `engine` | `klon`, `aufnahmen` oder `macos_say` |
| `model` | Nur bei `macos_say`: der Stimmname (leer: Anna) |
| `speed` | 1.0 ist Normaltempo. **Nach jeder Änderung `shorts calibrate` laufen lassen** |
| `pause_between_segments_ms` | Pause zwischen gewöhnlichen Segmenten |
| `pause_before_punchline_ms` | Pause vor der Pointe. Eigener Wert, weil sie dramaturgisch trägt |

Die Schlüssel `klon_*` beschreibt [`stimmklon.md`](stimmklon.md).

## `visual`

| Schlüssel | Wirkung |
|---|---|
| `model` | Nur zur Dokumentation im Kostenprotokoll; das echte Modell steht im Workflow |
| `comfy_url` | ComfyUI-Adresse, per `COMFY_URL` überschreibbar |
| `workflow` | Pfad zur Workflow-Vorlage, siehe [`workflows/README.md`](../workflows/README.md) |
| `base_seed` | Basis für alle Bilder. `seed = base_seed + segment_index` |
| `resolution` | 1080×1920 für 9:16 |
| `style_suffix` | Wird an **jeden** Bildprompt gehängt. Der stärkste Hebel für Wiedererkennung |
| `negative_prompt` | Zentral, damit er nicht je Bild variiert |
| `retries` | Fehlversuche je Bild, jeweils mit variiertem Seed |

Der `style_suffix` ist die wichtigste Einstellung der ganzen Datei. Er
entscheidet, ob drei Videos wie eine Serie wirken. Ändere ihn selten und dann
bewusst — nach einer Änderung sehen ältere Videos anders aus als neue.

## `typography`

| Schlüssel | Wirkung |
|---|---|
| `font` | Pfad zur Kanalschrift. Fehlt sie, greift `font_fallbacks` und es wird gewarnt |
| `font_name` | Name im ASS-Export |
| `size_px` | Schriftgröße. Beeinflusst indirekt, wie viel Text je Einblendung passt |
| `overlay_color` / `outline_color` | Textfarbe und Kontur |
| `box_color` / `box_opacity` | Halbtransparenter Kasten. `0` schaltet ihn ab |
| `shadow` | Zusätzlicher Schlagschatten |
| `max_lines` | Zeilen je Einblendung. Zwei ist für Hochformat richtig |
| `max_chars_per_line` | Nur Notbehelf. Der Umbruch misst die echte Pixelbreite |

## `safe_zones`

Anteile der Bildkanten, in denen Text liegen darf. Der wichtigste Block, wenn es
um Lesbarkeit auf den Plattformen geht.

| Schlüssel | Warum |
|---|---|
| `top: 0.10` | Oben blenden beide Plattformen Bedienelemente ein |
| `bottom: 0.75` | Unten: Beschreibung, Nutzername, Fortschrittsbalken |
| `right: 0.82` | Die TikTok-Buttonleiste |
| `left: 0.05` | Rand zur Kante |
| `debug_overlay` | Zonen dauerhaft einblenden. Für einen Lauf reicht `--debug-overlay` |

Nach jeder Änderung prüfen:

```bash
uv run shorts preview latest
```

## `render`

| Schlüssel | Wirkung |
|---|---|
| `fps` | 30 ist für beide Plattformen richtig |
| `kenburns_zoom` | Zoom über die Segmentdauer. `[1.0, 1.08]` ist bewusst dezent |
| `transition_ms` | Kreuzblende zwischen Segmenten |
| `punchline_hard_cut` | Harter Schnitt vor der Pointe statt Blende |
| `codec` / `crf` / `preset` | `libx264`, `crf 20` ist ein guter Kompromiss |
| `endcard_duration_s` | `0` lässt die Endcard weg |

## `audio`

| Schlüssel | Wirkung |
|---|---|
| `music_bed` | Datei im Repo. Keine Plattform-Musikbibliothek |
| `music_gain_db` | **Abstand zur Stimme**, nicht absoluter Gain. Das Bett wird darauf eingepegelt |
| `ducking` | Sidechain: die Stimme drückt die Musik weg |
| `target_lufs` | −14 ist der Wert, auf den beide Plattformen normalisieren |
| `music_stops_at_punchline` | Musik setzt mit dem harten Schnitt aus, kommt zur Endcard zurück |
| `intro_sting_gain_db` | Pegel des Intro-Tons |

## `structure`

| Schlüssel | Wirkung |
|---|---|
| `target_duration_s` / `max_duration_s` | Bei Überschreitung läuft ein Kürzungsdurchlauf, kein Zeitraffer |
| `word_budget` | **Hängt an der Stimme.** Mit `shorts calibrate` ermitteln |
| `segments` | Erlaubte Segmentzahl |

## `llm`

| Schlüssel | Wirkung |
|---|---|
| `model` | Modell für die Skriptgenerierung |
| `max_tokens` | Obergrenze je Antwort |

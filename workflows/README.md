# ComfyUI-Workflows

`style.yaml` verweist über `visual.workflow` auf eine dieser Dateien.

## Die Vorlage ist ein Gerüst, kein fertiger Workflow

Im Einsatz ist `z_image_turbo_gguf.json` (Z-Image Turbo, seit 07.10.2026).
`flux2_klein_4b_distilled.json` ist der Vorgabewert im Code und bleibt als
Rückfall. Ältere Workflows (FLUX.2 Klein base/gguf, SDXL Ligne claire) sind am
23.11.2026 entfernt worden und stehen in der Git-Geschichte.

Die Knotennamen hängen davon ab, welche Custom Nodes installiert sind. Der
verlässliche Weg zu einem neuen Workflow ist deshalb:

1. Den gewünschten Workflow in ComfyUI zusammenbauen und einmal durchlaufen
   lassen, bis das Ergebnis stimmt.
2. Den Textknoten für den Prompt per Rechtsklick → *Title* in `positive`
   umbenennen, den für den negativen Prompt in `negative`.
3. Über *Workflow → Export (API)* speichern — **nicht** über *Save*. Die
   UI-Fassung hat ein anderes Format und wird mit einer klaren Meldung
   abgelehnt.
4. Den Pfad in `style.yaml` unter `visual.workflow` eintragen.

## Was die Pipeline im Workflow ersetzt

Vor jedem Bild wird eine Kopie des Workflows gepatcht:

| Was | Wo |
|---|---|
| Prompt (inkl. `style_suffix`) | Textknoten mit dem Titel `positive` |
| Negativer Prompt | Textknoten mit dem Titel `negative` |
| Seed | Feld `seed` bzw. `noise_seed` in jedem Sampler-Knoten |
| Breite und Höhe | `width`/`height` in jedem Knoten: Skalierer (`ImageScale`, `LatentUpscale`) bekommen die Videoauflösung, alle anderen das Rechenformat (`visual.rechenformat`) |
| LoRA | `lora_name` und Stärke in `LoraLoader`-Knoten, falls `visual.lora` gesetzt |
| Schritte | `steps`, falls `visual.steps` gesetzt |

Alles andere bleibt unangetastet: Modell, Sampler, Scheduler.
Der Workflow bestimmt die Bildqualität, `style.yaml` den Kanalcharakter.

Ohne sprechende Titel nimmt die Pipeline den ersten Textknoten als positiven
und den zweiten als negativen Prompt. Das geht meistens gut, aber die Titel
sind der sichere Weg.

## Lizenz der Modelle

Nur Apache-2.0-Modelle verwenden — Z-Image Turbo, FLUX.2 [klein] oder
Qwen-Image 2.0.
FLUX.1 [dev] ist nicht-kommerziell lizenziert und scheidet für einen
monetarisierten Kanal aus.

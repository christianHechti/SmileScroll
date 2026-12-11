# ComfyUI einrichten

Stufe 5 ist der einzige Teil der Pipeline, der etwas braucht, das nicht
mitgeliefert wird. Ohne ComfyUI läuft alles andere; `--platzhalter-bilder`
erzeugt gekennzeichnete Platzhalter, mit denen sich die Montage prüfen lässt.

## Das Bildmodell: Z-Image Turbo (seit 07.10.2026)

| Datei | Größe | Ordner | Quelle |
|---|---|---|---|
| `z_image_turbo-Q4_K_M.gguf` | 4,5 GB | `models/diffusion_models/` | [jayn7/Z-Image-Turbo-GGUF](https://huggingface.co/jayn7/Z-Image-Turbo-GGUF) |
| `Qwen3-4B-Q4_K_M.gguf` | 2,5 GB | `models/text_encoders/` | derselbe wie für FLUX.2 Klein |
| `ae.safetensors` (FLUX.1-VAE) | 335 MB | `models/vae/` | [Comfy-Org/z_image_turbo](https://huggingface.co/Comfy-Org/z_image_turbo) |

Tongyi-MAI, 6B, **Apache 2.0** (Modellkarte geprüft). Workflow:
`workflows/z_image_turbo_gguf.json` — 9 Schritte, CFG 1, Sampler euler/simple,
Shift 3, wie im Beispiel des Herstellers. Der Text-Encoder wird mit Typ
`lumina2` geladen. Z-Image rechnet in Vielfachen von 16: gerechnet wird in
1088 × 1920, danach mittig auf 1080 zugeschnitten. Rund 12 Minuten je Bild
auf 16 GB. Warum Z-Image statt FLUX: `docs/projektstand.md`, Abschnitt 14.

Die FLUX-Abschnitte unten gelten weiter für ältere Projekte.

## Die Lizenzfrage zuerst

Der Plan nennt „FLUX.2 [klein]" als Apache-2.0-Modell. Das stimmt nur zur
Hälfte: **Apache 2.0 ist ausschließlich die 4B-Variante.** FLUX.2 Klein 9B und
FLUX.2 dev sind nicht-kommerziell lizenziert und scheiden für einen
monetarisierten Kanal aus — geprüft an der Modellkarte, nicht an Blogposts.

Das ist gleichzeitig die gute Nachricht: 4B ist das kleinste der Modelle und
läuft auf 16 GB komfortabel.

## Einrichten

```bash
git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git ~/ComfyUI
cd ~/ComfyUI
uv venv --python 3.12
uv pip install -r requirements.txt
```

Python 3.12, nicht die System-Version — PyTorch hinkt neueren Python-Versionen
regelmäßig hinterher.

Starten:

```bash
cd ~/ComfyUI && .venv/bin/python main.py --listen 127.0.0.1 --port 8188
```

Beim Start sollte `Device: mps` und `Total VRAM 16384 MB` im Log stehen. Zeilen
über fehlende CUDA- oder Triton-Backends sind auf einem Mac normal.

Die Adresse steht in `style.yaml` unter `visual.comfy_url` und lässt sich per
Umgebungsvariable `COMFY_URL` überschreiben.

## Auf Apple Silicon: keine fp8-Gewichte

Die offizielle ComfyUI-Anleitung nennt Dateien mit `-fp8` im Namen. **Die sind
auf einem Mac unbrauchbar.** PyTorch kann `Float8_e4m3fn`-Tensoren auf MPS nicht
verarbeiten — nicht rechnen und nicht einmal lesen:

```
RuntimeError: Undefined type Float8_e4m3fn
```

`--fp16-unet` hilft nicht, der Fehler kommt schon beim Laden. fp8 ist eine
NVIDIA-Optimierung; auf Apple Silicon braucht es die bf16-Fassung.

Erkennbar am Dateinamen: `flux-2-klein-4b.safetensors` (7,2 GB, brauchbar)
gegen `flux-2-klein-4b-fp8.safetensors` (3,8 GB, unbrauchbar).

## Die Modelle

Vier Dateien, zusammen 22,2 GB:

| Datei | Größe | Ziel |
|---|---|---|
| [`flux-2-klein-4b.safetensors`](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | 7,2 GB | `models/diffusion_models/` |
| [`flux-2-klein-base-4b.safetensors`](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-4B) | 7,2 GB | `models/diffusion_models/` |
| [`qwen_3_4b.safetensors`](https://huggingface.co/Comfy-Org/flux2-klein-4B) | 7,5 GB | `models/text_encoders/` |
| [`flux2-vae.safetensors`](https://huggingface.co/Comfy-Org/flux2-dev) | 0,3 GB | `models/vae/` |

Der Text-Encoder wird von beiden Diffusionsmodellen geteilt. Wer nur die
destillierte Fassung will, spart die zweite Zeile.

```bash
M=~/ComfyUI/models
curl -L -C - -o "$M/diffusion_models/flux-2-klein-4b.safetensors" \
  https://huggingface.co/black-forest-labs/FLUX.2-klein-4B/resolve/main/flux-2-klein-4b.safetensors
curl -L -C - -o "$M/diffusion_models/flux-2-klein-base-4b.safetensors" \
  https://huggingface.co/black-forest-labs/FLUX.2-klein-base-4B/resolve/main/flux-2-klein-base-4b.safetensors
curl -L -C - -o "$M/text_encoders/qwen_3_4b.safetensors" \
  https://huggingface.co/Comfy-Org/flux2-klein-4B/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors
curl -L -C - -o "$M/vae/flux2-vae.safetensors" \
  https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors
```

`-C -` setzt einen Abbruch fort, statt neu zu beginnen.

## Destilliert oder Base

Beide Workflows stammen aus ComfyUIs eigener Vorlage
`image_flux2_klein_text_to_image`. Im Repo liegt seit dem Aufräumen am
23.11.2026 nur noch die destillierte Fassung; die Base-Fassung steht in der
Git-Geschichte (`git show 6b41ac0:workflows/flux2_klein_4b_base.json`).

| | `flux2_klein_4b_distilled.json` | `flux2_klein_4b_base.json` |
|---|---|---|
| Schritte | 4 | 20 |
| CFG | 1 | 5 |
| Negativer Prompt | **wirkungslos** | wirksam |
| Tempo | schnell | rund fünfmal langsamer |

Voreingestellt ist die destillierte Fassung. Auf Apple Silicon ist der
Unterschied zwischen vier und zwanzig Schritten der zwischen erträglich und
zermalmend.

**Der wichtige Nebeneffekt:** Die destillierte Fassung nullt die negative
Bedingung aus (`ConditioningZeroOut`), weil sie ohne echtes CFG arbeitet.
`visual.negative_prompt` aus `style.yaml` bleibt dort wirkungslos — die Pipeline
weist beim Lauf darauf hin. Wer den negativen Prompt braucht, holt den
Base-Workflow aus der Git-Geschichte zurück und stellt in `style.yaml` um.

## Prüfen, bevor ein Video daran hängt

```bash
uv run shorts comfy-test
```

Geht die ganze Kette durch: erreichbar, Vorlage lesbar und im API-Format,
Prompt-Knoten gefunden, Seed setzbar, 1080×1920 setzbar — und ob ComfyUI alle
Knoten und Modelldateien kennt, die die Vorlage nennt.

Der letzte Punkt fängt den häufigsten Fehler ab: Der Workflow verweist auf eine
Datei, die auf diesem Rechner anders heißt. Sonst bricht erst Stufe 5 ab,
nachdem Stufe 4 schon Minuten gelaufen ist.

Eine Grenze hat die Prüfung: ComfyUI listet Modelldateien nach Namen, nicht nach
Vollständigkeit. Während ein Download läuft, meldet `comfy-test` das Modell
bereits als vorhanden. Warte den Download ab, bevor du dich auf das grüne
Häkchen verlässt.

## Einen eigenen Workflow verwenden

Die mitgelieferten Workflows sind ein Anfang, kein Gesetz. Für einen eigenen:

1. In ComfyUI zusammenbauen und **einmal durchlaufen lassen**, bis ein Bild
   herauskommt, das dir gefällt.
2. Den Textknoten für den Prompt per Rechtsklick → *Title* in `positive`
   umbenennen, den für den negativen Prompt in `negative`. Ohne Titel nimmt die
   Pipeline den ersten Textknoten als positiven — das geht meistens gut, aber
   die Titel sind der sichere Weg.
3. *Workflow → Export (API)* — **nicht** *Save*. Die UI-Fassung hat ein anderes
   Format und wird mit einer klaren Meldung abgelehnt.
4. Pfad in `style.yaml` unter `visual.workflow` eintragen, dann `comfy-test`.

## Was die Pipeline im Workflow ersetzt

| Was | Wo |
|---|---|
| Prompt inklusive `style_suffix` | Textknoten mit dem Titel `positive` |
| Negativer Prompt | Textknoten mit dem Titel `negative`, falls vorhanden |
| Seed | `seed` bzw. `noise_seed` in jedem Sampler-Knoten |
| Breite und Höhe | jeder Knoten, der beides als Zahl führt |

Alles andere bleibt unangetastet: Modell, Sampler, Schrittzahl, Scheduler,
LoRAs. **Der Workflow bestimmt die Bildqualität, `style.yaml` den
Kanalcharakter.** Deshalb stehen Schrittzahl und CFG auch nicht in `style.yaml`
— sie hängen am Modell.

Der Seed ist `base_seed + segment_index`: derselbe Kanal ergibt bei denselben
Prompts dieselben Bilder, und ein einzelnes Bild lässt sich nachziehen, ohne die
anderen zu verändern. Schlägt eine Generierung fehl, versucht die Pipeline es
bis zu dreimal mit variiertem Seed.

## Wenn die Bilder nicht wie eine Serie wirken

Das ist eine Sache von `style.yaml`, nicht von ComfyUI. Der `style_suffix` hängt
an jedem Prompt und ist der stärkste Hebel für Wiedererkennung. Der Plan
schlägt einen Test vor: drei verschiedene Artikel durchlaufen lassen und die
Bilder nebeneinander legen. Wirken sie wie eine Serie, stimmt die Konfiguration.

Ändere den Suffix selten und dann bewusst — nach einer Änderung sehen ältere
Videos anders aus als neue.

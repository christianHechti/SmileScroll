# Projektstand — Übergabe

Stand: 3. August 2026, zweite Sitzung. Diese Datei ist der Einstieg, wenn du in
einer neuen Sitzung weiterarbeitest. Sie sagt, was läuft, was nicht und was auf
diesem Rechner eingerichtet ist.

Die Stimmenfrage, die beim letzten Stand offen war, **ist entschieden** —
Abschnitt 5.

---

## 1. Worum es geht

`goodnews-shorts` macht aus einem Artikel-Link ein sendefertiges Short:
1080×1920, Sprecherspur, Bilder, eingebrannte Untertitel, Musikbett. Ohne
Abspann — das Video endet auf der Pointe und läuft in die Schleife.
Fünf Stufen, dazwischen **ein Zwischenstopp**, an dem ein Mensch das Skript
liest und freigibt. Die Faktenprüfung, früher Stufe 3, ist am 29.09.2026
entfallen ([`entscheidungen.md`](entscheidungen.md), Abschnitt 11); die übrigen
Stufen behalten ihre Nummern. Seit 11.11.2026 ist sie als **Hilfe beim
Freigeben** zurück, ohne eigene Stufe und ohne etwas anzuhalten (Abschnitt 31).

```
shorts make <url>
URL → [1] Extraktion → [2] Skript
                            ↓
                     ⏸ Zwischenstopp: Freigabe
                            ↓
shorts render <projekt>
    → [4] Sprachsynthese → [5] Bilder → [6] Montage → short.mp4
```

Der Zwischenstopp ist keine Bequemlichkeitsfrage. Er ist der Unterschied
zwischen einem generierten und einem verantworteten Video — und damit zwischen
den beiden Kategorien, die die Plattform-Monetarisierungsregeln unterscheiden.
`--yes` überspringt ihn und ist ausdrücklich der Notausgang.

**Der komplette Projektplan steht im ersten Beitrag des Ursprungschats.**
Die Begründung jeder technischen Detailentscheidung steht in
[`entscheidungen.md`](entscheidungen.md).

---

## 2. Was fertig ist

Alle sieben Meilensteine des Plans plus zwei Erweiterungen. 113 Tests, Linting
sauber.

| Stufe | Zustand | Anmerkung |
|---|---|---|
| 1 Extraktion | läuft | trafilatura, robots.txt, Paywall-Erkennung — an echten Artikeln geprüft |
| 2 Skript | gebaut, **nie live** | seit 09.11.2026 über den eigenen vLLM-Server (Abschnitt 27); Schlüssel und Modellname fehlen noch; nur mit gemockten Antworten getestet |
| ~~3 Faktenprüfung~~ | **entfernt** am 29.09.2026 | seit 11.11.2026 als Hilfe beim Freigeben zurück (Abschnitt 31), hält nichts an |
| 4 Sprachsynthese | läuft | Klonstimme (seit 17.11.), Piper entfernt am 23.11. (Abschnitt 47); Timecodes aus gemessener Audiolänge |
| 5 Bilder | läuft | ComfyUI + FLUX.2 Klein 4B als GGUF, rund 3,5 Min je Bild bei freiem Speicher (07.08.–29.09.: SDXL 1.0 mit LoRA) |
| 6 Montage | läuft | Ken Burns, Untertitel, Ducking, Pointen-Regel, −14,9 LUFS |

**Zusätzlich gebaut, nicht im Plan:**

- **Weboberfläche** (`shorts web`) — Artikel-Link einsetzen, Skript als
  Manuskript lesen und ändern, freigeben, Video bauen. Mit Längenlineal, das
  beim Tippen die Sprechdauer gegen die 32-Sekunden-Grenze zeigt.
- **`shorts calibrate`** — misst das Sprechtempo der eingestellten Stimme und
  leitet das Wortbudget ab.
- **`shorts comfy-test`** — prüft die ComfyUI-Anbindung bis hin zu den
  Modellnamen im Workflow.

---

## 3. Was auf diesem Rechner eingerichtet ist

M1 Pro, 16 GB, macOS.

| | Ort |
|---|---|
| Projekt | `~/Claude/PosNewsShorts` |
| ComfyUI | `~/ComfyUI` (eigenes venv, Python 3.12) |
| ComfyUI starten | `cd ~/ComfyUI && .venv/bin/python main.py --listen 127.0.0.1 --port 8188` |
| Bildmodelle | `~/ComfyUI/models/` — GGUF Q4 in Benutzung, bf16 liegt daneben |
| Piper-Stimmen | `assets/models/` (nicht im Git) — seit 23.11.2026 ungenutzt, darf weg |
| Stimmproben | `output/stimmproben/` (nicht im Git) |

**Aufräumbar:** Die bf16-Modelle (`flux-2-klein-4b.safetensors` und
`flux-2-klein-base-4b.safetensors`, je 7,2 GB) laufen auf 16 GB nicht und
liegen ungenutzt in `~/ComfyUI/models/diffusion_models/`. Ebenso der
7,5-GB-Text-Encoder `qwen_3_4b.safetensors` — GGUF nutzt den quantisierten.
Zusammen rund 22 GB, die frei werden können.

---

## 4. Sechs Befunde, die vom Plan abweichen

Jeder davon entstand aus einer Messung, nicht aus einer Vermutung. Sie sind der
eigentliche Wert dieser Sitzung.

### Wortbudget hängt an der Stimme

Der Plan setzt 75–85 Wörter für 30 Sekunden an. Gemessen spricht
`de_DE-thorsten-high` 2,56 Wörter/Sekunde — 83 Wörter ergaben 33,75 s, die
Pipeline brach korrekt ab. `de_DE-kerstin-low` ist mit 2,35 W/s noch langsamer.

**Konsequenz:** Nach jedem Stimmen- oder Tempowechsel `shorts calibrate`
laufen lassen und `structure.word_budget` in `style.yaml` nachziehen.

Nachtrag: Eine zweite Messung derselben Stimme ergab 2,64 W/s. `calibrate`
mittelt über drei Proben, und die streuen stark — der Mittelwert schwankt um
einige Prozent. Verlass dich nicht auf die zweite Nachkommastelle.

**Zweiter Nachtrag, teurer:** Die Kalibrierung war systematisch zu optimistisch,
nicht nur unscharf. Ein echtes Skript mit 74 Wörtern lag im damaligen Budget
`[68, 77]` und ergab trotzdem **32,57 s** — die 32-Sekunden-Grenze riss, und weil
daraufhin der Kürzungsdurchlauf ansprang, sah der Nutzer einen fehlenden
API-Schlüssel statt der wahren Ursache.

Zwei Fehler in den Messproben:

- Sie schrieben **`zurueck` und `Landsaeugetiers`** — gemessen wurde also eine
  Aussprache, die im fertigen Video gar nicht vorkommt. Derselbe Umlautfehler
  wie überall sonst, nur an der Stelle, die alle Zahlen liefert.
- Sie enthielten **keine Ziffern**. „39.000" ist *ein* Wort und dauert wie vier.
  Echte Skripte tragen im `turn`-Segment fast immer eine Zahl.

Beides ist repariert; die dritte Probe trägt jetzt bewusst Ziffern. Danach misst
`calibrate` 2,49 statt 2,64 W/s. Das echte Skript wurde mit 2,40 gesprochen —
also weiterhin langsamer als jede Probe. Deshalb steht die Obergrenze mit **70**
unter der rechnerischen 73: Drei Proben können nicht jedes Skript vorwegnehmen.

### „ComfyUI reagiert nicht" heisst meistens: der Speicher ist voll

Gemeldet als Fehler bei einem bestimmten Prompt, war es keiner. Dieselben
Prompts liefen anschliessend durch — nur langsam: **440 Sekunden je Bild statt
280**. Gemessen stand der Swap dabei bei 15,2 von 16 GB, freier Speicher
praktisch null. Kein einzelner Speicherfresser, sondern die Summe aus zwei
Browsern, der Claude-App und ComfyUI mit seinen 4,8 GB Gewichten.

Bei 600 s Zeitgrenze je Bild ist der Abstand dann gering. Was auffiel: Die
Meldung „ComfyUI wurde nach 600 s nicht fertig" zeigt auf ComfyUI, während die
Ursache eine Etage tiefer liegt.

**Behoben:** `speicher.py` liest die Swap-Lage, Stufe 5 warnt vor dem Start,
`shorts comfy-test` zeigt sie mit an, und der Zeitüberlauf nennt jetzt die
Zahlen samt dem Rat, Browser zu schliessen. Die Grenze steht als
`visual.timeout_s` in `style.yaml` statt im Code.

### fp8-Gewichte rechnen auf Apple Silicon nicht

Die offizielle ComfyUI-Anleitung nennt Dateien mit `-fp8` im Namen. PyTorch
kann `Float8_e4m3fn` auf MPS nicht verarbeiten — `RuntimeError: Undefined type
Float8_e4m3fn`, schon beim Laden. `--fp16-unet` hilft nicht.

### 16 GB reichen für bf16 nicht

7,2 GB Transformer + 7,5 GB Text-Encoder = 14,7 GB Gewichte. Gemessen sprang
der Swap binnen 60 Sekunden von 9 auf 21 GB, ohne einen Sampling-Schritt zu
schaffen. `--lowvram` wirkt auf MPS nicht (ComfyUI erzwingt dort `SHARED`).

**Lösung:** GGUF Q4_K_M — 4,8 GB statt 14,7 GB. Läuft mit Swap-Spitze 13,4 GB
und 4 Minuten je Bild. Optisch völlig ausreichend.

### Nur FLUX.2 Klein **4B** ist Apache 2.0

Klein 9B und FLUX.2 dev sind nicht-kommerziell lizenziert und scheiden für
einen monetarisierten Kanal aus. Geprüft an der Modellkarte.

### Homebrews ffmpeg hat kein libass

Die Filter `subtitles`, `ass` und `drawtext` fehlen. Die Untertitel werden
deshalb mit Pillow als transparente PNG-Ebenen gerendert und einkopiert —
gleiches Ergebnis, sogar pixelgenauer. `subtitles.ass` wird trotzdem
geschrieben; Stufe 6 erkennt ein libass-fähiges ffmpeg automatisch.

### „low"-Stimmen verschlucken Laute in Zahlen

Alle Piper-Stimmen der Qualitätsstufe `low` kennen nur 130 Phoneme statt 154.
Getestet mit acht Zahlenbeispielen:

| Stimme | Phoneme | Zahlen |
|---|---|---|
| `de_DE-thorsten-high` | 154 | sauber |
| `de_DE-thorsten_emotional-medium` | 154 | sauber |
| `kerstin`, `ramona`, `karlsson`, `pavoque` (alle low) | 130 | „39.000", „40 Prozent", „1987" fehlerhaft |

Das trifft ausgerechnet das `turn`-Segment, das laut Plan „die konkreteste
Angabe des ganzen Skripts" trägt. Für ein Faktenformat disqualifizierend.

Die Pipeline warnt jetzt beim Synthetisieren, wenn die Stimme Laute im Text
nicht darstellen kann (`PiperEngine.unaussprechbar`).

---

## 5. Die Stimme ist entschieden: `de_DE-thorsten-high`

Ausschlaggebend waren die Zahlen. Von den zehn deutschen Piper-Stimmen sprechen
genau zwei sauber, und beide sind Thorsten — alle `low`-Stimmen kennen nur 130
Phoneme statt 154 und verschlucken Laute in „39.000" oder „1987". Das trifft
ausgerechnet das `turn`-Segment, das die konkreteste Angabe des Skripts trägt.
Der Wunsch nach einer weiblichen Stimme ließ sich damit nicht vereinbaren.

**Eingetragen:** `de_DE-thorsten-high`, Tempo 1,0, Wortbudget `[64, 70]`.

Das Budget ist gemessen, nicht geschätzt: `shorts calibrate` ergibt 2,49
Wörter/Sekunde (149 WPM), bei sieben Segmenten blieben nach 1,95 s Pausenbudget
rechnerisch 64 bis 73 Wörter. Die Obergrenze steht bewusst tiefer bei 70 —
warum, steht im zweiten Nachtrag in Abschnitt 4. Die Testvorlage in
`tests/conftest.py` liegt mit 69 Wörtern im Fenster.

**Nicht weiterverfolgt:** `de_DE-thorsten_emotional-medium` mit Sprecher 0
(`amused`) wäre die Alternative mit anderem Ton. Eine Auswahl per `speaker_id`
ist in `PiperEngine` **nicht** implementiert — dort wird nur `length_scale`
gesetzt. Wer sie nutzen will, muss `SynthesisConfig(speaker_id=…)` ergänzen und
einen Schlüssel in `style.yaml` vorsehen.

Hörproben aller Stimmen liegen weiterhin in `output/stimmproben/`.

### Der Umlautfehler war größer als gedacht

Der ursprüngliche Verdacht, die Stimme könne keine Umlaute, war falsch — die
Testvorlage schrieb „zurueck" statt „zurück", und Piper las brav vor, was
dastand:

| Text | Lautschrift | |
|---|---|---|
| `Rückkehr` | `rˈʏkeːɾ` | richtig |
| `Rueckkehr` | `rˈuːɛkˌeːɾ` | „ru-eck-kehr" |

**Derselbe Fehler steckte auch im Skript des Testprojekts** — sechs Stellen in
Sprechtext, Titel und Beschreibung, dazu der Quellentitel in `article.json`.
Er fiel wieder erst beim Anhören auf, weil keine Stufe ihn meldet: Die
Buchstaben sind darstellbar, `PiperEngine.unaussprechbar` schweigt zu Recht.

**Behoben, damit er nicht ein drittes Mal auftritt:**

- `src/goodnews_shorts/umlaute.py` führt die Liste eindeutiger Ersatzformen.
- Stufe 4 warnt beim Synthetisieren, wenn eine davon im Sprechtext steht.
- `prompts/script_system.md` verbietet Ersatzschreibungen ausdrücklich.
- Zwei Tests: die Testvorlage bleibt deutsch, und die Erkennung schlägt nicht
  an gültigem Deutsch an („Bauern", „muss", „Steuer").

### Bekannte Lücke: `shorts approve` nimmt nur Segmenttexte zurück

`script.md` bietet unter „Uploadfelder" auch Titel und Beschreibung zum
Bearbeiten an, und der Hinweis am Dateiende verspricht, Änderungen würden
übernommen. Tatsächlich liest `approve` **nur die Segmenttexte** zurück.
Titel und Beschreibung müssen von Hand in `script.json`. Noch nicht behoben.

---

## 6. Der Bildstil steht: US-Fernsehanimation

> **Überholt.** Der Abschnitt unten beschreibt den Stand vom August. Seitdem:
>
> - **07.08.2026:** Wechsel auf SDXL 1.0 mit der LoRA
>   `Flat_Cel_Shading_Style` im **Ligne-claire**-Stil, ab 18.08. mit
>   Hand-Detailer (Commits `5cbd208`, `5e275fd`).
> - **29.09.2026, gemessen:** Von 252 Bildern in 31 Projekten wurden unter
>   SDXL mindestens 42 (17 %) neu gewürfelt — mindestens 91 Zusatzläufe, rund
>   9 Stunden. Der Stiltext belegte 59 von 75 CLIP-Tokens.
> - **30.09.2026:** Zurück auf **FLUX.2 Klein 4B (GGUF)**, der Ligne-claire-Stil
>   steht jetzt als Beschreibung im Stiltext. Grundlage ist ein Vergleich am
>   Projekt `muell-samurais-tokio` (gleiche Motive, gleiche Seeds, Bilder unter
>   `.work/vergleich/`): FLUX traf das Motiv in 7 bis 8 von 9 Bildern, SDXL in
>   5 von 9 — bei SDXL fehlte die Zange, oder der Samurai hielt ein Schwert.
>
> - **30.09.2026, zweiter Lauf am Tokio-Projekt:** Mit einer wörtlich
>   wiederholten Figurenbeschreibung wird aus sechs verschiedenen „Samurais"
>   eine Figur; Ortsmerkmale ohne Schrift beseitigen den Buchstabensalat auf
>   Schildern. Bilder unter `.work/vergleich_figur/` im Projektordner. Daraus
>   die Bildregeln in Prompt v12.
>
> - **01.10.2026, Exoskelett-Projekt neu mit FLUX:** Unter SDXL zeigten alle
>   Bilder humanoide Roboter statt eines Menschen im Exoskelett; mit
>   umschriebenem Gerät („weiße Schienen an beiden Beinen, Rahmen am Rücken,
>   Gesicht sichtbar, ein Mensch, kein Roboter") stimmte es in allen Bildern.
>   Zwei Befunde: Die Anweisung „Figur in der unteren Hälfte, oben Himmel"
>   hielt nur in **zwei von vier** Versuchen — der Hook bekam deshalb das
>   gelungene Vorschaumotiv. Und ein Mann wurde **zweimal größer** gemalt,
>   obwohl „genau gleich groß" dastand; mit einer Freundin klappte es sofort.
>   Offen: das Vorschaumotiv grundsätzlich als erstes Bild nehmen, statt die
>   Anordnung zweimal zu erwürfeln.
>
> **Was FLUX nicht löst:** Überzählige Beine, sobald ein Bein angehoben ist
> oder sich Figuren überlappen, besonders unter weiter Kleidung — dagegen
> steht jetzt eine Posenregel im Prompt, einen Reparaturschritt gibt es nicht.
> Ungewohnte Gegenstände geraten wirr (eine
> „Müllzange" wurde zum Riesengerät oder zu Körben), und ohne Ortsangabe sieht
> keine Straße nach Tokio aus — beides ist Sache der Bildbeschreibung. Einen
> Detailer für Hände gibt es im FLUX-Workflow nicht.

Gewählt aus fünf Proben mit identischem Motiv und identischem Seed, damit
wirklich nur der Stil variierte. Sie liegen in `output/stilproben/`, der jeweils
benutzte Prompt daneben als `.txt`.

| Probe | Ergebnis |
|---|---|
| Ligne claire | sauber, aber nüchtern |
| **US-Fernsehanimation der 2000er** | **gewählt** — dicke Konturen, große Formen, im Feed sofort erkennbar |
| Silver Age | erzeugt einen **Papierrand** statt randloser Fläche — nicht verwendbar ohne Prompt-Korrektur |
| Flat Vector | lässt **Gesichter leer** — für ein Format mit Menschen disqualifizierend |
| Aquarell-Graphic-Novel | schönstes Einzelbild, aber ebenfalls Papierrand und zu weicher Kontrast für eingebrannte Untertitel |

Beschrieben sind die Merkmale einer Machart, nicht eine bestimmte Serie. Der
Zeichenstil als solcher ist frei, ein Figurendesign wäre es nicht — für einen
Kanal, der monetarisiert werden soll, ist das kein Detail.

Der `style_suffix` ist der stärkste Hebel für Wiedererkennung. Selten ändern —
nach einer Änderung sehen ältere Videos anders aus als neue.

### Der teure Befund: die Augenanweisung wirkt auf alles

Der erste Suffix enthielt `large oval eyes with small pupils`. Bei Menschen
macht das den Stil aus. Bei einem tierlastigen Kanal setzt es Kulleraugen auf
das auffälligste Objekt im Bild — und wenn dort **Knochen** liegen, bekommen
die Knochen Augen. Genau das ist im Segment über die Dezimierung des Bestands
passiert.

Abschwächen auf `simple expressive eyes` half nur halb: die kleinen Knochen im
Hintergrund wurden sauber, die beiden großen im Vordergrund behielten ihre
Augen. Die eigentliche Regel lautet deshalb:

> **Jede Bildbeschreibung braucht ein Subjekt, das Augen haben darf.**

Das ist eine Anforderung an Stufe 2, nicht an `style.yaml` — sie steht seit
Version 2 in `prompts/script_system.md`. Dazu die Posenregel: `standing in
profile` und `grazing` gelingen, `looking back over its shoulder` verdreht die
Anatomie (einmal gemessen, das Bild war unbrauchbar).

### Stand des Testprojekts

Alle fünf Bilder sind im neuen Stil und brauchbar. Segment 1 und 2 haben dabei
neue Bildprompts bekommen, weil die alten kein Subjekt trugen. Segment 3 und 4
stammen noch vom Suffix mit der starken Augenklausel; im fertigen Video fällt
kein Bruch auf, weil dort keine Nahaufnahmen vorkommen.

Rechenzeit zur Einordnung: rund 4 bis 5 Minuten je Bild, insgesamt gut 70
Minuten für diese Sitzung.

---

## 7. Was noch fehlt

| Punkt | Was zu tun ist |
|---|---|
| **`LLM_API_KEY`** | In `.env` eintragen, `llm.model` setzen, `shorts llm-test`. Ohne ihn läuft Stufe 2 nicht — der ganze Weg von der URL zum Skript ist ungetestet |
| **Prompt-Iteration** | Der Plan sieht vor, `prompts/script_system.md` an drei Testartikeln zu schärfen. Der aufwendigste Teil, steht aus. Die Datei ist auf **v13** (01.10.: Hook-Bild zeigt den überraschendsten Moment, Fragen im Hook erlaubt, wenn das Video sie beantwortet; 29.09.2026: neue Erzählweise — Was/Wie/Wer/Warum/Wirkung, Szene statt Zusammenfassung, durchgehende Metapher; 30.09.: Bildbeschreibungen bleiben wörtlich, nennen den Ort ohne Schrift, umschreiben ungewohnte Gegenstände, wiederholen eine feste Figurenbeschreibung, zeigen eine Handlung je Bild und lassen beide Füße am Boden; gleichlautend in `prompts/manuell.md`). Im Handbetrieb in Gebrauch, **aber an keinem Testartikel systematisch gegengeprüft** — Stufe 2 lief nie live |
| **`approve` nimmt Titel/Beschreibung nicht zurück** | Siehe Abschnitt 5. `script.md` bietet sie zum Bearbeiten an, `approve` liest nur die Segmenttexte |
| **Kanalschrift** | `assets/fonts/kanal.ttf` fehlt; es greift eine Systemschrift. Eine eigene Schrift ist das billigste Mittel für Wiedererkennung |
| **Endcard** | Abgeschafft. `render.endcard_duration_s: 0` — die 3,12 s waren 9,4 % der Laufzeit, und zwar die, an der weggewischt wird. Damit entfiel auch der gesprochene Schlusssatz; er *war* der Abspann. Aufnahme und `assets/endcard.jpeg` liegen weiter da, zwei Werte holen beides zurück |
| **Musikbett** | `assets/music/bed_01.wav` ist ein synthetischer Klangteppich, den ich selbst erzeugt habe. Rechtlich unbedenklich, musikalisch belanglos — ersetzen |
| **Kdenlive-Export** | Nach MLT-Spezifikation gebaut, aber nie in Kdenlive geöffnet. `project.otio` ist der verlässlichere Weg |
| **Direkt veröffentlichen** | Knopf unter dem fertigen Video, gebaut am 24.09.2026. **YouTube läuft**: erster echter Upload am selben Tag („Housing First"), YouTube meldete `public` — ob es wirklich öffentlich ist oder gesperrt, ist in Studio noch zu prüfen. **TikTok auf dem Weg zum Audit**: Website steht, Upload-Seite nach TikToks Vorgaben gebaut (28.09.2026); erster Sandbox-Upload in ein privates Testkonto gelungen (29.09.2026). Nächster Schritt: Demovideo, App-Prüfung, Audit. Ohne Audit müsste das ganze Konto privat sein; bis dahin von Hand. Einzelheiten: [`veroeffentlichen.md`](veroeffentlichen.md) |
| **Abnahme auf dem Telefon** | Das Abnahmekriterium des Plans — MP4 mit TikTok- und YouTube-Oberfläche im Kopf ansehen — steht noch aus |

---

## 8. Was außerhalb des Git liegt

Der Arbeitsbaum ist sauber; alles aus dieser Sitzung ist committet.

Wichtiger ist, was **nicht** im Git liegen kann: `output/` ist ignoriert. Damit
sind die von Hand korrigierten Bildprompts und Umlaute in `script.json` des
Testprojekts nicht gesichert. Bewusst so — das Testprojekt ist Wegwerfmaterial,
und die Lehren daraus stehen dort, wo sie wirken:

| Erkenntnis | Wo sie jetzt steht |
|---|---|
| Ersatzschreibungen im Sprechtext | `src/goodnews_shorts/umlaute.py`, Warnung in Stufe 4, zwei Tests |
| Bildprompt braucht ein Subjekt | `prompts/script_system.md` v2 |
| Einfache Posen | `prompts/script_system.md` v2 |
| Stimme, Budget, Bildstil | `style.yaml` mit Begründung im Kommentar |

Ebenfalls nicht im Git und nicht ersetzbar: `output/stilproben/` (die fünf
Stilvergleiche) und `output/stimmproben/`. Wenn die Belege überdauern sollen,
gehören sie nach `docs/`.

Seit 24.11.2026 ebenfalls nicht mehr im Git: `assets/marke/endcard_stimme.m4a`,
der Endcard-Satz in Christians Stimme. Eine saubere Aufnahme der eigenen
Stimme genügt zum Klonen, und das Repo soll öffentlich werden. Die Datei liegt
weiter lokal, ist aber **nur noch dort** — sichern, wenn sie bleiben soll. In
der Git-Geschichte steckt sie noch (seit Commit 153161f, 14.08.2026); für ein öffentliches
Repo heißt das: frische Historie oder `git filter-repo`.

Nebenbei: zwei `.DS_Store` sind untracked und sollten in `.gitignore`.

---

## 9. Einstieg in eine neue Sitzung

```bash
cd ~/Claude/PosNewsShorts
uv sync
uv run pytest                    # 113 Tests, muss grün sein
uv run shorts list               # vorhandene Projekte
uv run shorts status latest
```

Für Bilder zusätzlich ComfyUI starten und prüfen:

```bash
cd ~/ComfyUI && .venv/bin/python main.py --listen 127.0.0.1 --port 8188 &
cd ~/Claude/PosNewsShorts && uv run shorts comfy-test
```

**Weiterführend:**

- [`bedienung.md`](bedienung.md) — alle Befehle und Schalter
- [`stil.md`](stil.md) — jede Einstellung in `style.yaml`
- [`entscheidungen.md`](entscheidungen.md) — warum die Implementierung so aussieht
- [`comfyui.md`](comfyui.md) — Bildgenerierung einrichten und prüfen
- [`../assets/README.md`](../assets/README.md) — welche Platzhalter zu ersetzen sind

---

## 10. Eine Sache, die im Plan steht und leicht untergeht

Der Plan ist in Abschnitt 8 nüchtern über die Geschäftsseite: YouTube schließt
massenhaft produzierte, repetitive Formate von der Monetarisierung aus, und
eine Pipeline, die Artikel in Videos verwandelt, ist genau dieses Muster.

Was den Unterschied macht, erzeugt keine Software: eigene Themenauswahl, ein
wiedererkennbarer Stil, und ein Schluss, der eine echte Beobachtung enthält
statt einer Umformulierung der Überschrift.

Die Pipeline nimmt die zwei Stunden Fleißarbeit ab. Die zwanzig Minuten
Denkarbeit pro Video bleiben — und sie sind der Grund, warum das Format
funktionieren könnte.

---

## 11. Reichweite — gemessen am 22.09.2026

Abgelesen in YouTube Studio und TikTok Studio, nicht geschätzt.

**YouTube** (Shorts, 25.08.–21.09.2026): 2.510 Aufrufe, davon 723 aktive
Wiedergaben (29 %). *Angesehen statt weggewischt: 26 %.* 90 % der Aufrufe aus
dem Shorts-Feed. Wer bleibt, bleibt: Beim neuesten Short lag die
durchschnittliche Wiedergabedauer bei 91 %. 13 Abonnenten, +2 im Zeitraum.
Jedes Video bekommt eine Spitze ein bis zwei Tage nach dem Upload und wird
danach nicht weiter verteilt.

**TikTok** (letzte 7 Tage): 2,2 Tsd. Aufrufe, 99,6 % aus „Für dich", 11
Kommentare, 3 geteilt, 4 Profilaufrufe. Jedes Video liegt bei 250 bis 370
Aufrufen — keines bricht aus der ersten Testgruppe aus. Zwei Videos im Detail:

| Video | Ø Wiedergabe | Ganz angesehen |
|---|---|---|
| Keine Wildtiere im Zirkus | 9,75 s | 12,8 % |
| Impfaktion für Pinguine | 7,47 s | 8,2 % |

TikTok meldet beim Zirkus-Video: Die meisten hören bei **0:01** auf.

**Schluss daraus:** Auf beiden Plattformen fällt die Entscheidung in der ersten
Sekunde. Deshalb seit diesem Stand: der Satz vom Vorschaubild groß im ersten
Bild (`branding.erstbild_text_s`), das Logo erst ab 1,0 s
(`branding.logo_start_s`). Beides wurde gleichzeitig geändert — eine
Verbesserung lässt sich also nicht einem der beiden zuordnen.

**Offen:** Nach fünf Videos mit dem neuen Einstieg die Quote „angesehen statt
weggewischt" gegen die 26 % vergleichen. Die Zahlen oben sind der Maßstab.

**Nachtrag 29.09.2026:** Die Erzählweise ist umgebaut (Prompt v10), ohne den
Vergleich abzuwarten — es waren noch zu wenige neue Videos. Damit ändern sich
drei Dinge fast gleichzeitig: Satz im ersten Bild, Logo später, neue
Erzählweise. Eine Verbesserung lässt sich keinem davon einzeln zuordnen. Der
Vergleich gegen die 26 % bleibt trotzdem sinnvoll: Er sagt, ob die Richtung
insgesamt stimmt. Zusätzlich lohnt der Blick auf die **durchschnittliche
Wiedergabedauer bei TikTok** (bisher 7,5 bis 9,75 s): Die neue Erzählweise
zielt genau auf den Abbruch zwischen Sekunde 4 und 10.

**Nachtrag 01.10.2026 — TikTok je Video, abgelesen in TikTok Studio:**

| Video | veröffentlicht | Aufrufe | Ø Wiedergabe | ganz gesehen | Likes |
|---|---|---|---|---|---|
| Elternzeit | 16.09. | 172 | 8,72 s | 9,9 % | 8 |
| Zirkus | 17.09. | 368 | 9,58 s | 12,8 % | 46 |
| Housing First | 24.09. | 301 | 9,48 s | 9,6 % | 16 |
| Kolumbien | 27.09. | 260 | 6,48 s | 4,8 % | 2 |
| Kinderlungen | 30.09. | 244 | 6,12 s | 3,6 % | 2 |
| mRNA-Impfstoff | 30.09. | 265 | 3,55 s | 1,5 % | 3 |

Alle Aufrufe kommen am ersten Tag und zu 98–99 % aus „Für dich"; danach
verteilt TikTok nicht weiter. 0 bis 2 neue Follower je Video. Das Publikum
stimmt (91 % Deutschland, Österreich, Schweiz). **Ausgeschlossen, weil
gemessen:** stille erste Sekunde (der erste Ton kommt überall nach 0,1–0,16 s)
und der Produktionsstand — die drei schwächsten Videos wurden im August
montiert, also noch ohne Satz im ersten Bild und ohne Wischer.

**Nachtrag 01.10.2026 — YouTube je Short, abgelesen in YouTube Studio (Kanal SmileScroll):**

| Short | veröffentlicht | Aufrufe | aktive Wiedergaben | Anteil | Ø Dauer | aus Shorts-Feed |
|---|---|---|---|---|---|---|
| Amazonas | 13.08. | 891 | 137 | 15 % | 0:37 von 0:32 | 96,8 % |
| KI erkennt Herzleiden | 09.09. | 808 | 206 | 25 % | 0:10 von 0:32 | – |
| Housing First (über den Knopf) | 24.09. | 243 | 82 | 34 % | 0:15 von 0:32 | – |
| Kolumbien | 14.09. | 9 | 5 | – | 0:30 | **0 %** |
| Pinguine | 17.09. | 3 | – | – | – | 66,7 % |

Zwei verschiedene Probleme:

1. **Wie bei TikTok:** Alle Aufrufe in den ersten ein bis zwei Tagen, danach
   nichts mehr. Zwei Drittel bis fünf Sechstel wischen sofort weg; wer bleibt,
   sieht oft bis zum Ende.
2. **Nur bei YouTube:** Einige Shorts wurden fast gar nicht ausgespielt —
   Kolumbien 0 % aus dem Shorts-Feed, Pinguine 3, London und Mongolei je 15,
   mRNA 20 Aufrufe. Geprüft und ausgeschlossen: Ansprüche (keine), „speziell
   für Kinder" (nein), Altersbeschränkung (nein), Sichtbarkeit (öffentlich).
   Die Ursache ist in Studio nicht zu sehen. **Offen.**

Der offene Punkt vom 24.09. ist geklärt: Der Upload über den Knopf
(J6o05BkM8mE, Housing First) ist **öffentlich**, YouTube hat ihn trotz
ungeprüftem API-Projekt nicht gesperrt.

**Nachtrag 01.10.2026 — Prompt v13, ohne Gesicht:** Der Kanal bleibt bewusst
ohne Gesicht. Für die erste Sekunde zwei Änderungen im Skript: Das Hook-Bild
zeigt den überraschendsten Moment statt der Ausgangslage, und der Hook darf
eine Frage sein, die das Video beantwortet. **Maßstab für die nächsten drei
bis vier Videos:** die durchschnittliche Wiedergabezeit bei TikTok (bisher
3,6 bis 9,6 s) und der Hinweis „aufgehört bei 0:…". Erst danach die nächste
Stellschraube (Bewegung in der ersten Sekunde, dann eigenes Bildmaterial).

## 12. Bildprüfung im Nachtlauf — gemessen am 05./06.10.2026

Grundlage: 45 FLUX-Bilder aus fünf Projekten von Hand gesichtet (Fehler:
Chemnitz 6 verschmolzene Ringer, Chemnitz 8 klatschende Hände ohne Körper)
plus der SDXL/FLUX-Vergleich zu Tokio (`output/2026-09-29-muell-samurais-tokio/.work/vergleich/`,
Motiv verfehlt: SDXL 2, 6, 8, 9 und FLUX 6). Die Motivmessung lief über 55
der 63 Bilder, dann stürzte Ollama ab; die fehlenden 8 Kosovo-Bilder
ändern am Bild nichts.

| Prüfung | Echte Fehler gefunden | Gute Bilder abgelehnt | Zeit je Bild |
|---|---|---|---|
| Handregel (YOLO Hand + Person) | Chemnitz 8 | 0 von 36 | ~3 s |
| Motiv, Ja/Nein je Gegenstand (`qwen3-vl:8b`) | 5 von 5 | 15 von 36 | 20–90 s |
| Motiv, offen gefragt | 0 von 5 | 0 | 25–50 s |
| Anatomie per Sprachmodell | 0 von 2 | 0 | 10–50 s |

**Entschieden:** Nur die Handregel entscheidet. Die Motivprüfung ist gebaut,
aber aus (`bildpruefung.motivpruefung`) — jedes dritte gute Bild wäre neu
gerechnet worden. Die Anatomieprüfung per Sprachmodell ist entfernt.

Was dabei auffiel:

- **Das Sprachmodell füllt aus, statt hinzusehen.** Bei verschmolzenen
  Ringern trug es je Figur „2 Arme, 2 Beine, 2 Hände“ ein, auch frei
  gefragt. Mit einer Liste „problems“ im Antwortformat schrieb es die
  Prüfpunkte der Anweisung ab und wiederholte sie bis zur Längengrenze.
- **Die Motiv-Fehlalarme** kamen von Orten und Gebäuden („Rabat Morocco“,
  „city hall“ — 5 von 9 Marokko-Bildern), Kleidung („white kimono“ bei
  weißem Hemd unter der Weste — 6 Tokio-Bilder) und Kleinkram (Papier am
  Boden, Räder). Die Zerlegung der Beschreibung erfand außerdem Gegenstände
  (Rüstung, Handschuhe); dagegen hilft `woertlich()`.
- **Antworten schwanken:** Die Zange in FLUX 8 war einmal „ja“, einmal
  „nein“.
- **Ollama 0.34 und qwen3-vl:** Mit `"think": false` steht die Antwort in
  `thinking` statt `content`. Mit Denkmodus 502 statt 48 s je Bild.
- **Die Handregel** braucht mindestens eine erkannte Person — Ringer im
  Clinch erkennt der Personendetektor nicht, ihre Hände wären sonst alle
  „lose“. Unter Konfidenz 0,55 gab es an zwei SDXL-Bildern schwache Treffer;
  die echten lagen bei 0,56–0,79.

**Offen:** Verschmolzene Körper, dritte Beine und falsch gebogene Gelenke
erkennt nichts, was hier auf 16 GB läuft. Ein Kandidat wäre eine
Pose-Erkennung (zu viele Gliedmaßen je Skelett), nicht gemessen.

## 13. Erfundene Menschen — der Stilzusatz war schuld (06.10.2026)

FLUX setzte Menschen in Bilder, deren Beschreibung keine verlangte — etwa
zwei Leute auf dem Sofa hinter dem Joystick in Exoskelett Bild 8. Ursache
war ein Satz im `style_suffix`, der an **jedem** Bildprompt hängt:
„People are caught mid-movement in natural, energetic poses…“.

Gemessen an diesem Motiv mit zwei Seeds (Bilder in
`output/2026-09-28-exoskelett-eve-wandercraft-gehen/.work/vergleich_leute/`):

| Fassung | Seed 20260737 | Seed 20261737 |
|---|---|---|
| A: alter Stilzusatz | 2 erfundene Menschen | 2 erfundene, verschmolzene Menschen |
| B: Satz gestrichen, Blickwinkel bleibt | keine | keine |
| C: wie B, dazu `no people` im Prompt | keine | keine |

**Entschieden:** Der Satz ist gestrichen, der Blickwinkel bleibt im
Stilzusatz („Dynamic composition seen from a three-quarter angle…“). Die
Bewegung der Figuren beschreibt jetzt die Bildbeschreibung selbst, und
Bilder ohne Menschen sagen es ausdrücklich (`no people`) — Skript-Prompt v14.
B allein reichte schon; C kostet nichts und sichert ab.

**Offen:** Ob Figuren ohne den Satz wieder steifer und frontaler stehen —
der Grund, aus dem er am 30.09. hineinkam. Nicht gemessen; beim nächsten
Projekt mit Menschen darauf achten.

**Nachtrag, Chemnitz neu gerechnet (06.10.2026):** Alle Bildbeschreibungen
nach v14 neu geschrieben (feste Figuren, zwei Schauplätze, kein Clinch, kein
klatschendes Publikum, leerer Ring mit `no people`). Alle zehn Bilder
bestehen die Handregel; von Hand gesichtet keine verschmolzenen Körper mehr.
Die Hook-Formulierung „She fills the lower half of the image…" setzte FLUX
nicht um — der Textkasten verdeckte das Gesicht im Vorschaubild. „Seen from a
distance: she appears small, standing in the bottom third…" (wie schon beim
Exoskelett) löste es. Steht jetzt so im Prompt. Alte Bilder in
`.work/vor_v14/` und `.work/vor_ferne/`.

## 14. Z-Image Turbo gegen FLUX — gemessen in der Nacht auf den 07.10.2026

Z-Image Turbo (6B, Apache 2.0, GGUF Q4, `workflows/z_image_turbo_gguf.json`,
9 Schritte, CFG 1) gegen FLUX.2 Klein 4B: die zehn Chemnitz-Prompts (v14) mit
Stilzusatz, je drei Seeds, beide Modelle mit denselben Seeds. Vergleichsseite:
`output/2026-10-04-chemnitz-wrestling-konflikte/.work/vergleich_zimage/vergleich.html`.

| | FLUX | Z-Image |
|---|---|---|
| Rechenzeit je Bild (Median) | 190 s | 713 s |
| Anatomie verzeichnet (von Hand) | 2 von 30 | 0 von 30 |
| Anweisung verfehlt (von Hand) | 2 (4 statt 3 Personen) | 4 (Haarfarbe, Publikum nur von hinten) |
| Kanalstil | trifft ihn | verfehlt ihn: weich, Anime, kaum Konturen |

**Entschieden:** Bei FLUX bleiben. Mit den v14-Prompts verzeichnet es sich
selten; beide Fehler im selben Motiv (eine Figur liegt, die andere steht dicht
daneben — Füße und Kopf greifen ineinander). Z-Image ist sauberer, aber fast
viermal so langsam und trifft den Kanalstil nicht. Die Modelldateien bleiben
liegen (`~/ComfyUI/models/diffusion_models/z_image_turbo-Q4_K_M.gguf`, 4,5 GB;
`vae/ae.safetensors`).

**Korrektur zur Handregel (Abschnitt 12):** Hier schlug sie bei 3 von 60
sauberen Bildern an (FLUX 2, Z-Image 1) und fand keinen der echten Fehler. Die
„0 Fehlalarme" aus der ersten Messung gelten also nicht allgemein; über Nacht
kostet ein Fehlalarm ein unnötig neu gerechnetes Bild.

**Für die Prompts:** Liegende Figur neben stehender meiden oder ausdrücklich
Abstand schreiben (`standing a step away from him`).

## 15. Umstieg auf Z-Image, Bilder nachts (07.10.2026)

Christian findet Z-Image trotz des anderen Stils deutlich besser
(Vergleich in Abschnitt 14) — es ist jetzt das Bildmodell. Weil ein Bild
rund zwölf Minuten braucht, ist der Ablauf umgestellt:

- **Einlesen startet nichts mehr.** Früher lief sofort der volle Weg aus
  Stimme, Bildern und Montage; bei eigener Stimme brach er an der fehlenden
  Aufnahme ab, bevor ein Bild entstand. „Bilder sofort rechnen" gibt es als
  Häkchen.
- **Die Nachtwache** (`nachtlauf.Nachtwache`, gestartet mit `shorts web`)
  sieht jede Minute nach und startet um `nachtlauf.start` einmal je Nacht
  den Nachtlauf — mit allen Projekten, denen Bilder fehlen oder deren Bilder
  ungeprüft sind, sofern sie zum aktuellen Bildmodell passen. Läuft ComfyUI
  nicht, startet sie es (`nachtlauf.comfy_start`). Solange Arbeit wartet,
  hält sie den Mac per `caffeinate -i` wach.

**Offen:** Ob der Mac mit aufgeklapptem Deckel, aber ohne Netzteil die Nacht
durchhält; nicht gemessen. Ob Z-Image auf andere Motive (Tiere, Landschaften,
Gegenstände) genauso gut anspricht; gemessen nur an Chemnitz.

## 16. Vom Handy im WLAN (08.10.2026)

`shorts web --wlan` startet neben dem Server auf 127.0.0.1 einen zweiten auf
`0.0.0.0:8443` — HTTPS mit eigener Zertifizierungsstelle (`.zugang/wlan/`,
einmal aufs iPhone), Zugangsschlüssel als Cookie. Beide teilen eine App,
also dieselben Läufe und dieselbe Nachtwache. HTTPS ist Pflicht, nicht
Schmuck: Ohne sichere Seite gibt Safari das Mikrofon nicht frei.

- **Einsprechen im Browser** (`/projekt/<name>/aufnehmen`): MediaRecorder,
  Safari liefert `.m4a`, Chrome/Android `.webm` (jetzt in `ENDUNGEN`). Ohne
  Rauschunterdrückung und automatische Lautstärke.
- **Video von selbst**, sobald Aufnahmen und Bilder vollständig sind — nach
  der letzten Aufnahme oder am Ende des Nachtlaufs (`arbeit.bereit_zum_bauen`).

Gemessen: TLS gegen die eigene Stelle über IP und `.local`-Namen, 401 ohne
Schlüssel, Zertifikat ohne Schlüssel ladbar, Strg+C beendet beide Server.
**Nicht gemessen:** Aufnahme auf einem echten iPhone — Klang, Format, ob
Safari das MP4 sauber schreibt. Erster echter Durchgang steht aus.

**Erster Durchgang am iPhone (08.10.2026):** Satz 1 kam an (4,2 s, AAC),
die Sätze 2 bis 9 als 0-Byte-Dateien. Ursache: Die Seite hielt den
Mikrofonstrom offen und hängte für jede Aufnahme einen neuen MediaRecorder
daran — Safari liefert dann ab der zweiten nichts mehr. Danach galten alle
neun als vorhanden, das Video startete von selbst und brach beim Messen ab
(„moov atom not found"). Behoben: je Aufnahme ein frischer Strom, Aufnahme
in Sekundenstücken, leere Aufnahmen werden am Handy nicht angeboten und vom
Server abgelehnt (`aufnahmen.unbrauchbar`, ffprobe vor dem Ablegen), leere
Dateien zählen nicht als Aufnahme. **Ob Safari mit dem frischen Strom
zuverlässig aufnimmt, ist noch nicht am iPhone bestätigt.**

**Bestätigt am selben Tag:** Alle neun Sätze des E-Auto-Projekts am iPhone
eingesprochen, je 3,0 bis 4,2 s, AAC in `.m4a`; das Video hat sich danach
von selbst gebaut. Der ganze Weg vom Handy funktioniert.

**Handy-Ansicht (iPhone 13 mini, 375 × 812):** Die Projektseite lief auf 456
bis 481 px Breite aus — zwei Raster (`.aufbau`, `.ergebnis`) fielen am Handy
auf `1fr` zurück, und `1fr` wächst mit dem breitesten Inhalt (lange Adresse,
Video mit 1080 px Eigenbreite). Jetzt `minmax(0, 1fr)`. Dazu: Projektliste
mit Titel über voller Breite, Rolle über dem Satz, Eingabefelder mit 16 px
(sonst zoomt Safari hinein), Knöpfe mindestens 44 px, drei Bildkacheln je
Reihe, Symbol und Name für „Zum Home-Bildschirm". Alle Seiten an 375 px
nachgemessen: nichts läuft mehr über.

## 17. Stille automatisch abschneiden (09.10.2026)

Jede neue Aufnahme wird beim Speichern auf Stille vorn und hinten gemessen;
das Ergebnis landet in `zuschnitt.json` und wirkt beim Bauen
(`voice.stille_automatisch`). Vorher gab es das nur als Knopf auf der
Projektseite — am Handy kam man nie dorthin, das Video baute sich vorher.

**Befund dabei:** Die Messung fand an iPhone-Aufnahmen kaum etwas (2,4 s auf
neun Sätzen), obwohl jeder Satz eine halbe Sekunde Stille trug. Ursache:
ffmpegs `silencedetect` vergleicht jeden Abtastwert mit der Schwelle. Bei
leisen Aufnahmen (Mittel −44 dB, Schwelle −56 dB) lag das Rauschen in den
Pausen im Mittel bei −65 dB, einzelne Spitzen aber darüber. Jetzt wird der
RMS-Pegel in 50-ms-Fenstern verglichen (`aufnahmen.pegelverlauf`): 7,7 s auf
denselben neun Sätzen, und die bestehenden Tests („nichts von der Stimme
wird abgeschnitten“, auch mit Grundrauschen) bleiben grün.

## 18. Kein Logo im Video, keine geteilten Bilder (13.10.2026)

- **Logo:** `branding.logo_intro_s: 0` — das Logo erscheint nicht mehr im
  Video. Auf dem Vorschaubild bleibt es (`thumbnail_logo_*`).
- **Springende Bilder:** Ursache war `render.einstellungen_je_bild: 2`. Ein
  Bild wurde in zwei Einstellungen geteilt; am harten Schnitt sprang dasselbe
  Motiv von Zoom 1,20 zurück auf 1,0 und von oben auf unten (Murmeltier-Video,
  Bild 1, bei 2,27 s). Das las sich wie ein Fehler. Jetzt 1: eine Fahrt je
  Bild. Der Preis: Ein Bild steht wieder rund 6 s statt zweimal 3 s.

## 19. Kurze Fassung: sechs Segmente, rund 20 s (13.10.2026)

**TikTok je Video, abgelesen in TikTok Studio am 13.10.2026:**

| Video | veröffentlicht | Aufrufe | Ø Wiedergabe | ganz gesehen | Likes | aufgehört bei |
|---|---|---|---|---|---|---|
| Chemnitz Wrestling | 08.10. | 261 | 4,41 s | 2,7 % | 1 | 0:01 |
| Schweiz Pelzverbot | 09.10. | 259 | 5,82 s | 4,2 % | 33 | 0:03 |
| Geisternetze | 10.10. | 249 | 10,03 s | 7,6 % | 13 | 0:02 |
| E-Autos Europa | 11.10. | 251 | 5,39 s | 4,2 % | 12 | 0:01 |
| Mensen pflanzlich | 13.10. | 252 | 7,98 s | 8,6 % | 12 | 0:02 |

Wie am 01.10.: Jedes Video bleibt in der ersten Testgruppe (249 bis 261
Aufrufe, 99,6 % aus „Für dich"), 0 neue Follower. Mehr Likes ändern daran
nichts — TikTok verteilt nach Wiedergabezeit und Anteil „ganz gesehen“, und
der liegt bei 32 s Länge unter 10 %.

**Geändert, und nur das:** `structure.segments: [5, 7]` (Ziel sechs),
`structure.word_budget: [38, 44]`, `structure.target_duration_s: 20`, beide
Prompts auf v16. `max_duration_s` bleibt 40, damit ältere Projekte mit neun
Segmenten weiter bauen; beim Einlesen zeigen sie nur eine Wortbudget-Warnung.
Nebenwirkung: Der Nachtlauf rechnet sechs statt neun Bilder je Projekt.

**Maßstab für die nächsten drei bis vier kurzen Videos:** Anteil „ganz
gesehen“ (bisher 2,7 bis 8,6 %) und Aufrufe (bisher 249 bis 261). Die
Wiedergabe in Sekunden sinkt bei kürzeren Videos zwangsläufig und taugt hier
nicht als Vergleich. Erst danach die nächste Stellschraube.

## 20. Wochenrückblick (15.10.2026)

TikTok bezahlt nur Videos über einer Minute; die Kurzvideos sind seit
Abschnitt 19 rund 20 s lang. Statt sie wieder zu verlängern, setzt
`rueckblick.py` zwei bis fünf fertige Kurzvideos zu einem langen zusammen:
Einstiegssatz (eingesprochen) über einer Collage aus den Hook-Bildern, dann
die Sätze, Bilder und Aufnahmen der Kurzvideos samt Zuschnitt, vor jeder
Nachricht eine Tafel „Nr. n: …“. Kein Bild wird gerechnet.

Ein gewöhnliches Projekt mit zwei Vermerken im Zustand: `max_dauer_s`
(statt `structure.max_duration_s`, 40 s) und `rueckblick.kapitel` (wo jede
Nachricht beginnt — die Zeiten der Tafeln kommen aus der gemessenen
Timeline). Der Nachtlauf lässt Rückblicke aus; ihre Bilder sind die schon
geprüften der Kurzvideos.

**Gemessen** an Kopien von Geisternetze, E-Autos und Mensen (lange Fassung):
28 Segmente, 102,7 s, Montage rund 2 min 20 s. Die Collage schnitt aus der
Bildmitte zunächst am Motiv vorbei (Taucher ohne Kopf); seit
`rueckblick.einstieg_fokus: 0.75` sitzen die Streifen dort, wo die Hook-Bilder
ihr Motiv haben.

**Offen:** Drei Kurzvideos der kurzen Fassung ergeben mit Einstieg knapp
60 s — dann vier nehmen. Ob ein Rückblick bei TikTok gehalten wird, ist
ungemessen; Maßstab wie in Abschnitt 19.

## 21. Artikeltext in den Prompt (20.10.2026)

Die ersten sechs Skripte mit Prompt v16/v17 waren allgemein gehalten
(„Abgeordnete streichen diskriminierende Passagen aus Vorschriften",
„Gesetze wandeln sich"). Gegenprobe am DW-Artikel zu Ungarn, geholt mit
`stages.extract`: 909 Wörter mit Partei (Tisza), Mehrheit (zwei Drittel),
Datum, EuGH-Urteil, 32.000 Euro Strafe für eine Budapester Buchhandlung —
nichts davon im Skript. In keinem der sechs Projekte lag ein Artikeltext,
nur der Link. Wahrscheinliche Ursache: Die KI bekam nur den Link und
konnte ihn nicht öffnen (das Webwerkzeug hier scheitert an dw.com auch).
Belegt ist das nicht — was die KI tatsächlich gelesen hat, sieht die
Pipeline nicht.

Seitdem: Die Prompt-Seite nimmt einen Link, holt den Text mit Stufe 1 und
hängt ihn unter „Der Artikel:" an. Der Artikel wird unter
`output/.artikel/` gemerkt; das Einlesen nimmt ihn ins Projekt
(`article.json`), wenn der Link übereinstimmt — auch als Markdown-Link.

**Nachtrag 20.10.2026 — Countdown.** Der Rückblick zählt jetzt herunter
(Platz 3, 2, 1), die Plätze vergibt man im Formular. Vor jeder Nachricht
ein eigener Satz „Platz n." mit Platzkarte (erstes Bild der Nachricht,
Gauß-Unschärfe 40) und Tafel. Die Ansagen werden einmal eingesprochen und
unter `assets/rueckblick/platz_n.*` gemerkt (nicht im Git — eigene Stimme).
Rückblicke von vorher behalten ihre Tafeln „Nr. n: …"
(`rueckblick.kapitel_alt`). Gemessen an Kopien (Ansagen per `say`
stellvertretend): 104,8 s, Platzkarten bei 3,1 / 35,3 / 71,4 s.
Projektliste und Rückblick-Liste zeigen das Erstellungsdatum.

**Nachtrag 26.10.2026 — Rangliste.** Ab der ersten Platzkarte steht oben
links eine Rangliste (1. bis n.), Plätze ohne Text, bis sie dran waren; der
aktuelle in `akzent_color`, die Ziffern Gold/Silber/Bronze
(`rueckblick.rangliste`). Je Stand ein PNG, hart umgeschaltet an den
Platzkarten. Text je Platz: das neue Skriptfeld `ranking_titel` (3–4 Wörter,
Prompt v18), sonst die ersten vier Wörter von `thumbnail_text`; im Formular
änderbar. Schrift 0.05 schnitt 27 Zeichen ab, 0.042 fasst die 28, die der
Prompt erlaubt. Die Auswahl markiert Kurzvideos, die schon in einem
Rückblick stecken.

## 22. Das Thema ist das Motiv (26.10.2026)

Zwei Videos vom 20.10. zeigten ihr Thema kaum: Korallen — Hook-Bild ein
Forscher vor Himmel, keine Koralle, ein Segment ein leeres Labor; Graffiti —
fünf von sechs Bildern Sprayer, Passantin oder graue Wand. Ursache im
Prompt: Die festen Bausteine (Hauptfigur wörtlich, Hook-Formel „Person klein
vor Himmel", „no people") ließen dem Thema keinen Platz. Prompt v18: Das
Thema-Motiv wird als Erstes festgelegt und muss im Hook-Bild, im
Vorschaubild und in mindestens vier von sechs Segmentbildern groß zu sehen
sein; Menschen stehen daneben. Ungemessen, ob das Bildmodell es so umsetzt —
an den nächsten Projekten prüfen.

## 23. Aufnahmen einzeln angleichen (27.10.2026)

Im Rückblick KW 44 sprang die Lautstärke. Gemessen je Segment: die
Platz-Ansagen bei −28,5 bis −31,3 LUFS, alle übernommenen Aufnahmen bei −49,6
bis −53,8 — gut 20 dB Unterschied. Die Endnormalisierung hebt nur die ganze
Spur an und lässt den Abstand stehen. Innerhalb eines Kurzvideos streuen die
Segmente um 3 bis 5 dB.

Jetzt bringt die Aufnahmemaschine jede Datei nach dem Zuschnitt mit einem
festen Faktor auf `audio.aufnahmen_lufs` (−23), keine Kompression. Die
Spitze wird nicht über −1 dBFS gehoben; der größte gemessene Abstand
Spitze–Lautheit lag bei 20,5 dB, bei −23 greift die Grenze also nicht. An
einer Kopie von KW 44 nachgemessen: alle 22 Segmente −23,0 ± 0,02 LUFS,
Länge unverändert 65,9 s. „Speichern und Video neu bauen" auf der
Rückblick-Seite baut die Sprecherspur jetzt mit neu. Ältere Kurzvideos
klingen erst nach einem Neubau ihrer Stimme anders.

## 24. Zahlen nach zwei Wochen kurzer Fassung (28.10.2026)

**TikTok, abgelesen in TikTok Studio am 28.10.2026:**

| Video | Länge | veröffentlicht | Aufrufe | Ø Wiedergabe | ganz gesehen | aufgehört bei |
|---|---|---|---|---|---|---|
| Kindersterblichkeit | 20 s | 27.10. | 287 | 9,11 s | 24,5 % | 0:01 |
| Ungarn Homophobie-Gesetz | 19 s | 26.10. | 260 | 8,84 s | 17,6 % | 0:01 |
| Elche | 17 s | 24.10. | 242 | 6,6 s | 14,6 % | 0:02 |
| Amazonas | 20 s | 23.10. | 258 | 6,2 s | 9,8 % | 0:02 |
| Lernort Stadion | 20 s | 28.10. | 265 | 4,11 s | 3,7 % | 0:02 |
| Schulen frittiertes Essen | 28 s | 22.10. | 261 | 6,35 s | 4,2 % | 0:01 |
| Gentherapie Blinde | 34 s | 21.10. | 243 | 6,57 s | 6,5 % | 0:01 |
| Rückblick KW 43 | 1:51 | 25.10. | 247 | 13,28 s | 3,2 % | 0:02 |
| Rückblick KW 44 | 1:05 | 27.10. | 278 | 10,56 s | 2,8 % | 0:02 |

„Ganz gesehen“ ist mit der kurzen Fassung von 2,7–8,6 % auf bis zu 24,5 %
gestiegen. Die Aufrufe bleiben trotzdem bei 242–287, alle 48 Beiträge, zu
98–99 % aus „Für dich“. Die meisten hören bei 0:01–0:02 auf: Wer die erste
Sekunde übersteht, bleibt oft bis zum Ende. Die zwei besten Einstiegstexte
enthalten eine harte Zahl oder einen klaren Bruch („27-fach gesunken“,
„Ungarn streicht Homophobie-Gesetz“), der schwächste ist allgemein („Lernort
Stadion erreicht Jugendliche“). Neue Follower bringen nur die Rückblicke (je 2).

**YouTube, Kanal SmileScroll, 30.09.–27.10.2026:** 8.553 Aufrufe (+161 %),
21,3 h Wiedergabezeit (+245 %), +13 Abonnenten, 3.115 Engaged Views.
„Angesehen statt weggewischt“ 36,4 % (am 21.09.: 26 %). 93,8 % aus dem
Shorts-Feed, 4,3 % aus der Suche. Drei Shorts über 1.100 Aufrufe (Helsinki,
Schulen frittiertes Essen, Müll-Samurais), Rückblick KW 43 714 Aufrufe bei
Ø 0:42 (38 %).

**Offen:** Ob ein Einstiegstext mit Zahl die erste Sekunde trägt, ist an zwei
Videos abgelesen, nicht belegt.

**Geändert, und nur das:** Prompt v19 (beide Fassungen). `thumbnail_text`
muss aufhalten: konkrete Zahl, Vorher-nachher-Gegensatz oder klares Ergebnis
mit Handelndem; „X erreicht Y" ist verboten. Maßstab für die nächsten drei
bis vier Videos: „ganz gesehen" bei TikTok (bisher 3,7 bis 24,5 %) und die
Stelle, an der die meisten aufhören (bisher 0:01–0:02).

## 25. Zahlen vom 01.11.2026 und Hashtags im YouTube-Titel

**TikTok, abgelesen in TikTok Studio:**

| Video | veröffentlicht | Aufrufe | Ø Wiedergabe | ganz gesehen |
|---|---|---|---|---|
| Rückblick KW 44 | 01.11. | 405 (erste Stunden) | 11,15 s | 6,2 % |
| Koala | 31.10. | 764 | 4,06 s | 3,6 % |
| Breisgau-Banksy | 30.10. | 786 | 5,66 s | 6,9 % |
| Korallen | 29.10. | 761 | 5,45 s | 8,7 % |
| Lernort Stadion | 28.10. | 270 | 4,15 s | 4 % |

Die Decke von 242–288 Aufrufen ist bei den drei Kurzvideos ab 29.10. weg, das
Ansehen ist dabei nicht besser geworden. **Offen:** Was den Sprung ausgelöst hat.

**YouTube, 04.–31.10.2026:** 8.411 Aufrufe (+89 %), 21,0 h, 37,7 % angesehen
statt weggewischt. Von den letzten sieben Kurzvideos blieben fünf unter 200
Aufrufen, drei davon unter 20.

Kurzvideos und Rückblicke seit 29.09., ohne den Rückblick vom 01.11.: mit von
Hand beim Hochladen gesetzten Hashtags im Titel Median 352 Aufrufe (19 Videos),
ohne Median 48 (10 Videos). Laut Nutzer waren sie immer schon beim Hochladen
drin, die Reihenfolge ist also nicht umgekehrt. **Offen:** Ursache belegt das
nicht, Alter und Thema der Videos sind nicht herausgerechnet; Elche (18) und
Murmeltiere (5) blieben trotz Hashtags stecken.

**Geändert:** `upload.youtube_titel_hashtags` hängt beim YouTube-Upload
`#goodnews #gutenachrichten` an den Titel. Nur YouTube, `metadata.yaml` bleibt
unverändert. Maßstab: Anteil neuer Videos unter 100 Aufrufen nach einer Woche.

**Prompt v20 (01.11.2026, beide Fassungen):** Tafel und erster Satz sagten
dasselbe, die Nachricht war nach einer Sekunde auserzählt. Jetzt lässt der Hook
etwas Konkretes offen, das spätestens Segment 3 auflöst, und `thumbnail_text`
ergänzt ihn. Damit ist die Regel aus v9 ersetzt, nach der beide dieselbe
Kernaussage tragen. Nicht geändert: erstes Bild und erster Schnitt (bei
3,0–3,9 s), damit die Wirkung zuzuordnen bleibt. **Offen:** Ob es wirkt. Maßstab
für die nächsten vier bis fünf TikTok-Videos: Ø-Wiedergabe (neue Videos bisher
4–6 s, zuvor bis 9 s) und „ganz gesehen“ (3,6–8,7 %, zuvor bis 24,5 %).

## 26. Zahlen vom 05.11.2026

**TikTok:** Sieben Kurzvideos in Folge (29.10.–05.11.) bei 753–786 Aufrufen,
Ø 4,9–5,7 s, ganz gesehen 5,1–9,7 %, Abbruch meist bei 0:01–0:02, 100 % „Für
dich“. Das neue Video vom 05.11. hatte die 760 nach wenigen Stunden. Keins
bekommt eine zweite Welle. Alle sieben Skripte sind älter als v20.

**YouTube, 08.10.–04.11.2026:** 9.123 Aufrufe (+145 %), 36,3 % bis zum Ende
statt weggewischt. Neue Kurzvideos: Herzinfarkt 608 (18,4 % bis zum Ende),
Koala 410 (19,9 %), Amazonas 54 (35,6 %, Ø 0:13 von 0:21), Serbien 33 (ein
Tag alt), Vorlesemonitor 3 (Stunden alt). YouTube selbst nennt als üblich
10–670 Aufrufe.

Amazonas ist das auffälligste: bestes Ansehen, kaum Aufrufe, 26 % aus der
Suche. Es ist das vierte Amazonas-Projekt und das zweite Kurzvideo mit fast
derselben Schlagzeile binnen elf Tagen (23.10.: 649 Aufrufe). Serbien erschien
erst nach dem Rückblick vom 01.11., der es schon enthielt; Rückblicke aus
bereits gezeigten Clips kommen auf YouTube auf 20 und 78 Aufrufe.
**Offen:** Ob YouTube Wiederholungen bremst. Lernort (14), Kindersterblichkeit
(9) und Elche (19) waren keine Wiederholungen und blieben trotzdem stecken.

Seit 29.10. sind die YouTube-Videos von Hand hochgeladen, ohne Video-ID im
Projekt; die Titel-Hashtags aus Abschnitt 25 greifen nur beim Knopf.

**Geändert:** Die Projektseite warnt, wenn ein anderes Kurzvideo der letzten
30 Tage dasselbe Thema hat (`themen.py`, `wiederholung` in `style.yaml`).
Verglichen werden Stichwörter aus Skript-, Artikel- und Ranglistentitel, ab zwei
gemeinsamen gilt es als dasselbe. An allen 60 Projekten probiert: Es fand die
Doppelungen Amazonas, Nerzzucht, Libanon, Demenz und Solarparkplätze und einen
Fehlgriff (Kinder ohne Schule gegen Kindersterblichkeit). Rückblicke sind
ausgenommen. Der Hinweis entscheidet nichts.

**Geändert:** YouTube lässt sich über den Knopf planen (`publishAt`,
`upload.youtube_planen_uhrzeit: "17:00"`). Grundlage: YouTube Studio,
Zuschauer, 08.10.–04.11.2026, am stärksten 16–21 Uhr, am Wochenende schon ab
11 Uhr. YouTube selbst schreibt dazu, der Zeitpunkt wirke nicht auf die
langfristige Leistung. **Offen:** Nicht live erprobt (docs/veroeffentlichen.md,
„Beim ersten echten Lauf prüfen“).

**Prompt v21 (05.11.2026, beide Fassungen):** Der offene Hook aus v20 nennt das
Thema-Wort trotzdem („Korallen“, „Koalas“) — offen bleibt das Wie, nie das
Worum. Anlass: Creator-Hinweise, dass TikTok und YouTube ein Video ohne
erkennbares Thema den falschen Testgruppen zeigen; nicht belegt, aber billig.
Gemessen wird v20 und v21 zusammen.

## 27. Eigener Sprachmodell-Server statt Claude-API (09.11.2026)

Anlass: Der geplante Wochenablauf (Kandidaten So/Mi, Auswahl Mo/Do, nach dem
Einsprechen automatisch posten) braucht Stufe 2 ohne Handbetrieb. Christian
hostet dafür ein eigenes Modell (vLLM, OpenAI-kompatibel) unter
`https://dein-server.example/v1`.

**Geändert:** `llm.structured()` kennt zwei Anbieter (`llm.anbieter` in
`style.yaml`): `anthropic` wie bisher, `openai` für jeden Server mit
`/v1/chat/completions`. Das Pydantic-Schema geht als
`response_format: json_schema` mit, die Antwort wird hier noch einmal
validiert; ein vorangestellter `<think>`-Block oder Codezaun wird
abgeschnitten. Kosten werden mit 0 USD protokolliert, Tokens trotzdem
gezählt. Neu: `shorts llm-test` (Schlüssel, Erreichbarkeit, Modellliste,
eine strukturierte Probeanfrage mit Zeitmessung). Kein neues Paket, der
Aufruf geht über httpx.

**Offen:**
- Eingerichtet am 09.11.: Modell `sw-gemma`, Schlüssel in `.env`.
  `shorts llm-test`: erreichbar, strukturierte Antwort in 2,8 s.
- Messung Prompt v21 mit `sw-gemma` (09.11.):
  - Ein erster Lauf an Zucker, Amazonas und Libanon war **ungültig**: Die
    drei Projekte stammen aus dem Handbetrieb, ihr Artikeltext ist leer.
    Gemma schrieb trotzdem — aus der Überschrift, mit erfundenen Aussagen.
    Stufe 2 weist jetzt Artikel unter 40 Wörtern ab
    (`script.MIN_ARTIKEL_WOERTER`).
  - Mit echtem Text (Korallen, Koala-Nationalpark, Vorlesemonitor, je zwei
    Läufe): **6 von 6 beim ersten Versuch** im Budget, 4–5 s je Skript.
    Zahlen und Namen aus dem Artikel kommen an (93 Prozent, 12.000 Koalas,
    Stanford, Lesestart 1-2-3).
  - Schwächer als Claude: Grammatikfehler („geschieht Wunder“, „Bisher
    bedrohten den Verlust der Wälder“, „hören täglich vor“), einmal ein Satz
    über zwei Segmente zerrissen, kleine Ungenauigkeiten („täglich“ statt
    „regelmäßig“), der Vorher-Nachher-Vergleich (78 → 93 Prozent) fehlt.
    Der Zwischenstopp zum Lesen ist mit Gemma deshalb Pflicht, nicht Formsache.
  - Eingebaut, unabhängig vom Modell: eine fehlende Pointenmarkierung wird
    ergänzt, wenn genau ein Segment die Rolle punchline hat; der Nutzerprompt
    nennt ein Wortziel und verlangt eine belegende Zahl; ein neuer Versuch
    bekommt den vorigen Sprechtext mit Wortzahl je Segment. Ob diese drei
    etwas bewirken, ist nicht getrennt gemessen — die Fehlschläge davor
    gingen auf die leeren Artikel zurück.
- `effort` wirkt nur bei Anthropic; `llm.max_tokens: 4000` kann für ein
  denkendes Modell zu knapp sein (Fehlermeldung nennt dann den Schalter).

## 28. Themensuche (09.11.2026)

Bauabschnitt 2 des Wochenablaufs. `shorts themen` liest die Feeds aus
`style.yaml` (`themensuche.feeds`), sortiert aus und lässt den Rest vom
Sprachmodell nach `prompts/themen_bewertung.md` bewerten. Maßstab vom Nutzer:
jedes Thema, solange es konstruktiv und/oder positiv ist, Deutsch und
Englisch gleichwertig. Weiter geht es von Hand mit `shorts make <link>`.

**Quellen** (alle am 09.11. abgerufen): tagesschau, tagesschau Wissen, ZEIT,
Spiegel Wissenschaft, Destatis, Deutschlandfunk Wissen, Squirrel News (de und
en), Positive News, Good News Network, Reasons to be Cheerful, Good Good Good,
Our World in Data, ScienceDaily. Squirrel News bündelt rund zehn Meldungen je
Ausgabe; `sammelausgabe: true` lädt die Ausgabe und zerlegt sie in
Einzelmeldungen mit Link auf die Originalquelle (FR, NDR, ZEIT, euronews …).
Nicht dabei: Fix the News (Wochenbrief, Einzelmeldungen nicht sauber
getrennt), Perspective Daily (kein Feed).

**Aussortiert vor der Bewertung:** älter als `alter_tage`, Link schon in einem
Projekt, Thema schon dran (Stichwörter wie `themen.py`, nur gegen Projekte der
letzten `wiederholung.tage`), doppelte Links. Danach dieselbe Geschichte aus
zwei Feeds nur einmal und höchstens `je_quelle` Vorschläge je Quelle.

**Erster Lauf (sw-gemma):** 621 Meldungen gelesen, 414 zu alt, 204 bewertet,
rund 1 Minute. Ohne Quellengrenze kamen alle fünf Vorschläge von Good News
Network, daher `je_quelle: 2`. Mit Grenze: Armut in Usbekistan, Hirntumor-
Therapie (Mäuse), Plastikflaschen-Dorf in Panama, Müttersterblichkeit in
Sierra Leone, Mangroven in Mexiko. Ein Stapel von 25 sprengte 4000 Tokens;
jetzt eigene Grenze (`themensuche.max_tokens`), Stapel 20, und ein zu langer
Stapel wird halbiert neu gestellt.

**Offen:**
- Gemmas Begründungen sind nicht immer genau (Hirntumor: „Kinder mit
  Hirntumoren“, getestet wurde an Mäusen). Die Punkte sind ein Vorschlag,
  kein Urteil.
- Ob die Punkte mit dem späteren Erfolg eines Videos zusammenhängen, ist
  nicht gemessen.
- Englische Artikel: Stufe 1 liest sie, Stufe 2 schreibt deutsch. An einem
  englischen Artikel noch nicht durchlaufen.
- Zeitsteuerung (So/Mi) und automatisches Posten fehlen noch.

**Oberfläche (09.11.):** Die Startseite zeigt unter „Vorschläge“ die letzte
bewertete Liste: Punkte, Titel mit Link zum Artikel, Begründung, Quelle,
Sprache. „Skript schreiben“ schickt den Link an dieselbe Stelle wie das
Linkfeld (`/neu`); hat ein Vorschlag schon ein Projekt, steht dort „Zum
Projekt“. „Jetzt Themen suchen“ startet die Suche im Hintergrund
(`/themen/suchen`, Stand unter `/themen/stand`); die Seite zeigt den Schritt
und lädt am Ende neu. Probelauf über die Oberfläche: 202 Schlagzeilen in
rund 2 Minuten, ein Stapel wurde halbiert.

**Skripte gleich mitschreiben (09.11.):** `themensuche.skripte_schreiben`
legt für die Vorschläge Projekt und Skript an (Stufen 1 und 2, keine Bilder,
Freigabe bleibt beim Menschen). Gesperrte Artikel werden übersprungen, der
nächste aus der Rangliste rückt nach (`max_versuche`). Erster Lauf: 5 Skripte
aus 8 Versuchen. Übersprungen: rnd.de und indianexpress.com (403, sperren den
ehrlichen User-Agent), medicalxpress.com (Fehlalarm — 'paywall' stand nur im
JavaScript eines Spendenhinweises; Merkwörter werden seitdem nur außerhalb von
`<script>`/`<style>` gesucht, der Artikel lässt sich jetzt holen).
Offen: Artikeltext von Hand einfügen für gesperrte Seiten (nicht gebaut).

## 29. Bilder vom eigenen Modellserver (10.11.2026)

Auf dem Server, auf dem Gemma läuft, liegt `openai/sw-flux3-klein` (FLUX 3
Klein), erreichbar über die OpenAI-Bildschnittstelle
(`/images/generations`) mit demselben Schlüssel. Stufe 5 kennt ihn jetzt als
Bildquelle: `visual.quelle: server` — seit 10.11. auf Wunsch des Nutzers die
Voreinstellung. Antwortet der Server nicht (kein Schlüssel, Netz, Modell
fehlt), fällt Stufe 5 auf ComfyUI zurück und vermerkt das im Log; die
Prüfung wird 60 s zwischengespeichert. Der Nachtlauf startet ComfyUI nur noch,
wenn der Server nicht antwortet, und hält Bilder beider Modelle für aktuell
(gemischte nicht). Dazu
`visual.server_modell`, `visual.server_groesse`. Das Bild kommt in 1024×1792
und wird mittig auf `visual.resolution` zugeschnitten. In `images.json` steht
das Servermodell; der Nachtlauf lässt solche Projekte deshalb in Ruhe
(`nachtlauf.passt`).

**Gemessen:** rund 8 s je Bild (sieben Bilder Mangroven: 56 s), gegen rund
12 min mit Z-Image auf dem Mac. Stil des Kanals kommt über den Stilzusatz an,
Hände in der Stichprobe korrekt. Abweichung: „dead brown seedlings“ kam grün.

**Offen:**
- Lizenz: FLUX Kommunity License statt Apache 2.0 — für den monetarisierten
  Kanal nicht geprüft, obwohl der Server jetzt Voreinstellung ist.
- Ob der Server den Seed beachtet (gleiche Anfrage, gleiches Bild), ist nicht
  geprüft.
- Die Handprüfung des Nachtlaufs läuft für Serverbilder nicht.

## 30. Startseite nach Arbeitsschritt, Archiv, Vorschaubild ohne Logo (10.11.2026)

Die Startseite listete alle Projekte nach Datum, 70 und mehr, die meisten
längst veröffentlicht. Jetzt ordnet sie die offenen nach dem nächsten
Schritt (`GRUPPEN` und `_gruppe` in `web/app.py`): Freigabe, Bilder, Bauen,
Hochladen. Live auf irgendeiner Plattform heißt Archiv (`/archiv`) — auch wenn
TikTok noch fehlt; das zeigen dort die Marken. Rückblicke bleiben auf ihrer
eigenen Seite.

Beim Umbau sichtbar geworden: unter „Video bauen" und „Fertig, noch nicht
online" stehen Projekte aus dem August (Libanon, Demenz doppelt,
Alphabetisierung, Solar-Parkplätze, Indien), die wohl Dubletten oder liegen
geblieben sind. Wegräumen ist Sache von Christian.

Das Kanallogo kommt nicht mehr aufs Vorschaubild (`branding.thumbnail_logo:
false`, Wunsch von Christian). Gilt für neu gebaute Vorschaubilder; schon
gebaute behalten es. Die Lage- und Größenwerte bleiben in `style.yaml`.
Am 16.11.2026 alle 74 vorhandenen Vorschaubilder aus ihrem Rohmotiv
(`.work/`) ohne Logo neu gebaut; Video und Uploads nutzen die Datei nicht,
der Projektzustand blieb unberührt.

## 31. Faktenprüfung mit sw-gemma (11.11.2026)

**Frage:** Kann Gemma ohne Internet prüfen? Ja, denn geprüft wird nicht
Wahrheit, sondern Deckung: Steht, was das Skript sagt, im Artikel? Den
Artikeltext hat Stufe 1 schon. Ob der Artikel selbst stimmt, prüft niemand —
dafür steht die Feedliste.

**Gebaut:** `stages/fakten.py`, Prompt `prompts/faktenpruefung.md` (der alte
von Stufe 3, ergänzt um Sprache und weggelassene Einschränkungen). Zwei
Schichten: ein fester Zahlenabgleich ohne Sprachmodell (jede Ziffernzahl im
Skript muss im Artikel stehen, deutsche und englische Trenner), dann Gemma
Aussage für Aussage. Rund 2 s je Skript. Läuft nach jedem von Gemma
geschriebenen Skript mit (`fuer_projekt`), Bericht in `fakten.json`. Auf der
Projektseite stehen Blocker („ungedeckt") und Warnungen („zugespitzt") unter
dem Segment, mit Belegstelle und Vorschlag; Hinweise (`note`) nicht — in der
Messung waren das fast nur „korrekt wiedergegeben". Ändert sich der Text,
heißt der Bericht veraltet; „Erneut prüfen" oder `shorts fakten <projekt>`.

**Gemessen** (je zwei Läufe, Server-Standardtemperatur):

*13 absichtlich verfälschte Skripte* (je ein Fehler in sonst geprüftem Text):

| Art | Fälle | gefunden |
|---|---|---|
| Zahl geändert (17→27 Prozent, 478.000→578.000 …) | 4 | 4/4, beide Läufe, Blocker; der Zahlenabgleich allein fand alle vier |
| Zahlwort („ein Drittel"→„die Hälfte") | 1 | 1/1, Blocker |
| Verhältnis („um 7 Prozent"→„auf 7 Prozent") | 1 | 1/1, Blocker |
| Name/Ort (Stanford→Harvard, New Jersey→Kalifornien) | 2 | 2/2, Blocker |
| Superlativ („die ersten Modulwohnungen Deutschlands") | 1 | 1/1, Blocker |
| Einschränkung weg (Labor→Meer, Mäuse→Patienten) | 2 | 2/2, Blocker |
| erfundene Zahl („zwölf Luchse") | 1 | 1/1, Blocker |
| erfundene Ursache („dank eines Auswilderungsprogramms") | 1 | **0/2** — übersehen, auch bei Temperatur 0 |

*23 echte Skripte* (22 Projekte mit Artikeltext, dazu das ursprüngliche
Mangroven-Skript mit den Krokodilen): Im Schnitt 2–3 markierte Stellen je
Skript, kaum eines bleibt leer. Zehn Stellen, die ich beim Abgleich für echte
Fehler halte, waren in beiden Läufen markiert: Gophers fressen Eulen
(vertauscht), „der größte Rückgang" (seit über zehn Jahren), Grippeimpfung
„schützt vor Alzheimer" (nur Zusammenhang), 98 Prozent (nur im Labor),
Krokodile halten Mangroven gesund (laut Artikel unbelegt), Hirntumor „einfach
ausgelöscht" (Mäuse), Säuglings- statt Neugeborenensterblichkeit, E-Auto-Prämie
als Tatsache (Artikel: „offenbar"), „Obdachlosigkeit endet" (effektives Ende),
„um ein Drittel" (bis zu). Aber nur zwei davon jedes Mal als Blocker
(Gophers, größter Rückgang); Alzheimer, Labor und Krokodile kamen nur als
Warnung. Klarer Fehlalarm: Virginia, „nach der Haft wieder wählen" ist richtig,
markiert in beiden Läufen. Dazu viel Pedanterie („schätzungsweise 12.000").

*Stabilität:* Bei 5 von 23 Skripten änderte sich die Zahl der Blocker zwischen
zwei Läufen. Temperatur 0 half nicht (wieder 5 von 23, vLLM ist im Stapelbetrieb
nicht deterministisch) und lief einmal in eine Schleife bis zum Tokenlimit —
deshalb nicht eingebaut.

**Einschränkung der Messung:** Ob Gemma bei den echten Skripten Fehler
übersehen hat, habe ich nur an den Stellen geprüft, die ich selbst beim Lesen
von Skript und Artikelauszügen gefunden habe — kein vollständiger
Gegenleser aller 23 Artikel.

**Folgerung:** Als Hilfe beim Freigeben taugt es: Die gefährlichen Fehler
werden markiert, mit Belegstelle, in 2 s. Für eine **automatische Freigabe
taugt es nicht**: „Kein Blocker" ließe Alzheimer, Labor-98-Prozent und
Krokodile durch; „gar nichts markiert" hielte fast jedes Skript an; und die
Einstufung schwankt von Lauf zu Lauf. **Offen:** Über einige Wochen
vergleichen, was Christian beim Freigeben ändert, mit dem, was markiert war.
Erst wenn dort nichts Wesentliches unmarkiert bleibt, über Selbstfreigabe neu
reden — und dann eher über eine zweite Prüfung mit anderem Modell als über
eine Schwelle.

## 32. Autopilot (11.11.2026)

Ziel: Pro Video bleiben zwei Handgriffe beim Menschen, **Skript freigeben**
und **einsprechen**. Alles andere passiert von selbst, solange `shorts web`
läuft. Einstellungen unter `autopilot` in `style.yaml`, Code in
`autopilot.py`.

1. **Themensuche nach Zeitplan** (`themensuche: ["So 18:00", "Mi 18:00"]`),
   samt Skripten und Faktenprüfung. War der Mac zum Termin zu, holt er die
   Suche innerhalb eines Tages nach, ältere nicht. Gemerkt in
   `output/.autopilot.json`.
2. **Bilder gleich nach der Freigabe** (`bilder_nach_freigabe`), nur vom
   Bildserver und ohne Rückfall auf ComfyUI — lokal wären es zwölf Minuten je
   Bild mitten am Tag. Ist danach alles da (auch die Aufnahmen), wird gleich
   das Video gebaut. Ohne Server bleibt es beim Nachtlauf.
3. **Hochladen** (`hochladen`): Fertige, freigegebene Kurzvideos gehen auf
   YouTube, geplant zur Uhrzeit `upload.youtube_planen_uhrzeit`, **eins je
   Tag** (ein Tag mit geplantem oder veröffentlichtem Video ist belegt), und
   als Entwurf in den TikTok-Posteingang. Ein Lauf für alle, nacheinander,
   damit jeder Termin den vorigen sieht. Rückblicke nicht.
   - `hochladen_ab: 2026-11-09`: Ältere Projekte gehen nie von selbst hoch.
     Im August liegen fertige, teils doppelte Videos, die nie online waren.
   - Gescheitert (etwa Token abgelaufen): vermerkt in `notes.autopilot_fehler`,
     neuer Versuch nach `wiederholen_h` (6 h), sonst jede Minute.
   - Von Hand als live vermerkt zählt als draußen.

**Nur ein Prozess.** Laufen zwei Oberflächen, etwa der Prüfserver neben der
eigentlichen, luden sonst beide hoch, und jedes Video ginge doppelt auf
YouTube. Der Autopilot nimmt deshalb eine Dateisperre
(`output/.autopilot.lock`, `flock`); der zweite Prozess lässt ihn aus. Dazu
startet der Prüfserver mit `--ohne-autopilot`.

**Offen:**
- Live gelaufen ist noch nichts davon, getestet ist nur mit nachgebauten
  Uploads.
- Ob „eins je Tag um 17:00" der richtige Takt ist, ist nicht gemessen; es ist
  die Uhrzeit, die schon als Vorschlag beim Planen stand.
- Ob der Mac nachts und am Wochenende wach genug ist, damit die Termine
  greifen (Abschnitt 13, Deckel zu ohne Netzteil), ist weiter nicht gemessen.
- Die KI-Kennzeichnung steht auf `upload.ki_kennzeichnung: false`. Beim Knopf
  hat Christian das bewusst so gesetzt. Mit dem Autopiloten geht kein Upload
  mehr an einem Menschen vorbei, deshalb gehört die Frage neu entschieden.

## 33. Zurück auf lokale Bilder (13.11.2026)

Auf Wunsch von Christian steht `visual.quelle` wieder auf `comfyui`: Bilder
rechnet Z-Image auf dem Mac, nachts (rund 12 min je Bild). Der Server bleibt in
`style.yaml` eingetragen und lässt sich mit `quelle: server` zurückholen.

- Projekte mit Serverbildern behalten sie. Fehlt dort ein Bild, nimmt der
  Nachtlauf das Projekt nicht (gemischte Modelle passen nicht, `nachtlauf.passt`)
  — es steht dann mit „Bilder fehlen" in der Liste und braucht einen Klick.
- Der Autopilot rechnet nach der Freigabe nur noch mit `quelle: server` Bilder;
  lokal bleibt es beim Nachtlauf (`_bilder_gleich` in `web/app.py`).

## 34. Vorschläge der Faktenprüfung werden eingesetzt (13.11.2026)

Auf Wunsch von Christian setzt die Faktenprüfung ihre Vorschläge gleich ins
frisch geschriebene Skript ein (`fakten.vorschlaege_uebernehmen`), vor der
Freigabe. Danach prüft Gemma das neue Skript ein zweites Mal; die Befunde auf
der Projektseite gelten dem Text, der dort steht.

- Der Prompt verlangt als `suggestion` jetzt den **ganzen neuen Sprechtext
  des Segments**, nicht mehr nur eine Formulierung — sonst ließe er sich nicht
  sauber einsetzen.
- Je Segment höchstens ein Vorschlag, der schwerste zuerst. Ausgelassen wird,
  was das Skript länger macht und dabei über `structure.word_budget` hebt.
- Auf der Projektseite steht unter jedem geänderten Segment der Grund und der
  alte Text, mit **Zurücknehmen** (nur, solange dort noch der eingesetzte Text
  steht). Offene Befunde mit Vorschlag haben **Übernehmen** — das geht auch
  nach der Freigabe und setzt dann Ton und Video zurück, wie jede
  Textänderung.
- Nach der Freigabe setzt die automatische Prüfung nichts mehr ein.

**Gemessen** an 22 Skripten (die echten aus Abschnitt 31, soweit noch da, und
das Mangroven-Original), ohne die Projekte zu verändern:

- 32 Vorschläge eingesetzt, 5 wegen des Wortbudgets ausgelassen. Rund 4 s je
  Skript für beide Prüfungen.
- **Die echten Fehler sind korrigiert**: Eulen fressen Gophers (vorher
  vertauscht), „größter Rückgang seit über zehn Jahren", Alzheimer „in
  Verbindung gebracht", „im Labor" 98 Prozent, Krokodile „könnten", B-SYNC
  „in ersten Tests", Minnesota „effektiv beendet", Kojoten 50.000 Dollar.
- **Aber**: Pointen und Einstiege werden oft flacher („Ein Vorbild für ganz
  Amerika" → „Ein Modell für weitere Projekte"; „So landet kein Plastik im
  Ozean" → „So wird weniger Plastik im Ozean landen"), manches doppelt
  vorsichtig („könnte wohl"), manches vager („Themen wie Mobbing" → „Themen wie
  die psychische Gesundheit"), und Gemma baut eigene Grammatikfehler ein
  („um bis zu ein Drittel"). Skripte werden im Schnitt länger (bis 44 Wörter,
  die Obergrenze).
- Die zweite Prüfung findet weniger (37 → 31 markierte Stellen), aber nicht
  null: Blocker 4 → 5, teils neue Befunde an unveränderten Segmenten (die
  Schwankung aus Abschnitt 31), teils Fehlalarm am korrigierten Text („seit
  über zehn Jahren" blieb Blocker, obwohl es jetzt stimmt).

**Folgerung:** Korrekter wird das Skript, besser klingen tut es nicht immer.
Die Freigabe bleibt deshalb Pflicht. `fakten.schweren: [blocker]` hieße
weniger Eingriffe, ließe aber Alzheimer, Labor und Krokodile durch — die kamen
als Warnung.

**Beim Einbau aufgefallen:** Das Eulen-Projekt ist freigegeben und enthält noch
„35.000 Gophers fressen Schleiereulen" — vertauscht. Nach der Freigabe greift
das Einsetzen nicht mehr; dort hilft nur „Übernehmen" von Hand.

## 35. Autopilot: Fehler sichtbar, Wochenrückblick, KI-Kennzeichen (16.11.2026)

**Was live lief (11.–16.11.):** Die Themensuche am So 15.11. schrieb fünf
Skripte. Fünf TikTok-Entwürfe gingen von selbst in den Posteingang. YouTube
scheiterte ab dem 13.11. bei jedem Versuch: „Die Anmeldung bei YouTube ist
abgelaufen" — die Sieben-Tage-Falle aus `veroeffentlichen.md` (Token vom
08.11., Zustimmungsbildschirm auf „Testing"). Abhilfe liegt bei Christian:
in der Google Cloud Console auf **In Produktion** stellen, einmal neu
verbinden. Bemerkt hat es drei Tage niemand — die einzige Spur war eine Zeile
auf der Startseite.

**Fehler sichtbar:** Solange ein Upload des Autopiloten scheitert, steht oben
auf jeder Seite ein roter Hinweis je Plattform (Anzahl, Grund, **Neu
verbinden**; `autopilot.fehler_uebersicht`). Nach dem Neuverbinden räumt die
Oberfläche alle Fehlvermerke dieser Plattform ab, der Autopilot versucht es
in der nächsten Minute statt nach `wiederholen_h`. Dazu eine Mitteilung auf
dem Mac (`autopilot.mitteilung`, `osascript`), einmal je Plattform und Lauf.

**Wochenrückblick** (`autopilot.rueckblick: ["So 10:00"]`): Er nimmt die
`rueckblick_teile` (3) besten Kurzvideos, die in den letzten
`rueckblick_tage` (14) fertig wurden — Zeitstempel von `short.mp4`, nicht das
Anlegen — und in keinem Rückblick stecken. Rangfolge nach den Punkten der
Themensuche, sonst das neuere vorn; **nicht gemessen**, ob das die
Nachrichten sind, die am besten ankommen. Einstieg ist
`rueckblick.einleitung` („Drei Dinge, die diese Woche besser geworden
sind."); dieser Satz und die Platz-Ansagen 1–5 liegen schon eingesprochen
unter `assets/rueckblick/`, also baut sich ein Dreier-Rückblick ohne neue
Aufnahme und geht hoch wie ein Kurzvideo. Fehlt eine Aufnahme, steht er unter
„Zu tun → Wochenrückblick einsprechen", mit Mitteilung. Hochgeladen werden
nur Rückblicke mit `notes.autopilot_rueckblick`; von Hand gebaute nicht.

Ein Zeitfenster von sieben Tagen hätte am 22.11. nichts gefunden: Die
fertigen Kurzvideos stammen vom 13./14.11. Deshalb 14 Tage. Am 22.11. wären es
Luchs, Hirntumor-Mäuse, Usbekistan.

**KI-Kennzeichen** wieder an (`upload.ki_kennzeichnung: true`): Mit dem
Autopiloten geht kein Upload mehr an einem Menschen vorbei. Es wirkt auf
YouTube; ein TikTok-Entwurf kann es nicht tragen, das setzt man beim Posten in
der App.


## 36. Eigene Stimme, geklont (17.11.2026)

Neue Sprachmaschine `voice.engine: klon`: **Qwen3-TTS** (Alibaba, Apache 2.0
laut Modellkarte) spricht mit Christians Stimme, ohne Training — aus einer
Referenzaufnahme von 13 s und ihrem Wortlaut. Gerechnet wird lokal über
mlx-audio, in einem **eigenen Python** unter `~/stimmklon/.venv`
(`werkzeuge/stimmklon.py`), wie die Handregel mit dem Python von ComfyUI: Das
Projekt holt sich weder mlx noch transformers ins Haus. Der Prozess lädt das
Modell einmal je Stufe 4 und endet danach; Einrichten in
[`stimmklon.md`](stimmklon.md).

**Seit dem Nachmittag des 17.11. eingeschaltet** — siehe Abschnitt 37.

**Gemessen** (M1 Pro, 16 GB, Modell `Qwen3-TTS-12Hz-1.7B-Base-8bit`, 3,1 GB):

| Größe | Wert |
|---|---|
| Stufe 4, sechs Segmente, Herzinfarkt-Skript | 44,5 s und 47,0 s |
| Rechenzeit je Satz (Einzelprobe) | 4,1 bis 10,1 s für 1,6 bis 5,2 s Audio |
| Speicherspitze | 8,5 GB |
| Sprechtempo | 2,45 Wörter/s (Piper-Thorsten: 2,49) |
| Zwei Läufe mit `klon_seed: 0` | bitgleich |
| Ähnlichkeit zu Christians Aufnahmen | 0,978 (Aufnahmen untereinander 0,990, Piper-Thorsten 0,901) |

Die Ähnlichkeit ist der Kosinus der Sprecherprofile aus dem Sprecher-Encoder
des Klonmodells selbst — damit zu seinen Gunsten gefärbt und kein Maß für
Betonung oder Natürlichkeit.

**Wortlaut:** Zwölf Proben, von `sw-qwen3-asr` zurückgelesen. Neun wortgleich,
darunter „2019", „37 Prozent", „1,4 Millionen", „0,8 Mikrogramm", „San
Francisco", „Tübingen". Abweichend: „senken" → „senkten", „hatte 110" →
„hatte über 110", „15. November" → „fünfzehn November". Ob Klon oder
Erkennung daneben lag, ist **nicht angehört**.

**Offen:**
- Klingt es nach Christian? Die Hörproben liegen unter
  `output/stimmproben/klon-qwen3/`; nur Hören entscheidet.
- **Speicher:** 8,5 GB neben einem laufenden ComfyUI-Bildlauf (Z-Image) passen
  auf 16 GB nicht ohne Auslagern. Baut der Autopilot ein Video, während der
  Nachtlauf rechnet, wird es langsam oder kippt. Nicht gemessen. Ausweg, falls
  nötig: das 0.6B-Modell (2 GB Download), ebenfalls ungetestet.
- `voice.speed` wirkt beim Klon nicht (mlx-audio unterstützt es für Qwen3-TTS
  nicht); die Maschine warnt, wenn es nicht 1,0 ist.
- Wie oft ein Satz danebengeht (Verschlucker, falsche Betonung), ist an zwölf
  Sätzen nicht zu sagen. Bis dahin: vor dem Veröffentlichen anhören.
- KI-Kennzeichen ist ohnehin an (Abschnitt 35) — bei geklonter Stimme Pflicht.

## 37. Neuer Ablauf: freigeben, nachts bauen, selbst hochladen (17.11.2026)

Christian hat sich die Klonstimme angehört („klingt gut") und den Ablauf
festgelegt: **Ideen freigeben → nachts Bilder, Stimme, Video → morgens
auswählen, was hochgeht.**

- `voice.engine: klon`. Eingesprochen wird nicht mehr; die Seite zum
  Einsprechen bleibt, wirkt aber erst wieder mit `engine: aufnahmen`.
- **Nachtwache baut auch ohne Bildarbeit.** Bisher startete die Nacht nur,
  wenn Bilder fehlten, und gebaut wurden nur die Projekte dieses Laufs. Ein
  freigegebenes Projekt mit fertigen Bildern blieb so ewig liegen — am
  17.11. waren es sechs (9. und 10.11.). Jetzt meldet die Oberfläche der
  Nachtwache, was nur noch gebaut werden muss (`zu_bauen`), und der Lauf baut
  nach den Bildern **alle** freigegebenen, ungebauten Projekte. Gebaut wird
  erst, nachdem ComfyUI seine Modelle freigegeben hat (`comfy_freigeben`).
  Die sechs wartenden Projekte entstehen also in der Nacht auf den 18.11.
- `autopilot.hochladen: false`. Hochgeladen wird von Hand auf der
  Projektseite: **Veröffentlichen** (YouTube), **TikTok-Entwurf**. Das
  Automatisieren ist der nächste Schritt; TikTok geht dabei weiter nur als
  Entwurf, solange Direct Post nicht freigegeben ist (`veroeffentlichen.md`).

**Gemessen:** Gründach-Projekt (Kopie) über `arbeit.rendern`, wie im
Nachtlauf: Stimme 47 s, Montage 22 s, zusammen 69 s für 18,0 s Video. Danach
kein Klonprozess mehr im Speicher. Sechs Projekte heißen also rund sieben
Minuten nach den Bildern.

**Offen:**
- Ob ComfyUI nach `/free` wirklich genug Speicher zurückgibt, ist nicht
  gemessen. In der Nacht auf den 18.11. hat der Lauf keine Bilder zu
  rechnen, ComfyUI startet also gar nicht — der erste echte Test mit Bildern
  ist das nächste freigegebene Projekt.
- Der Wochenrückblick (So 10 Uhr) baut sich weiter tagsüber und spricht jetzt
  auch die Teile neu, die ursprünglich eingesprochen waren.
- `assets/fonts/kanal.ttf` fehlt (älter als diese Änderung); gerendert wird
  mit Avenir Next als Ausweichschrift.

## 38. Hochladen nach Auswahl (17.11.2026)

Christians Ablauf aus Abschnitt 37, letzter Schritt: Er **wählt aus**, der
Autopilot **lädt hoch**.

- Neuer Knopf **Vormerken** — in der Startliste neben jedem fertigen, noch
  nicht veröffentlichten Video und oben im Abschnitt „Veröffentlichen" der
  Projektseite. Er setzt `zum_hochladen` (Zeitpunkt) im Projektzustand;
  zurücknehmen geht, solange es nicht hochgeladen ist.
- `autopilot.hochladen: true` mit `nur_vorgemerkte: true`: Der Autopilot
  nimmt beim minütlichen Nachsehen nur Vorgemerktes, in der Reihenfolge des
  Vormerkens. YouTube geplant für den nächsten freien Tag um 17 Uhr,
  TikTok als Entwurf. `hochladen_ab` gilt dann nicht, und auch Rückblicke
  brauchen die Vormerkung — wer auswählt, hat entschieden.
- Beim Einschalten: 0 Kandidaten, es ging also nichts ungefragt hoch.

**TikTok bleibt Entwurf.** Direct Post ist für dieses Werkzeug nach den
Richtlinien vom 04.08.2026 ausgeschlossen („private or personal use",
Hilfswerkzeug für eigene Konten, siehe `backlog.md`). Ein neuer Audit ist
deshalb keine Frage der Upload-Seite. Gepostet wird weiter in der App,
danach unter „Veröffentlicht" abhaken.

**Offen:** Der erste echte Lauf. Ob die YouTube-Anmeldung noch gilt, zeigt
sich beim ersten Vorgemerkten — scheitert er, steht es rot oben auf jeder
Seite.

## 39. Startseite „Heute" (18.11.2026)

Die Startseite stammte aus der Zeit, als jedes Video von Hand angestoßen,
eingesprochen und hochgeladen wurde. Seit Klonstimme, Nachtlauf und
Vormerken (Abschnitte 36–38) bleiben zwei Entscheidungen beim Menschen:
**freigeben** und **auswählen**. Danach ist die Seite jetzt gebaut:

- **Heute** (`heute()` in `web/app.py`): Freigeben mit erstem Satz und Stand
  der Faktenprüfung; Einsprechen nur, wo Aufnahmen fehlen; **Ansehen und
  auswählen** als Videokacheln mit Vormerken und Wegräumen; **Geplant** mit
  YouTube-Terminen und TikTok-Entwürfen samt Knopf **Gepostet**
  (`POST /projekt/{name}/gepostet`); **Läuft von selbst** als Liste.
  „Bilder fehlen" und „Video bauen" sind keine eigenen Listen mehr — sie
  stehen bei der Nacht, außer das Projekt hat Bilder eines anderen Modells
  oder braucht Aufnahmen.
- Linkfeld und JSON-Import eingeklappt unten („Eigenen Artikel einreichen").
- Neue Seiten **Themen** (Vorschläge der Themensuche) und **Einstellungen**
  (Stimme, Verweise auf Nachtlauf, WLAN, Prompt, Import).
- Kopfzeile: Heute · Archiv · Themen · Rückblick · Einstellungen.

Geprüft mit den echten Projekten am 18.11.: 6 zum Freigeben, 5 zum
Auswählen, 3 geplant (darunter ein TikTok-Entwurf vom 06.11., der nie als
gepostet vermerkt wurde), 2 für die Nacht.

Am selben Tag die **Projektseite nach Stand** (`projekt.html`): Die
Abschnitte werden mit `{% set teil_… %}` eingesammelt und je nach Stand in
anderer Reihenfolge ausgegeben. Fertig: Video (mit Vorschaubild als
Standbild), Vormerken oder Plattformstand, Text zum Kopieren — darunter
zugeklappt Text, Bilder, Bauen, Skript ersetzen, „Von Hand veröffentlichen",
„Live vermerken" (vorher „Veröffentlicht"), „Dateien und
Sicherheitszonen". „Die Stimme" nur noch mit `engine: aufnahmen`. Beim
Freigeben ist **Freigeben** der Hauptknopf, „Freigeben und Video bauen"
der Nebenknopf. Gemessen: Seitenhöhe eines fertigen Projekts im schmalen
Fenster 5383 → 2536 px.

## 40. TikTok: höchstens fünf offene Entwürfe (18.11.2026)

Am 18.11. gingen zwischen 08:00 und 16:26 fünf TikTok-Entwürfe hoch, der
sechste (Basel, Gründächer) scheiterte um 19:25 mit
`spam_risk_too_many_pending_share`. TikTok nimmt laut Content Posting API
**höchstens fünf noch nicht gepostete Entwürfe je 24 Stunden** an. Der
rote Hinweis empfahl trotzdem „Neu verbinden" — das hilft hier nicht.

- `upload.tiktok_entwuerfe_je_tag: 5` in `style.yaml`. Der Autopilot zählt
  die Entwürfe der letzten 24 Stunden, die nicht als gepostet vermerkt sind
  (`offene_tiktok_entwuerfe`), und hält weitere TikTok-Uploads zurück.
  YouTube läuft davon unberührt weiter.
- Platz macht: 24 Stunden warten, **oder** den Entwurf in der App posten
  und „Gepostet" tippen.
- Kommt der Fehler trotzdem (etwa durch Entwürfe aus anderer Quelle), steht
  ein verständlicher Grund oben, ohne „Neu verbinden".

**Offen:** Ob TikTok einen in der App geposteten Entwurf sofort nicht mehr
mitzählt, ist nicht gemessen — die Doku spricht nur von „pending shares".

Am selben Abend auf Christians Wunsch: **Der TikTok-Entwurf kommt am
YouTube-Tag** (`upload.tiktok_entwurf_uhrzeit: "08:00"`). Der Autopilot
schickt ihn erst ab 08:00 an dem Tag, an dem das Video auf YouTube um 17 Uhr
erscheint (`tiktok_entwurf_ab`). Solange YouTube noch nicht hochgeladen ist,
wartet TikTok. Gepostet wird also jedes Video am selben Tag auf beiden
Plattformen, und es liegt nur ein Entwurf je Tag im Posteingang — die
Fünfergrenze greift im Normalfall nicht mehr. Unter „Geplant" steht
„TikTok-Entwurf kommt …". Die fünf Entwürfe vom 18.11. lagen da schon im
Posteingang; der sechste (Basel) kommt am 23.11.

Ebenfalls 18.11.: Knopf **„Entwurf gelöscht – neu schicken"** (Startseite
unter „Geplant" und Projektseite, `POST /projekt/{name}/tiktok/neu`). Wer
einen Entwurf in der TikTok-App löscht, hat sonst keinen Weg zurück: Der
Vermerk „Entwurf im Posteingang" sperrt jeden zweiten Versuch gegen
Duplikate. Der Knopf löscht den Vermerk; ist das Video vorgemerkt, schickt
der Autopilot den Entwurf zu seiner Zeit (am YouTube-Tag), sonst geht er
gleich los. Bereits gepostete bleiben unangetastet. Erster Einsatz: Christian
hatte alle Entwürfe gelöscht; der für die Flüsse ging um 19:48 neu hoch, die
übrigen drei kommen am 20., 21. und 22.11.

## 41. Oberfläche als Hintergrunddienst (19.11.2026)

In der Nacht zum 19.11. brach der Nachtlauf um 01:59 ab: Die Claude-App hat
sich nach Leerlauf selbst aktualisiert (`stealth-update` in
`~/Library/Logs/Claude/main.log`) und dabei alle Shells ihres Terminal-Panels
beendet — darin lief `shorts web`. Liegen blieben das Blauwal-Projekt (1 von
6 Bildern) und das Video zum Solarstrom-Boom (Bilder fertig, nicht gebaut).
Kein Speicherproblem, kein Neustart des Macs.

Seitdem läuft die Oberfläche als LaunchAgent `local.goodnews-shorts.web`
(`RunAtLoad`, `KeepAlive`, Ausgabe nach
`~/Library/Logs/goodnews-shorts/web.log`). Geprüft: lokal und WLAN antworten,
WLAN-Schlüssel und Zugänge unverändert; nach `kill -9` stand der Server nach
wenigen Sekunden wieder, und der neue Prozess hielt die Autopilot-Sperre.
Bedienung in `docs/bedienung.md`, Abschnitt „Hintergrunddienst".

**Offen:** Ob der Dienst nach einer Abmeldung oder einem Neustart des Macs
sauber anläuft, ist nicht ausprobiert — `RunAtLoad` sollte es tun.

## 42. Zahlen vom 20.11.2026

**TikTok, abgelesen in TikTok Studio** (74 Beiträge). Die Aufrufe liegen in
drei Stufen, unabhängig von Thema, Länge, Uhrzeit und Ansehen:

| Zeitraum | Beiträge | Aufrufe |
|---|---|---|
| 16.09.–28.10. | 46 | 179–383, fast alle 245–275 |
| 29.10.–18.11. | 25 | 687–793 |
| 19./20.11. | 2 | 387 / 15 (Stunden alt) |

Dänemark (61 Likes) und Usbekistan (9 Likes) liegen beide bei rund 750 — auch
Likes heben die Decke nicht. 99,6 % „Für dich", 0,3 % Suche, 8 Profilaufrufe
in sieben Tagen. Im Detail (alle Prompt v21, Abbruch überall bei 0:02):

| Video | Länge | Aufrufe | Ø Wiedergabe | ganz gesehen | Follower |
|---|---|---|---|---|---|
| Mangroven | 24 s | 756 | 6,64 s | 12,9 % | 0 |
| Usbekistan | 16 s | 745 | 5,57 s | 10,5 % | 0 |
| Hamburg (Klonstimme) | 18 s | 752 | 5,06 s | 9,9 % | 0 |
| Giftstoffe (Klonstimme) | 18 s | 745 | 5,28 s | 8,4 % | 0 |
| Luchs | 16 s | 739 | 4,97 s | 7,0 % | 0 |
| Obdachlosigkeit | 15 s | 689 | 4,52 s | 6,9 % | 0 |
| Hirntumore | 18 s | 755 | 7,67 s | 6,6 % | 2 |
| Sierra Leone | 19 s | 755 | 4,66 s | 4,3 % | 0 |
| App Kora | 20 s | 725 | 3,89 s | 3,4 % | 1 |
| Rückblick KW 46 | 1:04 | 687 | 10,78 s | 6,4 % | 5 |

Gegenüber v19/v20 (Abschnitte 24–26: Ø 4–9 s, ganz gesehen 3,6–24,5 %) hat
v21 nichts bewegt. Ebenso wenig zu sehen: KI-Kennzeichen (ab 16.11.) und
Klonstimme (zwei Videos).

**YouTube, 23.10.–19.11.2026:** 10.698 Aufrufe, 30,0 h, +8 Abonnenten (jetzt
25), 4.235 Engaged Views, 42,0 % bis zum Ende statt weggewischt (bisher
36,3–37,7 %), Ø Wiedergabe 53,8 %. 92,2 % Shorts-Feed, 4,9 % Suche.

| Short | veröffentlicht | Aufrufe | Ø Dauer | Ø % | angesehen statt weggewischt |
|---|---|---|---|---|---|
| Elektroflugzeug | 07.11. | 1.480 | 0:14 | 69,7 % | 47,2 % |
| Rückblick KW 45 | 10.11. | 1.456 | 0:36 | 50,9 % | 58,6 % |
| US-Midterms | 09.11. | 898 | 0:26 | 121,6 % | 53,4 % |
| Rückblick KW 46 | 17.11. | 693 | 0:29 | 45,1 % | 50,7 % |
| Herzinfarkt | 02.11. | 611 | 0:09 | 52,6 % | 18,8 % |
| Hirntumore | 13.11. | 589 | 0:11 | 62,7 % | 29,4 % |
| Giftstoffe | 18.11. | 282 | 0:12 | 67,1 % | 47,8 % |
| Hamburg | 19.11. | 254 | 0:12 | 63,3 % | 30,4 % |
| Obdachlosigkeit | 17.11. | 232 | 0:10 | 63,1 % | 26,3 % |
| App Kora | 16.11. | 184 | 0:12 | 60,8 % | 15,0 % |
| Nerzzucht | 06.11. | 160 | 0:14 | 71,6 % | 34,7 % |
| Limonaden | 08.11. | 128 | 0:13 | 62,2 % | 28,2 % |
| Rückblick KW 44 | 01.11. | 80 | 0:26 | 34,8 % | 43,9 % |
| Mangroven | 14.11. | 70 | 0:16 | 64,8 % | 25,9 % |
| Amazonas | 03.11. | 56 | 0:12 | 61,8 % | 37,0 % |
| Serbien | 04.11. | 38 | 0:22 | 97,7 % | 50,0 % |
| Usbekistan | 11.11. | 29 | 0:21 | 125,3 % | 70,6 % |
| Luchs | 15.11. | 18 | 0:14 | 83,4 % | 80,0 % |
| Sierra Leone | 12.11. | 6 | 0:22 | 111,8 % | 100 % |
| Vorlesemonitor | 05.11. | 5 | 0:22 | 103,4 % | 50,0 % |

Kurzvideos seit 01.11.: Median 144 Aufrufe (16 Videos), 7 davon unter 100.
Die drei stärksten haben einen Hook mit überraschender Einzelheit („Nur fünf
Dollar Strom für einen Testflug", „In Kansas gewinnt ein Demokrat nach 94
Jahren") und liegen bei 47–53 % angesehen. Herzinfarkt und Hirntumore kamen
mit 19–29 % trotzdem auf 600. **Offen:** Ob der Hook die Verteilung trägt —
drei Videos.

Seit 16.11. blieb kein Kurzvideo unter 180 (vier Videos, ein bis vier Tage
alt), vom 11. bis 15.11. vier von fünf unter 100. Was sich dazwischen
geändert hat, ist nicht eindeutig (Anmeldung erneuert, Hochladen über den
Knopf mit festem Termin). **Offen.**

**Rückblicke und Wiederholung (zu Abschnitt 26):** Rückblick KW 45 besteht
nur aus Clips, die zwei bis drei Tage vorher einzeln liefen, und ist mit 1.456
das zweitstärkste Video. Der schwache Rückblick vom 01.11. (80) ist der
einzige seit Oktober ohne Hashtags im Titel; alle mit Hashtags liegen bei
693–1.456 (beim Rückblick mit 20 Aufrufen nicht nachgesehen). Die Vermutung
„Wiederholungen bremsen YouTube" ist damit für Rückblicke eher widerlegt; die
Hashtag-Beobachtung aus Abschnitt 25 passt dazu.

**Auffällig im Vergleich:** Dasselbe Video wird auf YouTube im Schnitt zu
60–70 % gesehen, auf TikTok zu 25–35 %, und dort hören die meisten bei 0:02
auf. Die ersten 3,5 s zeigen ein stehendes Bild mit leichtem Zoom, oben die
Tafel, unten der Untertitel — zwei verschiedene Texte gleichzeitig. Erstes
Bild und erster Schnitt sind seit Abschnitt 25 absichtlich unverändert.

**Geändert, und nur das:** Erster Schnitt nach 1,5 s (`render.erster_schnitt_s`).
Das erste Bild steht als Totale bis 1,5 s, danach hart geschnitten dasselbe
Bild als Nahaufnahme (`erster_schnitt_zoom: [1.30, 1.45]`). Die Nahaufnahme
beginnt größer, als die Totale endet (rund 1,08) — der Schnitt springt nach
vorn. Der Ruck zurück auf 1,0 war im Oktober der Grund, `einstellungen_je_bild`
wieder auf 1 zu stellen. Erste Segmente sind gemessen 2,9–4,7 s lang; mit
`erster_schnitt_rest_min_s: 1.2` bekommen alle den Schnitt. Tafel, Text und
Prompt bleiben unverändert. An einer Kopie des Hamburg-Projekts gebaut: Länge
unverändert 18,6 s, Schnitt bei 1,5 s sichtbar.

Gilt für jedes Video, das ab jetzt montiert wird. Bereits gebaute Videos und
die für YouTube bis 29.11. eingeplanten sind ohne den Schnitt. **Maßstab**
nach vier bis fünf TikTok-Videos mit dem Schnitt: Ø Wiedergabe (bisher
3,9–7,7 s) und die Stelle, an der die meisten aufhören (bisher 0:02).

## 43. Verbindungen in den Einstellungen (20.11.2026)

Verbinden, Prüfen und Trennen für YouTube und TikTok stehen jetzt auf der
Einstellungsseite, mit Status je Plattform: verbunden / läuft bald ab /
letzter Upload gescheitert / Anmeldung abgelaufen / nicht verbunden /
App-Schlüssel fehlen. Bisher ging Verbinden nur auf der Projektseite oder über
den roten Hinweis nach einem gescheiterten Upload.

**Prüfen** erneuert den Zugang bei der Plattform; bei TikTok kommt der
Kontoname dazu. Live erprobt am 20.11. mit TikTok: „SmileScroll
(@smilescrollnews)". Die Tokendatei merkt sich dazu `verbunden_am`,
`geprueft_am`, `konto` und — neu auch für Google — `erneuerung_laeuft_ab`.

Zum Zeitpunkt des Baus war YouTube **nicht verbunden**: `.zugang/youtube.json`
war am 20.11. um 20:26 gelöscht worden. **Offen:** YouTube neu verbinden;
die zehn bis 29.11. eingeplanten Videos liegen schon bei YouTube und brauchen
dafür keine Verbindung.

## 44. Skripte mit Spannungsbogen: sw-coder-medium und Prompt v22 (23.11.2026)

Anlass: Christian fehlte der Punch. Die Gemma-Skripte lasen sich wie
Merkzettel — sechs Sätze, die jeder für sich stimmen, aber nicht aufeinander
ziehen („Das geschah nach dem Ende der Waljagd. Forscher der University of
Washington belegten das.").

**Gemessen** an vier Artikeln (Blauwale, Karlsruher Zukunftspreis, mobile
Notaufnahme Saarland, Säugling mit 110 Anfällen; für v22 statt der Blauwale
die Alzheimer-Pille, weil das Beispiel im Prompt von den Blauwalen handelt):

| Modell | Prompt | Zeit je Skript | brauchbar |
|---|---|---|---|
| sw-gemma | v21 | 10–19 s | 4 von 4 |
| sw-gemma | v22 | 8–12 s | 4 von 4 |
| sw-gemma | v22 + Planungsfeld | 10–11 s | 4 von 4 |
| sw-coder-medium | v21 | 2–4 min | 3 von 4 (einmal leere Antwort) |
| sw-coder-medium | v22 | 3–3,5 min | 3 von 4 (einmal leere Antwort) |
| sw-coder-xhigh | v21 | 3–7 min | 0 von 3 — bei 16.000 und bei 32.000 Tokens noch im Denken abgeschnitten |

- **sw-coder-xhigh** prüft das Regelwerk (rund 12.000 Tokens Prompt) immer
  wieder durch und kommt nicht zur Antwort. Unbrauchbar, solange der Prompt
  so lang ist.
- **sw-coder-medium** holt Szenen aus dem Artikel, statt Befunde zu reihen:
  „Im Hof des Pflegeheims steht ein Computertomograf." / „110 Krämpfe am Tag.
  Dann: null." Die Einzelheiten (grüne Kittel, der 95-Jährige) stehen im
  Artikel. Rund 17.000 Denk-Tokens je Skript. Zweimal von acht kam ein leerer
  Inhalt zurück, obwohl das Modell fertig gedacht hatte.
- **sw-gemma** folgt v22 nur äußerlich: Jedes Skript bekommt sein „Doch",
  bleibt aber hölzern; dazu ein Sinnfehler („Diese Pille bremst
  Alzheimer-Patienten aus"). Ein Feld, in dem Gemma den Bogen vorab planen
  muss, half wenig.
- Fehler bleiben auch mit medium, nur seltener: „Jede 13 Minuten", „Eine
  Woche später: Meilensteine" (entlassen wurde das Baby nach einer Woche, die
  Meilensteine kamen später), „Der jüngste Patient der Welt" (nur für dieses
  Medikament). Lesen vor der Freigabe bleibt Pflicht.

Die Stichprobe ist klein — drei bis vier Skripte je Variante. Für die
Richtung reicht das, für mehr nicht.

**Geändert:**
- Prompt v22 (`script_system.md` und `manuell.md`): Abschnitt „Der
  Spannungsbogen" — Gegner, Fallhöhe, Wende, Steigerung, Schluss;
  Gelenkwörter („Dann", „Doch", „Seitdem"); mindestens ein Satz von drei bis
  vier Wörtern. Die Fallhöhe darf in Segment 2, aber nur als ein Satz, der
  wehtut oder staunen lässt — nie als Hintergrund. Das hält die Messung aus
  Abschnitt 24 ein (Verluste zwischen Sekunde 4 und 10). Prüfregel 5 neu.
- `llm.skript_modell: sw-coder-medium`, `llm.skript_max_tokens: 32000`,
  `llm.timeout_s: 600`. Nur Stufe 2 (Schreiben und Kürzen) nimmt das
  Skriptmodell; Faktenprüfung und Themensuche bleiben bei `sw-gemma`, dort
  wären Minuten je Anfrage zu viel. `shorts llm-test` prüft beide Namen.
- Eine Antwort ohne gültiges JSON (`UngueltigeAntwortError`) zählt in
  Stufe 2 als Fehlversuch und wird wiederholt, statt die Stufe abzubrechen.

**Offen:**
- Ob v22 bei TikTok und YouTube länger gesehen wird. Vergleichen über
  `prompt_fassung` (21 gegen 22), sobald es eine Woche Zahlen gibt.
- Ob die leere Antwort am Modell oder am Proxy (LiteLLM, erkennbar an
  `provider_specific_fields`) liegt. Wird sie häufiger, dort nachsehen.
- Die Themensuche (So/Mi 18 Uhr) schreibt fünf Skripte, im schlechtesten
  Fall 15 Versuche: mit medium rund 20 Minuten, höchstens knapp eine Stunde.
  Bleibt vor dem Nachtlauf um 23 Uhr. Am ersten Sonntag nachsehen, wann
  sie fertig war.

## 45. Mehr Bewegung in der Klonstimme: Hörvergleich (23.11.2026)

Der Klon klingt gleichförmig. Das Basismodell übernimmt aus der Referenz
nicht nur die Stimmfarbe, sondern auch Melodie und Energie, und die bisherige
Referenz (Elch-Segmente 2 bis 5) war bewusst ruhig gewählt. Anweisungen wie
„begeistert sprechen" nimmt nur die Qwen3-Variante mit festen Sprechern an,
nicht das Klonmodell.

**Gemessen an allen eigenen Aufnahmen** (67 Projekte, 399 Segmente; grobe
Tonhöhenschätzung je 10 ms, Streuung in Halbtönen): Einstiege (Segment 1,
Median 3,85) und Pointen (Segment 6, 3,71) sind nicht bewegter als der
Mittelteil (3,59 bis 3,84). Die alte Referenz liegt bei 4,04.

**Neue Referenz** `assets/stimme/referenz_lebhaft.wav` (15,0 s, nicht im
Git): die fünf bewegtesten Einzelaufnahmen ohne Störgeräusch, Stille am Rand
mit `stille_am_rand` geschnitten, je 0,3 s Pause. Streuung 6,1. Wortlaut
von `sw-qwen3-asr` zurückgelesen, wortgleich mit dem Skript:

> Fußball spielen und dabei massiv Gewicht verlieren. Schulen verbieten ab
> sofort jegliches frittierte Essen. Der Tierschutz steht nun an erster
> Stelle. Ein Londoner Bezirk will sein Bauland verschenken. Doch die
> Produktionskosten für Akkus fallen drastisch.

**Neu einstellbar:** `voice.klon_temperatur` (leer = Modellwert 0,9),
durchgereicht an `werkzeuge/stimmklon.py` als sechstes Argument.

**Hörproben** mit dem Karlsruhe-Skript vom 22.11., Seed 0, unter
`output/_hoerprobe-stimme/`:

| Probe | Referenz | Temperatur | Sprechzeit | Tempo | Tonhöhe Median | Streuung | Lautheit Streuung |
|---|---|---|---|---|---|---|---|
| A | alt | 0,9 | 14,1 s | 2,49 W/s | 111 Hz | 3,9 | 4,7 dB |
| B | lebhaft | 0,9 | 12,6 s | 2,79 W/s | 128 Hz | 5,5 | 6,5 dB |
| C | lebhaft | 1,0 | 13,8 s | 2,54 W/s | 133 Hz | 5,2 | 6,5 dB |

Wortlaut: alle 18 Segmente richtig zurückgelesen; bei A hörte die
Erkennung „Qualitätsteam" statt „KIT-Team" (Erkennung oder Klon, offen).
Je Probe knapp eine Minute Rechenzeit.

**Abgeschnittene Enden.** Christian hörte bei B hinten abgeschnittene
Wörter. Gemessen: Der Pegel in den letzten 100 ms vor der digitalen Stille
lag bei „…Euro" und „…Daten" nur 9 und 5 dB unter dem Sprachpegel — das
Modell hört mitten im Ausklang auf. Ursache zum Teil die Referenz: Die
Schnipsel waren hinten bis auf die Sprache beschnitten, und der Klon ahmt
das harte Ende nach. **B2** (Schnipsel hinten unbeschnitten, je 0,4 s Pause,
16,7 s): 4 von 6 Segmenten enden sauber (−24 bis −36 dB), „…Daten" weiter
hart (−9 dB). Andere Satzenden im Text (Leerzeichen, „…", zusätzlicher
Punkt) verschieben die Enden nur zufällig. Eine Ausblende von 60 ms wurde
angehört und verworfen.

**Entschieden am 23.11.2026: B2 ohne Ausblende**, als
`assets/stimme/referenz_lebhaft.wav`. `shorts calibrate` misst jetzt
2,68 Wörter/s (vorher 2,45): Die Videos werden bei gleichem Wortbudget rund
9 % kürzer. `structure.word_budget` bleibt bei 32 bis 44 — es ist eine
Inhaltsgrenze (Abschnitt Struktur in `style.yaml`), keine Folge der
Kalibrierung, und schnelleres Sprechen löst „zu lang" nicht aus.

**Offen:**
- Ob „…Daten" ein Einzelfall ist oder Satzenden auf Nasal öfter abreißen:
  an den nächsten Nachtläufen hören.
- Ein Skript, ein Seed. Ob die Bewegung über andere Skripte hält, ist nicht
  geprüft.
- Kürzere Videos: am nächsten Wochenrückblick prüfen, ob er noch über 60 s
  kommt (`notes.max_dauer_s`).

## 46. Aufgeräumt: Direct Post, Motivprüfung, alte Workflows (23.11.2026)

Gesucht mit vulture und einer eigenen Erreichbarkeitsanalyse (AST-Bezüge,
Vorlagen, mehrere Runden). Ergebnis: Toter Code im engen Sinn gab es kaum —
eine ungenutzte Konstante (`LATENT_NODES` in `stages/images.py`). Alle Module
werden importiert, alle Einstellungen gelesen, `style.yaml` hat keine
verwaisten Schlüssel.

Was übrig war, waren **abgeschaltete Wege**. Auf Christians Wunsch entfernt
(alles steht in der Git-Geschichte, Commit 6dc8077 und davor):

- **TikTok-Direct-Post-Seite:** Route `/projekt/<name>/tiktok` (GET und POST),
  Vorlage `tiktok.html`, ihr CSS, in `veroeffentlichen/tiktok.py` `Beitrag`,
  `pruefe`, `hochladen`, `text`; in `veroeffentlichen/__init__.py`
  `tiktok_posten`, `tiktok_konto`, `tiktok_vorschlag`, `video_dauer`; die
  zugehörigen Tests. Seit dem abgelehnten Audit (05.10.) nicht verlinkt, ein
  neuer Antrag aussichtslos (17.11.). Der Entwurf-Upload und „Prüfen" in den
  Einstellungen bleiben; Tests, die über Direct Post Allgemeines prüften
  (Fehlerübersetzung, log_id, Sperre gegen Duplikate), laufen jetzt über den
  Entwurf. Der Scope `video.publish` wird weiter angefragt — ohne ihn ist die
  Anmeldung nicht live erprobt.
- **Motivprüfung über Ollama** (`bildpruefung.py`, Einstellungen
  `motivpruefung`, `modell`, `ollama_url`, `bildgroesse`, `timeout_s`): seit
  06.10. aus, lehnte jedes dritte gute Bild ab (Abschnitt 12). Die Handregel
  bleibt; der Nachtlauf ruft kein `entladen()` mehr auf.
- **Alte ComfyUI-Workflows:** FLUX.2 Klein base und gguf, SDXL Ligne claire
  (zwei Dateien). Z-Image Turbo und FLUX.2 Klein distilled (Vorgabewert im
  Code) bleiben. `workflows/README.md` war veraltet und ist nachgezogen.
- **`assets/endcard.png`:** Der Renderer liest `endcard.jpeg`;
  `prompts/endcard.md` nannte noch die PNG.

Bewusst geblieben: die anderen Stimmen (Piper, macOS `say` — Piper ging danach doch, Abschnitt 47), der Bildserver
(`visual.quelle: server`) und die Claude-API in `llm.py` — alles Rückfälle,
die per `style.yaml` umschaltbar sind.

## 47. Piper entfernt (23.11.2026)

Anlass ist die Frage nach einer Veröffentlichung als Open Source
(`docs/backlog.md`). Installiert war `piper-tts` **1.6.0**, und das ist der
Zweig `piper1-gpl`: **GPL-3.0**, nicht MIT. MIT war nur die alte Fassung 1.2.
Der Kommentar in `style.yaml` („die Maschine MIT") war damit seit dem
Versionssprung falsch. Als Abhängigkeit hätte Piper die Lizenz des ganzen
Projekts auf die GPL-Familie festgelegt.

Gebraucht wurde Piper nicht mehr: Seit 17.11. spricht der Klon, und kein
anderer Weg fiel auf Piper zurück.

**Geändert:**
- `tts/piper_engine.py` gelöscht. `voice.engine: piper` bricht jetzt mit einer
  eigenen Meldung ab, die auf `klon` oder `aufnahmen` zeigt.
- Vorgabe in `config.py`: `engine` jetzt `aufnahmen` (geht überall ohne
  Zutun), `model` leer — es zählt nur noch für `macos_say`.
- Einstellungsseite ohne Piper-Wahl und ohne Modellauswahl;
  `einstellungen.stimmmodelle` und der erlaubte Schlüssel `voice.model` sind
  weg.
- `piper-tts` aus Extras und Entwicklergruppe; mit ihm gehen `onnxruntime`,
  `numpy`, `protobuf`, `pathvalidate` aus dem venv. Das Projekt selbst nutzt
  numpy nicht; `werkzeuge/stimmklon.py` läuft im eigenen Python des Klons.
- Der Test für „zu lang ohne Schlüssel" sprach bisher echt mit Piper. Er
  benutzt jetzt eine Ersatzstimme, deren Länge am Text hängt.

**Geblieben:** Die Abtastrate von 22050 Hz für eigene Aufnahmen (früher die
von Piper) und die Messwerte mit Thorsten in den Abschnitten 4, 5 und 36 —
die sind Geschichte, keine Anleitung. `assets/models/` kann gelöscht werden.

**Folge:** Wer keinen Mac mit Apple Silicon hat, kann nur selbst einsprechen.
Eine synthetische Stimme unter Linux wäre Qwen3-TTS über torch statt mlx —
dasselbe Modell, Apache 2.0, nicht gebaut.

## 48. Drei Rückblicke je Woche (24.11.2026)

Christian will zusätzlich zu den Kurzvideos dreimal je Woche einen Rückblick
posten, statt nur sonntags.

**Geändert:**
- `autopilot.rueckblick: ["Di 10:00", "Do 10:00", "So 10:00"]` (vorher nur
  So). Abstand 2, 2 und 3 Tage.
- **Eigener YouTube-Platz für Rückblicke:** `upload.youtube_rueckblick_uhrzeit:
  "19:00"`. Bisher galt „ein Video je Tag" für alles — ein Rückblick hätte
  einem vorgemerkten Kurzvideo den Tag weggenommen und die ganze Reihe um
  einen Tag nach hinten geschoben. Jetzt zählen Rückblicke und Kurzvideos ihre
  Tage getrennt (`autopilot.youtube_termin`). Leer heißt wieder: ein
  gemeinsamer Platz. Der Terminhinweis und das vorbelegte „Planen"-Feld auf
  der Projektseite eines Rückblicks zeigen 19 Uhr.
- TikTok bleibt wie es ist: Entwurf am Tag des YouTube-Termins um 8 Uhr. An
  Rückblick-Tagen liegen dann zwei Entwürfe im Posteingang; die Grenze von
  fünf je 24 Stunden reicht.
- Meldungen sagen „Rückblick" statt „Wochenrückblick".

**Offen, nicht gemessen:**
- **Nachschub.** Drei Rückblicke zu drei Teilen brauchen neun frische
  Kurzvideos je Woche; fertig wurden in KW 41–47 zwischen 2 und 15, im Mittel
  rund 7. Fehlen sie, fällt der Termin aus („zu wenig neue fertige
  Kurzvideos"), ab zwei Teilen entsteht ein kürzerer. Ob über 60 s mit zwei
  Teilen noch erreicht werden, ist nicht geprüft (`notes.max_dauer_s`).
- **Titel und Einstieg** sagen weiter „der Woche" / „diese Woche". Inhaltlich
  stimmt das (alle Teile aus den letzten 14 Tagen), dreimal dieselbe Formel
  je Woche kann aber eintönig wirken.
- **Hochgeladen wird weiter nur Vorgemerktes** — jeder Rückblick braucht den
  Knopf „Vormerken", wie bisher.

## 49. Zahlen vom 25.11.2026

Abgelesen in YouTube Studio und TikTok Studio. Der gespeicherte YouTube-Zugang
hat weiter nur `youtube.upload` — für Zahlen per API muss einmal neu
verbunden werden (`docs/veroeffentlichen.md`, „Rechte").

**Der erste Schnitt nach 1,5 s (Abschnitt 42) ist noch nicht messbar.** Alle
seit 20.11. veröffentlichten Kurzvideos wurden vor der Änderung gebaut
(18.11. 00:12–00:15 bzw. 20.11. 07:05, Commit 20.11. 13:57). Das erste
Video mit dem Schnitt ist vermutlich San Francisco (gebaut 21.11., YouTube
01.12.); die Blauwal-, Alzheimer-Pillen-, Säugling- und Kaugummi-Videos
(gebaut 20.11. 07:05–07:08) sind noch ohne.

**TikTok** (alle ohne Schnitt, Kurzvideos noch Prompt v21):

| Video | veröffentlicht | Aufrufe | Ø Wiedergabe | ganz gesehen | aufgehört bei | Follower |
|---|---|---|---|---|---|---|
| Eulen | 20.11. | 742 | 4,74 s | 6,0 % | 0:01 | — |
| Grippeimpfung | 21.11. | 747 | 6,71 s | 7,9 % | 0:02 | — |
| Mikroplastik | 22.11. | 675 | 4,25 s | 4,5 % | 0:01 | 0 |
| Brauerei-Wasser | 23.11. | 646 | 5,43 s | 8,1 % | 0:02 | 0 |
| Solarstrom | 24.11. | 632 | 4,4 s | 5,6 % | 0:02 | 0 |
| Rückblick (51 s) | 24.11. | 625 | 7,73 s | 3,3 % | 0:02 | 0 |
| Rückblick (59 s) | 19.11. | 393 | — | — | — | — |

Die Stufe bei rund 650–750 Aufrufen hält (Abschnitt 42: 687–793), 99–100 %
„Für dich". Ø Wiedergabe und „ganz gesehen" liegen im bisherigen Band
(3,9–7,7 s, 3,4–12,9 %). Der Rückblick vom 19.11. ist mit 393 der einzige
darunter.

**YouTube, 27.10.–23.11.2026:** 9.198 Aufrufe (Vorzeitraum 10.698), 24,0 h,
3.605 Engaged Views, +5 Abonnenten (jetzt 25), 42,4 % bis zum Ende statt
weggewischt (vorher 42,0 %). 91,7 % Shorts-Feed, 5,4 % Suche.

| Short | veröffentlicht | Aufrufe 20.11. | Aufrufe 25.11. |
|---|---|---|---|
| Eulen | 20.11. | — | 2 |
| Grippeimpfung | 21.11. | — | 97 |
| Mikroplastik | 22.11. | — | 25 |
| Brauerei-Wasser | 23.11. | — | 169 |
| Solarstrom | 24.11. | — | 50 |
| Rückblick KW 48 | 24.11. | — | 17 (Stunden alt) |
| Hamburg | 19.11. | 254 | 319 |
| Giftstoffe | 18.11. | 282 | 284 |
| Obdachlosigkeit | 17.11. | 232 | 230 |
| Rückblick KW 46 | 17.11. | 693 | 694 |
| App Kora | 16.11. | 184 | 192 |
| Luchs | 15.11. | 18 | 31 |

Die Beobachtung aus Abschnitt 42 „seit 16.11. kein Kurzvideo unter 180"
**hält nicht**: Von den fünf neuen liegen drei unter 100, Eulen nach fünf
Tagen bei 2 — wie Vorlesemonitor (5) und Sierra Leone (6). Erneuerte
Anmeldung und fester Termin erklären die gute Phase also nicht. Nach dem
ersten Tag kommt weiter fast nichts dazu (Giftstoffe +2, Obdachlosigkeit ±0).

**Offen:** Warum einzelne Shorts praktisch null Aufrufe bekommen (Eulen,
Sierra Leone, Vorlesemonitor), während dasselbe Video auf TikTok normal
läuft. Hinweise in Studio zeigen bei Eulen nichts an.

**Klonstimme und KI-Kennzeichen (nachgesehen 25.11.):** Die Klonstimme baut der
Nachtlauf seit 17.11. 13:22 (`840a5c1`), das KI-Kennzeichen setzt jeder
YouTube-Upload seit 16.11. 20:42 (`c9912e1`). Abgeglichen mit Bauzeit der
Stimmspur und Upload-Zeitpunkt:

| Gruppe | Videos (YouTube-Aufrufe) | Median |
|---|---|---|
| alte Stimme, ohne Kennzeichen (Upload 11.–16.11.) | Usbekistan 29, Sierra Leone 6, Hirntumore 593, Mangroven 70, Luchs 31, App Kora 192 | 50 |
| alte Stimme, mit Kennzeichen (Upload 17.11.) | Obdachlosigkeit 230, Rückblick KW 46 694 | — |
| Klonstimme, mit Kennzeichen | Giftstoffe 284, Hamburg 319, Eulen 2, Grippe 97, Mikroplastik 25, Brauerei 169 (Solarstrom 50, einen Tag alt) | 133 |

Jedes Video mit Klonstimme trägt auch das Kennzeichen — die beiden lassen
sich mit diesen Daten nicht trennen. Die schwachen Werte gab es aber schon
vorher ohne beides (11.–16.11.). Auf TikTok laufen dieselben Klonstimmen-Videos
im gewohnten Band. Als Ursache für die Einbrüche auf YouTube ist das damit
**nicht belegt und eher unwahrscheinlich**; die Streuung ist bei allen
Gruppen gleich groß. Luchs und App Kora wurden 26 Minuten vor dem Commit
hochgeladen — ob sie das Kennzeichen tragen, ist nicht nachgesehen.

## 50. Mehr Wörter, und eine Pointe mit Gewicht (25.11.2026)

Anlass: Christian fand die Videos zu knapp und wollte einen Schlusssatz mit
mehr Pathos — langsamer oder stärker betont.

**Die Videos waren unbemerkt kürzer geworden.** Die lebhafte Referenz
(Abschnitt 45) spricht 2,68 statt 2,45 Wörter/s; 44 Wörter ergaben nur noch
rund 18 s. **Wortbudget jetzt 40 bis 54** (Prompt v23: acht bis neun Wörter
je Segment), rund 17 bis 22 s.

**Gemessen am Blauwal (Prompt v23, Klonstimme, 25.11.):** Der Schlusssatz war
der *schnellste* des Videos — 3,29 Wörter/s gegen 2,13 bis 2,56 bei den
anderen. Der Klon hetzt über den längsten Satz, genau dort, wo Gewicht hin
soll. Die Klonstimme kennt kein Tempo (`voice.speed` wirkungslos).

**Mittel für die Pointe:**

| Hebel | Wo | Stand |
|---|---|---|
| Pause davor | `voice.pause_before_punchline_ms` | seit 25.11. 1000 statt 700 ms |
| Harter Bildschnitt davor | `render.punchline_hard_cut` | an, schon da |
| Musik setzt zur Pointe aus | `audio.music_stops_at_punchline` | seit 25.11. an |
| **Pointe gedehnt sprechen** | `voice.pointe_tempo` (neu) | seit 25.11. 0,8 |
| **Text: feierlich statt laut** | Prompt v23, „Der Schluss hat Gewicht" | neu |

`voice.pointe_tempo` dehnt die fertige Aufnahme der Pointe mit ffmpeg
`atempo` (Tonhöhe bleibt), direkt nach dem Sprechen und vor dem Messen — die
Timecodes kommen weiter per ffprobe aus der echten Länge. Wirkt für Klon und
eigene Aufnahmen gleich.

Hörvergleich, dieselbe Aufnahme, gebaut wie ein echtes Video:

| Variante | Pointe | Video |
|---|---|---|
| A wie heute | 3,04 s, 3,29 W/s | 21,0 s |
| B Tempo 0,85 | 3,55 s, 2,82 W/s | 21,5 s |
| C Tempo 0,80, Pause 1,0 s | 3,77 s, 2,65 W/s | 22,0 s |
| D wie C, Musik setzt aus | 3,77 s, 2,65 W/s | 22,0 s |

Prompt v23 an einem unbekannten Artikel (Simbabwe): Schluss vorher „Die
Wächter sind die Nachbarn selbst.", jetzt „Die Herden wachsen, und die Löwen
bleiben im Land." Zwei Stellen gehen über den Artikel hinaus („die Dörfer
schossen zurück" — dort steht nur *Vergeltungstötung*; „Herden wachsen" für
„livestock are thriving"). Beim Blauwal übernahm das Modell den Bogen aus dem
Prompt-Beispiel fast wörtlich — der Wal taugt nicht mehr als Testartikel.

**Am 25.11.2026 erst Variante D gewählt, dann zurückgenommen:** Die
Dehnung klang Christian zu künstlich. Es bleiben 1,0 s Pause und die Musik,
die zur Pointe aussetzt; `voice.pointe_tempo` steht wieder auf 1,0.

### Der Pointen-Stil: eine eigene Referenz für den Schlusssatz

Statt zu dehnen, spricht der Klon die Pointe nach einer **zweiten Referenz**
— gebaut aus Christians eigenen Schlusssätzen. Der Klon ahmt Tempo und
Melodie seiner Referenz nach (Abschnitt 45).

**Gemessen an allen eigenen Pointen** (66 Projekte mit Aufnahmen, Rand nach
`zuschnitt.json`): Median 2,3 Wörter/s, die Stimme fällt im letzten Drittel
um 1,4 Halbtöne. Ausgewählt nach Rang aus Tempo (langsam) und Fall (stark),
jeder Schnipsel von `sw-qwen3-asr` zurückgelesen. Zwei Kandidaten fielen
raus, weil hinter dem Satz ein Wortrest steckte („…denn", „Auf!").

| Pointe | Tempo | Fall |
|---|---|---|
| Der Park sichert die Zukunft der Koalas. | 2,10 W/s | −5,4 Ht |
| Der Verbrennungsmotor verliert seine alte Mehrheit endgültig. | 2,08 | −3,3 |
| Hybrid-Flugzeuge bringen der Branche neuen Auftrieb. | 1,93 | −8,2 |
| Auf Augenhöhe verändert Technik das ganze Leben. | 2,41 | −8,1 |
| Gemeinsam kicken besiegt das schwere Übergewicht. | 2,15 | −7,2 |

`assets/stimme/referenz_pointe.wav`, 17,7 s (vorne knapp, hinten 0,35 s
Ausklang, je 0,4 s Pause), nicht im Git. Eingestellt über
`voice.klon_pointe_referenz` und `…_text`; `werkzeuge/stimmklon.py` nimmt
eine Referenz jetzt auch je Auftrag.

**Vier Schlusssätze, je mit beiden Referenzen (Seed 0):**

| Satz | bisher | Pointen-Stil | Fall bisher | Fall Pointen-Stil |
|---|---|---|---|---|
| Wal | 3,29 W/s | 3,05 W/s | +0,3 Ht | −3,4 Ht |
| Simbabwe | 3,88 | 3,63 | −3,4 | −5,0 |
| Karlsruhe | 3,95 | 2,50 | −8,0 | −3,5 |
| Pinguine (Beispielsatz) | 3,19 | 2,71 | −3,5 | −0,7 |

Langsamer in allen vier Fällen (7 bis 37 %), aber nicht so langsam wie
Christian selbst (2,3). Die Melodie ist gemischt — die Tonhöhenschätzung ist
grob, entschieden hat das Ohr: **Christian hat am 25.11.2026 nach dem
Hörvergleich (Wal-Videos E und F, drei Satzpaare) den Pointen-Stil
übernommen.**

**Offen:**
- Ein Seed, vier Sätze. Ob es über andere Seeds hält, ist nicht geprüft.
- Ob mehr Wörter die Wiedergabezeit kosten: an den nächsten Zahlen ablesen,
  getrennt nach `prompt_fassung` 22 und 23.

## 51. Zahlen vom 01.12.2026

Abgelesen in YouTube Studio und TikTok Studio (Zugang weiter nur
`youtube.upload`).

**YouTube: weniger, aber vor allem weil die Ausreißer fehlen.** Letzte 7 Tage
(24.–30.11.) 1.278 Aufrufe. Aus den beiden 28-Tage-Werten (9.198 bis 23.11.,
8.364 bis 30.11.) ergibt sich für die herausgefallene Woche 27.10.–02.11.
rund 2.100 — also gut ein Drittel weniger. 43,0 % angesehen statt
weggewischt (vorher 42,4 %), 90,8 % Shorts-Feed, 6,1 % Suche, +1 Abonnent
in sieben Tagen.

Median der Kurzvideos je Upload-Woche (nur Videos, die mindestens zwei Tage
alt sind):

| Woche | Kurzvideos (Aufrufe) | Median |
|---|---|---|
| 06.–09.11. | Nerzzucht 160, Elektroflugzeug 1.483, Limonaden 128, Midterms 898 | 529 |
| 11.–17.11. | Usbekistan 29, Sierra Leone 6, Hirntumore 594, Mangroven 70, Luchs 34, App Kora 192, Obdachlosigkeit 230 | 70 |
| 18.–24.11. | Giftstoffe 284, Hamburg 321, Eulen 2, Grippe 97, Mikroplastik 25, Brauerei 169, Solarstrom 67 | 97 |
| 25.–29.11. | Blauwale 332, Alzheimer-Pille 19, Säugling 668, Kaugummi 43, Virginia 24 | 43 |

Dazu KI-Erinnerungen (30.11.) 23. Der Rückgang seit Anfang November ist
deutlich, innerhalb der letzten drei Wochen ist er nicht sicher — die
Streuung (2 bis 668) ist größer als der Unterschied der Mediane.

**Rückblicke sind eingebrochen:** KW 45 (10.11.) 1.456, KW 46 (17.11.) 694,
dann 24.11. 38 und 30.11. 4 (Stunden alt). An den Hashtags liegt es nicht:
KW 45 trug wie die beiden neuen nur `#goodnews #gutenachrichten` im Titel.
Ursache offen. Die Rückblicke vom 26. und
29.11. sind gebaut, aber nicht hochgeladen: **Die YouTube-Anmeldung ist am
27.11. um 20:39 abgelaufen** (Sieben-Tage-Falle des Testmodus,
`docs/veroeffentlichen.md`), seitdem meldet der Autopilot „Anmeldung bei
YouTube ist abgelaufen". Die Kurzvideos bis 05.12. lagen schon geplant bei
YouTube und laufen weiter; danach geht nichts mehr hoch, bis neu verbunden
ist.

**TikTok: unverändert auf der Stufe.**

| Video | veröffentlicht | Aufrufe | Ø Wiedergabe | ganz gesehen | aufgehört bei |
|---|---|---|---|---|---|
| Blauwale | 25.11. | 706 | 6,59 s | 11,4 % | 0:02 |
| Alzheimer-Pille | 26.11. | 658 | 4,83 s | 5,6 % | 0:03 |
| Säugling | 27.11. | 714 | 3,22 s | 0,9 % | 0:01 |
| Kaugummi | 28.11. | 685 | 4,71 s | 4,6 % | 0:01 |
| Virginia | 29.11. | 671 | 6,23 s | 10,0 % | 0:01 |
| KI-Erinnerungen (mit Schnitt) | 30.11. | 672 | 3,73 s | 2,9 % | 0:01 |
| Rückblick (Luchs, Blauwale, Säugling) | 30.11. | 699 | 3,72 s | 5,7 % | 0:02 |

658–714 Aufrufe gegenüber 625–747 in der Woche davor. Ø Wiedergabe im Mittel
4,7 s (Vorwoche 5,5 s), im bisherigen Band. Säugling ist auf TikTok das
schwächste (0,9 % ganz gesehen) und auf YouTube das stärkste der Woche (668).

**Erster Schnitt (Abschnitt 42):** KI-Erinnerungen (gebaut 23.11.) ist das
erste veröffentlichte Kurzvideo mit dem Schnitt — 3,73 s, Abbruch bei 0:01.
Ein Video; Maßstab bleibt vier bis fünf.

**Rückblick vom 30.11. auf TikTok nur 13,6 s:** Das gepostete Video ist
wirklich so kurz (Länge im Player und in den Seitendaten 13 s) und zeigt nur
Einstieg und Platz 3 (Luchs). Hochgeladen wurde die richtige Datei:
`2026-11-22-rueckblick-kw47/short.mp4`, 63,2 s, 34 MB, ein Stück, als Entwurf
am 30.11. um 08:00 — derselbe Weg wie beim Rückblick vom 24.11., der mit
0:51 richtig ankam. Gekürzt wurde also zwischen Posteingang und Posten
(20:15) in der TikTok-App; wodurch (Zuschneiden, Sound gewählt), ist offen.
Folge: Der Beitrag liegt unter 60 s und zählt nicht für die Vergütung, und
seine Werte (3,72 s, 5,7 %) taugen nicht als Rückblick-Messung.

**Nachtrag 01.12.: Wo die Woche verloren geht.** „Angesehen statt
weggewischt" je YouTube-Short seit Veröffentlichung:

| Short | Aufrufe | angesehen | erster Satz |
|---|---|---|---|
| Säugling | 675 | 25,8 % | „110 Anfälle täglich bei einem Säugling." |
| Blauwale | 332 | 32,1 % | „Die Blauwal-Population ist um 1000 Prozent gestiegen." |
| Kaugummi | 43 | 14,9 % | „Ein Kaugummi senkt HPV-Werte um bis zu 93 Prozent." |
| Rückblick 24.11. | 38 | 44,4 % | — |
| Virginia | 24 | 50,0 % | „In Virginia endet ein lebenslanges Wahlverbot." |
| KI-Erinnerungen | 23 | 8,7 % | „KI macht verlorene Erinnerungen wieder sichtbar." |
| Alzheimer-Pille | 19 | 25,0 % | „Eine Pille kann den kognitiven Verfall …" |

Zwei von sechs Kurzvideos kamen über die erste Testgruppe von rund 20–50
Zuschauern hinaus — so wie in den beiden Wochen davor (zwei bis drei von
sieben). Wer hängen bleibt, hatte fast immer einen schwachen Anteil
„angesehen" (9–25 %); Virginia (50 % bei 24 Aufrufen) und der Rückblick
(44 % bei 38) passen nicht dazu — bei so wenigen Zuschauern ist der Anteil
kaum belastbar. Ein Muster bei den ersten Sätzen ist nicht zu sehen: Auch
Mikroplastik („98 Prozent …", 25) und Eulen („35.000 Gophers …", 2) hatten
eine Zahl vorn.

Alle Kurzvideos der Woche sind noch **Prompt v21, ohne Pointen-Referenz,
ohne den ersten Schnitt** (außer KI-Erinnerungen). Auch die bis 05.12. eingeplanten
fünf sind v21 (mit Schnitt). Prompt v22/v23 und die Pointe (Abschnitte 44,
50) erreichen YouTube frühestens ab 06.12. — und nur mit gültiger
YouTube-Anmeldung.

## 52. Zahlen vom 11.12.2026, Zahlen per API, feste Beobachtung

**Datenlage.** Die YouTube-Anmeldung hat seit 01.12. die Leserechte
(`youtube.readonly`, `yt-analytics.readonly`), ist aber am **08.12. um
13:22 abgelaufen** (Sieben-Tage-Falle). Damit gehen weder Uploads noch
Zahlen über die API, bis neu verbunden ist. Die Zahlen unten sind deshalb die
öffentlichen Aufrufe von Kanalseite und TikTok-Profil, ohne Wiedergabedauer.
TikTok liefert über die eigene App keine Zahlen (nur `video.upload`); die
Display-API (`video.list`) bräuchte eine neue Prüfung, und auch sie nennt
nur Aufrufe und Likes, nicht Ø Wiedergabe.

**Neu: `shorts zahlen`** (`zahlen.py`). Holt alle öffentlichen Videos des
Kanals über die Data API (Aufrufe, Likes, Kommentare, Länge) und je Video
Ø Wiedergabe, Ø gesehen, Abonnenten aus der Analytics-API, ordnet sie über
die `video_id` den Projekten und ihrer Prompt-Fassung zu, speichert eine
Momentaufnahme unter `output/zahlen/` und zeigt den Median je Fassung (nur
Kurzvideos, mindestens zwei Tage online). Nach dem Neu-Verbinden am 11.12.
gegen die echte API gelaufen: 98 öffentliche Videos, alle Kennzahlen kommen,
auch `engagedViews`. Erster Stand: ohne Fassungsangabe (bis Anfang November)
64 Kurzvideos, Median 176 Aufrufe; v21 21 Kurzvideos, Median 43. Die Videos
mit mehr als 200 Aufrufen sind im Median 31 s lang, die unter 50 nur 20 s —
das fällt aber mit der Zeit zusammen (die langen sind die alten) und ist
damit kein Beleg für längere Videos. „Angesehen statt
weggewischt" gibt es per API nicht, das bleibt Studio.

**Feste Beobachtung:** Aufgabe „SmileScroll: Zahlen beobachten" in der
Claude-App, Mo und Do 10:30. Sie ruft `shorts zahlen`, liest das
TikTok-Profil, vergleicht mit der vorigen Momentaufnahme, prüft den
Nachschub und schreibt `output/zahlen/bericht-<Datum>.md`. Sie ändert
nichts, sie schlägt nur vor.

**YouTube (öffentliche Aufrufe, 11.12.):** 25 Abonnenten, unverändert seit
25.11. Median der Kurzvideos je Upload-Woche, fortgeschrieben aus
Abschnitt 51:

| Woche | Median | Spanne |
|---|---|---|
| 06.–09.11. | 529 | 128–1.483 |
| 11.–17.11. | 70 | 6–594 |
| 18.–24.11. | 97 | 2–329 |
| 25.–29.11. | 43 | 19–674 |
| 30.11.–10.12. (11 Videos) | 33 | 3–272 |

Darüber liegen nur noch Mobile Notaufnahme (272) und Rothbury Estate (244),
Wohnen ohne Heizung (115). Der Rückgang hält an.

**Rückblicke auf YouTube sind praktisch tot:** KW 45 1.456, KW 46 694, seit
24.11. (dreimal je Woche, Abschnitt 48) 38, 16, 5, 11, 5, 58. Alle tragen
denselben Titel „3 gute Nachrichten der Woche". Zeitlich fällt der Einbruch
mit dem Wechsel auf drei je Woche zusammen; ob YouTube die gleich
betitelten, aus schon gezeigten Clips gebauten Videos als Wiederholung
wertet, ist eine Vermutung, nicht belegt.

**TikTok (öffentliches Profil, 11.12.):** 40 Follower, 864 Likes. Jedes der
48 Videos liegt zwischen 626 und 790 Aufrufen, einziger Ausreißer der
Rückblick vom 19.11. (393). Median der zehn neuesten 676, der zehn ältesten
758. Kein Video kommt über die erste Testgruppe hinaus — Thema, Länge,
Rückblick oder nicht, Prompt-Fassung: alles dieselbe Stufe. Was die Stufe
entscheidet, ist die Bindung in den ersten Sekunden: Ø Wiedergabe lag in
den Abschnitten 49 und 51 bei 3,2–6,7 s, Abbruch meist bei 0:01–0:02.

**Erste Sekunden angesehen** (Lenacapavir, v23, Bilder bei 0 / 0,8 / 1,6 /
3 s): Ein gezeichnetes Standbild mit langsamem Zoom, oben die Tafel
„5.000 Frauen. Null HIV.", gesprochen „Die HIV-Spritze kostet in den USA
28.000 Dollar, doch nun nur noch 40 Dollar." Der erste Schnitt nach 1,5 s
ist ein Bildausschnitt desselben Motivs, kein neues Bild. In der ersten
Sekunde bewegt sich also fast nichts, und Tafel und Satz erzählen zwei
verschiedene Zahlen.

**Nachschub ist das dringendste Problem.** Seit 29.11. ist kein neues
Kurzvideo fertig geworden: Die fünf Skripte vom 02.12. warten auf Freigabe,
die Themensuche vom 06.12. lief, aber der Sprachmodell-Server antwortete
nicht (600-s-Zeitgrenzen), die vom 09.12. fand kein Netz. Nachgeholt am
11.12. von Hand über die Oberfläche. Die eingeplanten YouTube-Videos reichen
noch einige Tage; danach steht der Kanal, und der Rückblick vom 10.12.
fiel mangels Kurzvideos aus.

**Maßstab bleibt:** v23 (Pointe, Abschnitt 50) ist auf YouTube erst mit
einem Video draußen (Wolbachia, 3 Aufrufe). Vor der nächsten Prompt-Änderung
vier bis fünf v23-Videos abwarten, sonst lassen sich die Fassungen nicht
mehr trennen.

## 53. Prompt v24 „Der rote Faden", ein YouTube-Rückblick je Woche, sw-coder-low (11.12.2026)

**Anlass:** Christian fand die Texte in den Videos „oft zu unübersichtlich"
und wollte im Prompt verankert haben, dass jedes Video eine durchgehende
Geschichte erzählt. Die v23-Skripte vom 02.12. zeigen, woran es lag: sie
springen von Zahl zu Zahl (Lenacapavir: 28.000 Dollar, Sambia, zwei
Spritzen, 5.000 Frauen, 2028, Stigma), schreiben Stichworte statt Sätze
(„280.000 Bäume. 40 Jahre.") und setzen auf die Tafel eine andere Zahl als
in den Hook. Getrieben war das von drei v20–v23-Regeln: jedes Segment eine
*neue Tatsache*, Zahlen auf Segmente verteilen, die Tafel ergänzt den Hook.

**v24** (Systemprompt und Handbetrieb gleich): neuer Abschnitt „Der rote
Faden" vor dem Spannungsbogen. Ein Nacherzähl-Satz zuerst (wer, wo, was,
gegen welchen Gegner); eine Frage, eine Hauptfigur mit durchgehend gleichem
Namen, eine Hauptzahl (gern Vorher/Nachher) und höchstens zwei Zahlen dazu,
nie zwei in einem Satz; jeder Satz hängt am vorigen; ganze Sätze. „Neue
Tatsache" wird zu „einen Schritt weiter". Die Tafel nennt nur die Hauptzahl.
Neue Prüfregel 19 (Handbetrieb 20).

**Probe an drei Artikeln** — Tschadsee mit sw-coder-low, vorher/nachher:

| v23 | v24 |
|---|---|
| Lake Chad: 90 Prozent weniger, dann mehr als verdoppeltes Volumen. | Der Tschadsee war fast weg – jetzt wächst er wieder. |
| Jahrelang war er das weltweite Symbol der Klimakrise. | 90 Prozent seiner Fläche fehlten bis in die Neunziger. |
| Doch seit 2000 stieg der Regen im Sahel an. | Dann gab es in der Sahel wieder mehr Regen. |
| Heute: 8300 Quadratkilometer. | In 25 Jahren: verdoppelt. |
| 30 Millionen Menschen in sechs Ländern trinken aus ihm. | Seitdem haben 30 Millionen Menschen im Becken Wasser. |
| Lake Chad, den man abgeschrieben hatte, ist wieder Lebensader. | Der Tschadsee ist heute fast so groß wie Yellowstone. |

Ein Name durch, eine Richtung, ganze Sätze. Bei Lenacapavir wurde der Faden
klarer (Preis → Lieferung → Wirkung → Studie), aber die Tafel „Studie:
keine" ist unbrauchbar und der Schluss schwach — vor Freigabe lesen bleibt
nötig. Wirkung auf die Zahlen noch nicht gemessen.

**sw-coder-medium bricht seit dem 11.12. morgens ab:** Von fünf Skripten der
nachgeholten Themensuche (noch v23) endeten vier bei 32.000 Tokens im Denken,
mit v24 alle drei Proben ebenso. Der Prompt ist es also nicht; am 02.12.
lief derselbe Weg noch. `llm.skript_modell` steht deshalb auf
**sw-coder-low**, das v24 in normaler Zeit schreibt. Zurück auf medium, wenn
`shorts llm-test` und ein Probeskript wieder durchgehen.

**Rückblicke** (Christian: „minimieren", auf TikTok bringen sie aber
Follower): neu `upload.youtube_rueckblick_tage: ["So"]`. Auf YouTube geht nur
noch der Rückblick, der sonntags angelegt wurde; die von Di und Do gehen nur
als TikTok-Entwurf raus, ohne auf einen YouTube-Termin zu warten
(`autopilot.nicht_auf_youtube`). Der Titel ist noch immer derselbe — falls
der Sonntags-Rückblick weiter einbricht, ist das der nächste Hebel.

**Nachtrag 11.12.: Woran die Abbrüche liegen.** Nicht am Server — Christian
hatte recht, alle Modelle laufen dort. `costs.jsonl` zeigt den Verbrauch je
Skript: sw-gemma (bis 22.11.) 650–970 Tokens, sw-coder-medium seit 25.11.
14.500–27.900, also schon immer knapp unter der Grenze von 32.000. Am 11.12.
lagen die Artikel länger (bis 2.206 Wörter), und mehrere Läufe dachten bis
zur Grenze — medium wie low. Mit 60.000 Tokens schrieb medium den
Ruanda-Artikel, beim Tiger-Artikel dachte es auch bis 60.000 ohne Ende:
Einzelne Läufe kommen aus dem Denken nicht heraus. Derselbe Artikel ging
beim nächsten Anlauf jedes Mal durch. Deshalb ist eine abgeschnittene
Antwort jetzt `AbgeschnittenError` und wird wie eine leere Antwort bis zu
dreimal neu versucht. Die Grenze bleibt 32.000 (jeder Fehlversuch kostet
sonst noch länger). Zurück auf medium ist damit wieder möglich.

**Nachtrag 11.12.: sw-coder-xhigh.** Christian: hinter den sw-coder-Modellen
steckt Qwen4; eine Stufe „high" gibt es für unseren Schlüssel nicht
(„not available for this API key"). Verglichen an Tschadsee, Tiger und
HIV-Spritze, alle v24:

| Weg | fertig | Tokens je Anlauf | Zeit je Anlauf |
|---|---|---|---|
| medium + `reasoning_effort: high`, Grenze 32.000 | 1 von 3 | 22.600, sonst dreimal 32.000 | 2–3 min |
| xhigh, Grenze 100.000 | 3 von 3 | 34.000–100.000 | 3–8 min |

Die xhigh-Skripte waren die klarsten; bei der HIV-Spritze passten Tafel
(„40 statt 28.000") und erster Satz erstmals zusammen. Auf Christians
Wunsch Stufe 2 seitdem mit **sw-coder-xhigh**, 100.000 Tokens, 900 s
Zeitgrenze; die zwölf nicht freigegebenen Skripte neu geschrieben, die
Fassung davor je Projekt unter `alt-vor-xhigh/`.

## 54. Projekte ohne Skript nicht mehr unter „Freigeben" (16.12.2026)

**Befund.** Auf „Heute" standen unter „Skript lesen und freigeben" Einträge
mit blossem Ordnernamen und nichts zum Freigeben. Ursache: Die Startseite
ordnete jedes nicht freigegebene Projekt dort ein, auch wenn Stufe 2 nie ein
Skript abgelegt hatte. Das passiert, wenn die Themensuche einen Artikel
holt, das Projekt anlegt und das Skript dann scheitert (Sprachmodell nicht
erreichbar, Zeitüberschreitung, drei Fehlversuche) — das Projekt bleibt
absichtlich liegen —, oder wenn der Dienst während der gut drei Minuten
Skriptschreiben neu startet. Den Grund sah man nirgends: Er stand nur in der
Meldung des Hintergrundlaufs, die im Speicher lebt. Und der im Code
versprochene „zweite Versuch auf der Projektseite" hatte keinen Knopf.

**Jetzt.**
- Eigene Gruppe `ohne_skript` (`web/app.py::_gruppe`), auf „Heute" als
  Abschnitt „Skript fehlt" mit Artikeltitel, Grund, Knopf „Neu schreiben"
  und Papierkorb.
- `stages/script.py::fuer_projekt` vermerkt den Grund in
  `notes["skript_fehler"]` und löscht ihn beim Erfolg.
- Neue Route `POST /projekt/{name}/skript/schreiben`; die Projektseite zeigt
  ohne Skript einen Hinweis mit demselben Knopf.
- `Project._write_model` schreibt jetzt erst in eine Zwischendatei und
  benennt dann um. Vorher konnte die Oberfläche eine halb geschriebene
  `state.json` lesen, während ein Hintergrundlauf schrieb (im Test
  aufgefallen).

Vorhandene leere Projekte landen von selbst im neuen Abschnitt; einen Grund
zeigen sie nicht, weil er damals nicht vermerkt wurde.

## 55. Durchgang mit dem YouTube-Skill (22.12.2026)

Anlass: Christian wollte SmileScroll mit allen 14 Teilen des Skills
`/youtube` (PR 2, Dritthersteller) optimiert haben. Ausgewertet sind die
Zahlen aus den Abschnitten 11 bis 52; neuere lagen nicht vor.

**Was die eigenen Zahlen zum Rat des Skills sagen:**

- *„KI-Stimme kostet 70 Prozent Bindung"* — bei uns nicht zu sehen. TikTok,
  Ø Wiedergabe im Median: eigene Stimme 4,97 s (7 Kurzvideos, Abschnitt 42),
  Klonstimme 4,83 s (13 Kurzvideos, Abschnitte 42, 49, 51). Nicht
  herausgerechnet: Thema und Zeitraum.
- *„Angesehen statt weggewischt entscheidet"* — nur zum Teil. Über alle 20
  Shorts aus Abschnitt 42 kein Zusammenhang mit den Aufrufen (Spearman −0,22),
  unter den 12 mit mindestens 100 Aufrufen schon (+0,62). Kleine Stichprobe,
  und die Auswahl nach Aufrufen kann den Wert verzerren.
- *1 bis 3 Shorts am Tag* — nicht übernommen. Die Rückblicke brachen ein, als
  es mehr wurden (Abschnitt 52), und YouTubes Regel gegen massenhaft
  hergestellte Inhalte nennt Bilderfolgen und Vorlagen ausdrücklich.

**Geändert:**

- **Sprache beim Upload.** `defaultLanguage` und `defaultAudioLanguage` kommen
  aus `channel.language`. Bisher fehlte beides, YouTube musste raten. Laut
  Dokumentation sind die Felder nicht „output only"; gegen die echte API noch
  nicht gelaufen.
- **Eigener Titel je Rückblick** (`rueckblick.upload_titel`): „Taucher bergen
  Geisternetze – 3 gute Nachrichten der Woche". Vorn steht die Nachricht, die
  im Video zuerst läuft, nicht Platz 1. Der Satz im ersten Bild bleibt. Das
  ist der „nächste Hebel" aus Abschnitt 53. Gilt für neu angelegte.
- **`shorts zahlen`** zeigt je Video „geblieben" (Engaged Views je Aufruf) und
  je Prompt-Fassung den Median davon und wie viele unter 100 Aufrufen blieben.
  Ein Ersatz für „angesehen statt weggewischt", nicht derselbe Wert.

**Absichtlich nicht geändert:** der Skript-Prompt und der Schnitt. v24 ist noch
nicht gemessen; eine weitere Änderung ließe sich nicht mehr zuordnen.

**Danach, einzeln und in dieser Reihenfolge**, je vier bis fünf Videos:
1. Erster Schnitt früher: `render.erster_schnitt_s` von 1,5 auf 0,8. Die
   meisten hören bei 0:01 bis 0:02 auf, der Schnitt kommt oft zu spät.
2. In den ersten Sekunden nur ein Text: kein Untertitel, solange die Tafel
   steht (Abschnitt 42 nennt die zwei gleichzeitigen Texte als Auffälligkeit).
   Dafür fehlt noch ein Schalter.

### Zweiter Durchgang mit den Zahlen vom Mac (22.12.2026, abends)

**Fehler gefunden: Textänderung löscht die Tafel.** Wer beim Freigeben in der
Oberfläche einen Satz änderte, verlor `thumbnail_text`, `thumbnail_prompt`,
`ranking_titel` und `prompt_fassung`: `web/app.py::_texte_uebernehmen` baute
das Skript neu, statt es zu kopieren. Auf der Tafel im ersten Bild stand dann
der Titel. Betroffen: NRW-Kitajahr, Brustkrebs São Paulo, Spirulina; vermutlich
auch Kosovo, Murmeltier und Koala. Derselbe Fehler war in `read_markdown_edits` schon
behoben, in der Oberfläche nicht.

**Außerdem in Stufe 2:**
- Lässt das Modell `thumbnail_text` oder `ranking_titel` aus (Tattoos,
  Weihnachtslichter, Yurok), wird neu versucht. Fehlt das Feld auch im dritten
  Anlauf, wird das Skript trotzdem übernommen.
- Schreibt das Modell in Ersatzschreibung (Ruanda: „fuer", „zurueck"), werden
  die Umlaute ergänzt. Nur bei eindeutigen Formen, sonst würde aus „Venezuela"
  ein „Venezüla".

**Zahlen** (YouTube 21.12.2026, 95 Kurzvideos bis 18.12., Median der Aufrufe):
- ab 25 s Länge 219,5 (42 Videos), darunter 108 (53). Nur Oktober: 238 (18)
  gegen 142 (8). Länge und Zeitraum sind nicht getrennt.
- seit 1.11.: Themen aus Deutschland 129 (11), übrige 68 (35). Von Hand
  zugeordnet; alle Ausreißer über 500 stammen aus der zweiten Gruppe.
- „Geblieben" erklärt die Aufrufe nicht: 31,6 % bei Videos ab 100 Aufrufen,
  36,1 % bei denen darunter.

**Vergleich mit anderen Kanälen** (YouTube, 22.12.2026): AliTube (4.130
Abonnenten, deutsch) nennt im Wochenrückblick zuerst eine Nachricht,
„Rekordstrafe für TikTok + 4 gute Nachrichten der Woche", und liegt bei 227
bis 1.427 Aufrufen. @Good__News (556.000, englisch) veröffentlicht fast nur
Listen mit fünf bis sechs Nachrichten. TikTok ließ sich nicht vergleichen.

**Offen:** Die Themensuche erkennt dieselbe Meldung aus zwei Quellen nicht
(Feinstaub lief zweimal).

### Konkurrenz genauer angesehen (23.12.2026)

YouTube-Shorts, Median der Aufrufe der letzten Videos, abgelesen auf den
Kanalseiten: Gutes vom Tag 832 (16 Videos, 12 Abonnenten), Konstantin Gritzner
758 (7), AliTube-Rückblicke 374 (6), SmileScroll 106 (16), Weltlichter 73 (16),
Endlich gute Nachrichten 35 (10), Gute Nachrichten direkt 6 (16).

Bester Vergleich, weil dieselbe Nachricht (Wildtierbrücke): „die kein Mensch
benutzen soll" 1.097 Aufrufe, „Die größte Wildtierbrücke der Welt ist offen"
27. Beide sind animiert und 45 s lang; Bewegung und Länge allein reichen also
nicht. Die Gründe sind Vermutungen, die Bindung fremder Kanäle ist nicht
sichtbar.

**Kandidaten, noch nicht umgesetzt:** Hook ohne Vorwissen und mit Vergleich aus
dem Alltag, keine unerklärten Fremdnamen (nächste Prompt-Fassung, nach der
Messung von v24); Rückblick reißt Platz 1 im ersten Satz an; kein Untertitel,
solange die Tafel steht; Bewegung im ersten Bild.

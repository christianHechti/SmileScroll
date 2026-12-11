"""Die eigene Stimme klonen -- laeuft in einem eigenen Python, nicht im Projekt.

Aufgerufen von goodnews_shorts.tts.klon. Qwen3-TTS rechnet ueber mlx-audio,
das mlx, transformers und einiges mehr mitbringt. Statt das ins Projekt zu
holen, laeuft dieses Skript mit einem getrennten Interpreter
(voice.klon_python) und bleibt fuer alle Segmente eines Laufs geladen.

    python stimmklon.py <modell> <referenz.wav> <referenztext> <sprache> <seed> [<temperatur>]

Fehlt die Temperatur oder ist sie leer, gilt der Wert des Modells.

Protokoll: je Zeile auf stdin ein JSON-Auftrag {"text": ..., "ziel": ...},
optional mit "referenz" und "referenz_text" -- eine andere Aufnahme fuer
diesen einen Satz (die Pointe spricht nach eigener Vorlage),
je Zeile auf stdout eine Antwort {"ok": true, "dauer_s": ...} oder
{"ok": false, "fehler": ...}. Die erste Zeile auf stdout meldet {"bereit": true},
sobald das Modell geladen ist. Alles andere -- Ladebalken, Warnungen -- geht
nach stderr, damit es das Protokoll nicht zerschiesst.
"""

import json
import sys


def main() -> None:
    modell, referenz, referenztext, sprache, seed = sys.argv[1:6]
    seed = int(seed)
    temperatur = float(sys.argv[6]) if len(sys.argv) > 6 and sys.argv[6] else None

    # mlx-audio schreibt beim Laden auf stdout. Das Protokoll bekommt den
    # echten Kanal, alles andere landet auf stderr.
    antwort = sys.stdout
    sys.stdout = sys.stderr

    def melden(daten: dict) -> None:
        antwort.write(json.dumps(daten, ensure_ascii=False) + "\n")
        antwort.flush()

    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from mlx_audio.tts.utils import load_model

    m = load_model(modell)
    melden({"bereit": True, "sprachen": m.get_supported_languages()})

    for zeile in sys.stdin:
        if not zeile.strip():
            continue
        try:
            auftrag = json.loads(zeile)
            # Gleicher Text, gleicher Seed, gleiche Aufnahme: ein Neubau des
            # Videos soll nicht ploetzlich anders klingen.
            mx.random.seed(seed)
            teile = [
                np.array(r.audio)
                for r in m.generate(
                    text=auftrag["text"],
                    ref_audio=auftrag.get("referenz") or referenz,
                    ref_text=auftrag.get("referenz_text") or referenztext,
                    lang_code=sprache,
                    temperature=temperatur,
                )
            ]
            if not teile:
                raise RuntimeError("Das Modell hat kein Audio geliefert.")
            audio = np.concatenate(teile)
            sf.write(auftrag["ziel"], audio, m.sample_rate)
            melden({"ok": True, "dauer_s": round(len(audio) / m.sample_rate, 3)})
        except Exception as exc:  # noqa: BLE001 -- jeder Fehler geht als Antwort zurueck
            melden({"ok": False, "fehler": f"{type(exc).__name__}: {exc}"})


if __name__ == "__main__":
    main()

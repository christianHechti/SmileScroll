"""Haende ohne Koerper finden -- laeuft im Python von ComfyUI, nicht im Projekt.

Aufgerufen von goodnews_shorts.bildpruefung. Die Erkennung braucht torch und
ultralytics; beides bringt ComfyUI (Impact-Pack) schon mit, das Projekt
nicht. Statt torch ein zweites Mal zu installieren, laeuft dieses Skript mit
dem Interpreter von ComfyUI und gibt sein Ergebnis als JSON aus.

    python haende.py <handmodell> <personenmodell> <schwelle> <bild>

Ausgabe: {"personen": n, "haende": n, "lose": [Konfidenz, ...]}
"""

import json
import sys

from ultralytics import YOLO

# Wie weit eine Hand ueber den Kasten der Person hinausragen darf -- ein
# ausgestreckter Arm endet oft knapp ausserhalb.
RAND = 0.15


def innen(hand, personen) -> bool:
    x0, y0, x1, y1 = hand
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for a, b, c, d in personen:
        w, h = c - a, d - b
        if a - RAND * w <= cx <= c + RAND * w and b - RAND * h <= cy <= d + RAND * h:
            return True
    return False


def main() -> None:
    handmodell, personenmodell, schwelle, bild = sys.argv[1:5]
    schwelle = float(schwelle)
    personen = [
        b.xyxy[0].tolist()
        for b in YOLO(personenmodell)(bild, verbose=False, conf=0.3, classes=[0])[0].boxes
    ]
    haende = [
        (b.xyxy[0].tolist(), float(b.conf))
        for b in YOLO(handmodell)(bild, verbose=False, conf=schwelle)[0].boxes
    ]
    lose = [round(k, 2) for h, k in haende if not innen(h, personen)]
    print(json.dumps({"personen": len(personen), "haende": len(haende), "lose": lose}))


if __name__ == "__main__":
    main()

"""Planches de contrôle : aperçus de poses (contour IGN sur le plan) assemblés en grille.

    python planche_controle.py sortie_ta_doubs/reprise.csv --statut calé --colonnes 3 --lignes 2
"""
import argparse
import csv
from pathlib import Path

import cv2
import numpy as np


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--statut", default="calé", help="statuts séparés par des virgules")
    ap.add_argument("--colonnes", type=int, default=3)
    ap.add_argument("--lignes", type=int, default=2)
    ap.add_argument("--largeur", type=int, default=640)
    ap.add_argument("--max-ecart", type=float, default=9)
    args = ap.parse_args()
    base = Path(args.csv).parent
    rows = [r for r in csv.DictReader(open(args.csv, encoding="utf-8"))
            if r["statut"] in args.statut.split(",") and r.get("apercu") and float(r["ecart_2e"] or 0) <= args.max_ecart]
    rows.sort(key=lambda r: float(r["ecart_2e"] or 0))
    W, H = args.largeur, int(args.largeur * 0.8)
    n = args.colonnes * args.lignes
    (base / "planches").mkdir(exist_ok=True)
    for f in (base / "planches").glob(f"{Path(args.csv).stem}_*.jpg"):
        f.unlink()
    for i in range(0, len(rows), n):
        grille = np.full((H * args.lignes, W * args.colonnes, 3), 255, np.uint8)
        for j, r in enumerate(rows[i:i + n]):
            im = cv2.imdecode(np.fromfile(str(base / r["apercu"]), dtype=np.uint8), cv2.IMREAD_COLOR)
            k = min(W / im.shape[1], H / im.shape[0])
            im = cv2.resize(im, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)[:H, :W]
            y, x = j // args.colonnes * H, j % args.colonnes * W
            grille[y:y + im.shape[0], x:x + im.shape[1]] = im
        cv2.imwrite(str(base / "planches" / f"{Path(args.csv).stem}_{i // n:02d}.jpg"), grille, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(len(rows), "plans,", (len(rows) + n - 1) // n, "planches")


if __name__ == "__main__":
    main()

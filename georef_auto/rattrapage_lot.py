"""Deuxième passe sur les échecs d'un lot de lot_aveugle.py (Ain).

- « à vérifier » / « aucune pose » : seules les grandes échelles sont essayées. Un petit contour
  au 1/20 000 se pose à peu près partout et masque la bonne pose d'un TA au 1/5 000 ;
- ancienne commune absente des feuilles du Parcellaire Express : contour de la commune qui l'a
  absorbée (la pose peut être juste, le masque est alors trop grand).

    python rattrapage_lot.py --dept 01 --lot sortie_lot_01/lot_01.csv --dpi 200 --denominateurs 4000,5000

Sortie : rattrapage/<lot>_rattrapage.csv, à côté du lot (toutes les lignes rejouées, colonne « contour ») et son dossier
d'aperçus ; le lot d'origine n'est pas modifié. Les poses gagnées sont à contrôler à l'œil.
"""
import argparse
import collections
import csv
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import cv2

from contours_ign import Contours
from lot_aveugle import COLS, traiter_un

HERE = Path(__file__).resolve().parent
CATALOGUE = ("insee", "commune", "cote", "image_url", "manifeste", "canvas")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dept", required=True)
    ap.add_argument("--lot", required=True)
    ap.add_argument("--dpi", type=float, default=200)
    ap.add_argument("--denominateurs", default="4000,5000")
    ap.add_argument("--tous-denominateurs", default="4000,5000,8000,10000,16000,20000",
                    help="échelles pour les communes sans contour d'époque, jamais essayées")
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    lot = Path(a.lot)
    out = lot.parent / "rattrapage"
    (out / "apercus").mkdir(parents=True, exist_ok=True)
    src = Contours("pci", HERE / "sortie_chanfrein/cache_contours")
    taches = []
    for r in csv.DictReader(open(lot, encoding="utf-8")):
        d = {k: r[k] for k in CATALOGUE if r.get(k)}
        denoms, contour = a.denominateurs, "ancienne"
        if "LookupError" in r["statut"]:
            h = src.heritiere(d["insee"])
            if not h:
                print(d["commune"], ": pas de commune héritière connue", flush=True)
                continue
            contour, d["insee"], denoms = f"héritière de {d['insee']}", h, a.tous_denominateurs
        elif r["statut"] not in ("à vérifier", "aucune pose"):
            continue
        args = argparse.Namespace(dept=a.dept, contours="pci", denominateurs=denoms, sans_insee=False,
                                  contour_actuel=False, dpi=a.dpi, relance=True, pas_angle=2.0,
                                  diam_min=0.10, saturation=0.3, debord=0.1)
        taches.append((d, args, contour))
    print(len(taches), "plans à rejouer", flush=True)
    rows = []
    with ProcessPoolExecutor(a.jobs, initializer=cv2.setNumThreads, initargs=(2,)) as ex:
        futurs = {ex.submit(traiter_un, d, args, out): contour for d, args, contour in taches}
        for f in as_completed(futurs):
            rows.append(dict(f.result(), contour=futurs[f]))
            with open(out / f"{lot.stem}_rattrapage.csv", "w", newline="", encoding="utf-8") as g:
                wr = csv.DictWriter(g, COLS + ["contour"], extrasaction="ignore")
                wr.writeheader()
                wr.writerows(rows)
    print(collections.Counter(r["statut"] for r in rows))


if __name__ == "__main__":
    main()

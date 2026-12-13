"""Doubs : reprise des cotes sans TA calé dans ta_doubs.csv (INSEE non résolu, TA non trouvé, erreurs).

Par rapport à trouver_ta_doubs.py :
- nom ancien résolu par le COG depuis 1943 (contours_ign.resoudre_nom) ; homonymes départagés par
  la cote (3P<n> suit l'ordre des codes INSEE : n = code + 1, à quelques unités près) ;
- contour de l'ancienne commune (« a25123 »), sinon celui de la commune qui l'a absorbée ;
- toutes les pages sont essayées, sauf pose très nette (écart >= 0,25) ; la meilleure est gardée ;
- échelles élargies (×0,8–×1,25) sur les deux pages les plus plausibles si rien n'est calé.

    python reprise_ta_doubs.py --workers 8            # tout le reliquat (reprise possible)
    python reprise_ta_doubs.py --cotes 3P125,3P10
    python reprise_ta_doubs.py --echelles 2500,5000   # « à vérifier » : grandes échelles seules

Sortie : sortie_ta_doubs/reprise.csv (mêmes colonnes que ta_doubs.csv + « contour ») et
sortie_ta_doubs/reprise/apercus/.
"""
import argparse
import collections
import csv
import json
import time
from multiprocessing import Pool
from pathlib import Path
from urllib.parse import quote

import cv2
import numpy as np

from communs import fetch_image
from contours_ign import Contours, resoudre_nom
from lot_aveugle import WORKER, apercu, largeur_pleine
from recalage_chanfrein import recaler_image
from trouver_ta_doubs import COLS, DENOMS, DPI, cotes_doubs, densite

HERE = Path(__file__).resolve().parent
OUT = HERE / "sortie_ta_doubs"
NET = 0.25                                   # écart au-delà duquel on n'essaie pas les autres pages
# noms du catalogue que resoudre_nom ne trouve pas (code COG vérifié par le rang de la cote)
A_LA_MAIN = {"3P82": "25081",                # Boulois (Le) et Essarts-Cuenot -> Le Boulois
             "3P140": "25139",               # Chaux-de-Gilley (La) -> La Chaux
             "3P387": "25386",               # Montancy-Brémoncourt -> Montancy
             "3P462": "25461"}               # Pompierre-sur-le-Doubs -> Pompierre-sur-Doubs


def code_ancien(cote, nom, index):
    """(code, libellé) de la commune d'époque, ou None."""
    par_code = {c: n for v in index.values() for c, n in v}
    if cote in A_LA_MAIN:
        return A_LA_MAIN[cote], par_code[A_LA_MAIN[cote]]
    hits = resoudre_nom(nom, index)
    rang = 25000 + int(cote[2:]) - 1
    if int(cote[2:]) <= 632:                 # au-delà, les cotes ne suivent plus les codes
        hits = sorted((h for h in hits if abs(int(h[0]) - rang) <= 4), key=lambda h: abs(int(h[0]) - rang))[:1]
    return hits[0] if len(hits) == 1 else None


def contour_epoque(src, code):
    """(code de contour utilisable, anneaux) : ancienne commune, sinon son héritière actuelle."""
    try:
        return code, src.contour("a" + code)
    except LookupError:
        h = src.heritiere(code)
        if not h:
            raise
        return h, src.contour("a" + h)


def essayer(page, rings, facteurs, **kw):
    num, url = page
    m = dict(id=Path(url).stem, service=WORKER + quote(url, safe=""))
    path, w = fetch_image(m, 2000, OUT / "images")
    img = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    full_w = largeur_pleine(m["service"])
    if not full_w:                           # sans la vraie largeur, l'échelle et la pose sont fausses
        raise RuntimeError("info.json illisible")
    k = full_w / w
    r = recaler_image(img, rings, [d * 0.0254 / DPI * j * k for d in DENOMS for j in facteurs], **kw)
    return None if r is None else dict(r, num=num, url=url, img=img, full_w=full_w, k=k)


def chercher(d, rings):
    pages, essais, poses = d["pages"], [], []
    dens = {}
    for num, url in pages:
        try:
            dens[num] = densite(url, OUT / "vignettes")
        except Exception:  # noqa: BLE001
            dens[num] = 1.0
    ordre = sorted(pages, key=lambda p: (p[0] != "01", dens[p[0]]))

    def passe(liste, facteurs, marque):
        for p in liste:
            try:
                r = essayer(p, rings, facteurs)
            except Exception as ex:  # noqa: BLE001 — une page illisible ne condamne pas la cote
                essais.append(f"{p[0]}{marque}:erreur {type(ex).__name__}")
                continue
            essais.append(f"{p[0]}{marque}:{r['statut']}:{r['ecart_2e']:.2f}" if r else f"{p[0]}{marque}:aucune")
            if r:
                r.pop("img") if r["ecart_2e"] < 0.02 else None
                poses.append(r)
                if r["ecart_2e"] >= NET:
                    return

    passe(ordre, (0.97, 1.0, 1.03), "")
    if not any(r["statut"] == "calé" for r in poses):
        cand = [p for r in sorted(poses, key=lambda r: -r["ecart_2e"])[:1] for p in pages if p[0] == r["num"]]
        cand += [p for p in sorted(pages, key=lambda p: dens[p[0]]) if p not in cand][:1]
        passe(cand, np.geomspace(0.8, 1.25, 9), "*")
    return (max(poses, key=lambda r: r["ecart_2e"]) if poses else None), essais


_src = None


def reglages(denoms):
    """Réglages de chaque processus : fils OpenCV et échelles candidates (--echelles)."""
    global DENOMS
    cv2.setNumThreads(2)
    if denoms:
        DENOMS = denoms


def traiter(d):
    global _src
    if _src is None:
        _src = Contours("pci", HERE / "sortie_chanfrein/cache_contours")
    row = dict(dept="25", cote=d["cote"], insee=d["insee"], commune=d["commune"], titre=d["titre"], n_pages=len(d["pages"]))
    t0 = time.time()
    try:
        if not d["insee"]:
            row["statut"] = "INSEE non résolu"
            return row
        code, rings = contour_epoque(_src, d["insee"])
        row["insee"], row["contour"] = code, "ancienne" if code == d["insee"] else f"héritière de {d['insee']}"
        r, essais = chercher(d, rings)
        row.update(essais=" ".join(essais), rang_densite=len(essais))
        if r is None:
            row["statut"] = "aucune pose"
            return row
        mpx = r["m_par_px"] / r["k"]
        M = r["M"] @ np.diag([1 / r["k"], 1 / r["k"], 1])
        ech = int(round(mpx / 0.0254 * DPI, -2))
        row.update(page_ta=r["num"], statut=r["statut"], ecart_2e=round(r["ecart_2e"], 2), angle_deg=round(r["angle_deg"], 1),
                   echelle_deduite=ech, largeur_px=r["full_w"], image_url=r["url"],
                   pose_plein_l93=json.dumps(np.round(M[:2], 6).tolist()))
        if "img" in r:
            row["apercu"] = f"reprise/apercus/{d['cote']}_{r['num']}.jpg"
            apercu(r["img"], r["M"], rings, r["statut"],
                   f"{d['commune']} ({code}) {d['cote']}_{r['num']}  {r['statut']}  ecart {r['ecart_2e']:.2f}  1/{ech}",
                   OUT / row["apercu"])
    except Exception as ex:  # noqa: BLE001
        row["statut"] = f"erreur : {type(ex).__name__}: {ex}"[:160]
    finally:
        row["duree_s"] = round(time.time() - t0, 1)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cotes", default="")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--echelles", default="", help="ex. 2500,5000 : reprend les « à vérifier » avec ces seules "
                    "échelles (un petit contour au 1/20 000 se pose partout et masque la bonne pose) ; "
                    "une ligne n'est remplacée que si la nouvelle pose est calée ou probable")
    args = ap.parse_args()
    (OUT / "reprise/apercus").mkdir(parents=True, exist_ok=True)
    ref = Contours("france-geojson", HERE / "sortie_contour/cache_contours")
    toutes, index = cotes_doubs(ref), ref.index_cog("25")
    reste = [r["cote"] for r in csv.DictReader(open(HERE / "ta_doubs.csv", encoding="utf-8")) if r["statut"] != "calé"]
    if args.cotes:
        reste = args.cotes.split(",")
    fichier = OUT / "reprise.csv"
    rows = {r["cote"]: r for r in csv.DictReader(open(fichier, encoding="utf-8"))} if fichier.exists() else {}
    a_faire = []
    for c in reste:
        if args.echelles and rows.get(c, {}).get("statut") != "à vérifier":
            continue
        if c in rows and not rows[c]["statut"].startswith("erreur") and not args.cotes and not args.echelles:
            continue
        d = toutes[c]
        if not d["insee"]:
            d["insee"], d["commune"] = code_ancien(c, d["titre"], index) or (None, None)
        a_faire.append(d)
    print(len(a_faire), "cotes à reprendre ; sans INSEE :", [d["titre"] for d in a_faire if not d["insee"]], flush=True)
    denoms = [int(e) for e in args.echelles.split(",")] if args.echelles else None
    if args.workers > 1:
        flux = Pool(args.workers, initializer=reglages, initargs=(denoms,)).imap_unordered(traiter, a_faire)
    else:
        reglages(denoms)
        flux = map(traiter, a_faire)
    for row in flux:
        if not args.echelles or row["statut"] in ("calé", "probable"):
            rows[row["cote"]] = row
        print({k: row.get(k) for k in ("cote", "commune", "contour", "page_ta", "statut", "ecart_2e", "essais", "duree_s")}, flush=True)
        with open(fichier, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, COLS + ["contour"], extrasaction="ignore")
            wr.writeheader()
            wr.writerows(rows.values())
    print(collections.Counter(r["statut"] for r in rows.values()))


if __name__ == "__main__":
    main()

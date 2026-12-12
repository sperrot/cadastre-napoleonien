"""Ain : catalogue des TA à caler, depuis harvest/seed_ain.sql et les manifestes IIIF des AD01.

Le seed porte la commune actuelle ; le « Contexte » du manifeste donne la commune d'époque
(… > Amareins > Plans parcellaires > …), résolue par le COG depuis 1943. Une ligne par image
(un manifeste peut en contenir plusieurs). Manifestes en cache, requêtes espacées.

    python catalogue_ain.py        # -> catalogue_ain.csv
"""
import csv
import json
import re
import time
from pathlib import Path

import requests

from contours_ign import Contours, cle_nom, resoudre_nom

HERE = Path(__file__).resolve().parent
CACHE = HERE / "sortie_lot_01/manifestes"
COLS = ["dept", "insee", "commune", "insee_seed", "nom_epoque", "cote", "page", "titre", "annee", "largeur_px", "hauteur_px",
        "service", "manifeste", "canvas", "statut"]
PAT = re.compile(r"values \('(\d{5})', 'tableau_assemblage', ([^,]+), '((?:[^']|'')*)', '[^']*', '([^']*)'")


def lire_manifeste(url, session):
    f = CACHE / (url.split("/")[-2] + ".json")
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    for essai in range(4):
        r = session.get(url, timeout=90)
        if r.ok and "json" in r.headers.get("content-type", ""):
            f.write_text(r.text, encoding="utf-8")
            time.sleep(0.7)
            return r.json()
        time.sleep(5 * (essai + 1))
    raise RuntimeError(f"manifeste illisible (HTTP {r.status_code})")


def nom_epoque(man):
    """« Répertoire méthodique… > Amareins > Plans parcellaires > 3 P 4000… » -> « Amareins »."""
    for m in man.get("metadata") or []:
        if m.get("label") == "Contexte":
            morceaux = [x.strip() for x in str(m["value"]).split(">")]
            return morceaux[1] if len(morceaux) > 1 else ""
    return ""


def resoudre(nom, seed, index):
    """(code, libellé) : la commune d'époque si son nom est connu du COG, sinon celle du seed."""
    par_code = {c: n for v in index.values() for c, n in v}
    hits = resoudre_nom(nom, index) if nom else []
    if len(hits) > 1:                        # homonymes : celui du seed, sinon le nom exact
        hits = [h for h in hits if h[0] == seed] or [h for h in hits if cle_nom(h[1]) == cle_nom(nom)]
    if len(hits) == 1:
        return hits[0]
    return seed, par_code.get(seed, "")


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    index = Contours("pci", HERE / "sortie_chanfrein/cache_contours").index_cog("01")
    s = requests.Session()
    s.headers["User-Agent"] = "iiif-client/1.0"
    lignes, vus = [], set()
    for l in (HERE.parent / "harvest/seed_ain.sql").read_text(encoding="utf-8").splitlines():
        m = PAT.search(l)
        if not m or m.group(4) in vus:
            continue
        vus.add(m.group(4))
        seed, annee, cote, url = m.groups()
        base = dict(dept="01", insee_seed=seed, cote=cote.replace("''", "'"), annee="" if annee == "null" else annee, manifeste=url)
        try:
            man = lire_manifeste(url, s)
        except Exception as ex:  # noqa: BLE001
            lignes.append(dict(base, statut=f"erreur : {ex}"[:120]))
            continue
        nom = nom_epoque(man)
        code, lib = resoudre(nom, seed, index)
        for i, c in enumerate(man["sequences"][0]["canvases"], 1):
            lignes.append(dict(base, insee=code, commune=lib, nom_epoque=nom, page=i, titre=" ".join(str(man.get("label", "")).split()),
                               largeur_px=c["width"], hauteur_px=c["height"], canvas=c["@id"],
                               service=c["images"][0]["resource"]["service"]["@id"].rstrip("/"), statut=""))
    with open(HERE / "catalogue_ain.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, COLS)
        wr.writeheader()
        wr.writerows(lignes)
    print(len(vus), "manifestes,", len(lignes), "lignes,", sum(1 for x in lignes if x["statut"]), "erreurs")


if __name__ == "__main__":
    main()

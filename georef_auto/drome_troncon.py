"""Rivière Drôme : calage automatique des tableaux d'assemblage d'un tronçon, puis mosaïque.

Même chaîne que le Doubs et le Jura (recalage_chanfrein : contour Parcellaire Express posé sur
les traits du TA), avec deux différences :
  - images : JPEG pleine résolution d'archives.ladrome.fr, téléchargées en direct (certificat
    intermédiaire Gandi de harvest/certs) et gardées en local. Le worker ne les sert pas :
    licence AD26 non commerciale, overlay public soumis à accord écrit (to_do/drome/NOTES.md) ;
  - sortie : chaque TA calé est redressé en Lambert-93 (GeoTIFF, masque = contour communal de
    l'époque), puis les TA sont assemblés en une mosaïque du tronçon et une page de contrôle
    locale (Leaflet + tracé actuel de la rivière).

    python drome_troncon.py                       # Crest -> confluence du Rhône (défaut)
    python drome_troncon.py --insee 26108,26006   # quelques communes
    python drome_troncon.py --mosaique            # ne refait que redressement + mosaïque

Sorties (--out, défaut sortie_drome/, images non versionnées) :
  lot_26.csv, apercus/<insee>.jpg, geotiff/<insee>.tif, mosaique_l93.tif, carte/index.html
"""
import argparse
import csv
import json
import re
import sys
import time
import warnings
from pathlib import Path

import cv2
import numpy as np

from contours_ign import Contours
from lot_aveugle import COLS, apercu, code_contour
from recalage_chanfrein import recaler_image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
warnings.filterwarnings("ignore", category=UserWarning)

# tronçon Crest -> Rhône, de l'amont vers l'aval (pk de corridor_drome.json)
TRONCON_CREST_RHONE = ["26108", "26115", "26065", "26125", "26006", "26144", "26165", "26166"]


def catalogue(insees):
    """Premier TA de chaque commune dans harvest/seed_drome.sql."""
    pat = re.compile(r"values \('(\d{5})', 'tableau_assemblage', (\d{4}|null), '([^']*)', '([^']*)', '([^']+\.jpg)'")
    noms = {c["insee"]: c["nom"] for c in json.loads((ROOT / "harvest/corridor_drome.json").read_text(encoding="utf-8"))["communes"]}
    out = {}
    for line in (ROOT / "harvest/seed_drome.sql").read_text(encoding="utf-8").splitlines():
        m = pat.search(line)
        if m and m.group(1) in insees and m.group(1) not in out:
            out[m.group(1)] = dict(insee=m.group(1), commune=noms.get(m.group(1), ""), annee=m.group(2),
                                   cote=m.group(3), archive_url=m.group(4), image_url=m.group(5))
    return [out[i] for i in insees if i in out]


_session = None


def telecharger(url, chemin):
    """JPEG pleine résolution AD26 (session du connecteur : certificat Gandi + cookie license)."""
    global _session
    if chemin.exists():
        return
    if _session is None:
        sys.path.insert(0, str(ROOT / "harvest"))
        import harvest_drome as h
        h.prime()
        _session = h.session
    r = _session.get(url, timeout=180)
    r.raise_for_status()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(r.content)
    time.sleep(1)                                # 1 requête/s, comme le connecteur


def lire(chemin):
    return cv2.imdecode(np.fromfile(str(chemin), dtype=np.uint8), cv2.IMREAD_COLOR)


def caler(d, args, out, src):
    row = dict(dept="26", **{k: d[k] for k in ("insee", "commune", "cote", "image_url")})
    t0 = time.time()
    chemin = out / "images" / f"26_{d['insee']}_TA.jpg"
    telecharger(d["image_url"], chemin)
    plein = lire(chemin)
    full_w = plein.shape[1]
    img = cv2.resize(plein, (2000, int(plein.shape[0] * 2000 / full_w)), interpolation=cv2.INTER_AREA)
    k = full_w / 2000
    rings = src.contour(code_contour(d["insee"], True))
    denoms = [int(x) for x in args.denominateurs.split(",")]
    reg = dict(pas_angle=args.pas_angle, diam_min=0.10, saturation=0.3, debord=0.1)
    r = recaler_image(img, rings, [dd * 0.0254 / args.dpi * j * k for dd in denoms for j in (0.97, 1.0, 1.03)], **reg)
    row["echelles"] = "fonds"
    if r is None or r["statut"] != "calé":
        r2 = recaler_image(img, rings, [dd * 0.0254 / args.dpi * j * k for dd in denoms
                                        for j in np.geomspace(0.8, 1.25, 9)], **reg)
        if r2 is not None and (r is None or r2["ecart_2e"] > r["ecart_2e"]):
            r, row["echelles"] = r2, "élargies"
    if r is None:
        row["statut"] = "aucune pose"
    else:
        mpx = r["m_par_px"] / k
        M = r["M"] @ np.diag([1 / k, 1 / k, 1])
        row.update(statut=r["statut"], contraste=round(r["contraste"], 2), ecart_2e=round(r["ecart_2e"], 2),
                   couverture=round(r["couverture"], 2), angle_deg=round(r["angle_deg"], 1),
                   m_par_px_plein=round(mpx, 3), echelle_deduite=int(round(mpx / 0.0254 * args.dpi, -2)),
                   largeur_px=full_w, pose_plein_l93=json.dumps(np.round(M[:2], 6).tolist()))
        ap = f"apercus/26_{d['insee']}.jpg"
        apercu(img, r["M"], rings, r["statut"],
               f"{d['commune']} ({d['insee']})  {r['statut']}  ecart {r['ecart_2e']:.2f}  1/{row['echelle_deduite']}",
               out / ap)
        row["apercu"] = ap
    row["duree_s"] = round(time.time() - t0, 1)
    print({c: row.get(c) for c in ("insee", "commune", "statut", "ecart_2e", "echelle_deduite", "duree_s")}, flush=True)
    return row


# ------------------------------------------------------------------ redressement + mosaïque

def redresser(row, out, src, res, marge):
    """TA -> GeoTIFF L93 (RGBA), masque = contour de l'époque élargi de `marge` mètres
    (le lit de la rivière, limite entre deux communes, reste visible des deux côtés)."""
    import rasterio
    from rasterio.transform import from_origin
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    M = np.vstack([np.array(json.loads(row["pose_plein_l93"])), [0, 0, 1]])   # pixel plein -> L93
    plein = lire(out / "images" / f"26_{row['insee']}_TA.jpg")
    H, W = plein.shape[:2]
    zone = unary_union([Polygon(r) for r in src.contour(code_contour(row["insee"], True))]).buffer(marge)
    cadre = Polygon((M @ np.array([[0, 0, 1], [W, 0, 1], [W, H, 1], [0, H, 1]]).T)[:2].T)
    zone = zone.intersection(cadre)
    x0, y0, x1, y1 = zone.bounds
    x0, y1 = np.floor(x0 / res) * res, np.ceil(y1 / res) * res
    w, h = int(np.ceil((x1 - x0) / res)), int(np.ceil((y1 - y0) / res))
    # grille L93 -> pixel image : Minv @ (x0 + i*res, y1 - j*res)
    G = np.array([[res, 0, x0], [0, -res, y1], [0, 0, 1]])
    A = (np.linalg.inv(M) @ G)[:2]
    rgb = cv2.warpAffine(plein, A, (w, h), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    alpha = np.zeros((h, w), np.uint8)
    polys = zone.geoms if zone.geom_type == "MultiPolygon" else [zone]
    for p in polys:
        q = (np.asarray(p.exterior.coords) - [x0, y1]) / [res, -res]
        cv2.fillPoly(alpha, [np.round(q).astype(np.int32)], 255)
    chemin = out / "geotiff" / f"26_{row['insee']}.tif"
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(chemin, "w", driver="GTiff", width=w, height=h, count=4, dtype="uint8", crs="EPSG:2154",
                       transform=from_origin(x0, y1, res, res), compress="deflate", tiled=True,
                       photometric="RGB") as dst:
        for b, c in enumerate((2, 1, 0), start=1):
            dst.write(rgb[:, :, c], b)
        dst.write(alpha, 4)
    return chemin


def mosaique(rows, out, src, res, marge):
    """Assemble les GeoTIFF de l'amont vers l'aval : en recouvrement, le TA de la commune
    garde son propre territoire (contour strict), la marge ne comble que les vides."""
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    tifs = [(r, redresser(r, out, src, res, marge)) for r in rows]
    bornes = []
    for _, t in tifs:
        with rasterio.open(t) as s:
            bornes.append(s.bounds)
    x0 = min(b.left for b in bornes); y1 = max(b.top for b in bornes)
    x1 = max(b.right for b in bornes); y0 = min(b.bottom for b in bornes)
    w, h = int(np.ceil((x1 - x0) / res)), int(np.ceil((y1 - y0) / res))
    mos = np.full((4, h, w), 0, np.uint8)
    prio = np.zeros((h, w), np.uint8)              # 2 = territoire propre, 1 = marge
    for r, t in tifs:
        with rasterio.open(t) as s:
            a = s.read()
            j0 = int(round((y1 - s.bounds.top) / res)); i0 = int(round((s.bounds.left - x0) / res))
            hh, ww = a.shape[1:]
            # territoire propre de la commune (sans marge)
            propre = np.zeros((hh, ww), np.uint8)
            for ring in src.contour(code_contour(r["insee"], True)):
                q = (ring - [s.bounds.left, s.bounds.top]) / [res, -res]
                cv2.fillPoly(propre, [np.round(q).astype(np.int32)], 1)
            p = np.where(a[3] > 0, np.where(propre > 0, 2, 1), 0).astype(np.uint8)
            sl = (slice(j0, j0 + hh), slice(i0, i0 + ww))
            mieux = p > prio[sl]
            for b in range(4):
                mos[b][sl][mieux] = a[b][mieux]
            prio[sl][mieux] = p[mieux]
    tr = from_origin(x0, y1, res, res)
    chemin = out / "mosaique_l93.tif"
    with rasterio.open(chemin, "w", driver="GTiff", width=w, height=h, count=4, dtype="uint8", crs="EPSG:2154",
                       transform=tr, compress="deflate", tiled=True, photometric="RGB") as dst:
        dst.write(mos)

    # image web (EPSG:3857) pour la page de contrôle
    tr3, w3, h3 = calculate_default_transform("EPSG:2154", "EPSG:3857", w, h, left=x0, bottom=y0, right=x1, top=y1,
                                              resolution=res * 1.5)
    web = np.zeros((4, h3, w3), np.uint8)
    for b in range(4):
        reproject(mos[b], web[b], src_transform=tr, src_crs="EPSG:2154", dst_transform=tr3, dst_crs="EPSG:3857",
                  resampling=Resampling.bilinear)
    carte = out / "carte"
    carte.mkdir(exist_ok=True)
    png = np.dstack([web[2], web[1], web[0], web[3]])
    cv2.imwrite(str(carte / "mosaique.png"), png, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    lo0, la0 = t.transform(tr3.c, tr3.f + tr3.e * h3)
    lo1, la1 = t.transform(tr3.c + tr3.a * w3, tr3.f)
    return [[la0, lo0], [la1, lo1]], tifs


def page(rows, emprise, out, titre, valides=()):
    riv = json.loads((ROOT / "web/data/riviere_drome.geojson").read_text(encoding="utf-8"))
    insees = {r["insee"] for r in rows}
    feats = [f for f in riv["features"] if f["properties"].get("kind") == "riviere"
             or f["properties"].get("insee") in insees]
    legende = "".join(
        f"<li><b>{r['commune']}</b> — {r['cote']}, {r['annee'] if r.get('annee') not in (None, 'null') else 's.d.'} · "
        f"{'validé à l’œil' if r['insee'] in valides and r['statut'] != 'calé' else r['statut']} "
        f"(écart {r.get('ecart_2e', '')}, 1/{r.get('echelle_deduite', '')}) · "
        f"<a href='{r.get('archive_url', '')}' target='_blank'>visionneuse AD26</a></li>" for r in rows)
    html = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{titre}</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body{{margin:0;height:100%;font:14px system-ui,sans-serif}}#map{{position:absolute;inset:0}}
#panneau{{position:absolute;z-index:1000;top:10px;right:10px;max-width:380px;background:#fffd;padding:8px 12px;
border-radius:6px;box-shadow:0 1px 4px #0004}}#panneau ul{{padding-left:16px;margin:4px 0}}
#panneau h1{{font-size:15px;margin:0 0 4px}}</style></head><body><div id="map"></div>
<div id="panneau"><h1>{titre}</h1>
<label>Opacité du cadastre <input id="op" type="range" min="0" max="1" step="0.05" value="0.85"></label>
<ul>{legende}</ul><small>Tableaux d'assemblage calés automatiquement (contour Parcellaire Express),
précision ≈ 20–50 m. Sources : Arch. dép. Drôme, cotes ci-dessus — usage privé, non commercial.
Tracé actuel : IGN BD TOPO.</small></div>
<script>
const map=L.map('map');
const osm=L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'© OpenStreetMap'}}).addTo(map);
const ortho=L.tileLayer('https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/jpeg&TILEMATRIX={{z}}&TILEROW={{y}}&TILECOL={{x}}',{{maxZoom:19,attribution:'IGN'}});
const b={json.dumps(emprise)};
const cad=L.imageOverlay('mosaique.png',b,{{opacity:0.85}}).addTo(map);
const geo=L.geoJSON({json.dumps({"type": "FeatureCollection", "features": feats})},{{style:f=>f.properties.kind==='riviere'
 ?{{color:'#0057ff',weight:2,dashArray:'6 4'}}:{{color:'#c0392b',weight:1,fill:false}}}}).addTo(map);
L.control.layers({{'OSM':osm,'Photos IGN':ortho}},{{'Cadastre napoléonien':cad,'Drôme actuelle + communes':geo}}).addTo(map);
map.fitBounds(b);
document.getElementById('op').oninput=e=>cad.setOpacity(+e.target.value);
</script></body></html>"""
    (out / "carte" / "index.html").write_text(html, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--insee", default=",".join(TRONCON_CREST_RHONE), help="communes, de l'amont vers l'aval")
    ap.add_argument("--dpi", type=float, default=300)
    ap.add_argument("--denominateurs", default="10000,20000")
    ap.add_argument("--pas-angle", type=float, default=2.0)
    ap.add_argument("--res", type=float, default=2.0, help="m/px des GeoTIFF")
    ap.add_argument("--marge", type=float, default=150, help="m autour du contour communal")
    ap.add_argument("--mosaique", action="store_true", help="ne refait que redressement + mosaïque")
    ap.add_argument("--inclure", default="calé,probable", help="statuts assemblés")
    ap.add_argument("--exclure", default="", help="INSEE à ne pas assembler (pose jugée fausse)")
    ap.add_argument("--valides", default="26165",
                    help="INSEE « à vérifier » dont la pose est jugée juste à l'œil (Livron : seul le bord du "
                         "Rhône, déplacé depuis 1809, ne colle pas)")
    ap.add_argument("--out", default=str(HERE / "sortie_drome"))
    ap.add_argument("--titre", default="La Drôme de Crest au Rhône — cadastre napoléonien, 1809-1812")
    args = ap.parse_args()
    out = Path(args.out)
    (out / "apercus").mkdir(parents=True, exist_ok=True)
    src = Contours("pci", HERE / "sortie_chanfrein/cache_contours")
    insees = args.insee.split(",")
    cat = {d["insee"]: d for d in catalogue(insees)}
    fichier = out / "lot_26.csv"
    deja = {r["insee"]: r for r in csv.DictReader(open(fichier, encoding="utf-8"))} if fichier.exists() else {}
    rows = []
    for i in insees:
        if i not in cat:
            print(f"{i} : pas de TA dans seed_drome.sql")
            continue
        r = deja.get(i) if args.mosaique or (deja.get(i) or {}).get("statut") else None
        rows.append(r or caler(cat[i], args, out, src))
        with open(fichier, "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, COLS, extrasaction="ignore")
            wr.writeheader()
            wr.writerows(rows + [v for k, v in deja.items() if k not in {x["insee"] for x in rows}])
    for r in rows:
        r.update({k: cat[r["insee"]][k] for k in ("annee", "archive_url")})
    garder = [r for r in rows if (r.get("statut") in args.inclure.split(",") or r["insee"] in args.valides.split(",")) and r["insee"] not in args.exclure.split(",")]
    print(f"{len(garder)}/{len(rows)} TA assemblés")
    if garder:
        emprise, _ = mosaique(garder, out, src, args.res, args.marge)
        page(garder, emprise, out, args.titre, args.valides.split(","))
        print(f"-> {out / 'mosaique_l93.tif'}\n-> {out / 'carte' / 'index.html'}")


if __name__ == "__main__":
    main()

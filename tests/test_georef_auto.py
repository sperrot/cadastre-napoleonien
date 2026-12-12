"""Tests hors réseau de la chaîne de calage automatique et du calque publié.

    python -m unittest discover -s tests -v
"""
import json
import re
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "georef_auto"))

from annotations_auto import annotation, masque_px, to_wgs  # noqa: E402
from contours_ign import cle_nom, resoudre_nom  # noqa: E402
from lot_aveugle import _noms_du_titre  # noqa: E402
from recalage_chanfrein import recaler_image  # noqa: E402
from reprise_ta_doubs import code_ancien  # noqa: E402

ORIGINE = np.array([930000.0, 6680000.0])


def commune(graine=3, rayon=2000, n=60):
    """Contour irrégulier fermé, en Lambert-93."""
    rng = np.random.default_rng(graine)
    a = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = rayon * (1 + 0.35 * np.sin(2 * a + 1) + 0.2 * np.sin(3 * a) + rng.uniform(-0.08, 0.08, n))
    return ORIGINE + np.c_[r * np.cos(a), r * np.sin(a)]


def pose(m_par_px, angle_deg, centre_px):
    """Matrice pixel -> L93 (y image vers le bas)."""
    t = np.radians(angle_deg)
    A = m_par_px * np.array([[np.cos(t), np.sin(t)], [np.sin(t), -np.cos(t)]])
    M = np.eye(3)
    M[:2, :2] = A
    M[:2, 2] = ORIGINE - A @ np.asarray(centre_px, float)
    return M


def plan(contour, M, taille=(1500, 2000)):
    """Papier jauni bruité, contour encré en rose, quelques traits et un cadre noirs."""
    rng = np.random.default_rng(1)
    img = np.full((*taille, 3), (205, 225, 235), np.uint8)
    q = (np.c_[contour, np.ones(len(contour))] @ np.linalg.inv(M).T)[:, :2]
    cv2.polylines(img, [np.round(q).astype(np.int32)], True, (150, 130, 225), 4)
    for _ in range(12):
        p = rng.uniform((100, 100), (taille[1] - 100, taille[0] - 100), (2, 2)).astype(int)
        cv2.line(img, tuple(map(int, p[0])), tuple(map(int, p[1])), (90, 90, 90), 2)
    cv2.rectangle(img, (40, 40), (taille[1] - 40, taille[0] - 40), (30, 30, 30), 4)
    return np.clip(img + rng.normal(0, 4, img.shape), 0, 255).astype(np.uint8)


class Recalage(unittest.TestCase):
    ECH = [4.5, 5.0, 5.5]

    def test_retrouve_une_pose_tournee(self):
        c, vraie = commune(), pose(5.0, 30, (1000, 750))
        r = recaler_image(plan(c, vraie), [c], self.ECH, pas_angle=3.0)
        self.assertEqual(r["statut"], "calé")
        pts = np.array([[600, 400, 1], [1400, 400, 1], [1000, 1100, 1]], float)
        err = np.hypot(*((pts @ r["M"].T)[:, :2] - (pts @ vraie.T)[:, :2]).T)
        self.assertLess(err.max(), 15)       # 3 px

    def test_mauvaise_commune_non_calee(self):
        autre = commune(graine=9) * 1.0
        a = np.arctan2(*(autre - ORIGINE).T[::-1])
        autre = ORIGINE + (autre - ORIGINE) * (1 + 0.45 * np.sin(5 * a))[:, None]
        r = recaler_image(plan(commune(), pose(5.0, 30, (1000, 750))), [autre], self.ECH, pas_angle=3.0)
        self.assertNotEqual(r["statut"] if r else "aucune", "calé")


class Annotations(unittest.TestCase):
    def test_points_de_calage_reproduisent_la_pose(self):
        c, M = commune(), pose(0.85, -12, (5000, 3500))
        r = dict(dept="25", insee="25001", cote="3P1", commune="Essai", image_url="https://exemple.fr/a.jpg",
                 pose_plein_l93=json.dumps(M[:2].tolist()))
        it = annotation(r, [c], (10000, 7000))
        feats = it["body"]["features"]
        self.assertEqual(len(feats), 9)
        for f in feats:
            x, y = (M @ [*f["properties"]["resourceCoords"], 1])[:2]
            lon, lat = to_wgs.transform(x, y)
            self.assertAlmostEqual(f["geometry"]["coordinates"][0], lon, delta=1.5e-5)
            self.assertAlmostEqual(f["geometry"]["coordinates"][1], lat, delta=1.5e-5)

    def test_masque_rogne_a_l_image(self):
        m = masque_px([commune()], pose(0.85, 0, (500, 500)), 3000, 2000)
        self.assertTrue((m.min(0) >= 0).all() and m[:, 0].max() <= 2999 and m[:, 1].max() <= 1999)


class Noms(unittest.TestCase):
    INDEX = {}
    for code, nom in (("25123", "Charbonnières-les-Sapins"), ("25169", "Courcelles-lès-Châtillon"),
                      ("25171", "Courcelles"), ("25169", "Courcelles"), ("25260", "Le Friolais"),
                      ("25081", "Le Boulois"), ("25139", "La Chaux"), ("25386", "Montancy"),
                      ("25461", "Pompierre-sur-Doubs")):
        INDEX.setdefault(cle_nom(nom), []).append((code, nom))

    def test_graphie_voisine_et_article(self):
        self.assertEqual(resoudre_nom("Charbonières-les-Sapins", self.INDEX)[0][0], "25123")
        self.assertEqual(resoudre_nom("Friolais (Le)", self.INDEX)[0][0], "25260")

    def test_nom_inconnu(self):
        self.assertEqual(resoudre_nom("Zanzibar", self.INDEX), [])

    def test_homonyme_departage_par_la_cote(self):
        self.assertEqual(code_ancien("3P172", "Courcelles-lès-Quingey", self.INDEX)[0], "25171")

    def test_code_trop_loin_de_la_cote_refuse(self):
        self.assertIsNone(code_ancien("3P500", "Friolais (Le)", self.INDEX))

    def test_ta_commun(self):
        t = "Abergement-les-Thézy,Dournon,Lemuy, Montmarlon-les-Thézy, tableaux d'assemblage, -Tableaux"
        self.assertEqual(_noms_du_titre("", t), ["Abergement-les-Thézy", "Dournon", "Lemuy", "Montmarlon-les-Thézy"])


class CalquePublie(unittest.TestCase):
    """web/annotations : ce que lit la carte en ligne."""
    EMPRISES = {"01": (4.6, 45.5, 6.3, 46.6), "25": (5.6, 46.5, 7.2, 47.7), "39": (5.2, 46.2, 6.3, 47.4)}

    @classmethod
    def setUpClass(cls):
        d = ROOT / "web/annotations"
        cls.page = json.loads((d / "collection.json").read_text(encoding="utf-8"))["items"]
        cls.autos = {f.name: json.loads(f.read_text(encoding="utf-8"))["items"] for f in d.glob("ta_auto_*.json")}

    def test_tous_les_calages_auto_sont_dans_la_collection(self):
        presents = {i["target"]["source"]["id"] for i in self.page}
        for nom, items in self.autos.items():
            self.assertEqual([i["id"] for i in items if i["target"]["source"]["id"] not in presents], [], nom)

    def test_identifiants_uniques(self):
        ids = [i["id"] for i in self.page]
        self.assertEqual(len(ids), len(set(ids)))

    def test_aucun_fonds_sans_autorisation(self):
        """Drôme (26) et Côte-d'Or (21) : rediffusion non autorisée, voir to_do/licences_par_service.md."""
        for i in self.page:
            self.assertIsNone(re.search(r"ladrome\.fr|cotedor\.fr", i["target"]["source"]["id"]), i["id"])

    def test_points_dans_le_departement_et_masque_dans_l_image(self):
        for items in self.autos.values():
            for i in items:
                src = i["target"]["source"]
                dep = i["id"].rsplit("/", 1)[-1][:2]
                o, s, e, n = self.EMPRISES[dep]
                lon, lat = np.mean([f["geometry"]["coordinates"] for f in i["body"]["features"]], axis=0)
                self.assertTrue(o < lon < e and s < lat < n, i["id"])
                pts = re.search(r'points="([^"]+)"', i["target"]["selector"]["value"]).group(1)
                p = np.array([[float(v) for v in q.split(",")] for q in pts.split()])
                self.assertGreaterEqual(len(p), 3, i["id"])
                self.assertTrue(p.min() >= 0 and p[:, 0].max() <= src["width"] and p[:, 1].max() <= src["height"], i["id"])


if __name__ == "__main__":
    unittest.main()

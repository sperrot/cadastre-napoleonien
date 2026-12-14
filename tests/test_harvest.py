"""Tests hors réseau de la moisson."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harvest"))

import harvest_francearchives as hf  # noqa: E402
from refresh_georef_status import allmaps_id  # noqa: E402


class Moisson(unittest.TestCase):
    def test_classement_des_documents(self):
        self.assertEqual(hf.classify("Tableau d'assemblage"), "tableau_assemblage")
        self.assertEqual(hf.classify("Section A dite du Bourg"), "section")
        self.assertEqual(hf.classify("3e feuille"), "feuille")

    def test_cle_commune_sans_approximation(self):
        self.assertEqual(hf.cle_commune("Étrez"), hf.cle_commune("ETREZ"))
        self.assertNotEqual(hf.cle_commune("Ain"), hf.cle_commune("Ainhoa"))

    def test_alias_codes_valides_et_dans_le_departement(self):
        self.assertTrue(hf.COMMUNE_ALIAS)
        for (dep, nom), code in hf.COMMUNE_ALIAS.items():
            self.assertRegex(code, r"^\d[\dAB]\d{3}$", nom)

    def test_rubriques_ecartees_mais_pas_les_communes_en_plan(self):
        self.assertTrue(hf.PAS_UNE_COMMUNE.match("Section B dite du Tiret"))
        self.assertFalse(hf.PAS_UNE_COMMUNE.match("Plan-d'Orgon"))

    def test_echappement_sql(self):
        self.assertIn("''", hf.sql_escape("L'Aubépin"))

    def test_identifiant_allmaps(self):
        self.assertRegex(allmaps_id("https://exemple.fr/manifest"), r"^[0-9a-f]{16}$")


if __name__ == "__main__":
    unittest.main()

"""Calculette « prix du carton → prix unitaire » sur la fiche produit.

But : saisir le prix total d'un carton (ex. 12 000 F pour un carton de
12 bouteilles de Fanta) et obtenir automatiquement le prix unitaire
(1 000 F/bouteille), sans calcul manuel. Les champs « prix du carton »
sont des aides de saisie éphémères : ils ne sont jamais enregistrés sur
le produit.
"""

import os
import tempfile
import unittest

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class ProductCartonPriceHelperTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from app.database.connection import init_database
        from app.database.seed import seed_all
        cls.app = QApplication.instance() or QApplication([])
        init_database()
        seed_all()

    def _dialog(self):
        from app.ui.dialogs.product_dialog import ProductDialog
        return ProductDialog()

    def test_sale_carton_price_computes_unit_price(self):
        dlg = self._dialog()
        dlg.pack_content.setValue(12)
        dlg.sale_carton_price.setValue(12_000)
        self.assertAlmostEqual(dlg.sale_price.value(), 1_000.0)

    def test_purchase_carton_price_computes_unit_price(self):
        dlg = self._dialog()
        dlg.pack_content.setValue(20)
        dlg.purchase_carton_price.setValue(10_000)
        self.assertAlmostEqual(dlg.purchase_price.value(), 500.0)

    def test_entering_pack_content_after_carton_price_recomputes(self):
        dlg = self._dialog()
        dlg.sale_carton_price.setValue(6_000)
        # Pas encore de contenu renseigné : rien à calculer, pas d'erreur.
        self.assertAlmostEqual(dlg.sale_price.value(), 0.0)
        dlg.pack_content.setValue(6)
        self.assertAlmostEqual(dlg.sale_price.value(), 1_000.0)

    def test_carton_price_helpers_are_not_persisted(self):
        dlg = self._dialog()
        dlg.name.setText("Fanta carton test")
        dlg.pack_content.setValue(12)
        dlg.sale_carton_price.setValue(12_000)
        dlg.purchase_carton_price.setValue(9_600)
        dlg._save()
        self.assertNotIn("purchase_carton_price", dlg.data)
        self.assertNotIn("sale_carton_price", dlg.data)
        self.assertAlmostEqual(dlg.data["sale_price"], 1_000.0)
        self.assertAlmostEqual(dlg.data["purchase_price"], 800.0)
        self.assertAlmostEqual(dlg.data["pack_content"], 12.0)


if __name__ == "__main__":
    unittest.main()

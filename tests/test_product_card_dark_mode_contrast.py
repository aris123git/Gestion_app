"""Carte produit (catalogue caisse avec images) : le texte doit rester
lisible quel que soit le thème choisi (clair/sombre).

La carte produit a toujours un fond blanc fixe (#ffffff), quel que soit le
thème de l'application. Si un libellé de la carte n'a pas de couleur de
texte explicite, il hérite du thème sombre global (texte clair) et devient
invisible sur ce fond blanc — bug signalé par l'utilisateur : « Afficher
prix avec image, prix invisible. Couleur identique sûrement. »
"""

import os
import tempfile
import unittest

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class ProductCardDarkModeContrastTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from app.database.connection import init_database
        from app.database.seed import seed_all
        cls.app = QApplication.instance() or QApplication([])
        init_database()
        seed_all()

    def _card(self):
        from app.controllers.product_controller import ProductController
        from app.ui.widgets.pos_catalog_panel import PosCatalogPanel

        product = ProductController.create(
            {
                "name": "Carte test contraste",
                "barcode": "",
                "reference": "",
                "purchase_price": 500,
                "sale_price": 1_000,
                "min_price": 0,
                "quantity": 10,
                "min_stock": 1,
                "is_active": True,
            }
        )
        panel = PosCatalogPanel()
        return panel._make_product_card(product, "F")

    def test_card_background_is_fixed_light(self):
        card = self._card()
        self.assertIn("#ffffff", card.styleSheet())

    def test_every_text_label_has_an_explicit_dark_color(self):
        """Chaque QLabel texte de la carte doit fixer sa propre couleur
        sombre : sinon, en thème sombre, il hérite d'un texte clair
        invisible sur le fond blanc fixe de la carte."""
        from PySide6.QtWidgets import QLabel

        card = self._card()
        labels = card.findChildren(QLabel)
        self.assertGreaterEqual(len(labels), 2)  # au moins nom + prix
        for label in labels:
            style = label.styleSheet()
            self.assertIn(
                "color:",
                style,
                f"Le label « {label.text()} » n'a pas de couleur de texte "
                "explicite : invisible en thème sombre sur la carte "
                "(toujours blanche).",
            )


if __name__ == "__main__":
    unittest.main()

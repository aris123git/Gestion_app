"""Vérifie la vente en gros / détail (un seul stock, deux prix possibles) :
- le prix de vente en gros est préservé par la fiche produit même si le
  module est désactivé au moment de l'enregistrement ;
- une vente « en gros » déduit le stock selon le contenu du carton/bidon
  (pack_content), pas une unité par unité ;
- le prix minimum (détail) ne s'applique pas à une ligne en gros ;
- le catalogue caisse ne propose, en mode « Gros », que les produits ayant
  un prix de vente en gros défini.

La base de test est partagée par l'ensemble de la suite ``unittest
discover`` : noms uniques (uuid) et nettoyage explicite dans un
``try/finally`` pour ne jamais laisser de ligne orpheline corrompre un
autre test.
"""

import os
import tempfile
import unittest
import uuid

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class WholesaleSaleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.database.connection import init_database
        from app.database.seed import seed_all

        init_database()
        seed_all()

    def setUp(self):
        from app.services import wholesale_features

        self._was_enabled = wholesale_features.is_enabled()

    def tearDown(self):
        from app.services import wholesale_features

        wholesale_features.set_enabled(self._was_enabled)

    def _unique(self, base: str) -> str:
        return f"{base} {uuid.uuid4().hex[:8]}"

    def _cleanup(self, *, sale_id=None, product_id=None):
        from sqlalchemy import delete

        from app.database.connection import session_scope
        from app.models.product import Product
        from app.models.sale import Sale
        from app.models.stock import StockMovement
        from app.models.warehouse import ProductStock

        with session_scope() as session:
            if product_id is not None:
                session.execute(delete(StockMovement).where(StockMovement.product_id == product_id))
                session.execute(delete(ProductStock).where(ProductStock.product_id == product_id))
            if sale_id is not None:
                sale = session.get(Sale, sale_id)
                if sale is not None:
                    session.delete(sale)
            if product_id is not None:
                product = session.get(Product, product_id)
                if product is not None:
                    session.delete(product)

    def test_product_dialog_shows_wholesale_field_only_when_enabled(self):
        from PySide6.QtWidgets import QApplication

        from app.services import wholesale_features
        from app.ui.dialogs import product_dialog as mod

        QApplication.instance() or QApplication([])

        wholesale_features.set_enabled(False)
        dialog_off = mod.ProductDialog()
        self.assertIsNone(dialog_off.wholesale_price)

        wholesale_features.set_enabled(True)
        dialog_on = mod.ProductDialog()
        self.assertIsNotNone(dialog_on.wholesale_price)

    def test_dialog_save_omits_wholesale_key_when_feature_disabled(self):
        """Ne doit jamais écraser silencieusement un prix en gros existant
        si le module est désactivé au moment où quelqu'un d'autre enregistre
        la fiche produit."""
        from PySide6.QtWidgets import QApplication

        from app.services import wholesale_features
        from app.ui.dialogs import product_dialog as mod

        QApplication.instance() or QApplication([])

        wholesale_features.set_enabled(False)
        dialog = mod.ProductDialog()
        dialog.name.setText(self._unique("Produit sans gros"))
        dialog.sale_price.setValue(1000)
        dialog.purchase_price.setValue(600)
        dialog._save()
        self.assertNotIn("wholesale_price", dialog.data)

    def test_cart_line_wholesale_stock_quantity_uses_pack_content(self):
        from app.controllers.sale_controller import CartLine

        line = CartLine(
            product_id=1,
            name="Bidon d'huile",
            unit_price=15000,
            quantity=2,
            purchase_price=9000,
            pack_content=20,
            wholesale=True,
        )
        # 2 bidons de 20L chacun -> 40L retirés du stock (en unité de base, le litre).
        self.assertEqual(line.stock_quantity, 40)

    def test_sale_wholesale_deducts_stock_by_pack_content(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.sale_controller import CartLine, PaymentLine, SaleController

        pid = PC.create(
            {
                "name": self._unique("Huile en gros"),
                "sale_price": 1000,
                "purchase_price": 600,
                "quantity": 40,
                "wholesale_price": 15000,
                "pack_content": 20,
            }
        ).id
        result = None
        try:
            result = SaleController.create_sale(
                [CartLine(product_id=pid, name="Huile en gros", unit_price=15000, quantity=1, purchase_price=600, pack_content=20, wholesale=True)],
                [PaymentLine(method="Espèces", amount=15000)],
            )
            product = PC.get(pid)
            self.assertEqual(float(product.quantity), 20.0)
        finally:
            self._cleanup(sale_id=result.sale_id if result else None, product_id=pid)

    def test_sale_wholesale_line_ignores_retail_min_price(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.sale_controller import CartLine, PaymentLine, SaleController

        pid = PC.create(
            {
                "name": self._unique("Riz min-price gros"),
                "sale_price": 1000,
                "min_price": 900,
                "purchase_price": 600,
                "quantity": 100,
                "wholesale_price": 500,  # < min_price détail, mais prix de gros légitime
                "pack_content": 50,
            }
        ).id
        result = None
        try:
            result = SaleController.create_sale(
                [CartLine(product_id=pid, name="Riz min-price gros", unit_price=500, quantity=1, purchase_price=600, pack_content=50, wholesale=True)],
                [PaymentLine(method="Espèces", amount=500)],
            )
            self.assertIsNotNone(result)
        finally:
            self._cleanup(sale_id=result.sale_id if result else None, product_id=pid)

    def test_catalog_panel_gros_mode_filters_products_without_wholesale_price(self):
        from PySide6.QtWidgets import QApplication

        from app.controllers.product_controller import ProductController as PC
        from app.services import wholesale_features
        from app.ui.widgets.pos_catalog_panel import PosCatalogPanel

        QApplication.instance() or QApplication([])
        wholesale_features.set_enabled(True)

        pid_with = PC.create(
            {"name": self._unique("Avec gros"), "sale_price": 1000, "purchase_price": 600, "quantity": 10, "wholesale_price": 9000, "pack_content": 10}
        ).id
        pid_without = PC.create(
            {"name": self._unique("Sans gros"), "sale_price": 1000, "purchase_price": 600, "quantity": 10}
        ).id
        try:
            panel = PosCatalogPanel(show_pos_title=False)
            panel._select_sale_mode("gros")
            self.assertIn(pid_with, panel._grid_product_ids)
            self.assertNotIn(pid_without, panel._grid_product_ids)
        finally:
            self._cleanup(product_id=pid_with)
            self._cleanup(product_id=pid_without)


if __name__ == "__main__":
    unittest.main()

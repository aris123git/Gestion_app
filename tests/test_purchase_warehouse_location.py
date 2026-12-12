"""Vérifie que les achats (réceptions) alimentent le bon lieu de stockage
quand le multi-entrepôt est activé, et que l'annulation d'un achat retire le
stock du lieu qui l'avait reçu.

Les tests nettoient explicitement tout ce qu'ils créent (achat, produit,
fournisseur, lieu de stockage) : la base de test est partagée par l'ensemble
de la suite ``unittest discover`` au sein d'un même run, et d'autres tests
(par ex. ``test_purchases_page.py``) comptent sur un nombre d'achats précis.
"""

import os
import tempfile
import unittest
import uuid

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class PurchaseWarehouseLocationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.database.connection import init_database
        from app.database.seed import seed_all
        init_database()
        seed_all()

    def setUp(self):
        from app.services import warehouse_features
        self._wf_was_enabled = warehouse_features.is_enabled()

    def tearDown(self):
        from app.services import warehouse_features
        warehouse_features.set_enabled(self._wf_was_enabled)

    def _unique(self, base: str) -> str:
        return f"{base} {uuid.uuid4().hex[:8]}"

    def _cleanup(self, *, purchase_id=None, product_id=None, supplier_id=None, location_id=None):
        from sqlalchemy import delete

        from app.database.connection import session_scope
        from app.models.expense import Expense
        from app.models.product import Product
        from app.models.purchase import Purchase
        from app.models.stock import StockMovement
        from app.models.supplier import Supplier
        from app.models.warehouse import ProductStock, StockLocation

        with session_scope() as session:
            if purchase_id is not None:
                session.execute(delete(Expense).where(Expense.purchase_id == purchase_id))
            if product_id is not None:
                session.execute(delete(StockMovement).where(StockMovement.product_id == product_id))
                session.execute(delete(ProductStock).where(ProductStock.product_id == product_id))
            if purchase_id is not None:
                purchase = session.get(Purchase, purchase_id)
                if purchase is not None:
                    session.delete(purchase)
            if product_id is not None:
                product = session.get(Product, product_id)
                if product is not None:
                    session.delete(product)
            if supplier_id is not None:
                supplier = session.get(Supplier, supplier_id)
                if supplier is not None:
                    session.delete(supplier)
            if location_id is not None:
                location = session.get(StockLocation, location_id)
                if location is not None:
                    session.delete(location)

    def test_purchase_without_location_credits_default_location(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.warehouse_controller import WarehouseController
        from app.services.purchase_service import PurchaseLine, PurchaseService

        default_id = WarehouseController.ensure_default_location()
        pid = PC.create(
            {"name": self._unique("Sucre ach-entrepot"), "sale_price": 1000, "purchase_price": 700, "quantity": 0}
        ).id
        purchase = PurchaseService.create(
            [PurchaseLine(pid, "Sucre ach-entrepot", 10, 700)], amount_paid=7000
        )
        try:
            self.assertEqual(WarehouseController.quantity_at(pid, default_id), 10)
        finally:
            self._cleanup(purchase_id=purchase.id, product_id=pid)

    def test_purchase_with_explicit_location_credits_that_location(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.warehouse_controller import WarehouseController
        from app.services.purchase_service import PurchaseLine, PurchaseService

        default_id = WarehouseController.ensure_default_location()
        other = WarehouseController.create_location(self._unique("Dépôt secondaire"))
        pid = PC.create(
            {"name": self._unique("Farine ach-entrepot"), "sale_price": 1000, "purchase_price": 700, "quantity": 0}
        ).id
        purchase = PurchaseService.create(
            [PurchaseLine(pid, "Farine ach-entrepot", 6, 700, None, other.id)], amount_paid=4200
        )
        try:
            self.assertEqual(WarehouseController.quantity_at(pid, other.id), 6)
            self.assertEqual(WarehouseController.quantity_at(pid, default_id), 0)
        finally:
            self._cleanup(purchase_id=purchase.id, product_id=pid, location_id=other.id)

    def test_cancel_purchase_reverses_stock_at_original_location(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.warehouse_controller import WarehouseController
        from app.services.purchase_service import PurchaseLine, PurchaseService

        default_id = WarehouseController.ensure_default_location()
        other = WarehouseController.create_location(self._unique("Dépôt annulation"))
        pid = PC.create(
            {"name": self._unique("Huile ach-entrepot"), "sale_price": 1000, "purchase_price": 700, "quantity": 0}
        ).id
        purchase = PurchaseService.create(
            [PurchaseLine(pid, "Huile ach-entrepot", 4, 700, None, other.id)], amount_paid=2800
        )
        try:
            self.assertEqual(WarehouseController.quantity_at(pid, other.id), 4)

            PurchaseService.cancel_purchase(purchase.id)

            self.assertEqual(WarehouseController.quantity_at(pid, other.id), 0)
            self.assertEqual(WarehouseController.quantity_at(pid, default_id), 0)
        finally:
            self._cleanup(purchase_id=purchase.id, product_id=pid, location_id=other.id)

    def test_purchase_dialog_shows_location_combo_only_when_enabled(self):
        from PySide6.QtWidgets import QApplication

        from app.services import warehouse_features
        from app.ui.pages import purchases_page as mod

        QApplication.instance() or QApplication([])

        warehouse_features.set_enabled(False)
        dialog_off = mod.PurchaseDialog()
        self.assertIsNone(dialog_off.location)

        warehouse_features.set_enabled(True)
        dialog_on = mod.PurchaseDialog()
        self.assertIsNotNone(dialog_on.location)


if __name__ == "__main__":
    unittest.main()

"""Vérifie que les ventes (caisse) déstockent le bon lieu de stockage quand
le multi-entrepôt est activé, qu'elles refusent une vente si le lieu choisi
n'a pas assez de stock (même si le total global suffit), et que l'annulation
d'une vente restocke le lieu d'origine.

Mêmes précautions que ``tests/test_purchase_warehouse_location.py`` : base de
test partagée par toute la suite ``unittest discover`` au sein d'un run,
nettoyage explicite de tout ce que chaque test crée.
"""

import os
import tempfile
import unittest
import uuid

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class SaleWarehouseLocationTest(unittest.TestCase):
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

    def _cleanup(self, *, sale_id=None, product_id=None, location_id=None):
        from sqlalchemy import delete

        from app.database.connection import session_scope
        from app.models.product import Product
        from app.models.sale import Sale
        from app.models.stock import StockMovement
        from app.models.warehouse import ProductStock, StockLocation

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
            if location_id is not None:
                location = session.get(StockLocation, location_id)
                if location is not None:
                    session.delete(location)

    def _product(self, name: str, stock: float = 0, *, location_id=None):
        """Crée un produit avec un stock global, et le reflète dans un lieu
        précis (ProductStock) si ``location_id`` est donné — pour garder le
        total global et le détail par lieu cohérents, comme en conditions
        réelles (un achat crédite toujours les deux)."""
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.warehouse_controller import WarehouseController

        product = PC.create(
            {"name": self._unique(name), "sale_price": 1000, "purchase_price": 700, "quantity": stock}
        )
        if location_id is not None and stock:
            WarehouseController.set_quantity(product.id, location_id, stock)
        return product

    def test_sale_without_location_debits_default_location(self):
        from app.controllers.warehouse_controller import WarehouseController
        from app.controllers.sale_controller import CartLine, PaymentLine, SaleController

        default_id = WarehouseController.ensure_default_location()
        product = self._product("Riz vente-entrepot", stock=10, location_id=default_id)

        line = CartLine(product_id=product.id, name=product.name, unit_price=1000, quantity=3, purchase_price=700)
        result = None
        try:
            result = SaleController.create_sale(
                lines=[line],
                payments=[PaymentLine(method="Espèces", amount=3000)],
                amount_received=3000,
                discount=0,
                user_id=1,
            )
            self.assertEqual(WarehouseController.quantity_at(product.id, default_id), 7)
        finally:
            self._cleanup(sale_id=result.sale_id if result else None, product_id=product.id)

    def test_sale_with_explicit_location_debits_that_location(self):
        from app.controllers.warehouse_controller import WarehouseController
        from app.controllers.sale_controller import CartLine, PaymentLine, SaleController

        default_id = WarehouseController.ensure_default_location()
        other = WarehouseController.create_location(self._unique("Dépôt vente"))
        product = self._product("Huile vente-entrepot", stock=5, location_id=other.id)

        line = CartLine(
            product_id=product.id, name=product.name, unit_price=1000, quantity=2,
            purchase_price=700, location_id=other.id,
        )
        result = None
        try:
            result = SaleController.create_sale(
                lines=[line],
                payments=[PaymentLine(method="Espèces", amount=2000)],
                amount_received=2000,
                discount=0,
                user_id=1,
            )
            self.assertEqual(WarehouseController.quantity_at(product.id, other.id), 3)
            self.assertEqual(WarehouseController.quantity_at(product.id, default_id), 0)
        finally:
            self._cleanup(sale_id=result.sale_id if result else None, product_id=product.id, location_id=other.id)

    def test_sale_rejected_when_chosen_location_lacks_stock(self):
        """Le total global suffit, mais le lieu choisi est vide : refusé."""
        from app.controllers.warehouse_controller import WarehouseController
        from app.controllers.sale_controller import (
            CartLine,
            InsufficientStockError,
            PaymentLine,
            SaleController,
        )

        default_id = WarehouseController.ensure_default_location()
        other = WarehouseController.create_location(self._unique("Dépôt vide"))
        # Tout le stock est dans le lieu par défaut, rien dans « other ».
        product = self._product("Savon vente-entrepot", stock=20, location_id=default_id)

        line = CartLine(
            product_id=product.id, name=product.name, unit_price=1000, quantity=2,
            purchase_price=700, location_id=other.id,
        )
        try:
            with self.assertRaises(InsufficientStockError):
                SaleController.create_sale(
                    lines=[line],
                    payments=[PaymentLine(method="Espèces", amount=2000)],
                    amount_received=2000,
                    discount=0,
                    user_id=1,
                )
            # Rien n'a bougé.
            self.assertEqual(WarehouseController.quantity_at(product.id, default_id), 20)
            self.assertEqual(WarehouseController.quantity_at(product.id, other.id), 0)
        finally:
            self._cleanup(product_id=product.id, location_id=other.id)

    def test_cancel_sale_restocks_original_location(self):
        from app.controllers.warehouse_controller import WarehouseController
        from app.controllers.sale_controller import CartLine, PaymentLine, SaleController

        default_id = WarehouseController.ensure_default_location()
        other = WarehouseController.create_location(self._unique("Dépôt annulation vente"))
        product = self._product("Lait vente-entrepot", stock=8, location_id=other.id)

        line = CartLine(
            product_id=product.id, name=product.name, unit_price=1000, quantity=3,
            purchase_price=700, location_id=other.id,
        )
        result = None
        try:
            result = SaleController.create_sale(
                lines=[line],
                payments=[PaymentLine(method="Espèces", amount=3000)],
                amount_received=3000,
                discount=0,
                user_id=1,
            )
            self.assertEqual(WarehouseController.quantity_at(product.id, other.id), 5)

            SaleController.cancel_sale(
                result.sale_id, restock=True, user_id=1, reason="Erreur de saisie test",
            )

            self.assertEqual(WarehouseController.quantity_at(product.id, other.id), 8)
            self.assertEqual(WarehouseController.quantity_at(product.id, default_id), 0)
        finally:
            self._cleanup(sale_id=result.sale_id if result else None, product_id=product.id, location_id=other.id)

    def test_pos_page_asks_location_only_when_multiple_active_locations(self):
        from unittest import mock

        from PySide6.QtWidgets import QApplication

        from app.controllers.warehouse_controller import WarehouseController
        from app.services import warehouse_features
        from app.ui.pages import pos_page as mod
        from app.ui.state import AppState

        QApplication.instance() or QApplication([])
        state = AppState()
        state.auth.login("admin", "admin")

        # Désactivé : jamais de question, pas de lieu choisi.
        warehouse_features.set_enabled(False)
        page = mod.POSPage(state)
        product = self._product("Thé vente-entrepot")
        try:
            with mock.patch.object(mod, "QInputDialog") as dlg:
                ok = page._before_add_to_cart(product)
                dlg.getItem.assert_not_called()
            self.assertTrue(ok)
            self.assertIsNone(page._pending_location_id)

            # Activé mais un seul lieu actif : pas de question non plus.
            warehouse_features.set_enabled(True)
            with mock.patch.object(mod, "QInputDialog") as dlg:
                ok = page._before_add_to_cart(product)
                dlg.getItem.assert_not_called()
            self.assertTrue(ok)

            # Activé avec un second lieu : demande le lieu, le mémorise.
            other = WarehouseController.create_location(self._unique("Dépôt caisse"))
            try:
                with mock.patch.object(mod, "QInputDialog") as dlg:
                    dlg.getItem.return_value = (other.name, True)
                    ok = page._before_add_to_cart(product)
                    dlg.getItem.assert_called_once()
                self.assertTrue(ok)
                self.assertEqual(page._pending_location_id, other.id)

                # Annulation du choix : l'ajout est refusé.
                with mock.patch.object(mod, "QInputDialog") as dlg:
                    dlg.getItem.return_value = (other.name, False)
                    ok = page._before_add_to_cart(product)
                self.assertFalse(ok)
            finally:
                self._cleanup(location_id=other.id)
        finally:
            self._cleanup(product_id=product.id)

    def test_product_dialog_shows_stock_by_location_when_enabled(self):
        from PySide6.QtWidgets import QApplication

        from app.controllers.warehouse_controller import WarehouseController
        from app.services import warehouse_features
        from app.ui.dialogs.product_dialog import ProductDialog

        QApplication.instance() or QApplication([])
        product = self._product("Sucre fiche-entrepot")
        other = WarehouseController.create_location(self._unique("Dépôt fiche"))
        WarehouseController.set_quantity(product.id, other.id, 12)
        try:
            warehouse_features.set_enabled(False)
            dialog_off = ProductDialog(product)
            self.assertIsNone(dialog_off._by_location_label)

            warehouse_features.set_enabled(True)
            dialog_on = ProductDialog(product)
            self.assertIsNotNone(dialog_on._by_location_label)
            self.assertIn(other.name, dialog_on._by_location_label.text())
            self.assertIn("12", dialog_on._by_location_label.text())

            # Nouveau produit (pas encore de fiche) : pas de détail à afficher.
            dialog_new = ProductDialog()
            self.assertIsNone(dialog_new._by_location_label)
        finally:
            self._cleanup(product_id=product.id, location_id=other.id)


if __name__ == "__main__":
    unittest.main()

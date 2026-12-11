"""Multi-entrepôt : bascule « Modules » + page Entrepôts (lieux, transferts).

Fonctionnalité optionnelle, désactivée par défaut. Active, un nouvel item
de navigation « Entrepôts » apparaît, et la page permet de créer des lieux
de stockage et d'y transférer du stock.
"""

import os
import tempfile
import unittest
import uuid
from unittest import mock

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("GESTION_DATA_DIR", tempfile.mkdtemp(prefix="gestion_warehouses_page_"))


class WarehousesPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from app.database.connection import init_database
        from app.database.seed import seed_all
        cls.app = QApplication.instance() or QApplication([])
        init_database()
        seed_all()

    def setUp(self):
        from app.services import warehouse_features
        self._was_enabled = warehouse_features.is_enabled()

    def tearDown(self):
        from app.services import warehouse_features
        warehouse_features.set_enabled(self._was_enabled)

    def _unique(self, base: str) -> str:
        return f"{base} {uuid.uuid4().hex[:8]}"

    def _state(self):
        from app.ui.state import AppState
        state = AppState()
        state.auth.login("admin", "admin")
        return state

    def test_nav_item_hidden_by_default(self):
        from app.services import warehouse_features
        from app.ui.main_window import build_nav_items
        warehouse_features.set_enabled(False)
        self.assertFalse(any(item[0] == "Entrepôts" for item in build_nav_items()))

    def test_nav_item_shown_when_enabled(self):
        from app.services import warehouse_features
        from app.ui.main_window import build_nav_items
        warehouse_features.set_enabled(True)
        self.assertTrue(any(item[0] == "Entrepôts" for item in build_nav_items()))

    def test_page_lists_created_location(self):
        from app.ui.pages.warehouses_page import WarehousesPage
        from app.controllers.warehouse_controller import WarehouseController

        name = self._unique("Dépôt Nord")
        WarehouseController.create_location(name)
        page = WarehousesPage(self._state())
        names = [page.location_table.item(row, 0).text() for row in range(page.location_table.rowCount())]
        self.assertIn(name, names)

    def test_transfer_from_page_updates_breakdown(self):
        from app.ui.pages.warehouses_page import WarehousesPage
        from app.controllers.warehouse_controller import WarehouseController
        from app.controllers.product_controller import ProductController

        product = ProductController.create({
            "name": self._unique("Produit Page Entrepôt"),
            "purchase_price": 100,
            "sale_price": 200,
            "quantity": 20,
            "min_stock": 0,
        })
        default_id = WarehouseController.ensure_default_location()
        WarehouseController.set_quantity(product.id, default_id, 20)
        annex = WarehouseController.create_location(self._unique("Dépôt Page Annexe"))

        page = WarehousesPage(self._state())
        page.refresh()
        row = next(i for i, p in enumerate(page._products) if p.id == product.id)
        page.product_table.selectRow(row)
        from_idx = page.from_location.findData(default_id)
        to_idx = page.to_location.findData(annex.id)
        self.assertGreaterEqual(from_idx, 0)
        self.assertGreaterEqual(to_idx, 0)
        page.from_location.setCurrentIndex(from_idx)
        page.to_location.setCurrentIndex(to_idx)
        page.transfer_qty.setValue(8)
        import app.ui.pages.warehouses_page as warehouses_page_mod
        with mock.patch.object(warehouses_page_mod, "info") as info_mock:
            page._do_transfer()
        info_mock.assert_called_once()

        self.assertAlmostEqual(WarehouseController.quantity_at(product.id, default_id), 12.0)
        self.assertAlmostEqual(WarehouseController.quantity_at(product.id, annex.id), 8.0)

    def test_default_location_toggle_is_blocked(self):
        from app.ui.pages.warehouses_page import WarehousesPage
        from app.controllers.warehouse_controller import WarehouseController

        default_id = WarehouseController.ensure_default_location()
        page = WarehousesPage(self._state())
        page.refresh()
        row = page._location_ids.index(default_id)
        page.location_table.selectRow(row)
        import app.ui.pages.warehouses_page as warehouses_page_mod
        with mock.patch.object(warehouses_page_mod, "warn") as warn_mock:
            page._toggle_active_location()  # doit juste avertir, pas lever d'exception
        warn_mock.assert_called_once()
        locations = {loc.id: loc for loc in WarehouseController.list_locations(include_inactive=True)}
        self.assertTrue(locations[default_id].is_active)


if __name__ == "__main__":
    unittest.main()

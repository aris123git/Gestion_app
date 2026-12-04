"""Tests NexaGes : profil produit, avoirs, tables / commandes Maquis."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest

_DATA_DIR = tempfile.mkdtemp(prefix="nexages_")
os.environ["GESTION_DATA_DIR"] = _DATA_DIR
os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Pas de produit forcé via env pour tester le fichier.
os.environ.pop("NEXAGES_PRODUCT", None)

from app import config  # noqa: E402
from app.database.connection import engine, init_database  # noqa: E402
from app.database.seed import seed_all  # noqa: E402
from app.services import (  # noqa: E402
    avoir_service,
    order_service,
    product_profile,
    table_service,
)
class ProductProfileTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_database()
        seed_all()

    @classmethod
    def tearDownClass(cls) -> None:
        engine.dispose()
        shutil.rmtree(config.DATA_DIR, ignore_errors=True)

    def test_chantiers_product(self):
        product_profile.set_product("chantier")
        self.assertEqual(product_profile.get_product(), product_profile.PRODUCT_CHANTIERS)
        self.assertTrue(product_profile.is_chantiers())
        self.assertEqual(product_profile.product_label(), "Chantier Pro")
        self.assertFalse(product_profile.is_gestion())

    def setUp(self) -> None:
        path = product_profile.profile_path()
        if path.exists():
            path.unlink()
        os.environ.pop("NEXAGES_PRODUCT", None)

    def test_set_and_get_maquis(self) -> None:
        self.assertFalse(product_profile.is_product_chosen())
        product_profile.set_product(product_profile.PRODUCT_MAQUIS)
        self.assertTrue(product_profile.is_product_chosen())
        self.assertTrue(product_profile.is_maquis())
        self.assertEqual(product_profile.product_label(), "Maquis Caisse")
        from app.services import catalog_features

        self.assertTrue(catalog_features.product_images_enabled())
        self.assertTrue(catalog_features.category_browser_enabled())

    def test_nav_differs_by_product(self) -> None:
        from app.ui.main_window import build_nav_items

        product_profile.set_product(product_profile.PRODUCT_GESTION)
        gestion_labels = {item[0] for item in build_nav_items()}
        self.assertNotIn("Avoirs", gestion_labels)      # Avoirs est un onglet de Clients
        self.assertNotIn("Tables", gestion_labels)

        product_profile.set_product(product_profile.PRODUCT_MAQUIS)
        maquis_labels = {item[0] for item in build_nav_items()}
        self.assertIn("Tables", maquis_labels)
        self.assertIn("Commandes", maquis_labels)
        self.assertIn("Avoirs", maquis_labels)
        self.assertNotIn("Achats", maquis_labels)
        self.assertNotIn("Fournisseurs", maquis_labels)

    def test_restaurant_shop_type_behaves_like_maquis(self) -> None:
        """Un commerce « Restaurant » (ou « Maquis ») a besoin des
        tables/commandes même si le produit installé reste Gestion App."""
        from app.services import settings_service

        product_profile.set_product(product_profile.PRODUCT_GESTION)
        settings_service.save_shop_info(shop_type="Boutique")
        self.assertFalse(product_profile.is_maquis())

        settings_service.save_shop_info(shop_type="Restaurant")
        self.assertTrue(product_profile.is_maquis())

        from app.ui.main_window import build_nav_items

        labels = {item[0] for item in build_nav_items()}
        self.assertIn("Tables", labels)
        self.assertIn("Commandes", labels)

        settings_service.save_shop_info(shop_type="Maquis")
        self.assertTrue(product_profile.is_maquis())

        settings_service.save_shop_info(shop_type="Buvette / Bar")
        self.assertTrue(product_profile.is_maquis())

        # Revenir à un type de commerce ordinaire désactive de nouveau le mode.
        settings_service.save_shop_info(shop_type="Boutique")
        self.assertFalse(product_profile.is_maquis())

    def test_btp_shop_type_behaves_like_chantiers(self) -> None:
        """« BTP / Chantier » comme type de commerce active Chantier Pro,
        même si le produit installé reste Gestion App — même mécanisme que
        Restaurant/Maquis pour Maquis Caisse."""
        from app.services import settings_service

        product_profile.set_product(product_profile.PRODUCT_GESTION)
        settings_service.save_shop_info(shop_type="Boutique")
        self.assertFalse(product_profile.is_chantiers())

        settings_service.save_shop_info(shop_type="BTP / Chantier")
        self.assertTrue(product_profile.is_chantiers())
        self.assertFalse(product_profile.is_maquis())

        settings_service.save_shop_info(shop_type="Boutique")
        self.assertFalse(product_profile.is_chantiers())

    def test_profit_loyalty_on_both_products(self) -> None:
        product_profile.set_product(product_profile.PRODUCT_GESTION)
        self.assertTrue(product_profile.supports_profit_loyalty())
        self.assertIn(
            "fidélité",
            product_profile.PRODUCT_DESCRIPTIONS[
                product_profile.PRODUCT_GESTION
            ].lower(),
        )
        product_profile.set_product(product_profile.PRODUCT_MAQUIS)
        self.assertTrue(product_profile.supports_profit_loyalty())
        self.assertIn(
            "fidélité",
            product_profile.PRODUCT_DESCRIPTIONS[
                product_profile.PRODUCT_MAQUIS
            ].lower(),
        )


class AvoirTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_database()
        seed_all()

    def test_create_and_redeem(self) -> None:
        avoir = avoir_service.AvoirService.create(
            amount=5000, customer_name="Jean", reason="Geste"
        )
        self.assertEqual(float(avoir.amount_remaining), 5000)
        updated = avoir_service.AvoirService.redeem(avoir.id, 2000)
        self.assertEqual(float(updated.amount_remaining), 3000)
        self.assertIn("partiel", updated.status)


class MaquisTablesOrdersTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_database()
        seed_all()

    def test_defaults_and_open_order(self) -> None:
        table_service.TableService.ensure_defaults()
        tables = table_service.TableService.list()
        self.assertGreaterEqual(len(tables), 1)
        free = next(t for t in tables if t.status == "libre")
        order = order_service.OrderService.open_on_table(free.id)
        self.assertTrue(order.public_id.startswith("CMD-"))
        opens = order_service.OrderService.list_open()
        self.assertTrue(any(o.id == order.id for o in opens))
        order_service.OrderService.mark_paid(order.id)
        tables2 = table_service.TableService.list()
        t2 = next(t for t in tables2 if t.id == free.id)
        self.assertEqual(t2.status, "libre")

    def test_mark_served(self) -> None:
        from app.models.open_order import STATUS_SERVED
        from app.services.order_service import OrderService
        from app.services.table_service import TableService

        TableService.ensure_defaults()
        tables = TableService.list()
        self.assertTrue(tables)
        order = OrderService.open_on_table(tables[0].id)
        served = OrderService.mark_served(order.id)
        self.assertEqual(served.status, STATUS_SERVED)
        open_ids = {o.id for o in OrderService.list_open()}
        self.assertIn(served.id, open_ids)

    def test_upsert_cart_merges_on_same_table(self) -> None:
        from app.controllers.sale_controller import CartLine

        table_service.TableService.ensure_defaults()
        free = next(t for t in table_service.TableService.list() if t.status == "libre")
        line = CartLine(
            product_id=None,
            name="Test",
            unit_price=1000.0,
            quantity=1.0,
            purchase_price=0.0,
        )
        o1 = order_service.OrderService.upsert_cart_for_table(
            [line], table_id=free.id, table_label=free.display_name
        )
        line2 = CartLine(
            product_id=None,
            name="Test",
            unit_price=1000.0,
            quantity=2.0,
            purchase_price=0.0,
        )
        o2 = order_service.OrderService.upsert_cart_for_table(
            [line2], table_id=free.id, table_label=free.display_name
        )
        self.assertEqual(o1.id, o2.id)
        loaded = order_service.OrderService.get(o2.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded.items), 2)
        self.assertEqual(float(loaded.total), 3000.0)


if __name__ == "__main__":
    unittest.main()

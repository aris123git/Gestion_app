"""Multi-entrepôt (fonctionnalité optionnelle, désactivée par défaut) :

- La bascule ``warehouse_features.is_enabled()`` est fausse par défaut.
- À l'initialisation de la base, un lieu de stockage par défaut
  (« Magasin principal ») est créé et reçoit la quantité existante de
  chaque produit (``Product.quantity``) — sans rien changer pour les
  commerces à un seul lieu.
- Le contrôleur permet de créer des lieux et de transférer du stock
  entre eux.
"""

import os
import tempfile
import unittest
import uuid

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# NOTE isolation : ``GESTION_DATA_DIR`` n'a d'effet qu'à la toute première
# importation de ``app.config`` dans le process (les chemins y sont figés
# au niveau module). Comme ``python -m unittest discover`` importe tous les
# fichiers de tests dans un seul process, cette base SQLite est en pratique
# partagée par l'ensemble de la suite : on évite donc ici toute assertion
# sur un total global (ex. nombre de lignes d'une table) et on utilise des
# noms de lieux uniques par test, comme le fait déjà le reste de la suite.
os.environ.setdefault("GESTION_DATA_DIR", tempfile.mkdtemp(prefix="gestion_warehouse_"))


class WarehouseMultiLocationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.database.connection import init_database
        from app.database.seed import seed_all
        init_database()
        seed_all()

    def _unique(self, base: str) -> str:
        return f"{base} {uuid.uuid4().hex[:8]}"

    def _create_product(self, name=None, quantity=50):
        from app.controllers.product_controller import ProductController
        return ProductController.create({
            "name": name or self._unique("Produit Test Entrepôt"),
            "purchase_price": 100,
            "sale_price": 200,
            "quantity": quantity,
            "min_stock": 0,
        })

    def test_feature_disabled_by_default(self):
        from app.services import warehouse_features
        self.assertFalse(warehouse_features.is_enabled())

    def test_can_toggle_feature(self):
        from app.services import warehouse_features
        warehouse_features.set_enabled(True)
        self.assertTrue(warehouse_features.is_enabled())
        warehouse_features.set_enabled(False)
        self.assertFalse(warehouse_features.is_enabled())

    def test_default_location_created_and_mirrors_existing_quantity(self):
        from app.controllers.warehouse_controller import WarehouseController
        from app.models.warehouse import DEFAULT_LOCATION_NAME

        product = self._create_product(quantity=30)
        # Ré-exécute l'initialisation (idempotente) pour simuler le
        # comportement réel : la base existe déjà, on relance l'app.
        from app.database.connection import init_database
        init_database()

        locations = WarehouseController.list_locations()
        defaults = [loc for loc in locations if loc.is_default]
        self.assertEqual(len(defaults), 1, "un seul lieu par défaut, quel que soit le nombre d'autres lieux")
        self.assertEqual(defaults[0].name, DEFAULT_LOCATION_NAME)
        self.assertAlmostEqual(
            WarehouseController.quantity_at(product.id, defaults[0].id), 30.0
        )

    def test_backfill_is_idempotent_and_does_not_overwrite_manual_changes(self):
        from app.controllers.warehouse_controller import WarehouseController
        from app.database.connection import init_database

        product = self._create_product(quantity=30)
        default_id = WarehouseController.ensure_default_location()
        WarehouseController.set_quantity(product.id, default_id, 999)
        init_database()  # ré-exécution : ne doit pas écraser la valeur ajustée
        self.assertAlmostEqual(
            WarehouseController.quantity_at(product.id, default_id), 999.0
        )

    def test_create_location_rejects_duplicate_name(self):
        from app.controllers.warehouse_controller import WarehouseController
        name = self._unique("Dépôt annexe")
        WarehouseController.create_location(name)
        with self.assertRaises(ValueError):
            WarehouseController.create_location(name)

    def test_default_location_cannot_be_deactivated(self):
        from app.controllers.warehouse_controller import WarehouseController
        default_id = WarehouseController.ensure_default_location()
        with self.assertRaises(ValueError):
            WarehouseController.set_active(default_id, False)

    def test_transfer_moves_quantity_between_locations(self):
        from app.controllers.warehouse_controller import WarehouseController

        product = self._create_product(quantity=30)
        default_id = WarehouseController.ensure_default_location()
        # ProductController.create() ne peuple pas ProductStock lui-même
        # (ce sera branché dans une étape ultérieure) : on fixe le stock de
        # départ explicitement, comme le ferait le futur flux d'achat/vente.
        WarehouseController.set_quantity(product.id, default_id, 30)
        annex = WarehouseController.create_location(self._unique("Dépôt annexe"))
        WarehouseController.transfer(product.id, default_id, annex.id, 10)
        self.assertAlmostEqual(WarehouseController.quantity_at(product.id, default_id), 20.0)
        self.assertAlmostEqual(WarehouseController.quantity_at(product.id, annex.id), 10.0)

    def test_transfer_rejects_insufficient_stock(self):
        from app.controllers.warehouse_controller import WarehouseController

        product = self._create_product(quantity=5)
        default_id = WarehouseController.ensure_default_location()
        annex = WarehouseController.create_location(self._unique("Dépôt annexe"))
        with self.assertRaises(ValueError):
            WarehouseController.transfer(product.id, default_id, annex.id, 999)

    def test_transfer_rejects_same_location(self):
        from app.controllers.warehouse_controller import WarehouseController

        product = self._create_product(quantity=5)
        default_id = WarehouseController.ensure_default_location()
        with self.assertRaises(ValueError):
            WarehouseController.transfer(product.id, default_id, default_id, 1)


if __name__ == "__main__":
    unittest.main()

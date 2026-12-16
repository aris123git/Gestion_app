"""Bascule démo : 5 clics sur le libellé produit (Paramètres) permettent de
changer de produit NexaGes (Gestion App / Maquis Caisse / Chantier Pro) sans
repasser par l'assistant de premier démarrage."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXAPOS_SKIP_ACTIVATION", "1")


class ProductProfileSwitchTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.mkdtemp(prefix="gestion_product_switch_")
        os.environ["GESTION_DATA_DIR"] = self._dir
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from app.database.connection import engine, init_database
        from app.database.seed import seed_all
        engine.dispose()
        init_database()
        seed_all()
        # Le fichier de profil produit (nexages_product.dat) est partagé par tout
        # le process de test (comme DATA_DIR) : d'autres fichiers de test
        # appellent set_product() et ne reviennent pas forcément à Gestion App.
        # On force donc un état de départ connu ici plutôt que de supposer le défaut.
        from app.services import product_profile
        product_profile.set_product(product_profile.PRODUCT_GESTION)

    def tearDown(self):
        from app.database.connection import engine
        engine.dispose()
        shutil.rmtree(self._dir, ignore_errors=True)

    def _page(self):
        from app.ui.pages.settings_page import SettingsPage
        from app.ui.state import AppState
        state = AppState()
        state.auth.login("admin", "admin")
        return SettingsPage(state)

    def _click_label(self, page, times: int) -> None:
        from PySide6.QtCore import QEvent
        for _ in range(times):
            page.eventFilter(page.product_profile_label, QEvent(QEvent.Type.MouseButtonPress))

    def test_four_clicks_do_not_open_switcher(self):
        from app.ui.pages import settings_page

        page = self._page()
        with mock.patch.object(settings_page, "QInputDialog") as dlg:
            self._click_label(page, 4)
            dlg.getItem.assert_not_called()

    def test_five_clicks_then_confirm_switches_product(self):
        from app.ui.pages import settings_page
        from app.services import product_profile

        page = self._page()
        self.assertEqual(product_profile.require_product(), product_profile.PRODUCT_GESTION)
        with mock.patch.object(settings_page, "QInputDialog") as dlg, \
             mock.patch.object(settings_page, "confirm", return_value=True), \
             mock.patch("app.ui.relaunch.relaunch_application") as relaunch:
            dlg.getItem.return_value = (product_profile.PRODUCT_LABELS[product_profile.PRODUCT_MAQUIS], True)
            self._click_label(page, 5)
            dlg.getItem.assert_called_once()
            relaunch.assert_called_once()
        self.assertEqual(product_profile.get_product(), product_profile.PRODUCT_MAQUIS)

    def test_declining_confirmation_keeps_product(self):
        from app.ui.pages import settings_page
        from app.services import product_profile

        page = self._page()
        with mock.patch.object(settings_page, "QInputDialog") as dlg, \
             mock.patch.object(settings_page, "confirm", return_value=False), \
             mock.patch("app.ui.relaunch.relaunch_application") as relaunch:
            dlg.getItem.return_value = (product_profile.PRODUCT_LABELS[product_profile.PRODUCT_CHANTIERS], True)
            self._click_label(page, 5)
            relaunch.assert_not_called()
        self.assertEqual(product_profile.require_product(), product_profile.PRODUCT_GESTION)


if __name__ == "__main__":
    unittest.main()

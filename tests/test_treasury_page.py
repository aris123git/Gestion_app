"""Écran Trésorerie : soldes affichés, dépôt/retrait, droits d'accès."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

_D = tempfile.mkdtemp(prefix="gestion_treasury_ui_")
os.environ["GESTION_DATA_DIR"] = _D
os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from app.database.connection import engine, init_database  # noqa: E402
from app.database.seed import seed_all  # noqa: E402
from app.services import accounting_service as acc  # noqa: E402
from app.services import permissions as perms  # noqa: E402
from app.services import treasury_service  # noqa: E402
from app.ui.state import AppState  # noqa: E402


class TreasuryPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        init_database()
        seed_all()
        cls.keep = []

    @classmethod
    def tearDownClass(cls):
        engine.dispose()
        shutil.rmtree(_D, ignore_errors=True)

    def _state(self, role=perms.ROLE_ADMIN):
        state = AppState()
        state.auth.login("admin", "admin")
        if role != perms.ROLE_ADMIN and hasattr(state.auth, "_current_user"):
            state.auth._current_user.role = role
        self.keep.append(state)
        return state

    def _page(self, role=perms.ROLE_ADMIN):
        from app.ui.pages.treasury_page import TreasuryPage

        page = TreasuryPage(self._state(role))
        self.keep.append(page)
        return page

    def test_cards_show_current_balances(self):
        import datetime

        entry_id = acc.add_manual_entry(datetime.date.today(), "Capital test UI", "571", "101", 42_000)
        self.addCleanup(acc.delete_manual_entry, entry_id)
        page = self._page()
        from app.utils.helpers import format_money
        from app.services import settings_service
        currency = settings_service.get_currency()
        bal = treasury_service.balances()
        self.assertEqual(page.cash_value.text(), format_money(bal["cash"], currency))
        self.assertEqual(page.bank_value.text(), format_money(bal["bank"], currency))

    def test_deposit_button_opens_dialog_and_refreshes_table(self):
        import datetime

        entry_id = acc.add_manual_entry(datetime.date.today(), "Capital test dépôt", "571", "101", 100_000)
        self.addCleanup(acc.delete_manual_entry, entry_id)
        page = self._page()
        rows_before = page.table.rowCount()
        with mock.patch("app.ui.pages.treasury_page._MoveDialog.exec", return_value=QDialog.DialogCode.Accepted), \
             mock.patch("app.ui.pages.treasury_page._MoveDialog.values", return_value=(20_000, "Sécurité")):
            page._deposit()
        self.assertEqual(page.table.rowCount(), rows_before + 1)
        self.addCleanup(lambda: acc.delete_manual_entry(page._movements[0][0]))

    def test_buttons_disabled_without_view_profits_permission(self):
        page = self._page(role=perms.ROLE_CASHIER)
        self.assertFalse(page.state.can(perms.VIEW_PROFITS))
        self.assertFalse(page.deposit_btn.isEnabled())
        self.assertFalse(page.withdraw_btn.isEnabled())
        self.assertFalse(page.delete_btn.isEnabled())

    def test_deposit_above_cash_balance_warns_and_does_not_create_entry(self):
        page = self._page()
        manual_count_before = len(acc.list_manual_entries())
        huge = treasury_service.balances()["cash"] + 10_000_000
        with mock.patch("app.ui.pages.treasury_page._MoveDialog.exec", return_value=QDialog.DialogCode.Accepted), \
             mock.patch("app.ui.pages.treasury_page._MoveDialog.values", return_value=(huge, "")), \
             mock.patch("app.ui.pages.treasury_page.warn") as warn_mock:
            page._deposit()
        warn_mock.assert_called_once()
        self.assertEqual(len(acc.list_manual_entries()), manual_count_before)


if __name__ == "__main__":
    unittest.main()

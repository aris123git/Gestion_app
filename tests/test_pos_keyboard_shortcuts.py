"""Raccourcis clavier caisse :

1. Dans la fenêtre « montant libre », la flèche du bas depuis le champ
   montant bascule en saisie quantité, et le bouton « Ajouter » est
   l'action par défaut (Entrée valide).
2. Dans le panier (caisse), Entrée (hors édition d'une cellule) ouvre le
   paiement.
3. Dans la fenêtre de paiement, Entrée paie tout en espèces et valide
   directement (équivalent à « Payer le total en espèces » + « Valider »).
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXAPOS_SKIP_ACTIVATION", "1")


class FreeAmountDialogKeyboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._dir = tempfile.mkdtemp(prefix="gestion_free_amount_kbd_")
        os.environ["GESTION_DATA_DIR"] = self._dir
        from app.database.connection import engine, init_database
        from app.database.seed import seed_all
        engine.dispose()
        init_database()
        seed_all()

    def tearDown(self):
        from app.database.connection import engine
        engine.dispose()
        shutil.rmtree(self._dir, ignore_errors=True)

    def _dialog(self, pack_content=10, unit_name="kg"):
        from app.ui.dialogs.free_amount_dialog import FreeAmountDialog
        return FreeAmountDialog(
            "Chinchard", 1_500, pack_content=pack_content, unit_name=unit_name
        )

    def test_ok_button_is_dialog_default(self):
        dlg = self._dialog()
        self.assertTrue(dlg.ok.isDefault())

    def test_down_arrow_in_amount_field_switches_to_quantity_mode(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent

        dlg = self._dialog()
        self.assertFalse(dlg._is_quantity_mode())
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)
        handled = dlg.eventFilter(dlg.custom, event)
        self.assertTrue(handled)
        self.assertTrue(dlg._is_quantity_mode())

    def test_down_arrow_is_ignored_once_already_in_quantity_mode(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent

        dlg = self._dialog()
        idx = dlg.mode.findData("quantity")
        dlg.mode.setCurrentIndex(idx)
        event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)
        handled = dlg.eventFilter(dlg.custom, event)
        self.assertFalse(handled)  # laisse le spin box gérer la flèche normalement


class PosCartEnterKeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._dir = tempfile.mkdtemp(prefix="gestion_pos_kbd_")
        os.environ["GESTION_DATA_DIR"] = self._dir
        from app.database.connection import engine, init_database
        from app.database.seed import seed_all
        engine.dispose()
        init_database()
        seed_all()

    def tearDown(self):
        from app.database.connection import engine
        engine.dispose()
        shutil.rmtree(self._dir, ignore_errors=True)

    def _page_with_one_cart_line(self):
        from app.controllers.product_controller import ProductController
        from app.controllers.sale_controller import CartLine
        from app.ui.pages.pos_page import POSPage
        from app.ui.state import AppState

        product = ProductController.create(
            {
                "name": "Article clavier caisse",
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
        state = AppState()
        state.auth.login("admin", "admin")
        page = POSPage(state)
        page.cart.append(
            CartLine(
                product_id=product.id,
                name=product.name,
                unit_price=float(product.sale_price),
                quantity=1,
                purchase_price=float(product.purchase_price),
            )
        )
        page._render_cart()
        return page

    def _enter_event(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)

    def test_enter_on_cart_opens_checkout_when_not_editing(self):
        from PySide6.QtWidgets import QAbstractItemView

        page = self._page_with_one_cart_line()
        self.assertEqual(page.cart_table.state(), QAbstractItemView.State.NoState)
        with mock.patch.object(page, "_checkout") as checkout_mock:
            handled = page.eventFilter(page.cart_table, self._enter_event())
        self.assertTrue(handled)
        checkout_mock.assert_called_once()

    def test_enter_on_cart_does_not_checkout_while_editing_a_cell(self):
        # En mode caisse normal (non « maquis »), la cellule Qté est couverte
        # par un widget stepper (QLineEdit dans une QWidget) : elle ne passe
        # donc jamais par l'éditeur d'item natif de la table. La cellule Prix
        # unitaire, elle, reste un QTableWidgetItem éditable au double-clic
        # (quand l'utilisateur a le droit de modifier les prix) : c'est donc
        # elle qui permet de déclencher réellement QAbstractItemView.EditingState.
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QAbstractItemView

        page = self._page_with_one_cart_line()
        page.show()
        QApplication.processEvents()
        try:
            price_item = page.cart_table.item(0, page.COL_PRICE)
            self.assertTrue(bool(price_item.flags() & Qt.ItemFlag.ItemIsEditable))
            page.cart_table.setCurrentItem(price_item)
            page.cart_table.editItem(price_item)
            QApplication.processEvents()
            self.assertEqual(page.cart_table.state(), QAbstractItemView.State.EditingState)
            with mock.patch.object(page, "_checkout") as checkout_mock:
                handled = page.eventFilter(page.cart_table, self._enter_event())
            self.assertFalse(handled)
            checkout_mock.assert_not_called()
        finally:
            page.close()

    def test_keypress_enter_opens_checkout_when_no_lineedit_focused(self):
        # Filet de sécurité : après un ajout via clic produit/scan, le focus
        # réel peut ne pas être précisément sur cart_table (ex. widget carte
        # produit sans politique de focus). Tant qu'aucun champ de saisie
        # n'a le focus, Entrée doit quand même ouvrir le paiement.
        from PySide6.QtWidgets import QApplication

        page = self._page_with_one_cart_line()
        page.show()
        QApplication.processEvents()
        page.setFocus()
        QApplication.processEvents()
        try:
            with mock.patch.object(page, "_checkout") as checkout_mock:
                page.keyPressEvent(self._enter_event())
            checkout_mock.assert_called_once()
        finally:
            page.close()

    def test_keypress_enter_in_search_field_does_not_open_checkout(self):
        # La recherche a sa propre signification pour Entrée (ajouter le
        # premier résultat) : ne doit jamais être court-circuitée.
        from PySide6.QtWidgets import QApplication

        page = self._page_with_one_cart_line()
        page.show()
        QApplication.processEvents()
        page._catalog.search_input.setFocus()
        QApplication.processEvents()
        try:
            with mock.patch.object(page, "_checkout") as checkout_mock:
                page.keyPressEvent(self._enter_event())
            checkout_mock.assert_not_called()
        finally:
            page.close()

    def test_ask_new_price_preselects_and_returns_current_value(self):
        from PySide6.QtWidgets import QDialog

        page = self._page_with_one_cart_line()
        with mock.patch.object(QDialog, "exec", return_value=1):
            value = page._ask_new_price(1_000.0)
        self.assertAlmostEqual(value, 1_000.0)

    def test_ask_new_price_returns_none_when_cancelled(self):
        from PySide6.QtWidgets import QDialog

        page = self._page_with_one_cart_line()
        with mock.patch.object(QDialog, "exec", return_value=0):
            value = page._ask_new_price(1_000.0)
        self.assertIsNone(value)


class PaymentDialogQuickCashTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.mkdtemp(prefix="gestion_payment_kbd_")
        os.environ["GESTION_DATA_DIR"] = self._dir
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from app.database.connection import engine, init_database
        from app.database.seed import seed_all
        engine.dispose()
        init_database()
        seed_all()

    def tearDown(self):
        from app.database.connection import engine
        engine.dispose()
        shutil.rmtree(self._dir, ignore_errors=True)

    def _dialog(self, **kwargs):
        from app.ui.dialogs.payment_dialog import PaymentDialog
        return PaymentDialog(10_000, **kwargs)

    def test_validate_button_is_dialog_default(self):
        dialog = self._dialog()
        self.assertTrue(dialog.validate.isDefault())

    def test_quick_cash_confirm_pays_all_cash_and_accepts(self):
        dialog = self._dialog()
        dialog._quick_cash_confirm()
        self.assertTrue(dialog.result())
        self.assertEqual(len(dialog.result_payments), 1)
        payment = dialog.result_payments[0]
        self.assertEqual(payment.method, "Espèces")
        self.assertAlmostEqual(payment.amount, 10_000.0)
        self.assertAlmostEqual(dialog.amount_received, 10_000.0)
        self.assertEqual(dialog.change_due, 0.0)

    def test_quick_cash_confirm_splits_cash_and_debt_for_known_client(self):
        from app.controllers.client_controller import ClientController

        client = ClientController.create({"name": "Client Test Dette", "phone": "70000000"})
        dialog = self._dialog()
        dialog._on_client_picked(client.id)
        dialog.received_input.setValue(6_000)
        dialog._quick_cash_confirm()
        self.assertTrue(dialog.result())
        self.assertTrue(dialog.use_credit)
        self.assertEqual(dialog.result_client_id, client.id)
        amounts = {p.method: p.amount for p in dialog.result_payments}
        self.assertAlmostEqual(amounts.get("Espèces", 0.0), 6_000.0)
        self.assertAlmostEqual(amounts.get(dialog.credit_method, 0.0), 4_000.0)

    def test_quick_cash_confirm_prompts_for_client_name_when_none_entered(self):
        from types import SimpleNamespace

        dialog = self._dialog()
        dialog.received_input.setValue(6_000)
        fake_client = SimpleNamespace(id=4242, name="Nouveau Client Clavier")
        with mock.patch(
            "app.ui.dialogs.payment_dialog.QInputDialog.getText",
            return_value=("Nouveau Client Clavier", True),
        ) as getText_mock, mock.patch.object(
            dialog, "_create_client_quick", return_value=fake_client
        ) as create_mock:
            dialog._quick_cash_confirm()
        getText_mock.assert_called_once()
        create_mock.assert_called_once_with("Nouveau Client Clavier")
        self.assertTrue(dialog.result())
        self.assertEqual(dialog.result_client_id, 4242)
        amounts = {p.method: p.amount for p in dialog.result_payments}
        self.assertAlmostEqual(amounts.get("Espèces", 0.0), 6_000.0)
        self.assertAlmostEqual(amounts.get(dialog.credit_method, 0.0), 4_000.0)

    def test_quick_cash_confirm_does_not_validate_when_client_name_declined(self):
        dialog = self._dialog()
        dialog.received_input.setValue(6_000)
        with mock.patch(
            "app.ui.dialogs.payment_dialog.QInputDialog.getText",
            return_value=("", False),
        ):
            dialog._quick_cash_confirm()
        self.assertFalse(dialog.result())
        self.assertEqual(dialog.result_payments, [])


if __name__ == "__main__":
    unittest.main()

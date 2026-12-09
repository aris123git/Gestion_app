"""Fenêtre « Nouveau client » (ContactDialog) : Entrée doit valider le
formulaire, comme le bouton « Enregistrer ».

Contexte : en cliquant sur « Mettre tout en dette » dans le paiement, si
aucun client n'est sélectionné, cette fenêtre s'ouvre pour en créer un.
L'utilisateur tape le nom puis s'attend à pouvoir valider avec Entrée sans
avoir à cliquer sur « Enregistrer » à la souris.
"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXAPOS_SKIP_ACTIVATION", "1")


class ContactDialogEnterKeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_enter_in_name_field_saves_like_the_button(self):
        from app.ui.dialogs.contact_dialog import ContactDialog

        dialog = ContactDialog("Nouveau client")
        dialog.name.setText("Moussa Traoré")
        dialog.name.returnPressed.emit()
        self.assertIsNotNone(dialog.data)
        self.assertEqual(dialog.data["name"], "Moussa Traoré")
        self.assertTrue(dialog.result())  # dialogue accepté (comme un clic Enregistrer)

    def test_enter_in_phone_field_saves_too(self):
        from app.ui.dialogs.contact_dialog import ContactDialog

        dialog = ContactDialog("Nouveau client")
        dialog.phone.setText("70000000")
        dialog.phone.returnPressed.emit()
        self.assertIsNotNone(dialog.data)
        self.assertEqual(dialog.data["phone"], "70000000")

    def test_enter_with_empty_name_and_phone_shows_warning_and_does_not_save(self):
        from unittest import mock

        from app.ui.dialogs.contact_dialog import ContactDialog

        dialog = ContactDialog("Nouveau client")
        with mock.patch("app.ui.dialogs.contact_dialog.warn") as warn_mock:
            dialog.name.returnPressed.emit()
            warn_mock.assert_called_once()
        self.assertIsNone(dialog.data)

    def test_save_button_is_the_dialog_default(self):
        from app.ui.dialogs.contact_dialog import ContactDialog

        dialog = ContactDialog("Nouveau client")
        from PySide6.QtWidgets import QPushButton
        save_buttons = [b for b in dialog.findChildren(QPushButton) if b.text() == "Enregistrer"]
        self.assertEqual(len(save_buttons), 1)
        self.assertTrue(save_buttons[0].isDefault())


if __name__ == "__main__":
    unittest.main()

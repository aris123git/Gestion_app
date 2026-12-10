"""Un clic (ou une tabulation) dans un champ de montant (MoneySpinBox)
doit sélectionner tout le texte, pour pouvoir retaper directement la
valeur sans avoir à l'effacer à la main — utilisé dans le panier et sur
la page de paiement."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class MoneySpinBoxSelectAllTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _focus_in_event(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QFocusEvent
        return QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason)

    def test_focus_in_selects_all_text(self):
        from app.ui.widgets.money_spin import MoneySpinBox

        spin = MoneySpinBox()
        spin.setRange(0, 1_000_000)
        spin.setValue(12_500)
        spin.focusInEvent(self._focus_in_event())
        line_edit = spin.lineEdit()
        self.assertEqual(line_edit.selectedText(), line_edit.text())
        self.assertTrue(len(line_edit.selectedText()) > 0)

    def test_focus_in_selects_all_after_value_change(self):
        from app.ui.widgets.money_spin import MoneySpinBox

        spin = MoneySpinBox()
        spin.setRange(0, 1_000_000)
        spin.setValue(1_000)
        spin.setValue(2_750.5)
        spin.focusInEvent(self._focus_in_event())
        line_edit = spin.lineEdit()
        self.assertEqual(line_edit.selectedText(), line_edit.text())


if __name__ == "__main__":
    unittest.main()

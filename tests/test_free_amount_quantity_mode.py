"""Vente montant libre : en plus du montant, le caissier peut saisir une
quantité (unité de base, carton ou demi-carton) et le montant se calcule
automatiquement — pour éviter le calcul mental inverse."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXAPOS_SKIP_ACTIVATION", "1")


class FreeAmountQuantityModeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _dialog(self, pack_content=0.0, unit_name="kg"):
        from app.ui.dialogs.free_amount_dialog import FreeAmountDialog
        return FreeAmountDialog(
            "Chinchard",
            1_500,
            pack_content=pack_content,
            unit_name=unit_name,
        )

    def test_amount_mode_is_default_and_unchanged(self):
        # Widget jamais affiché (pas de show()/exec()) : isVisible() vaut
        # toujours False ici ; isHidden() reflète le setVisible() explicite.
        dlg = self._dialog(pack_content=10, unit_name="kg")
        self.assertFalse(dlg._is_quantity_mode())
        self.assertFalse(dlg.amount_group.isHidden())
        self.assertTrue(dlg.qty_group.isHidden())

    def test_quantity_mode_base_unit_computes_amount(self):
        dlg = self._dialog(pack_content=10, unit_name="kg")
        idx = dlg.mode.findData("quantity")
        dlg.mode.setCurrentIndex(idx)
        self.assertTrue(dlg._is_quantity_mode())
        self.assertFalse(dlg.qty_group.isHidden())
        dlg.qty_input.setValue(0.2)  # 0,2 kg
        self.assertTrue(dlg.ok.isEnabled())
        dlg._confirm_custom()
        self.assertAlmostEqual(dlg.amount, 300.0)  # 0,2 kg x 1500 F/kg

    def test_quantity_mode_carton_unit_computes_amount(self):
        dlg = self._dialog(pack_content=10, unit_name="kg")
        idx = dlg.mode.findData("quantity")
        dlg.mode.setCurrentIndex(idx)
        # Sélectionne l'entrée "Carton" (index 1 : 0=kg, 1=carton, 2=demi-carton).
        dlg.qty_unit.setCurrentIndex(1)
        dlg.qty_input.setValue(1)  # 1 carton = 10 kg
        dlg._confirm_custom()
        self.assertAlmostEqual(dlg.amount, 15_000.0)  # 10 kg x 1500 F/kg

    def test_quantity_mode_half_carton_unit_computes_amount(self):
        dlg = self._dialog(pack_content=10, unit_name="kg")
        idx = dlg.mode.findData("quantity")
        dlg.mode.setCurrentIndex(idx)
        dlg.qty_unit.setCurrentIndex(2)  # demi-carton = 5 kg
        dlg.qty_input.setValue(1)
        dlg._confirm_custom()
        self.assertAlmostEqual(dlg.amount, 7_500.0)  # 5 kg x 1500 F/kg

    def test_no_pack_content_hides_carton_options(self):
        dlg = self._dialog(pack_content=0, unit_name="litre")
        self.assertEqual(dlg.qty_unit.count(), 1)  # seulement l'unité de base

    def test_zero_quantity_keeps_ok_disabled_in_quantity_mode(self):
        dlg = self._dialog(pack_content=10, unit_name="kg")
        idx = dlg.mode.findData("quantity")
        dlg.mode.setCurrentIndex(idx)
        self.assertFalse(dlg.ok.isEnabled())


if __name__ == "__main__":
    unittest.main()

"""Tests : trésorerie simplifiée (solde caisse/banque, dépôt, retrait).

Vitrine simple au-dessus de la comptabilité en partie double déjà testée
dans ``tests/test_accounting.py`` — mêmes écritures, donc même base de
données isolée (process-wide comme le reste de la suite ``unittest
discover`` : voir AGENTS.md) et même soin à nettoyer après soi.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import date

_DATA_DIR = tempfile.mkdtemp(prefix="gestion_treasury_")
os.environ["GESTION_DATA_DIR"] = _DATA_DIR
os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.database.connection import init_database  # noqa: E402
from app.database.seed import seed_all  # noqa: E402
from app.services import accounting_service as acc  # noqa: E402
from app.services import treasury_service  # noqa: E402


class TreasuryServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_database()
        seed_all()

    @classmethod
    def tearDownClass(cls) -> None:
        # NE PAS supprimer config.DATA_DIR ni appeler engine.dispose() ici :
        # tout le process ``unittest discover`` partage la même base (voir
        # AGENTS.md) — le faire a déjà cassé un autre fichier de test
        # (test_update_service.py, « unable to open database file »). Le
        # dossier temporaire ``_DATA_DIR`` créé en haut de ce fichier n'est de
        # toute façon pas celui réellement utilisé par ``app.config`` dans ce
        # process partagé ; rien à nettoyer ici, chaque test retire déjà ses
        # propres écritures manuelles.
        pass

    def setUp(self) -> None:
        # Capital de départ en caisse pour que les dépôts/retraits aient de
        # quoi travailler, sans dépendre des autres tests de la suite.
        self._capital_id = acc.add_manual_entry(date.today(), "Capital test trésorerie", "571", "101", 500_000)

    def tearDown(self) -> None:
        acc.delete_manual_entry(self._capital_id)
        for entry_id, *_rest in treasury_service.recent_movements(1000):
            acc.delete_manual_entry(entry_id)

    def test_deposit_moves_money_from_cash_to_bank(self) -> None:
        before = treasury_service.balances()
        treasury_service.deposit_to_bank(50_000, note="Dépôt test")
        after = treasury_service.balances()
        self.assertAlmostEqual(after["cash"], before["cash"] - 50_000)
        self.assertAlmostEqual(after["bank"], before["bank"] + 50_000)

    def test_withdraw_moves_money_from_bank_to_cash(self) -> None:
        treasury_service.deposit_to_bank(80_000)
        before = treasury_service.balances()
        treasury_service.withdraw_from_bank(30_000, note="Retrait test")
        after = treasury_service.balances()
        self.assertAlmostEqual(after["bank"], before["bank"] - 30_000)
        self.assertAlmostEqual(after["cash"], before["cash"] + 30_000)

    def test_deposit_rejects_amount_above_cash_balance(self) -> None:
        current = treasury_service.balances()["cash"]
        with self.assertRaises(ValueError):
            treasury_service.deposit_to_bank(current + 1_000_000)

    def test_withdraw_rejects_amount_above_bank_balance(self) -> None:
        with self.assertRaises(ValueError):
            treasury_service.withdraw_from_bank(1_000_000)

    def test_deposit_rejects_non_positive_amount(self) -> None:
        with self.assertRaises(ValueError):
            treasury_service.deposit_to_bank(0)
        with self.assertRaises(ValueError):
            treasury_service.deposit_to_bank(-10)

    def test_recent_movements_lists_deposits_and_withdrawals_with_note(self) -> None:
        treasury_service.deposit_to_bank(20_000, note="Sécurité")
        treasury_service.withdraw_from_bank(5_000, note="Achat matériel")
        moves = treasury_service.recent_movements()
        kinds_notes = [(kind, note) for (_id, _day, kind, note, _amount) in moves]
        self.assertIn(("Dépôt", "Sécurité"), kinds_notes)
        self.assertIn(("Retrait", "Achat matériel"), kinds_notes)

    def test_delete_movement_reverts_balances(self) -> None:
        before = treasury_service.balances()
        entry_id = treasury_service.deposit_to_bank(15_000)
        treasury_service.delete_movement(entry_id)
        after = treasury_service.balances()
        self.assertAlmostEqual(after["cash"], before["cash"])
        self.assertAlmostEqual(after["bank"], before["bank"])

    def test_balances_stay_consistent_with_accounting_cash_tab(self) -> None:
        """Le solde trésorerie doit toujours correspondre à ce que l'onglet
        « Trésorerie » de la page Comptabilité calcule pour la même date."""
        treasury_service.deposit_to_bank(10_000)
        data = acc.build(date.today(), date.today())
        acc_total = sum(r[5] for r in data["cash"]["rows"])
        self.assertAlmostEqual(acc_total, sum(treasury_service.balances().values()), places=2)


if __name__ == "__main__":
    unittest.main()

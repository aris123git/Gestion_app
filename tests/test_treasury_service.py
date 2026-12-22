"""Tests : trésorerie (caisse, mobile money, plusieurs comptes bancaires),
mouvements, réajustement et journal d'audit.

Vitrine au-dessus de la comptabilité en partie double déjà testée dans
``tests/test_accounting.py`` — mêmes écritures, donc même base de données
isolée (process-wide comme le reste de la suite ``unittest discover`` : voir
AGENTS.md) et même soin à nettoyer après soi.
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
from app.services import treasury_accounts  # noqa: E402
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
        # (test_update_service.py, « unable to open database file »). Rien à
        # nettoyer ici, chaque test retire déjà ses propres écritures.
        pass

    def setUp(self) -> None:
        # Capital de départ en caisse pour que les dépôts/retraits aient de
        # quoi travailler, sans dépendre des autres tests de la suite.
        self._capital_id = acc.add_manual_entry(date.today(), "Capital test trésorerie", "571", "101", 500_000)
        self._created_account_ids: list[int] = []

    def tearDown(self) -> None:
        acc.delete_manual_entry(self._capital_id)
        for entry_id, *_rest in treasury_service.recent_movements(1000):
            acc.delete_manual_entry(entry_id)
        for account_id in self._created_account_ids:
            try:
                treasury_accounts.deactivate_account(account_id)
            except ValueError:
                pass

    def _new_bank_account(self, name: str, **kwargs) -> str:
        account_id = treasury_service.create_bank_account(name, **kwargs)
        self._created_account_ids.append(account_id)
        return treasury_accounts.get_account_by_id(account_id).code

    def test_deposit_moves_money_from_cash_to_bank(self) -> None:
        before = treasury_service.summary()
        treasury_service.deposit_to_bank(50_000, note="Dépôt test")
        after = treasury_service.summary()
        self.assertAlmostEqual(after["cash"], before["cash"] - 50_000)
        self.assertAlmostEqual(after["bank_total"], before["bank_total"] + 50_000)

    def test_withdraw_moves_money_from_bank_to_cash(self) -> None:
        treasury_service.deposit_to_bank(80_000)
        before = treasury_service.summary()
        treasury_service.withdraw_from_bank(30_000, note="Retrait test")
        after = treasury_service.summary()
        self.assertAlmostEqual(after["bank_total"], before["bank_total"] - 30_000)
        self.assertAlmostEqual(after["cash"], before["cash"] + 30_000)

    def test_deposit_rejects_amount_above_cash_balance(self) -> None:
        current = treasury_service.summary()["cash"]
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

    def test_recent_movements_lists_deposits_and_withdrawals(self) -> None:
        treasury_service.deposit_to_bank(20_000, note="Sécurité")
        treasury_service.withdraw_from_bank(5_000, note="Achat matériel")
        moves = treasury_service.recent_movements()
        kinds = [kind for (_id, _day, kind, _label, _amount) in moves]
        labels = [label for (_id, _day, _kind, label, _amount) in moves]
        self.assertIn("Dépôt", kinds)
        self.assertIn("Retrait", kinds)
        self.assertTrue(any("Sécurité" in label for label in labels))
        self.assertTrue(any("Achat matériel" in label for label in labels))

    def test_delete_movement_reverts_balances(self) -> None:
        before = treasury_service.summary()
        entry_id = treasury_service.deposit_to_bank(15_000)
        treasury_service.delete_movement(entry_id)
        after = treasury_service.summary()
        self.assertAlmostEqual(after["cash"], before["cash"])
        self.assertAlmostEqual(after["bank_total"], before["bank_total"])

    def test_balances_stay_consistent_with_accounting_cash_tab(self) -> None:
        """Le solde trésorerie doit toujours correspondre à ce que l'onglet
        « Trésorerie » de la page Comptabilité calcule pour la même date."""
        treasury_service.deposit_to_bank(10_000)
        data = acc.build(date.today(), date.today())
        acc_total = sum(r[5] for r in data["cash"]["rows"])
        self.assertAlmostEqual(acc_total, treasury_service.summary()["total"], places=2)

    def test_create_bank_account_with_opening_balance(self) -> None:
        before_total = treasury_service.summary()["bank_total"]
        code = self._new_bank_account("UBA — Compte courant", bank_name="UBA", opening_balance=120_000)
        after = treasury_service.summary()
        self.assertAlmostEqual(after["bank_total"], before_total + 120_000)
        match = [b for b in after["banks"] if b["code"] == code]
        self.assertEqual(len(match), 1)
        self.assertAlmostEqual(match[0]["balance"], 120_000)
        self.assertEqual(match[0]["bank_name"], "UBA")

    def test_move_between_two_bank_accounts(self) -> None:
        code_a = self._new_bank_account("Compte A", opening_balance=100_000)
        code_b = self._new_bank_account("Compte B", opening_balance=0)
        treasury_service.move(code_a, code_b, 40_000, note="Virement interne")
        bal = treasury_service.balances_by_code()
        self.assertAlmostEqual(bal[code_a], 60_000)
        self.assertAlmostEqual(bal[code_b], 40_000)

    def test_adjust_balance_sets_new_balance_and_is_reversible(self) -> None:
        before = treasury_service.balances_by_code()["571"]
        entry_id = treasury_service.adjust_balance("571", before + 2_500, note="Comptage physique")
        self.assertAlmostEqual(treasury_service.balances_by_code()["571"], before + 2_500)
        treasury_service.delete_movement(entry_id)
        self.assertAlmostEqual(treasury_service.balances_by_code()["571"], before)

    def test_adjust_balance_rejects_when_already_correct(self) -> None:
        current = treasury_service.balances_by_code()["571"]
        with self.assertRaises(ValueError):
            treasury_service.adjust_balance("571", current)

    def test_move_rejects_identical_accounts(self) -> None:
        with self.assertRaises(ValueError):
            treasury_service.move("571", "571", 1_000)

    def test_ledger_global_running_balance_matches_total(self) -> None:
        treasury_service.deposit_to_bank(7_000, note="Pour le journal")
        rows = treasury_service.ledger(scope="global", limit=5)
        self.assertTrue(rows)
        self.assertAlmostEqual(rows[0]["balance"], treasury_service.summary()["total"], places=2)

    def test_ledger_cash_scope_only_tracks_cash_account(self) -> None:
        before = treasury_service.balances_by_code()["571"]
        treasury_service.deposit_to_bank(3_000, note="Vers banque")
        rows = treasury_service.ledger(scope="cash", limit=5)
        self.assertAlmostEqual(rows[0]["balance"], before - 3_000, places=2)


if __name__ == "__main__":
    unittest.main()

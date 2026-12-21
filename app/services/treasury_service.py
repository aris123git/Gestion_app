"""Trésorerie simplifiée : solde caisse / banque, dépôt et retrait.

Vitrine simple au-dessus de la comptabilité en partie double déjà existante
(``app/services/accounting_service.py``). Les mêmes écritures (ventes,
achats, dépenses, écritures manuelles…) alimentent les deux écrans, donc les
soldes affichés ici restent toujours cohérents avec l'onglet « Trésorerie »
de la page Comptabilité — on ne duplique aucune donnée, on ajoute juste un
raccourci pour l'opération la plus courante : déplacer de l'argent entre la
caisse et la banque, sans jargon comptable (pas de « compte débité/crédité »).
"""

from __future__ import annotations

from datetime import date
from typing import List, Optional, Tuple

from app.services import accounting_service as acc
from app.services.chart_of_accounts import CASH_ACCOUNTS, account_label

ACCOUNT_CASH = "571"
ACCOUNT_BANK = "521"
ACCOUNT_MOBILE = "585"

MOVE_DEPOSIT = "Dépôt en banque"
MOVE_WITHDRAW = "Retrait de la banque"


def balances() -> dict:
    """Solde actuel (à l'instant présent) de la caisse, de la banque et du
    mobile money — cumul depuis le début de l'activité."""
    entries = acc.generate_entries(date.today())
    bal = {code: 0.0 for code in CASH_ACCOUNTS}
    for entry in entries:
        for account, debit, credit in entry.lines:
            if account in bal:
                bal[account] += debit - credit
    return {
        "cash": round(bal.get(ACCOUNT_CASH, 0.0), 2),
        "bank": round(bal.get(ACCOUNT_BANK, 0.0), 2),
        "mobile": round(bal.get(ACCOUNT_MOBILE, 0.0), 2),
    }


def deposit_to_bank(amount: float, *, note: str = "", user_id: Optional[int] = None) -> int:
    """Dépôt : l'argent sort de la caisse et entre en banque."""
    amount = round(float(amount), 2)
    if amount <= 0:
        raise ValueError("Le montant doit être positif.")
    current = balances()
    if amount > current["cash"] + 0.009:
        raise ValueError(
            f"Vous ne pouvez pas déposer plus que ce qu'il y a en caisse "
            f"(disponible : {current['cash']:g})."
        )
    label = MOVE_DEPOSIT if not note.strip() else f"{MOVE_DEPOSIT} — {note.strip()}"
    return acc.add_manual_entry(date.today(), label, ACCOUNT_BANK, ACCOUNT_CASH, amount, user_id)


def withdraw_from_bank(amount: float, *, note: str = "", user_id: Optional[int] = None) -> int:
    """Retrait : l'argent sort de la banque et entre en caisse."""
    amount = round(float(amount), 2)
    if amount <= 0:
        raise ValueError("Le montant doit être positif.")
    current = balances()
    if amount > current["bank"] + 0.009:
        raise ValueError(
            f"Vous ne pouvez pas retirer plus que ce qu'il y a en banque "
            f"(disponible : {current['bank']:g})."
        )
    label = MOVE_WITHDRAW if not note.strip() else f"{MOVE_WITHDRAW} — {note.strip()}"
    return acc.add_manual_entry(date.today(), label, ACCOUNT_CASH, ACCOUNT_BANK, amount, user_id)


def recent_movements(limit: int = 30) -> List[Tuple[int, str, str, str, float]]:
    """Mouvements caisse <-> banque récents : (id, date, type, note, montant)."""
    bank_prefix = f"{ACCOUNT_BANK} "
    cash_prefix = f"{ACCOUNT_CASH} "
    out: List[Tuple[int, str, str, str, float]] = []
    for entry_id, day, label, debit_label, credit_label, amount in acc.list_manual_entries():
        if debit_label.startswith(bank_prefix) and credit_label.startswith(cash_prefix):
            kind = "Dépôt"
        elif debit_label.startswith(cash_prefix) and credit_label.startswith(bank_prefix):
            kind = "Retrait"
        else:
            continue
        note = label
        for prefix in (MOVE_DEPOSIT, MOVE_WITHDRAW):
            if note.startswith(prefix):
                note = note[len(prefix):].lstrip(" —").strip()
                break
        out.append((entry_id, day, kind, note, amount))
        if len(out) >= limit:
            break
    return out


def delete_movement(entry_id: int) -> None:
    acc.delete_manual_entry(entry_id)


def account_labels() -> dict:
    return {"cash": account_label(ACCOUNT_CASH), "bank": account_label(ACCOUNT_BANK), "mobile": account_label(ACCOUNT_MOBILE)}

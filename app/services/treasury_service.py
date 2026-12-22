"""Trésorerie : soldes caisse / banque(s) / mobile money, mouvements et audit.

Vitrine au-dessus de la comptabilité en partie double déjà existante
(``app/services/accounting_service.py``). Les mêmes écritures (ventes,
achats, dépenses, écritures manuelles…) alimentent les deux écrans, donc les
soldes affichés ici restent toujours cohérents avec l'onglet « Trésorerie »
de la page Comptabilité — on ne duplique aucune donnée.

Le compte « Banque » historique (code ``521``) est créé automatiquement dès
le premier accès (voir ``treasury_accounts``). L'utilisateur peut ensuite
créer d'autres comptes bancaires, chacun avec son propre solde et son propre
historique, le tout agrégé dans un « total banques ».
"""

from __future__ import annotations

from datetime import date
from typing import List, Optional

from app.services import accounting_service as acc
from app.services import audit_service, treasury_accounts
from app.services.chart_of_accounts import account_label, cash_account_codes

ACCOUNT_CASH = "571"
ACCOUNT_MOBILE = "585"
ADJUSTMENT_ACCOUNT = "471"  # « Comptes d'attente » : contrepartie des réajustements.
CAPITAL_ACCOUNT = "101"

MOVE_DEPOSIT = "Dépôt en banque"
MOVE_WITHDRAW = "Retrait de la banque"
MOVE_TRANSFER = "Virement"
MOVE_ADJUST = "Réajustement solde"
MOVE_OPENING = "Solde initial"

EPS = 0.009


def _round(amount) -> float:
    return round(float(amount), 2)


def bank_accounts():
    """Les comptes bancaires actifs (objets ``TreasuryAccount``)."""
    return treasury_accounts.list_accounts(active_only=True)


def bank_codes() -> List[str]:
    return [a.code for a in bank_accounts()]


def default_bank_code() -> str:
    accounts = bank_accounts()
    for a in accounts:
        if a.code == treasury_accounts.DEFAULT_CODE:
            return a.code
    return accounts[0].code if accounts else treasury_accounts.DEFAULT_CODE


def balances_by_code() -> dict:
    """Solde actuel (cumul depuis le début de l'activité) de chaque compte de
    trésorerie (caisse, mobile money, chaque compte bancaire)."""
    codes = set(cash_account_codes())
    entries = acc.generate_entries(date.today())
    bal = {code: 0.0 for code in codes}
    for entry in entries:
        for account, debit, credit in entry.lines:
            if account in bal:
                bal[account] += debit - credit
    return {code: _round(v) for code, v in bal.items()}


def balances() -> dict:
    """Forme historique (un seul compte banque) — conservée le temps de
    migrer la page Trésorerie vers l'affichage multi-comptes (``summary()``)."""
    s = summary()
    return {"cash": s["cash"], "bank": s["bank_total"], "mobile": s["mobile"]}


def account_labels() -> dict:
    return {"cash": account_label(ACCOUNT_CASH), "bank": account_label(default_bank_code()), "mobile": account_label(ACCOUNT_MOBILE)}


def summary() -> dict:
    """Vue d'ensemble : caisse, mobile money, et le détail + total des banques."""
    bal = balances_by_code()
    banks = []
    for a in bank_accounts():
        banks.append({
            "code": a.code, "name": a.name, "bank_name": a.bank_name or "",
            "account_number": a.account_number or "", "balance": bal.get(a.code, 0.0),
        })
    bank_total = round(sum(b["balance"] for b in banks), 2)
    cash = bal.get(ACCOUNT_CASH, 0.0)
    mobile = bal.get(ACCOUNT_MOBILE, 0.0)
    return {
        "cash": cash, "mobile": mobile, "banks": banks, "bank_total": bank_total,
        "total": round(cash + mobile + bank_total, 2),
    }


# --- Comptes bancaires -------------------------------------------------------
def create_bank_account(name: str, *, bank_name: str = "", account_number: str = "",
                         opening_balance: float = 0.0, user_id: Optional[int] = None) -> int:
    account_id = treasury_accounts.create_account(name, bank_name=bank_name, account_number=account_number)
    opening_balance = _round(opening_balance)
    if abs(opening_balance) > EPS:
        account = treasury_accounts.get_account_by_id(account_id)
        label = f"{MOVE_OPENING} — {account.name}"
        if opening_balance > 0:
            acc.add_manual_entry(date.today(), label, account.code, CAPITAL_ACCOUNT, opening_balance, user_id)
        else:
            acc.add_manual_entry(date.today(), label, CAPITAL_ACCOUNT, account.code, abs(opening_balance), user_id)
    return account_id


def rename_bank_account(account_id: int, *, name: str = None, bank_name: str = None, account_number: str = None) -> None:
    treasury_accounts.rename_account(account_id, name=name, bank_name=bank_name, account_number=account_number)


def deactivate_bank_account(account_id: int) -> None:
    treasury_accounts.deactivate_account(account_id)


# --- Mouvements ---------------------------------------------------------------
def move(from_code: str, to_code: str, amount: float, *, note: str = "", user_id: Optional[int] = None,
         label: Optional[str] = None) -> int:
    """Déplace de l'argent entre deux comptes de trésorerie quelconques."""
    amount = _round(amount)
    if amount <= 0:
        raise ValueError("Le montant doit être positif.")
    if from_code == to_code:
        raise ValueError("Le compte de départ et le compte d'arrivée doivent être différents.")
    current = balances_by_code()
    available = current.get(from_code, 0.0)
    if amount > available + EPS:
        raise ValueError(
            f"Montant insuffisant sur « {account_label(from_code)} » (disponible : {available:g})."
        )
    if label is None:
        label = f"{MOVE_TRANSFER} {account_label(from_code)} → {account_label(to_code)}"
    if note.strip():
        label = f"{label} — {note.strip()}"
    return acc.add_manual_entry(date.today(), label, to_code, from_code, amount, user_id)


def deposit_to_bank(amount: float, *, bank_code: Optional[str] = None, note: str = "",
                     user_id: Optional[int] = None) -> int:
    """Dépôt : l'argent sort de la caisse et entre en banque."""
    bank_code = bank_code or default_bank_code()
    label = f"{MOVE_DEPOSIT} — {account_label(bank_code)}"
    return move(ACCOUNT_CASH, bank_code, amount, note=note, user_id=user_id, label=label)


def withdraw_from_bank(amount: float, *, bank_code: Optional[str] = None, note: str = "",
                        user_id: Optional[int] = None) -> int:
    """Retrait : l'argent sort de la banque et entre en caisse."""
    bank_code = bank_code or default_bank_code()
    label = f"{MOVE_WITHDRAW} — {account_label(bank_code)}"
    return move(bank_code, ACCOUNT_CASH, amount, note=note, user_id=user_id, label=label)


def adjust_balance(code: str, new_balance: float, *, user_id: Optional[int] = None, note: str = "") -> Optional[int]:
    """Réajuste le solde d'un compte au montant réellement compté. Laisse une
    trace complète (écriture de régularisation + journal d'audit)."""
    new_balance = _round(new_balance)
    current = balances_by_code().get(code, 0.0)
    delta = _round(new_balance - current)
    if abs(delta) < EPS:
        raise ValueError("Le solde est déjà correct, aucun réajustement nécessaire.")
    label = f"{MOVE_ADJUST} — {account_label(code)}"
    if note.strip():
        label = f"{label} — {note.strip()}"
    if delta > 0:
        entry_id = acc.add_manual_entry(date.today(), label, code, ADJUSTMENT_ACCOUNT, abs(delta), user_id)
    else:
        entry_id = acc.add_manual_entry(date.today(), label, ADJUSTMENT_ACCOUNT, code, abs(delta), user_id)
    audit_service.log_action(
        "Réajustement trésorerie", "Treasury",
        f"{account_label(code)} : {current:g} -> {new_balance:g} (écart {delta:+g})" + (f" — {note.strip()}" if note.strip() else ""),
        user_id,
    )
    return entry_id


def delete_movement(entry_id: int) -> None:
    acc.delete_manual_entry(entry_id)


# --- Historique des mouvements manuels (dépôts/retraits/virements/réajust.) --
def _is_treasury_code(code: str, treasury_codes: set) -> bool:
    return code in treasury_codes or code == ADJUSTMENT_ACCOUNT


def _classify(debit: str, credit: str, cash_code: str, banks: set) -> Optional[str]:
    if debit == ADJUSTMENT_ACCOUNT or credit == ADJUSTMENT_ACCOUNT:
        return "Réajustement"
    if debit in banks and credit == cash_code:
        return "Dépôt"
    if debit == cash_code and credit in banks:
        return "Retrait"
    if debit in banks and credit in banks:
        return "Virement"
    if debit == ACCOUNT_MOBILE or credit == ACCOUNT_MOBILE:
        return "Transfert"
    return None


def recent_movements(limit: int = 50) -> List[tuple]:
    """Mouvements manuels de trésorerie récents : (id, date, type, libellé, montant)."""
    treasury_codes = set(cash_account_codes())
    banks = set(bank_codes())
    out: List[tuple] = []
    for entry_id, day, label, debit_label, credit_label, amount in acc.list_manual_entries():
        debit_code = debit_label.split(" ", 1)[0]
        credit_code = credit_label.split(" ", 1)[0]
        if not (_is_treasury_code(debit_code, treasury_codes) and _is_treasury_code(credit_code, treasury_codes)):
            continue
        kind = _classify(debit_code, credit_code, ACCOUNT_CASH, banks)
        if kind is None:
            continue
        out.append((entry_id, day, kind, label, amount))
        if len(out) >= limit:
            break
    return out


# --- Journal d'audit (toutes les écritures qui touchent la trésorerie) ------
def ledger(scope: str = "global", limit: int = 300) -> List[dict]:
    """Journal chronologique avec solde cumulé, pour l'audit.

    ``scope`` : "global" (caisse + mobile money + toutes les banques),
    "cash" (caisse seule), "bank" (toutes les banques), ou le code exact
    d'un compte bancaire précis (ex. ``"521.3"``).
    """
    banks = set(bank_codes())
    if scope == "global":
        codes = {ACCOUNT_CASH, ACCOUNT_MOBILE} | banks
    elif scope == "cash":
        codes = {ACCOUNT_CASH}
    elif scope == "mobile":
        codes = {ACCOUNT_MOBILE}
    elif scope == "bank":
        codes = set(banks)
    else:
        codes = {scope}

    rows: List[dict] = []
    running = 0.0
    for entry in acc.generate_entries(date.today()):
        delta = round(sum(debit - credit for account, debit, credit in entry.lines if account in codes), 3)
        if abs(delta) < 0.0005:
            continue
        running = round(running + delta, 3)
        manual_id = None
        if entry.piece.startswith("M-"):
            try:
                manual_id = int(entry.piece[2:])
            except ValueError:
                manual_id = None
        rows.append({
            "date": entry.date, "date_str": entry.date.strftime("%d/%m/%Y %H:%M"),
            "journal": entry.journal, "label": entry.label, "amount": delta,
            "balance": running, "manual_entry_id": manual_id,
        })
    if limit:
        rows = rows[-limit:]
    rows.reverse()  # plus récent en premier, comme un relevé bancaire
    return rows

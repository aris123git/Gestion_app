"""Registre des comptes bancaires de la trésorerie (module bas niveau).

Volontairement séparé de ``treasury_service`` (qui orchestre les mouvements
d'argent) pour éviter un cycle d'import : ``chart_of_accounts`` et
``accounting_service`` ont besoin de connaître les codes de compte bancaires
créés dynamiquement (pour accepter les écritures qui les utilisent et les
inclure dans les rapports de trésorerie), sans dépendre de la logique
« métier » de ``treasury_service``.

Le compte « Banque » historique (code ``521``) est créé automatiquement dès
le premier accès, pour rester cohérent avec les données déjà saisies avant
l'introduction du multi-compte. Chaque compte supplémentaire reçoit un code
``521.<id>``.
"""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select

from app.database.connection import session_scope
from app.models.treasury_account import TreasuryAccount

DEFAULT_CODE = "521"
DEFAULT_NAME = "Banque"


def ensure_default_account() -> None:
    """Crée le compte banque historique s'il n'existe aucun compte."""
    with session_scope() as session:
        exists = session.scalar(select(TreasuryAccount.id).limit(1))
        if exists is None:
            session.add(TreasuryAccount(code=DEFAULT_CODE, name=DEFAULT_NAME, is_active=True))


def list_accounts(active_only: bool = True) -> List[TreasuryAccount]:
    ensure_default_account()
    with session_scope() as session:
        query = select(TreasuryAccount).order_by(TreasuryAccount.id)
        if active_only:
            query = query.where(TreasuryAccount.is_active.is_(True))
        rows = session.scalars(query).all()
        session.expunge_all()
        return rows


def get_account(code: str) -> Optional[TreasuryAccount]:
    ensure_default_account()
    with session_scope() as session:
        account = session.scalar(select(TreasuryAccount).where(TreasuryAccount.code == code))
        if account is not None:
            session.expunge(account)
        return account


def get_account_by_id(account_id: int) -> Optional[TreasuryAccount]:
    with session_scope() as session:
        account = session.get(TreasuryAccount, account_id)
        if account is not None:
            session.expunge(account)
        return account


def account_codes() -> dict[str, str]:
    """{code: libellé affichable} pour tous les comptes bancaires actifs."""
    out: dict[str, str] = {}
    for a in list_accounts(active_only=True):
        label = a.name or DEFAULT_NAME
        if a.bank_name and a.bank_name.strip() and a.bank_name.strip() not in label:
            label = f"{label} ({a.bank_name.strip()})"
        out[a.code] = label
    return out


def label_for_code(code: str) -> Optional[str]:
    return account_codes().get(code)


def create_account(name: str, *, bank_name: str = "", account_number: str = "") -> int:
    name = (name or "").strip()
    if not name:
        raise ValueError("Le nom du compte est obligatoire.")
    ensure_default_account()
    with session_scope() as session:
        account = TreasuryAccount(
            code="__tmp__", name=name, bank_name=bank_name.strip() or None,
            account_number=account_number.strip() or None, is_active=True,
        )
        session.add(account)
        session.flush()
        account.code = f"{DEFAULT_CODE}.{account.id}"
        session.flush()
        return account.id


def rename_account(account_id: int, *, name: str = None, bank_name: str = None, account_number: str = None) -> None:
    with session_scope() as session:
        account = session.get(TreasuryAccount, account_id)
        if account is None:
            raise ValueError("Compte introuvable.")
        if name is not None:
            name = name.strip()
            if not name:
                raise ValueError("Le nom du compte est obligatoire.")
            account.name = name
        if bank_name is not None:
            account.bank_name = bank_name.strip() or None
        if account_number is not None:
            account.account_number = account_number.strip() or None


def deactivate_account(account_id: int) -> None:
    with session_scope() as session:
        account = session.get(TreasuryAccount, account_id)
        if account is not None:
            if account.code == DEFAULT_CODE:
                raise ValueError("Le compte banque par défaut ne peut pas être désactivé.")
            account.is_active = False

"""Comptes bancaires de la trésorerie (plusieurs banques / plusieurs comptes).

Le compte « Banque » historique (code comptable ``521``) reste le compte par
défaut, créé automatiquement dès la première utilisation pour rester
cohérent avec les données déjà saisies. Chaque compte supplémentaire créé
par l'utilisateur reçoit son propre code (``521.<id>``) afin de garder un
solde et un historique distincts dans le grand livre, tout en restant un
compte de trésorerie « banque » comme les autres pour les rapports globaux.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class TreasuryAccount(Base):
    """Un compte bancaire suivi dans la trésorerie."""

    __tablename__ = "treasury_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), default="")
    bank_name: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    account_number: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

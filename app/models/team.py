"""Équipes qui réalisent les inventaires (créées une fois, puis choisies
dans une liste à chaque comptage — pas de nom libre à retaper)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class Team(Base):
    """Une équipe : un nom + quelques références (membres), en texte libre."""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    # Quelques repères sur qui compose l'équipe — texte libre, pas une liste
    # structurée d'employés : ex. "Awa, Issa et Rachel".
    members: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Team {self.name!r}>"

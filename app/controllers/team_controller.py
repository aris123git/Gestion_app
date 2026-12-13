"""Gestion des équipes (créées une fois, choisies dans une liste ensuite —
utilisées notamment pour associer un inventaire à l'équipe qui l'a réalisé)."""

from __future__ import annotations

from typing import List

from sqlalchemy import select

from app.database.connection import session_scope
from app.models.team import Team


class TeamController:
    @staticmethod
    def list_teams(include_inactive: bool = False) -> List[Team]:
        with session_scope() as session:
            stmt = select(Team).order_by(Team.name)
            if not include_inactive:
                stmt = stmt.where(Team.is_active.is_(True))
            teams = list(session.scalars(stmt).all())
            session.expunge_all()
            return teams

    @staticmethod
    def create(name: str, members: str = "") -> Team:
        name = (name or "").strip()
        if not name:
            raise ValueError("Le nom de l'équipe est obligatoire.")
        with session_scope() as session:
            existing = session.scalars(select(Team).where(Team.name == name)).first()
            if existing:
                raise ValueError(f"Une équipe « {name} » existe déjà.")
            team = Team(name=name, members=(members or "").strip(), is_active=True)
            session.add(team)
            session.flush()
            session.refresh(team)
            session.expunge(team)
            return team

    @staticmethod
    def rename(team_id: int, new_name: str, members: str | None = None) -> None:
        new_name = (new_name or "").strip()
        if not new_name:
            raise ValueError("Le nom de l'équipe est obligatoire.")
        with session_scope() as session:
            team = session.get(Team, team_id)
            if team is None:
                raise ValueError("Équipe introuvable.")
            other = session.scalars(
                select(Team).where(Team.name == new_name, Team.id != team_id)
            ).first()
            if other:
                raise ValueError(f"Une équipe « {new_name} » existe déjà.")
            team.name = new_name
            if members is not None:
                team.members = members.strip()

    @staticmethod
    def set_active(team_id: int, active: bool) -> None:
        with session_scope() as session:
            team = session.get(Team, team_id)
            if team is None:
                raise ValueError("Équipe introuvable.")
            team.is_active = active

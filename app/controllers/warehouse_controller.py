"""Gestion des lieux de stockage (multi-entrepôt, fonctionnalité optionnelle)."""

from __future__ import annotations

from typing import List, Optional

from sqlalchemy import select

from app.database.connection import session_scope
from app.models.warehouse import DEFAULT_LOCATION_NAME, ProductStock, StockLocation


class WarehouseController:
    @staticmethod
    def ensure_default_location() -> int:
        """Garantit l'existence d'un lieu par défaut et retourne son id.

        Idempotent : ne crée rien si un lieu par défaut existe déjà.
        """
        with session_scope() as session:
            existing = session.scalars(
                select(StockLocation).where(StockLocation.is_default.is_(True))
            ).first()
            if existing:
                return existing.id
            # Reprend un lieu nommé « Magasin principal » s'il existe déjà
            # (créé sans le flag par défaut), sinon en crée un.
            location = session.scalars(
                select(StockLocation).where(StockLocation.name == DEFAULT_LOCATION_NAME)
            ).first()
            if location is None:
                location = StockLocation(name=DEFAULT_LOCATION_NAME, is_active=True)
                session.add(location)
                session.flush()
            location.is_default = True
            session.flush()
            return location.id

    @staticmethod
    def list_locations(include_inactive: bool = False) -> List[StockLocation]:
        with session_scope() as session:
            stmt = select(StockLocation).order_by(StockLocation.name)
            if not include_inactive:
                stmt = stmt.where(StockLocation.is_active.is_(True))
            return list(session.scalars(stmt).all())

    @staticmethod
    def create_location(name: str) -> StockLocation:
        name = (name or "").strip()
        if not name:
            raise ValueError("Le nom du lieu de stockage est obligatoire.")
        with session_scope() as session:
            existing = session.scalars(
                select(StockLocation).where(StockLocation.name == name)
            ).first()
            if existing:
                raise ValueError(f"Un lieu de stockage « {name} » existe déjà.")
            location = StockLocation(name=name, is_active=True)
            session.add(location)
            session.flush()
            session.refresh(location)
            return location

    @staticmethod
    def rename_location(location_id: int, new_name: str) -> None:
        new_name = (new_name or "").strip()
        if not new_name:
            raise ValueError("Le nom du lieu de stockage est obligatoire.")
        with session_scope() as session:
            location = session.get(StockLocation, location_id)
            if location is None:
                raise ValueError("Lieu de stockage introuvable.")
            location.name = new_name

    @staticmethod
    def set_active(location_id: int, active: bool) -> None:
        with session_scope() as session:
            location = session.get(StockLocation, location_id)
            if location is None:
                raise ValueError("Lieu de stockage introuvable.")
            if location.is_default and not active:
                raise ValueError("Le lieu de stockage par défaut ne peut pas être désactivé.")
            location.is_active = active

    @staticmethod
    def quantity_at(product_id: int, location_id: int) -> float:
        with session_scope() as session:
            row = session.scalars(
                select(ProductStock).where(
                    ProductStock.product_id == product_id,
                    ProductStock.location_id == location_id,
                )
            ).first()
            return float(row.quantity) if row else 0.0

    @staticmethod
    def quantities_for_product(product_id: int) -> List[ProductStock]:
        with session_scope() as session:
            return list(
                session.scalars(
                    select(ProductStock).where(ProductStock.product_id == product_id)
                ).all()
            )

    @staticmethod
    def set_quantity(product_id: int, location_id: int, quantity: float) -> None:
        """Fixe la quantité d'un produit dans un lieu (crée la ligne si besoin)."""
        with session_scope() as session:
            row = session.scalars(
                select(ProductStock).where(
                    ProductStock.product_id == product_id,
                    ProductStock.location_id == location_id,
                )
            ).first()
            if row is None:
                row = ProductStock(product_id=product_id, location_id=location_id, quantity=0)
                session.add(row)
            row.quantity = quantity

    @staticmethod
    def adjust_quantity_in_session(session, product_id: int, location_id: int, delta: float) -> None:
        """Ajoute (ou retire, si ``delta`` est négatif) une quantité au stock
        d'un produit dans un lieu, sur la session fournie (pas de transaction
        propre) — pour être appelé depuis la transaction d'un autre service
        (achat, vente…) et rester atomique avec elle."""
        row = session.scalars(
            select(ProductStock).where(
                ProductStock.product_id == product_id,
                ProductStock.location_id == location_id,
            )
        ).first()
        if row is None:
            row = ProductStock(product_id=product_id, location_id=location_id, quantity=0)
            session.add(row)
            session.flush()
        row.quantity = float(row.quantity) + delta

    @staticmethod
    def transfer(product_id: int, from_location_id: int, to_location_id: int, quantity: float) -> None:
        """Déplace une quantité d'un lieu vers un autre (sans créer de
        mouvement de stock global : le total du produit ne change pas)."""
        if quantity <= 0:
            raise ValueError("La quantité à transférer doit être positive.")
        if from_location_id == to_location_id:
            raise ValueError("Les deux lieux doivent être différents.")
        with session_scope() as session:
            source = session.scalars(
                select(ProductStock).where(
                    ProductStock.product_id == product_id,
                    ProductStock.location_id == from_location_id,
                )
            ).first()
            available = float(source.quantity) if source else 0.0
            if quantity > available + 0.0009:
                raise ValueError("Stock insuffisant dans le lieu d'origine pour ce transfert.")
            source.quantity = available - quantity
            dest = session.scalars(
                select(ProductStock).where(
                    ProductStock.product_id == product_id,
                    ProductStock.location_id == to_location_id,
                )
            ).first()
            if dest is None:
                dest = ProductStock(product_id=product_id, location_id=to_location_id, quantity=0)
                session.add(dest)
            dest.quantity = float(dest.quantity) + quantity

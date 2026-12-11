"""Multi-entrepôt (optionnel) : lieux de stockage et stock par lieu.

Fonctionnalité désactivée par défaut (voir ``app.services.warehouse_features``),
pour les commerces qui répartissent leur stock sur plusieurs lieux (le local
principal étant trop petit pour tout contenir). Tant que la fonctionnalité
n'est pas activée, un unique lieu « Magasin principal » existe en coulisses
et reflète ``Product.quantity`` — aucun changement de comportement pour les
commerces à un seul lieu.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base

if TYPE_CHECKING:  # pragma: no cover - annotations seulement
    from app.models.product import Product

DEFAULT_LOCATION_NAME = "Magasin principal"


class StockLocation(Base):
    """Un lieu de stockage (magasin, entrepôt, dépôt…)."""

    __tablename__ = "stock_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<StockLocation {self.name!r}>"


class ProductStock(Base):
    """Quantité d'un produit dans un lieu de stockage donné."""

    __tablename__ = "product_stocks"
    __table_args__ = (
        UniqueConstraint("product_id", "location_id", name="ux_product_stock_location"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    location_id: Mapped[int] = mapped_column(ForeignKey("stock_locations.id"), nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(14, 3), default=0)

    product: Mapped["Product"] = relationship()
    location: Mapped["StockLocation"] = relationship()

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<ProductStock product={self.product_id} location={self.location_id} qty={self.quantity}>"

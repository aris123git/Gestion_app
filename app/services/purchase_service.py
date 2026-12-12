"""Service des achats / réceptions fournisseurs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from app.database.connection import session_scope
from app.models.expense import Expense
from app.models.product import Product
from app.models.purchase import Purchase, PurchaseItem
from app.models.stock import MOVEMENT_IN, MOVEMENT_OUT, StockMovement
from app.models.supplier import Supplier
from app.services import audit_service
from app.services.supplier_debt_service import SupplierDebtService
from app.utils.helpers import to_float


@dataclass
class PurchaseLine:
    product_id: Optional[int]
    name: str
    quantity: float
    unit_cost: float
    sale_price: Optional[float] = None  # nouveau prix de vente (appliqué après l'ancien stock)
    location_id: Optional[int] = None  # multi-entrepôt (optionnel) : lieu qui reçoit le stock

    @property
    def total(self) -> float:
        return round(to_float(self.quantity) * to_float(self.unit_cost), 2)


class PurchaseService:
    """Enregistre un achat, met à jour le stock et crée une dette si besoin."""

    @classmethod
    def create(
        cls,
        lines: List[PurchaseLine],
        *,
        supplier_id: Optional[int] = None,
        invoice_number: str = "",
        amount_paid: float = 0,
        discount: float = 0,
        note: str = "",
        user_id: Optional[int] = None,
        username: str = "",
    ) -> Purchase:
        if not lines:
            raise ValueError("Aucune ligne d'achat.")
        subtotal = round(sum(line.total for line in lines), 2)
        discount = max(0.0, to_float(discount))
        total = round(max(0.0, subtotal - discount), 2)
        amount_paid = round(to_float(amount_paid), 2)
        if amount_paid < 0:
            raise ValueError("Montant payé invalide.")
        if amount_paid < total and not supplier_id:
            raise ValueError(
                "Un achat partiellement payé doit être rattaché à un fournisseur."
            )

        from app.controllers.warehouse_controller import WarehouseController

        default_location_id = WarehouseController.ensure_default_location()

        with session_scope() as session:
            purchase = Purchase(
                supplier_id=supplier_id,
                date=datetime.now(),
                invoice_number=(invoice_number or "").strip(),
                subtotal=subtotal,
                discount=discount,
                total=total,
                amount_paid=min(amount_paid, total),
                status="completed",
                note=(note or "").strip(),
                user_id=user_id,
            )
            session.add(purchase)
            session.flush()

            for line in lines:
                qty = to_float(line.quantity)
                cost = to_float(line.unit_cost)
                if qty <= 0:
                    continue
                line_location_id = line.location_id or default_location_id
                session.add(
                    PurchaseItem(
                        purchase_id=purchase.id,
                        product_id=line.product_id,
                        product_name=line.name,
                        quantity=qty,
                        unit_cost=cost,
                        line_total=round(qty * cost, 2),
                        location_id=line_location_id,
                    )
                )
                if line.product_id:
                    product = session.get(Product, line.product_id)
                    if product:
                        before = float(product.quantity)
                        after = before + qty
                        product.quantity = after
                        WarehouseController.adjust_quantity_in_session(
                            session, product.id, line_location_id, qty
                        )
                        if cost > 0 or line.sale_price:
                            from app.services import price_layers

                            price_layers.register_arrival(
                                session, product, before, qty, cost, line.sale_price,
                                source=f"Achat #{purchase.id}",
                            )
                        session.add(
                            StockMovement(
                                product_id=product.id,
                                movement_type=MOVEMENT_IN,
                                quantity=qty,
                                quantity_before=before,
                                quantity_after=after,
                                unit_cost=cost,
                                reason=f"Achat #{purchase.id}",
                                invoice_number=(invoice_number or "").strip(),
                                supplier_id=supplier_id,
                                user_id=user_id,
                            )
                        )

            if total > 0:
                supplier_name = ""
                if supplier_id:
                    supplier = session.get(Supplier, supplier_id)
                    supplier_name = supplier.name if supplier else ""
                label = f"Achat #{purchase.id}" + (f" — {supplier_name}" if supplier_name else "")
                session.add(
                    Expense(
                        category="Achats marchandises",
                        label=label,
                        amount=total,
                        date=purchase.date,
                        notes=(f"Facture {invoice_number.strip()}" if invoice_number.strip() else ""),
                        user_id=user_id,
                        purchase_id=purchase.id,
                    )
                )

            credit = round(total - float(purchase.amount_paid), 2)
            purchase_id = purchase.id
            if credit > 0 and supplier_id:
                SupplierDebtService.create_debt(
                    supplier_id,
                    credit,
                    purchase_id=purchase_id,
                    note=f"Crédit achat #{purchase_id}",
                    user_id=user_id,
                    username=username,
                    session=session,
                )

        audit_service.log_action(
            "Création achat",
            "Purchase",
            f"#{purchase_id} total={total} payé={amount_paid} fournisseur={supplier_id}",
            user_id,
            username,
        )
        return cls.get(purchase_id)  # type: ignore[return-value]

    @staticmethod
    def get(purchase_id: int) -> Optional[Purchase]:
        with session_scope() as session:
            purchase = session.scalar(
                select(Purchase)
                .options(
                    joinedload(Purchase.items),
                    joinedload(Purchase.supplier),
                )
                .where(Purchase.id == purchase_id)
            )
            if purchase:
                session.expunge_all()
            return purchase

    @classmethod
    def cancel_purchase(
        cls,
        purchase_id: int,
        *,
        user_id: Optional[int] = None,
        username: str = "",
    ) -> None:
        """Annule un achat, retire le stock reçu et annule la dette liée."""
        from app.controllers.warehouse_controller import WarehouseController

        default_location_id = WarehouseController.ensure_default_location()
        cancelled_debts = 0
        with session_scope() as session:
            purchase = session.execute(
                select(Purchase)
                .options(joinedload(Purchase.items))
                .where(Purchase.id == purchase_id)
            ).unique().scalar_one_or_none()
            if not purchase or purchase.status == "cancelled":
                return

            for item in purchase.items:
                if not item.product_id:
                    continue
                product = session.get(Product, item.product_id)
                if not product:
                    continue
                qty = to_float(item.quantity)
                before = float(product.quantity)
                if before + 0.0001 < qty:
                    raise ValueError(
                        f"Stock insuffisant pour annuler l'achat : « {product.name} » "
                        f"dispose de {before:g}, reçu {qty:g}."
                    )
                after = before - qty
                product.quantity = after
                WarehouseController.adjust_quantity_in_session(
                    session, product.id, item.location_id or default_location_id, -qty
                )
                session.add(
                    StockMovement(
                        product_id=product.id,
                        movement_type=MOVEMENT_OUT,
                        quantity=qty,
                        quantity_before=before,
                        quantity_after=after,
                        unit_cost=float(item.unit_cost or 0),
                        reason=f"Annulation achat #{purchase.id}",
                        invoice_number=purchase.invoice_number or "",
                        supplier_id=purchase.supplier_id,
                        user_id=user_id,
                    )
                )

            cancelled_debts = SupplierDebtService.cancel_debts_for_purchase(
                purchase.id,
                user_id=user_id,
                username=username,
                session=session,
            )
            purchase.status = "cancelled"
            purchase.note = ((purchase.note or "") + " | Annulé").strip(" |")
            # Retire la dépense auto-créée pour cet achat : elle ne reflète
            # plus la réalité une fois l'achat annulé.
            session.execute(delete(Expense).where(Expense.purchase_id == purchase.id))

        audit_service.log_action(
            "Annulation achat",
            "Purchase",
            f"#{purchase_id} dettes_annulées={cancelled_debts}",
            user_id,
            username,
        )

    @staticmethod
    def list(limit: int = 300) -> List[Purchase]:
        with session_scope() as session:
            rows = session.scalars(
                select(Purchase)
                .options(joinedload(Purchase.supplier))
                .order_by(Purchase.date.desc())
                .limit(limit)
            ).unique().all()
            session.expunge_all()
            return list(rows)

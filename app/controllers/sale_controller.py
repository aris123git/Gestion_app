"""Contrôleur des ventes (module caisse) : création, historique, réimpression."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional

from sqlalchemy import func, select, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import joinedload

from app import config
from app.database.connection import session_scope
from app.models.debt import Debt, DebtPayment
from app.models.loyalty import CustomerPoints, CustomerPointsHistory
from app.models.product import Product
from app.models.sale import Payment, Sale, SaleItem
from app.models.stock import MOVEMENT_IN, MOVEMENT_SALE, StockMovement
from app.utils.helpers import generate_ticket_number, to_float
from app.utils.helpers import format_amount


def _product_tax_rate(session, product_id) -> float:
    """Taux de taxe (%) inclus du produit (0 si inconnu)."""
    if not product_id:
        return 0.0
    product = session.get(Product, product_id)
    return float(product.tax_rate or 0) if product else 0.0


@dataclass
class CartLine:
    """Ligne du panier de caisse (en mémoire, avant validation)."""

    product_id: Optional[int]
    name: str
    unit_price: float
    quantity: float
    purchase_price: float = 0.0
    free_amount: bool = False
    amount: float = 0.0
    pack_content: float = 0.0
    # Produit offert via fidélité bénéfices (pas une remise en argent).
    loyalty_reward: bool = False
    # Multi-entrepôt (optionnel) : lieu de stock d'où sort cette ligne.
    location_id: Optional[int] = None
    # Vente en gros (optionnelle) : quantity = nombre de cartons/bidons
    # (unit_price = prix du carton entier), stock déduit = quantity × pack_content.
    wholesale: bool = False

    @property
    def total(self) -> float:
        if self.loyalty_reward:
            return 0.0
        if self.free_amount:
            return round(float(self.amount), 3)
        return round(self.unit_price * self.quantity, 3)

    @property
    def reward_value(self) -> float:
        """Valeur catalogue débitée du crédit fidélité (0 si ligne normale)."""
        if not self.loyalty_reward:
            return 0.0
        if self.free_amount:
            return round(float(self.amount), 3)
        return round(float(self.unit_price) * float(self.quantity), 3)

    @property
    def stock_quantity(self) -> float:
        """Quantité à déduire du stock produit (unités d'achat / cartons)."""
        if self.free_amount and float(self.pack_content or 0) > 0:
            return round(float(self.quantity) / float(self.pack_content), 6)
        if self.wholesale and float(self.pack_content or 0) > 0:
            return round(float(self.quantity) * float(self.pack_content), 6)
        return float(self.quantity)

    @property
    def line_profit(self) -> float:
        if self.loyalty_reward:
            # Offert : pas de CA, coût d'achat supporté par le magasin.
            return round(0.0 - float(self.purchase_price) * float(self.quantity), 3)
        if self.free_amount:
            return round(float(self.amount) - float(self.purchase_price) * float(self.quantity), 3)
        if self.wholesale and float(self.pack_content or 0) > 0:
            pack_cost = float(self.purchase_price) * float(self.pack_content)
            return round((float(self.unit_price) - pack_cost) * float(self.quantity), 3)
        return round((float(self.unit_price) - float(self.purchase_price)) * float(self.quantity), 3)


@dataclass
class PaymentLine:
    method: str
    amount: float


@dataclass
class SaleResult:
    """Résultat d'une vente validée (utilisé pour l'impression du ticket)."""

    sale_id: int
    ticket_number: str
    total: float
    amount_received: float
    change_due: float
    lines: List[CartLine] = field(default_factory=list)
    payments: List[PaymentLine] = field(default_factory=list)
    # Reste de crédit fidélité après utilisation (None = ne rien écrire sur le ticket).
    loyalty_credit_remaining: Optional[float] = None


class InsufficientPaymentError(Exception):
    """Levée lorsque le paiement ne couvre pas le total sans crédit autorisé."""


class InsufficientStockError(Exception):
    """Levée lorsqu'une vente dépasserait le stock disponible."""


class BelowMinPriceError(Exception):
    """Levée lorsqu'une ligne est vendue sous le prix minimum du produit."""


class SaleController:
    @staticmethod
    def _next_ticket_number(session) -> str:
        max_id = session.scalar(select(func.max(Sale.id))) or 0
        return generate_ticket_number(max_id + 1)

    @staticmethod
    def _validate_lines(lines: List[CartLine]) -> None:
        for line in lines:
            if line.free_amount:
                if to_float(line.amount) <= 0:
                    raise ValueError("Le montant vendu doit être supérieur à zéro.")
                if to_float(line.unit_price) <= 0:
                    raise ValueError(
                        "Le prix de vente de référence est requis pour une vente "
                        "au montant libre (estimation de marge)."
                    )
                if to_float(line.quantity) <= 0:
                    raise ValueError("La quantité estimée doit être supérieure à zéro.")
                continue
            if to_float(line.quantity) <= 0:
                raise ValueError("La quantité vendue doit être supérieure à zéro.")
            if to_float(line.unit_price) < 0:
                raise ValueError("Le prix unitaire ne peut pas être négatif.")

    @staticmethod
    def _begin_immediate_if_sqlite(session) -> None:
        """Prend le verrou d'écriture SQLite avant la vérification du stock."""
        conn = session.connection()
        if conn.dialect.name != "sqlite":
            return
        try:
            conn.execute(text("BEGIN IMMEDIATE"))
        except DatabaseError as exc:
            message = str(exc).lower()
            if "cannot start a transaction within a transaction" in message:
                return
            raise

    @staticmethod
    def _reverse_loyalty_points(session, sale: Sale, user_id: Optional[int]) -> None:
        if not sale.client_id:
            return
        points = session.scalar(
            select(func.coalesce(func.sum(CustomerPointsHistory.delta), 0)).where(
                CustomerPointsHistory.sale_id == sale.id,
                CustomerPointsHistory.delta > 0,
            )
        )
        points_to_reverse = round(float(points or 0), 3)
        if points_to_reverse <= 0:
            return
        account = session.scalar(
            select(CustomerPoints).where(CustomerPoints.client_id == sale.client_id)
        )
        if not account:
            return
        before = float(account.points)
        account.points = max(0.0, before - points_to_reverse)
        account.lifetime_points = max(
            0.0, float(account.lifetime_points) - points_to_reverse
        )
        session.add(
            CustomerPointsHistory(
                client_id=sale.client_id,
                delta=round(float(account.points) - before, 3),
                balance_after=float(account.points),
                reason="Annulation vente",
                sale_id=sale.id,
                user_id=user_id,
            )
        )

    @classmethod
    def create_sale(
        cls,
        lines: List[CartLine],
        payments: List[PaymentLine],
        amount_received: float = 0,
        discount: float = 0,
        client_id: Optional[int] = None,
        user_id: Optional[int] = None,
        allow_credit: bool = False,
        debt_due_date: Optional[date] = None,
        loyalty_credit: float = 0,
        pickup_links: Optional[List[tuple]] = None,
    ) -> SaleResult:
        """Enregistre une vente complète, met à jour le stock et les paiements.

        - ``amount_received`` : espèces remises par le client (pour la monnaie).
        - ``allow_credit`` : autorise un paiement partiel / total porté à la dette
          client (méthode ``PAYMENT_METHOD_CREDIT`` / « Dette » sur le ticket).
        - ``loyalty_credit`` : ignoré — le crédit fidélité ne s'utilise que via
          des lignes ``loyalty_reward`` (produit offert, jamais une remise argent).
        """
        if not lines:
            raise ValueError("Le panier est vide.")
        cls._validate_lines(lines)

        # Fidélité = produits offerts uniquement (pas de remise monétaire libre).
        _ = loyalty_credit  # compat signature ; valeur dérivée des lignes.
        loyalty_credit = round(sum(float(line.reward_value) for line in lines), 2)
        if loyalty_credit > 0.009 and not client_id:
            raise ValueError(
                "Impossible d'offrir un produit fidélité sans client sélectionné."
            )
        if loyalty_credit > 0.009:
            from app.services.profit_loyalty_service import ProfitLoyaltyService

            available = ProfitLoyaltyService.credit_balance(int(client_id))
            if loyalty_credit > available + 0.009:
                raise ValueError(
                    f"Crédit fidélité insuffisant pour ces produits "
                    f"(besoin {loyalty_credit:g}, disponible {available:g})."
                )

        subtotal = round(sum(line.total for line in lines), 3)
        # Remise manuelle uniquement — la fidélité n'ajoute pas d'argent remisé.
        discount = min(subtotal, max(0.0, to_float(discount)))
        total = round(max(0.0, subtotal - discount), 3)

        credit_method = config.PAYMENT_METHOD_CREDIT
        for pay in payments:
            if to_float(pay.amount) < 0:
                raise ValueError("Le montant d'un paiement ne peut pas être négatif.")
        cash_paid = round(
            sum(
                to_float(p.amount)
                for p in payments
                if p.method != credit_method
            ),
            2,
        )
        credit_marked = round(
            sum(
                to_float(p.amount)
                for p in payments
                if p.method == credit_method
            ),
            2,
        )
        covered = round(cash_paid + credit_marked, 3)

        # Plafonds caissier + permissions (remise manuelle / crédit / montant libre).
        if user_id:
            from app.database.connection import session_scope as _user_scope
            from app.models.user import User
            from app.services.cash_controls import (
                assert_cashier_sale_limits,
                assert_sale_permissions,
            )

            user = None
            with _user_scope() as _sess:
                loaded = _sess.get(User, user_id)
                if loaded is not None:
                    _sess.expunge(loaded)
                    user = loaded
            credit_for_limit = credit_marked
            if covered < total and allow_credit:
                credit_for_limit = max(credit_for_limit, round(total - cash_paid, 3))
            assert_sale_permissions(
                user=user,
                discount=discount,
                credit_amount=credit_for_limit if allow_credit else credit_marked,
            )
            free_amounts = [
                to_float(line.amount)
                for line in lines
                if line.free_amount and not line.loyalty_reward
            ]
            assert_cashier_sale_limits(
                user=user,
                subtotal=subtotal,
                discount=discount,
                credit_amount=credit_for_limit,
                free_amount_lines=free_amounts,
            )

        if covered < total and not allow_credit:
            raise InsufficientPaymentError(
                f"Paiement insuffisant : {format_amount(cash_paid)} reçu pour un total de {format_amount(total)}."
            )
        if credit_marked > 0 and not client_id:
            raise ValueError(
                "Impossible de porter une vente en dette sans client sélectionné."
            )
        if covered < total and allow_credit and client_id:
            # Reste non saisi → complété automatiquement en dette (ticket).
            credit_marked = round(total - cash_paid, 3)
            covered = round(cash_paid + credit_marked, 3)
        if covered > total + 0.01:
            raise ValueError("Paiement supérieur au total.")

        # Montant réellement porté au ledger dette (= non encaissé).
        credit_amount = round(max(0.0, total - cash_paid), 3)
        if credit_amount > 0 and not client_id:
            raise InsufficientPaymentError(
                f"Paiement insuffisant : {format_amount(cash_paid)} reçu pour un total de {format_amount(total)}."
            )

        cash_due = round(
            sum(to_float(p.amount) for p in payments if p.method == "Espèces"),
            2,
        )
        amount_received_value = to_float(amount_received)
        change_due = (
            round(max(0.0, amount_received_value - cash_due), 3)
            if cash_due > 0 and amount_received_value > 0
            else 0.0
        )
        profit = 0.0

        from app.controllers.warehouse_controller import WarehouseController

        default_location_id = WarehouseController.ensure_default_location()

        with session_scope() as session:
            cls._begin_immediate_if_sqlite(session)
            ticket_number = cls._next_ticket_number(session)
            sale = Sale(
                ticket_number=ticket_number,
                date=datetime.now(),
                user_id=user_id,
                client_id=client_id,
                subtotal=subtotal,
                discount=discount,
                total=total,
                amount_received=to_float(amount_received),
                change_due=change_due,
                status="completed",
            )
            session.add(sale)
            session.flush()
            if pickup_links:
                from app.services import pickup_service

                pickup_service.link_sale(session, sale.id, pickup_links)

            # Vérifie le stock avant toute sortie (agrège les lignes du même produit).
            required: dict[int, float] = {}
            # Multi-entrepôt (optionnel) : si une ligne précise un lieu, vérifie
            # aussi que ce lieu précis a assez de stock (pas seulement le total).
            required_by_location: dict[tuple[int, int], float] = {}
            for line in lines:
                if line.product_id:
                    required[line.product_id] = (
                        required.get(line.product_id, 0.0) + float(line.stock_quantity)
                    )
                    if line.location_id:
                        key = (line.product_id, line.location_id)
                        required_by_location[key] = (
                            required_by_location.get(key, 0.0) + float(line.stock_quantity)
                        )
            min_prices: dict[int, tuple[float, str]] = {}
            free_amount_flags: dict[int, bool] = {}
            for product_id, needed in required.items():
                product = session.execute(
                    select(Product)
                    .where(Product.id == product_id)
                    .with_for_update()
                ).scalar_one_or_none()
                if product is None:
                    raise ValueError("Produit introuvable pendant la vérification du stock.")
                available = float(product.quantity)
                if not getattr(product, "sell_without_stock", False) and (available <= 0 or available < needed):
                    raise InsufficientStockError(
                        f"Stock insuffisant pour « {product.name} » : "
                        f"disponible {available:g}, demandé {needed:g}."
                    )
                if not getattr(product, "sell_without_stock", False):
                    for (pid, loc_id), loc_needed in required_by_location.items():
                        if pid != product_id:
                            continue
                        loc_available = WarehouseController.quantity_at(pid, loc_id)
                        if loc_available < loc_needed:
                            location = WarehouseController.list_locations(include_inactive=True)
                            loc_name = next(
                                (l.name for l in location if l.id == loc_id), f"#{loc_id}"
                            )
                            raise InsufficientStockError(
                                f"Stock insuffisant pour « {product.name} » au lieu "
                                f"« {loc_name} » : disponible {loc_available:g}, "
                                f"demandé {loc_needed:g}."
                            )
                min_prices[product_id] = (float(product.min_price), product.name)
                free_amount_flags[product_id] = bool(
                    getattr(product, "free_amount_sale", False)
                )

            # Montant libre : le produit doit être configuré pour l'autoriser.
            for line in lines:
                if not line.free_amount:
                    continue
                if line.product_id and not free_amount_flags.get(line.product_id, False):
                    raise ValueError(
                        f"« {line.name} » n'autorise pas la vente au montant libre."
                    )

            # Empêche de vendre en dessous du prix minimum défini sur le produit.
            # Montant libre / produit offert fidélité / vente en gros (prix de
            # catalogue, pas saisi par le caissier) : pas un prix client détail.
            below_min = []
            for line in lines:
                if line.free_amount or line.loyalty_reward or line.wholesale:
                    continue
                info = min_prices.get(line.product_id)
                if info and info[0] > 0 and float(line.unit_price) < info[0]:
                    below_min.append(
                        f"{info[1]} (min : {info[0]:g}, saisi : {float(line.unit_price):g})"
                    )
            if below_min:
                raise BelowMinPriceError(
                    "Prix de vente en dessous du minimum autorisé pour :\n- "
                    + "\n- ".join(below_min)
                )

            # Vérifie que la remise globale ne fait pas chuter le total
            # en dessous du plancher de prix minimum (somme des minima × qté).
            if discount > 0:
                min_floor = sum(
                    min_prices[l.product_id][0] * float(l.quantity)
                    for l in lines
                    if (
                        not l.free_amount
                        and not l.loyalty_reward
                        and not l.wholesale
                        and l.product_id in min_prices
                        and min_prices[l.product_id][0] > 0
                    )
                )
                if min_floor > 0 and total < min_floor - 0.001:
                    raise BelowMinPriceError(
                        f"La remise ({discount:g}) ramène le total ({total:g}) en dessous "
                        f"du seuil plancher ({min_floor:g}) imposé par les prix minimums."
                    )

            for line in lines:
                product = (
                    session.get(Product, line.product_id) if line.product_id else None
                )
                # Utilise le prix d'achat capturé au moment de l'ajout au panier
                # (line.purchase_price) afin de ne pas fausser la marge si un
                # nouvel achat fournisseur a mis à jour product.purchase_price
                # entre l'ajout et la validation de la vente.
                line_pp = float(line.purchase_price)
                if line_pp > 0:
                    purchase_price = line_pp
                elif product:
                    purchase_price = float(product.purchase_price)
                else:
                    purchase_price = 0.0
                if product and not getattr(product, "sell_without_stock", False):
                    # Coût FIFO : si des lots à d'autres prix attendent, le coût suit les unités réellement vendues.
                    from app.services import price_layers

                    fifo = price_layers.fifo_cost(session, product, float(line.stock_quantity))
                    if fifo is not None:
                        purchase_price = fifo
                if line.loyalty_reward:
                    profit += 0.0 - purchase_price * float(line.quantity)
                elif line.free_amount:
                    profit += float(line.amount) - purchase_price * float(line.quantity)
                else:
                    profit += (line.unit_price - purchase_price) * line.quantity

                item_name = line.name
                if line.loyalty_reward and "offert" not in item_name.lower():
                    item_name = f"{line.name} (offert fidélité)"
                line_location_id = line.location_id or default_location_id
                session.add(
                    SaleItem(
                        sale_id=sale.id,
                        product_id=line.product_id,
                        product_name=item_name,
                        unit_price=line.unit_price,
                        purchase_price=purchase_price,
                        quantity=line.quantity,
                        line_total=line.total,
                        tax_rate=(float(product.tax_rate or 0) if product and not line.loyalty_reward else 0.0),
                        location_id=line_location_id,
                    )
                )

                if product and not getattr(product, "sell_without_stock", False):
                    stock_out = float(line.stock_quantity)
                    before = float(product.quantity)
                    after = before - stock_out
                    product.quantity = after
                    WarehouseController.adjust_quantity_in_session(
                        session, product.id, line_location_id, -stock_out
                    )
                    from app.services import price_layers

                    price_layers.settle(session, product)
                    session.add(
                        StockMovement(
                            product_id=product.id,
                            movement_type=MOVEMENT_SALE,
                            quantity=stock_out,
                            quantity_before=before,
                            quantity_after=after,
                            reason=f"Vente {ticket_number}",
                            user_id=user_id,
                        )
                    )

            # Paiements encaissés (hors dette) + ligne « Dette » pour le ticket.
            stored_payments: List[PaymentLine] = []
            for pay in payments:
                amount = to_float(pay.amount)
                if amount == 0 or pay.method == credit_method:
                    continue
                session.add(
                    Payment(
                        sale_id=sale.id,
                        method=pay.method,
                        amount=amount,
                    )
                )
                stored_payments.append(PaymentLine(pay.method, amount))

            if credit_amount > 0:
                session.add(
                    Payment(
                        sale_id=sale.id,
                        method=credit_method,
                        amount=credit_amount,
                    )
                )
                stored_payments.append(PaymentLine(credit_method, credit_amount))

            sale.profit = round(profit - discount, 3)

            # Crédit : crée une dette (ledger) et synchronise le cache Client.debt.
            if credit_amount > 0 and client_id:
                from app.services.debt_service import DebtService

                DebtService.create_debt(
                    client_id,
                    credit_amount,
                    sale_id=sale.id,
                    due_date=debt_due_date,
                    note=f"Crédit vente {ticket_number}",
                    user_id=user_id,
                    session=session,
                )

            session.flush()
            result = SaleResult(
                sale_id=sale.id,
                ticket_number=ticket_number,
                total=total,
                amount_received=to_float(amount_received),
                change_due=change_due,
                lines=list(lines),
                payments=stored_payments,
            )

        if credit_amount > 0 and client_id:
            from app.services import audit_service

            audit_service.log_action(
                "Création dette",
                "Debt",
                f"client={client_id} montant={credit_amount} sale={result.sale_id}",
                user_id,
                "",
            )

        loyalty_remaining: Optional[float] = None
        # Fidélité + CRM (points uniquement sur la part encaissée, hors dette).
        if client_id:
            from app.services.customer_service import CustomerService
            from app.services.loyalty_service import LoyaltyService
            from app.services.profit_loyalty_service import ProfitLoyaltyService

            if loyalty_credit > 0.009:
                ProfitLoyaltyService.redeem_credit(
                    int(client_id),
                    loyalty_credit,
                    sale_id=result.sale_id,
                )

            LoyaltyService.add_points_for_sale(
                client_id, cash_paid, sale_id=result.sale_id, user_id=user_id
            )
            CustomerService.mark_visit(client_id)
            # Après la vente : nouveaux paliers de bénéfice → avoirs.
            ProfitLoyaltyService.grant_for_client(
                int(client_id),
                sale_id=result.sale_id,
                user_id=user_id,
            )
            # Ticket : n'écrire le reste de remise que s'il est > 0
            # (après utilisation éventuelle + nouveaux paliers).
            if loyalty_credit > 0.009:
                loyalty_remaining = ProfitLoyaltyService.ticket_remaining_line(
                    int(client_id)
                )

        result.loyalty_credit_remaining = loyalty_remaining
        return result

    # --- Ventes en attente (Sprint 5) --------------------------------------
    @classmethod
    def hold_sale(
        cls,
        lines: List[CartLine],
        *,
        discount: float = 0,
        client_id: Optional[int] = None,
        user_id: Optional[int] = None,
        note: str = "",
    ) -> Sale:
        """Met une vente en attente (sans déstocker ni encaisser)."""
        if not lines:
            raise ValueError("Le panier est vide.")
        cls._validate_lines(lines)
        subtotal = round(sum(line.total for line in lines), 3)
        discount = min(subtotal, max(0.0, to_float(discount)))
        total = round(max(0.0, subtotal - discount), 3)
        if user_id and discount > 0.009:
            from app.models.user import User
            from app.services.cash_controls import (
                assert_cashier_sale_limits,
                assert_sale_permissions,
            )

            user = None
            with session_scope() as _sess:
                loaded = _sess.get(User, user_id)
                if loaded is not None:
                    _sess.expunge(loaded)
                    user = loaded
            assert_sale_permissions(user=user, discount=discount, credit_amount=0)
            assert_cashier_sale_limits(
                user=user,
                subtotal=subtotal,
                discount=discount,
                credit_amount=0,
                free_amount_lines=[
                    to_float(line.amount) for line in lines if line.free_amount
                ],
            )
        with session_scope() as session:
            ticket_number = cls._next_ticket_number(session)
            sale = Sale(
                ticket_number=ticket_number,
                date=datetime.now(),
                user_id=user_id,
                client_id=client_id,
                subtotal=subtotal,
                discount=discount,
                total=total,
                amount_received=0,
                change_due=0,
                status="pending",
            )
            session.add(sale)
            session.flush()
            for line in lines:
                session.add(
                    SaleItem(
                        sale_id=sale.id,
                        product_id=line.product_id,
                        product_name=line.name,
                        unit_price=line.unit_price,
                        purchase_price=line.purchase_price,
                        quantity=line.quantity,
                        line_total=line.total,
                        tax_rate=_product_tax_rate(session, line.product_id),
                        location_id=line.location_id,
                    )
                )
            sale_id = sale.id
        from app.services import audit_service

        audit_service.log_action(
            "Vente en attente",
            "Sale",
            f"{ticket_number} {note}".strip(),
            user_id,
            "",
        )
        return cls.get(sale_id)  # type: ignore[return-value]

    @staticmethod
    def list_pending(limit: int = 100, user_id: Optional[int] = None) -> List[Sale]:
        """Liste les ventes en attente.

        Si ``user_id`` est fourni, ne retourne que celles de cet utilisateur
        (évite qu'un caissier reprenne le panier d'un autre).
        """
        with session_scope() as session:
            query = (
                select(Sale)
                .options(joinedload(Sale.items), joinedload(Sale.client))
                .where(Sale.status == "pending")
            )
            if user_id is not None:
                query = query.where(Sale.user_id == user_id)
            query = query.order_by(Sale.date.desc()).limit(limit)
            rows = session.scalars(query).unique().all()
            session.expunge_all()
            return list(rows)

    @staticmethod
    def _cart_line_from_item(item) -> CartLine:
        """Reconstruit une ligne panier ; détecte le montant libre si besoin."""
        from app.controllers.product_controller import ProductController

        unit_price = float(item.unit_price or 0)
        quantity = float(item.quantity or 0)
        line_total = float(item.line_total or 0)
        expected = round(unit_price * quantity, 3)
        free_amount = abs(expected - line_total) > 0.01 and line_total > 0
        pack_content = 0.0
        if item.product_id:
            product = ProductController.get(item.product_id)
            if product:
                pack_content = float(getattr(product, "pack_content", 0) or 0)
                if bool(getattr(product, "free_amount_sale", False)):
                    free_amount = True
        return CartLine(
            product_id=item.product_id,
            name=item.product_name,
            unit_price=unit_price,
            quantity=quantity,
            purchase_price=float(item.purchase_price or 0),
            free_amount=free_amount,
            amount=line_total if free_amount else 0.0,
            pack_content=pack_content,
            location_id=item.location_id,
        )

    @staticmethod
    def pending_to_cart(sale_id: int) -> tuple[List[CartLine], float, Optional[int]]:
        """Retourne (lignes, remise, client_id) d'une vente en attente."""
        sale = SaleController.get(sale_id)
        if not sale or sale.status != "pending":
            raise ValueError("Vente en attente introuvable.")
        lines = [SaleController._cart_line_from_item(item) for item in sale.items]
        return lines, float(sale.discount), sale.client_id

    @staticmethod
    def claim_pending(
        sale_id: int, user_id: Optional[int] = None, *, allow_any: bool = False
    ) -> tuple[List[CartLine], float, Optional[int]]:
        """Charge une vente en attente en mémoire puis supprime la ligne en base."""
        with session_scope() as session:
            sale = session.execute(
                select(Sale)
                .options(joinedload(Sale.items), joinedload(Sale.payments))
                .where(Sale.id == sale_id, Sale.status == "pending")
            ).unique().scalar_one_or_none()
            if not sale:
                raise ValueError("Vente en attente introuvable ou déjà reprise.")
            if (
                not allow_any
                and user_id is not None
                and sale.user_id is not None
                and int(sale.user_id) != int(user_id)
            ):
                raise ValueError(
                    "Cette vente en attente appartient à un autre caissier."
                )
            lines = [SaleController._cart_line_from_item(item) for item in sale.items]
            discount = float(sale.discount)
            client_id = sale.client_id
            ticket_number = sale.ticket_number
            session.delete(sale)
        from app.services import audit_service

        audit_service.log_action(
            "Reprise vente en attente", "Sale", ticket_number, user_id, ""
        )
        return lines, discount, client_id

    @staticmethod
    def delete_pending(
        sale_id: int, user_id: Optional[int] = None, *, allow_any: bool = False
    ) -> None:
        with session_scope() as session:
            sale = session.execute(
                select(Sale)
                .options(joinedload(Sale.items), joinedload(Sale.payments))
                .where(Sale.id == sale_id)
            ).unique().scalar_one_or_none()
            if not sale or sale.status != "pending":
                return
            if (
                not allow_any
                and user_id is not None
                and sale.user_id is not None
                and int(sale.user_id) != int(user_id)
            ):
                raise ValueError(
                    "Cette vente en attente appartient à un autre caissier."
                )
            session.delete(sale)
        from app.services import audit_service

        audit_service.log_action(
            "Suppression vente en attente", "Sale", str(sale_id), user_id, ""
        )

    @staticmethod
    def get(sale_id: int) -> Optional[Sale]:
        with session_scope() as session:
            sale = session.execute(
                select(Sale)
                .options(
                    joinedload(Sale.items),
                    joinedload(Sale.payments),
                    joinedload(Sale.user),
                    joinedload(Sale.client),
                )
                .where(Sale.id == sale_id)
            ).unique().scalar_one_or_none()
            if sale:
                session.expunge_all()
            return sale

    @staticmethod
    def list(
        search: str = "",
        start: Optional[date] = None,
        end: Optional[date] = None,
        limit: int = 5000,
        offset: int = 0,
        client_id: Optional[int] = None,
        with_items: bool = False,
    ) -> List[Sale]:
        """Ventes filtrées. ``search`` : n° de ticket / de facture, nom ou téléphone du client."""
        from sqlalchemy import or_

        from app.models.client import Client

        with session_scope() as session:
            options = [joinedload(Sale.user), joinedload(Sale.client), joinedload(Sale.payments)]
            if with_items:
                options.append(joinedload(Sale.items))
            query = select(Sale).options(*options)
            if client_id is not None:
                query = query.where(Sale.client_id == client_id)
            if search:
                like = f"%{search.strip()}%"
                query = query.outerjoin(Client, Client.id == Sale.client_id).where(
                    or_(
                        Sale.ticket_number.ilike(like),
                        Sale.invoice_number.ilike(like),
                        Sale.driver_name.ilike(like),
                        Sale.truck_ref.ilike(like),
                        Client.name.ilike(like),
                        Client.phone.ilike(like),
                        Client.phone2.ilike(like),
                    )
                )
            if start:
                query = query.where(Sale.date >= datetime.combine(start, datetime.min.time()))
            if end:
                query = query.where(Sale.date <= datetime.combine(end, datetime.max.time()))
            query = query.order_by(Sale.date.desc()).limit(limit)
            if offset > 0:
                query = query.offset(offset)
            rows = session.scalars(query).unique().all()
            session.expunge_all()
            return list(rows)

    @staticmethod
    def cancel_sale(
        sale_id: int,
        restock: bool = True,
        user_id: Optional[int] = None,
        username: str = "",
        reason: str = "",
        *,
        allow_old_sales: bool = False,
        max_age_hours: int = 24,
    ) -> None:
        """Annule une vente, restocke et annule les dettes liées.

        ``reason`` est obligatoire : au moins 10 lettres (Unicode).
        Sans ``allow_old_sales``, refuse les ventes de plus de ``max_age_hours``.
        """
        from datetime import datetime, timedelta

        from app.utils.cancel_reason import validate_cancel_reason

        motif = validate_cancel_reason(reason)
        if not motif:
            raise ValueError(
                "Motif d'annulation obligatoire (au moins 10 lettres)."
            )
        from app.controllers.warehouse_controller import WarehouseController

        default_location_id = WarehouseController.ensure_default_location()
        cancelled_debts = 0
        client_id: Optional[int] = None
        with session_scope() as session:
            sale = session.scalar(
                select(Sale).options(joinedload(Sale.items)).where(Sale.id == sale_id)
            )
            if not sale or sale.status == "cancelled":
                return
            if not allow_old_sales and sale.date is not None:
                age = datetime.now() - sale.date
                if age > timedelta(hours=max_age_hours):
                    raise ValueError(
                        f"Annulation refusée : vente trop ancienne "
                        f"(>{max_age_hours} h). Demandez à un administrateur."
                    )
            client_id = sale.client_id
            debt_payment_count = session.scalar(
                select(func.count())
                .select_from(DebtPayment)
                .join(Debt, Debt.id == DebtPayment.debt_id)
                .where(Debt.sale_id == sale_id)
            ) or 0
            if debt_payment_count:
                raise ValueError(
                    "Impossible d'annuler : des remboursements existent sur la dette "
                    "de cette vente."
                )
            # Les ventes « pending » n'ont jamais déstocké.
            if restock and sale.status == "completed":
                for item in sale.items:
                    if item.product_id:
                        product = session.get(Product, item.product_id)
                        if product and not getattr(product, "sell_without_stock", False):
                            restock_qty = float(item.quantity)
                            # Montant libre : quantity stockée = unités de vente (kg) ;
                            # le stock produit est en unités d'achat (cartons).
                            if (
                                bool(getattr(product, "free_amount_sale", False))
                                and float(getattr(product, "pack_content", 0) or 0) > 0
                            ):
                                restock_qty = round(
                                    restock_qty / float(product.pack_content), 6
                                )
                            before = float(product.quantity)
                            after = before + restock_qty
                            product.quantity = after
                            WarehouseController.adjust_quantity_in_session(
                                session,
                                product.id,
                                item.location_id or default_location_id,
                                restock_qty,
                            )
                            session.add(
                                StockMovement(
                                    product_id=product.id,
                                    movement_type=MOVEMENT_IN,
                                    quantity=restock_qty,
                                    quantity_before=before,
                                    quantity_after=after,
                                    reason=f"Annulation vente : {motif[:120]}",
                                    user_id=user_id,
                                )
                            )
            SaleController._reverse_loyalty_points(session, sale, user_id)
            from app.services.debt_service import DebtService

            cancelled_debts = DebtService.cancel_debts_for_sale(
                sale_id,
                user_id=user_id,
                username=username,
                session=session,
            )
            sale.status = "cancelled"
            sale.cancel_reason = motif
        if client_id:
            from app.services.customer_service import CustomerService

            CustomerService.refresh_stats(client_id)
        if cancelled_debts:
            from app.services import audit_service

            audit_service.log_action(
                "Annulation dette",
                "Debt",
                f"sale={sale_id} dettes_annulées={cancelled_debts}",
                user_id,
                username,
            )

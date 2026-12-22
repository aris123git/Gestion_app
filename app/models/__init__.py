"""Modèles ORM SQLAlchemy de l'application."""

from app.models.accounting import ManualEntry
from app.models.audit import AuditLog
from app.models.price_layer import PriceLayer
from app.models.avoir import Avoir, AvoirRedemption
from app.models.cash_session import CashSession
from app.models.chantier import Chantier, ChantierAddendum, ChantierExpense, ChantierLine, ChantierLot, ChantierMilestone, ChantierPayment, ChantierBudget
from app.models.category import Category
from app.models.client import Client
from app.models.debt import Debt, DebtPayment
from app.models.dining_table import DiningTable
from app.models.expense import Expense
from app.models.loyalty import CustomerPoints, CustomerPointsHistory
from app.models.open_order import OpenOrder, OpenOrderItem
from app.models.open_order_payment import OpenOrderPayment
from app.models.pickup import Pickup, PickupDelivery, PickupItem
from app.models.price_history import PriceHistory
from app.models.product import Product
from app.models.profit_loyalty import ClientProfitLoyalty
from app.models.purchase import Purchase, PurchaseItem
from app.models.sale import Payment, Sale, SaleItem
from app.models.settings import Setting, ShopInfo
from app.models.stock import StockMovement
from app.models.supplier import Supplier
from app.models.supplier_debt import SupplierDebt, SupplierDebtPayment
from app.models.treasury_account import TreasuryAccount
from app.models.unit import Unit
from app.models.user import User
from app.models.warehouse import ProductStock, StockLocation
from app.models.team import Team

__all__ = [
    "AuditLog",
    "ManualEntry",
    "Avoir",
    "AvoirRedemption",
    "CashSession",
    "Category",
    "Client",
    "ClientProfitLoyalty",
    "CustomerPoints",
    "CustomerPointsHistory",
    "Debt",
    "Pickup",
    "PickupDelivery",
    "PickupItem",
    "DebtPayment",
    "DiningTable",
    "Expense",
    "OpenOrder",
    "OpenOrderItem",
    "OpenOrderPayment",
    "Payment",
    "PriceHistory",
    "Product",
    "Purchase",
    "PurchaseItem",
    "Sale",
    "SaleItem",
    "Setting",
    "ShopInfo",
    "StockMovement",
    "Supplier",
    "SupplierDebt",
    "SupplierDebtPayment",
    "TreasuryAccount",
    "Unit",
    "User",
    "StockLocation",
    "ProductStock",
    "Team",
]

from app.models.rental import Rental, RentalItem, RentalLine  # noqa: E402,F401
from app.models.labor import Worker, WorkerAdvance, WorkerDay  # noqa: E402,F401
from app.models.subcontract import Subcontract, SubcontractPayment, Subcontractor  # noqa: E402,F401
from app.models.message_log import MessageLog  # noqa: E402,F401
from app.models.field_sales import (  # noqa: E402,F401
    FieldCommissionPayment, FieldCommissionRule, FieldRun, FieldRunLine, FieldSeller, FieldVisit,
)
from app.models.proforma import Proforma, ProformaLine  # noqa: E402,F401
from app.models.gas import GasDelivery, GasDeliveryItem, GasEmptiesReturn, GasLine, GasMovement, GasPayment, GasTrip, GasWholesaler  # noqa: E402,F401
from app.models.reminder import Reminder  # noqa: E402,F401

"""Vérifie qu'un achat crée automatiquement une dépense liée (et inversement
qu'annuler l'achat retire cette dépense).

Les tests nettoient explicitement tout ce qu'ils créent (achat, dépense,
produit, fournisseur) : la base de test est partagée par l'ensemble de la
suite ``unittest discover`` au sein d'un même run, et d'autres tests (par ex.
``test_purchases_page.py``) comptent sur un nombre d'achats précis.
"""

import os
import tempfile
import unittest

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class PurchaseExpenseLinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.database.connection import init_database
        from app.database.seed import seed_all
        init_database()
        seed_all()

    def _expenses_for(self, purchase_id):
        from sqlalchemy import select

        from app.database.connection import session_scope
        from app.models.expense import Expense

        with session_scope() as session:
            rows = session.scalars(
                select(Expense).where(Expense.purchase_id == purchase_id)
            ).all()
            session.expunge_all()
            return rows

    def _cleanup(self, *, purchase_id=None, product_id=None, supplier_id=None):
        """Retire tout ce que le test a créé, pour ne pas fausser les
        autres tests (comptage de lignes) qui partagent la même base."""
        from sqlalchemy import delete

        from app.database.connection import session_scope
        from app.models.expense import Expense
        from app.models.product import Product
        from app.models.purchase import Purchase
        from app.models.stock import StockMovement
        from app.models.supplier import Supplier
        from app.models.warehouse import ProductStock

        with session_scope() as session:
            if purchase_id is not None:
                session.execute(delete(Expense).where(Expense.purchase_id == purchase_id))
            if product_id is not None:
                session.execute(delete(StockMovement).where(StockMovement.product_id == product_id))
                session.execute(delete(ProductStock).where(ProductStock.product_id == product_id))
            if purchase_id is not None:
                purchase = session.get(Purchase, purchase_id)
                if purchase is not None:
                    session.delete(purchase)
            if product_id is not None:
                product = session.get(Product, product_id)
                if product is not None:
                    session.delete(product)
            if supplier_id is not None:
                supplier = session.get(Supplier, supplier_id)
                if supplier is not None:
                    session.delete(supplier)

    def test_create_purchase_creates_matching_expense(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.supplier_controller import SupplierController as SC
        from app.services.purchase_service import PurchaseLine, PurchaseService

        pid = PC.create(
            {"name": "Huile achat-dep", "sale_price": 1000, "purchase_price": 700, "quantity": 0}
        ).id
        sid = SC.create({"name": "Fournisseur Achat-Dep"}).id
        purchase = PurchaseService.create(
            [PurchaseLine(pid, "Huile achat-dep", 5, 700)],
            supplier_id=sid,
            invoice_number="F-42",
            amount_paid=3500,
        )
        try:
            expenses = self._expenses_for(purchase.id)
            self.assertEqual(len(expenses), 1)
            expense = expenses[0]
            self.assertEqual(expense.category, "Achats marchandises")
            self.assertEqual(float(expense.amount), float(purchase.total))
            self.assertIn(f"Achat #{purchase.id}", expense.label)
            self.assertIn("Fournisseur Achat-Dep", expense.label)
            self.assertIn("F-42", expense.notes)
        finally:
            self._cleanup(purchase_id=purchase.id, product_id=pid, supplier_id=sid)

    def test_zero_total_purchase_creates_no_expense(self):
        from app.controllers.product_controller import ProductController as PC
        from app.services.purchase_service import PurchaseLine, PurchaseService

        pid = PC.create(
            {"name": "Don gratuit achat-dep", "sale_price": 0, "purchase_price": 0, "quantity": 0}
        ).id
        purchase = PurchaseService.create(
            [PurchaseLine(pid, "Don gratuit achat-dep", 3, 0)],
            amount_paid=0,
        )
        try:
            self.assertEqual(self._expenses_for(purchase.id), [])
        finally:
            self._cleanup(purchase_id=purchase.id, product_id=pid)

    def test_cancelling_purchase_removes_linked_expense(self):
        from app.controllers.product_controller import ProductController as PC
        from app.controllers.supplier_controller import SupplierController as SC
        from app.services.purchase_service import PurchaseLine, PurchaseService

        pid = PC.create(
            {"name": "Riz achat-dep", "sale_price": 1000, "purchase_price": 700, "quantity": 0}
        ).id
        sid = SC.create({"name": "Fournisseur Achat-Dep 2"}).id
        purchase = PurchaseService.create(
            [PurchaseLine(pid, "Riz achat-dep", 10, 700)],
            supplier_id=sid,
            invoice_number="F-43",
            amount_paid=7000,
        )
        try:
            self.assertEqual(len(self._expenses_for(purchase.id)), 1)

            PurchaseService.cancel_purchase(purchase.id)

            self.assertEqual(self._expenses_for(purchase.id), [])
        finally:
            self._cleanup(purchase_id=purchase.id, product_id=pid, supplier_id=sid)


if __name__ == "__main__":
    unittest.main()

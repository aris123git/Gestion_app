"""Vérifie qu'un achat crée automatiquement une dépense liée (et inversement
qu'annuler l'achat retire cette dépense)."""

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

        expenses = self._expenses_for(purchase.id)
        self.assertEqual(len(expenses), 1)
        expense = expenses[0]
        self.assertEqual(expense.category, "Achats marchandises")
        self.assertEqual(float(expense.amount), float(purchase.total))
        self.assertIn(f"Achat #{purchase.id}", expense.label)
        self.assertIn("Fournisseur Achat-Dep", expense.label)
        self.assertIn("F-42", expense.notes)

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
        self.assertEqual(self._expenses_for(purchase.id), [])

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
        self.assertEqual(len(self._expenses_for(purchase.id)), 1)

        PurchaseService.cancel_purchase(purchase.id)

        self.assertEqual(self._expenses_for(purchase.id), [])


if __name__ == "__main__":
    unittest.main()

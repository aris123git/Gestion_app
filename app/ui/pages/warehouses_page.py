"""Multi-entrepôt : gestion des lieux de stockage et transferts de stock.

Page visible uniquement quand la fonctionnalité est activée (réglage
« Modules » dans Paramètres) — voir ``app.services.warehouse_features``.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.controllers.product_controller import ProductController
from app.controllers.warehouse_controller import WarehouseController
from app.i18n import t
from app.services import permissions as perms
from app.ui.state import AppState
from app.ui.widgets.helpers import info, make_card, page_title, section_title, warn
from app.utils.helpers import format_quantity


class WarehousesPage(QWidget):
    """Lieux de stockage (créer/renommer/activer) + transferts entre lieux."""

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._location_ids: list[int] = []
        self._products: list = []
        self._selected_product_id: Optional[int] = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.addWidget(page_title(t("Entrepôts")))
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self._build_locations(), 1)
        columns.addWidget(self._build_transfer(), 2)
        layout.addLayout(columns)
        self.refresh()

    # -- Lieux de stockage -------------------------------------------------

    def _build_locations(self) -> QWidget:
        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(section_title(t("Lieux de stockage")))
        add = QPushButton("+ " + t("common.add"))
        add.setObjectName("Primary")
        add.clicked.connect(self._add_location)
        layout.addWidget(add)
        self.location_table = QTableWidget(0, 2)
        self.location_table.setHorizontalHeaderLabels([t("Nom"), t("Statut")])
        self.location_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.location_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.location_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.location_table)
        actions = QHBoxLayout()
        rename = QPushButton(t("Renommer"))
        rename.clicked.connect(self._rename_location)
        self._toggle_active_btn = QPushButton(t("Activer / désactiver"))
        self._toggle_active_btn.clicked.connect(self._toggle_active_location)
        actions.addWidget(rename)
        actions.addWidget(self._toggle_active_btn)
        layout.addLayout(actions)
        hint = QLabel(t("Le lieu par défaut ne peut pas être désactivé."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #64748b; font-size: 12px;")
        layout.addWidget(hint)
        return make_card(wrap)

    def _selected_location_id(self) -> Optional[int]:
        row = self.location_table.currentRow()
        if row < 0 or row >= len(self._location_ids):
            return None
        return self._location_ids[row]

    def _add_location(self) -> None:
        if not self.state.can(perms.MANAGE_STOCK):
            warn(self, t("Vous n'avez pas l'autorisation de gérer les lieux de stockage."))
            return
        name, ok = QInputDialog.getText(self, t("Nouveau lieu de stockage"), t("Nom du lieu :"))
        name = (name or "").strip()
        if not ok or not name:
            return
        try:
            WarehouseController.create_location(name)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()

    def _rename_location(self) -> None:
        location_id = self._selected_location_id()
        if not location_id:
            warn(self, t("Sélectionnez un lieu de stockage."))
            return
        if not self.state.can(perms.MANAGE_STOCK):
            warn(self, t("Vous n'avez pas l'autorisation de gérer les lieux de stockage."))
            return
        row = self.location_table.currentRow()
        current_name = self.location_table.item(row, 0).text() if row >= 0 else ""
        name, ok = QInputDialog.getText(self, t("Renommer le lieu"), t("Nouveau nom :"), text=current_name)
        name = (name or "").strip()
        if not ok or not name:
            return
        try:
            WarehouseController.rename_location(location_id, name)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()

    def _toggle_active_location(self) -> None:
        location_id = self._selected_location_id()
        if not location_id:
            warn(self, t("Sélectionnez un lieu de stockage."))
            return
        if not self.state.can(perms.MANAGE_STOCK):
            warn(self, t("Vous n'avez pas l'autorisation de gérer les lieux de stockage."))
            return
        locations = {loc.id: loc for loc in WarehouseController.list_locations(include_inactive=True)}
        location = locations.get(location_id)
        if location is None:
            return
        try:
            WarehouseController.set_active(location_id, not location.is_active)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()

    # -- Transfert de stock --------------------------------------------------

    def _build_transfer(self) -> QWidget:
        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(section_title(t("Transférer du stock entre lieux")))
        self.product_search = QLineEdit()
        self.product_search.setPlaceholderText(t("Rechercher un produit..."))
        self.product_search.textChanged.connect(self._reload_products)
        layout.addWidget(self.product_search)
        self.product_table = QTableWidget(0, 2)
        self.product_table.setHorizontalHeaderLabels([t("Produit"), t("Stock total")])
        self.product_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.product_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.product_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.product_table.itemSelectionChanged.connect(self._on_product_selected)
        self.product_table.setMaximumHeight(180)
        layout.addWidget(self.product_table)
        self.stock_by_location_table = QTableWidget(0, 2)
        self.stock_by_location_table.setHorizontalHeaderLabels([t("Lieu"), t("Quantité")])
        self.stock_by_location_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.stock_by_location_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stock_by_location_table.setMaximumHeight(140)
        layout.addWidget(self.stock_by_location_table)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        self.from_location = QComboBox()
        self.to_location = QComboBox()
        self.transfer_qty = QDoubleSpinBox()
        self.transfer_qty.setRange(0, 10_000_000)
        self.transfer_qty.setDecimals(3)
        form.addRow(t("De"), self.from_location)
        form.addRow(t("Vers"), self.to_location)
        form.addRow(t("Quantité"), self.transfer_qty)
        layout.addWidget(form_widget)
        transfer_btn = QPushButton(t("Transférer"))
        transfer_btn.setObjectName("Primary")
        transfer_btn.clicked.connect(self._do_transfer)
        layout.addWidget(transfer_btn)
        return make_card(wrap)

    def _reload_products(self, *_args) -> None:
        text = self.product_search.text().strip()
        self._products = ProductController.list(search=text, only_active=True, limit=200)
        self.product_table.blockSignals(True)
        self.product_table.setRowCount(len(self._products))
        for row, product in enumerate(self._products):
            name_item = QTableWidgetItem(product.name)
            name_item.setData(Qt.ItemDataRole.UserRole, product.id)
            self.product_table.setItem(row, 0, name_item)
            total_item = QTableWidgetItem(format_quantity(product.quantity))
            total_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.product_table.setItem(row, 1, total_item)
        self.product_table.blockSignals(False)
        self._on_product_selected()

    def _on_product_selected(self) -> None:
        row = self.product_table.currentRow()
        if row < 0 or row >= len(self._products):
            self._selected_product_id = None
            self.stock_by_location_table.setRowCount(0)
            return
        product = self._products[row]
        self._selected_product_id = product.id
        rows = WarehouseController.quantities_for_product(product.id)
        locations = {loc.id: loc for loc in WarehouseController.list_locations(include_inactive=True)}
        self.stock_by_location_table.setRowCount(len(rows))
        for i, row_data in enumerate(rows):
            location = locations.get(row_data.location_id)
            name_item = QTableWidgetItem(location.name if location else "?")
            self.stock_by_location_table.setItem(i, 0, name_item)
            qty_item = QTableWidgetItem(format_quantity(row_data.quantity))
            qty_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.stock_by_location_table.setItem(i, 1, qty_item)

    def _do_transfer(self) -> None:
        if not self.state.can(perms.MANAGE_STOCK):
            warn(self, t("Vous n'avez pas l'autorisation de gérer le stock."))
            return
        if not self._selected_product_id:
            warn(self, t("Sélectionnez un produit."))
            return
        from_id = self.from_location.currentData()
        to_id = self.to_location.currentData()
        quantity = float(self.transfer_qty.value())
        if not from_id or not to_id:
            warn(self, t("Sélectionnez les deux lieux."))
            return
        try:
            WarehouseController.transfer(self._selected_product_id, from_id, to_id, quantity)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.transfer_qty.setValue(0)
        self.refresh()
        info(self, t("Transfert effectué."))

    # -- Rafraîchissement global ---------------------------------------------

    def refresh(self) -> None:
        locations = WarehouseController.list_locations(include_inactive=True)
        self._location_ids = [loc.id for loc in locations]
        self.location_table.setRowCount(len(locations))
        for row, location in enumerate(locations):
            self.location_table.setItem(row, 0, QTableWidgetItem(location.name))
            status = t("Par défaut") if location.is_default else (t("Actif") if location.is_active else t("Inactif"))
            self.location_table.setItem(row, 1, QTableWidgetItem(status))
        for combo in (self.from_location, self.to_location):
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for location in locations:
                if location.is_active:
                    combo.addItem(location.name, location.id)
            index = combo.findData(current)
            if index >= 0:
                combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self._reload_products()

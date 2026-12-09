"""Dialogue de saisie d'un montant libre (vente au montant demandé)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.i18n import t
from app.services import cash_controls, settings_service
from app.utils.helpers import format_money
from app.ui.widgets.money_spin import MoneySpinBox


class FreeAmountDialog(QDialog):
    """Le caissier choisit le montant demandé par le client (ex. 300 F)."""

    def __init__(
        self,
        product_name: str,
        sale_price: float,
        parent=None,
        *,
        pack_content: float = 0.0,
        unit_name: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle(f"{t('Montant')} — {product_name}")
        self.setModal(True)
        self.setMinimumWidth(420)
        self.amount: Optional[float] = None
        self.currency = settings_service.get_currency()
        self.sale_price = float(sale_price or 0)
        self.pack_content = float(pack_content or 0)
        self.unit_name = unit_name.strip() or t("unité")
        presets = cash_controls.get_free_amount_presets()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header_banner = QFrame()
        header_banner.setObjectName("DialogHeaderBanner")
        header_layout = QVBoxLayout(header_banner)
        header_layout.setContentsMargins(20, 14, 20, 16)
        header_layout.setSpacing(2)
        title = QLabel(product_name)
        title.setStyleSheet("font-size: 18px; font-weight: 800;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header_layout.addWidget(title)
        if self.sale_price > 0:
            ref = QLabel(
                f"{t('Prix de référence')} : "
                f"{format_money(self.sale_price, self.currency)} / {t('unité')}"
            )
            ref.setStyleSheet("font-size: 12px;")
            ref.setAlignment(Qt.AlignmentFlag.AlignCenter)
            header_layout.addWidget(ref)
        outer.addWidget(header_banner)

        layout = QVBoxLayout()
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(12)
        outer.addLayout(layout, 1)

        hint = QLabel(t("Saisissez le montant demandé par le client, ou la quantité."))
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: #64748b;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel(t("Je connais :")))
        self.mode = QComboBox()
        self.mode.addItem(t("le montant (F)"), "amount")
        self.mode.addItem(t("la quantité"), "quantity")
        mode_row.addWidget(self.mode, 1)
        layout.addLayout(mode_row)

        self.amount_group = QWidget()
        amount_group_layout = QVBoxLayout(self.amount_group)
        amount_group_layout.setContentsMargins(0, 0, 0, 0)
        amount_group_layout.setSpacing(12)
        layout.addWidget(self.amount_group)

        grid = QGridLayout()
        grid.setSpacing(8)
        if presets:
            for index, value in enumerate(presets):
                button = QPushButton(format_money(value, self.currency))
                button.setMinimumHeight(44)
                button.setObjectName("Primary")
                button.clicked.connect(lambda _=False, v=value: self._choose(v))
                grid.addWidget(button, index // 3, index % 3)
        else:
            empty = QLabel(t("Aucun raccourci configuré — saisissez un montant."))
            empty.setStyleSheet("color: #64748b;")
            grid.addWidget(empty, 0, 0)
        amount_group_layout.addLayout(grid)

        custom_card = QFrame()
        custom_card.setObjectName("SmallCard")
        custom_layout = QVBoxLayout(custom_card)
        custom_layout.setContentsMargins(12, 10, 12, 10)
        custom_layout.setSpacing(6)
        other_row = QHBoxLayout()
        other_row.addWidget(QLabel(t("Autre montant :")))
        self.custom = MoneySpinBox()
        self.custom.setRange(0, 1_000_000_000)
        self.custom.setDecimals(3)
        self.custom.setSingleStep(50)
        self.custom.setSuffix(f" {self.currency}")
        other_row.addWidget(self.custom, 1)
        custom_layout.addLayout(other_row)

        self.estimate = QLabel("")
        self.estimate.setStyleSheet("color: #64748b; font-size: 12px;")
        self.estimate.setWordWrap(True)
        custom_layout.addWidget(self.estimate)
        amount_group_layout.addWidget(custom_card)

        # --- Saisie par quantité (ex. 2,5 kg, 1 carton, 1/2 carton) --------
        self.qty_group = QWidget()
        qty_group_layout = QVBoxLayout(self.qty_group)
        qty_group_layout.setContentsMargins(0, 0, 0, 0)
        qty_group_layout.setSpacing(12)
        layout.addWidget(self.qty_group)

        qty_card = QFrame()
        qty_card.setObjectName("SmallCard")
        qty_layout = QVBoxLayout(qty_card)
        qty_layout.setContentsMargins(12, 10, 12, 10)
        qty_layout.setSpacing(6)
        qty_row = QHBoxLayout()
        qty_row.addWidget(QLabel(t("Quantité :")))
        self.qty_input = QDoubleSpinBox()
        self.qty_input.setRange(0, 1_000_000)
        self.qty_input.setDecimals(3)
        self.qty_input.setSingleStep(1)
        qty_row.addWidget(self.qty_input, 1)
        self.qty_unit = QComboBox()
        self.qty_unit.addItem(self.unit_name, 1.0)
        if self.pack_content > 0:
            self.qty_unit.addItem(
                f"{t('Carton')} (= {self.pack_content:g} {self.unit_name})",
                self.pack_content,
            )
            self.qty_unit.addItem(
                f"{t('Demi-carton')} (= {self.pack_content / 2:g} {self.unit_name})",
                self.pack_content / 2,
            )
        qty_row.addWidget(self.qty_unit)
        qty_layout.addLayout(qty_row)

        self.qty_estimate = QLabel("")
        self.qty_estimate.setStyleSheet("color: #64748b; font-size: 12px;")
        self.qty_estimate.setWordWrap(True)
        qty_layout.addWidget(self.qty_estimate)
        qty_group_layout.addWidget(qty_card)

        buttons = QHBoxLayout()
        cancel = QPushButton(t("Annuler"))
        cancel.clicked.connect(self.reject)
        ok = QPushButton(t("Ajouter"))
        ok.setObjectName("Success")
        ok.setEnabled(False)
        ok.setDefault(True)
        ok.setAutoDefault(True)
        ok.clicked.connect(self._confirm_custom)
        self.ok = ok
        cancel.setAutoDefault(False)
        buttons.addWidget(cancel)
        buttons.addStretch()
        buttons.addWidget(ok)
        layout.addLayout(buttons)

        self.mode.currentIndexChanged.connect(self._on_mode_changed)
        self.custom.valueChanged.connect(self._update_estimate)
        self.qty_input.valueChanged.connect(self._update_qty_estimate)
        self.qty_unit.currentIndexChanged.connect(self._update_qty_estimate)
        self._on_mode_changed()
        self._update_estimate()
        self._update_qty_estimate()

        # Flèche du bas depuis le champ montant : bascule en saisie quantité
        # sans avoir à cliquer sur le menu déroulant (voir eventFilter).
        self.custom.installEventFilter(self)
        self.custom.setFocus()
        self.custom.selectAll()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - signature Qt
        if (
            obj is self.custom
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Down
            and not self._is_quantity_mode()
        ):
            idx = self.mode.findData("quantity")
            if idx >= 0:
                self.mode.setCurrentIndex(idx)
            self.qty_input.setFocus()
            self.qty_input.selectAll()
            return True
        return super().eventFilter(obj, event)

    def _is_quantity_mode(self) -> bool:
        return self.mode.currentData() == "quantity"

    def _on_mode_changed(self, *_args) -> None:
        quantity_mode = self._is_quantity_mode()
        self.amount_group.setVisible(not quantity_mode)
        self.qty_group.setVisible(quantity_mode)
        if quantity_mode:
            self._update_qty_estimate()
        else:
            self._update_estimate()

    def _update_estimate(self) -> None:
        amount = float(self.custom.value())
        if not self._is_quantity_mode():
            self.ok.setEnabled(amount > 0)
        if amount <= 0 or self.sale_price <= 0:
            self.estimate.setText(
                t("Saisissez un montant supérieur à 0 pour continuer.")
                if amount <= 0
                else ""
            )
            return
        qty = amount / self.sale_price
        self.estimate.setText(
            f"{t('Quantité estimée')} : {qty:g} {t('unité(s) de vente')} "
            f"({format_money(amount, self.currency)} ÷ "
            f"{format_money(self.sale_price, self.currency)})"
        )

    def _quantity_in_base_unit(self) -> float:
        factor = float(self.qty_unit.currentData() or 1.0)
        return float(self.qty_input.value()) * factor

    def _update_qty_estimate(self, *_args) -> None:
        base_qty = self._quantity_in_base_unit()
        if self._is_quantity_mode():
            self.ok.setEnabled(base_qty > 0 and self.sale_price > 0)
        if base_qty <= 0:
            self.qty_estimate.setText(
                t("Saisissez une quantité supérieure à 0 pour continuer.")
            )
            return
        amount = round(base_qty * self.sale_price, 3)
        self.qty_estimate.setText(
            f"{t('Montant estimé')} : {format_money(amount, self.currency)} "
            f"({base_qty:g} {self.unit_name} × "
            f"{format_money(self.sale_price, self.currency)})"
        )

    def _choose(self, value: float) -> None:
        self.amount = float(value)
        self.accept()

    def _confirm_custom(self) -> None:
        if self._is_quantity_mode():
            base_qty = self._quantity_in_base_unit()
            if base_qty <= 0:
                return
            self.amount = round(base_qty * self.sale_price, 3)
        else:
            value = float(self.custom.value())
            if value <= 0:
                return
            self.amount = value
        self.accept()

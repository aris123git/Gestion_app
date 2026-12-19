"""Catalogue caisse (grille + chips) — partagé POS et commandes table Maquis."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.controllers.product_controller import ProductController
from app.i18n import t
from app.services import catalog_features, product_profile, settings_service, wholesale_features
from app.ui.responsive import LayoutProfile
from app.ui.theme import MAQUIS_PRIMARY, PRIMARY
from app.ui.widgets.helpers import page_title, warn
from app.utils.helpers import format_money, format_quantity


class PosCatalogPanel(QFrame):
    """Sélection produits : identique POS / tablette (chips + grille ou liste)."""

    product_chosen = Signal(object)
    # Maquis (restaurant) : saisie clavier de la quantité au lieu du pavé tactile.
    product_quantity_chosen = Signal(object, float)
    finalize_requested = Signal()
    # Plat de base + accessoires cochés (ex. attiéké/alloco/frites) -> une seule ligne.
    product_combo_chosen = Signal(object, list, float)

    def __init__(self, parent: QWidget | None = None, *, show_pos_title: bool = True):
        super().__init__(parent)
        self.setObjectName("Card")
        self._maquis = product_profile.is_maquis()
        self._accent = MAQUIS_PRIMARY if self._maquis else PRIMARY
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        if show_pos_title:
            layout.addWidget(page_title(t("pos.title")))
        search_row = QHBoxLayout()
        self.barcode_input = QLineEdit()
        self.barcode_input.setPlaceholderText(t("pos.barcode"))
        self.barcode_input.returnPressed.connect(self._add_by_barcode)
        search_row.addWidget(self.barcode_input)
        self._barcode_row = QWidget()
        self._barcode_row.setLayout(search_row)
        layout.addWidget(self._barcode_row)
        if self._maquis:
            self._barcode_row.setVisible(False)
        else:
            self._barcode_row.setVisible(False)  # un seul champ : recherche ou code-barres
        # Vente en gros / détail : onglets placés au-dessus des catégories
        # (le produit a un prix détail et, optionnellement, un prix en gros
        # pour le carton/bidon/pack entier — ex. bidon entier d'huile vs litre).
        self.sale_mode = 'detail'
        mode_row = QHBoxLayout()
        self.mode_detail_btn = QToolButton()
        self.mode_detail_btn.setText(t('Détail'))
        self.mode_detail_btn.setCheckable(True)
        self.mode_detail_btn.setChecked(True)
        self.mode_gros_btn = QToolButton()
        self.mode_gros_btn.setText(t('Gros'))
        self.mode_gros_btn.setCheckable(True)
        for _btn in (self.mode_detail_btn, self.mode_gros_btn):
            _btn.setMinimumHeight(36)
            _btn.setStyleSheet(
                "QToolButton { padding: 6px 18px; border-radius: 16px; font-weight: 600; "
                "border: 1px solid #d5dbe7; background: #ffffff; color: #44506b; }"
                f"QToolButton:checked {{ background: #eaf2ff; color: {self._accent}; "
                f"border-color: {self._accent}; }}"
            )
        self.mode_detail_btn.clicked.connect(lambda: self._select_sale_mode('detail'))
        self.mode_gros_btn.clicked.connect(lambda: self._select_sale_mode('gros'))
        mode_row.addWidget(self.mode_detail_btn)
        mode_row.addWidget(self.mode_gros_btn)
        mode_row.addStretch(1)
        self._mode_row_widget = QWidget()
        self._mode_row_widget.setLayout(mode_row)
        layout.addWidget(self._mode_row_widget)
        filter_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(t("Rechercher un produit ou scanner un code-barres") if not self._maquis else t("pos.search_product"))
        self.search_input.textChanged.connect(self._reload_products)
        self.search_input.returnPressed.connect(self._add_first_found)
        self.category_filter = QComboBox()
        self.category_filter.currentIndexChanged.connect(self._reload_products)
        filter_row.addWidget(self.search_input, 3)
        filter_row.addWidget(self.category_filter, 2)
        layout.addLayout(filter_row)
        # Saisie clavier de la quantité (Maquis) : on clique un produit, on tape la
        # quantité, Entrée ajoute au panier ; Entrée à nouveau sans reclic -> finalise.
        self._pending_product = None
        qty_row = QHBoxLayout()
        self.quantity_hint = QLabel(t('Cliquez un produit…'))
        self.quantity_hint.setStyleSheet('color: #64748b; font-size: 12px;')
        qty_row.addWidget(self.quantity_hint, 1)
        qty_row.addWidget(QLabel(t('Qté')))
        self.quantity_input = QLineEdit('1')
        self.quantity_input.setFixedWidth(70)
        self.quantity_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.quantity_input.returnPressed.connect(self._confirm_quantity)
        qty_row.addWidget(self.quantity_input)
        self._quantity_row_widget = QWidget()
        self._quantity_row_widget.setLayout(qty_row)
        self._quantity_row_widget.setVisible(self._maquis)
        layout.addWidget(self._quantity_row_widget)
        self.category_chips_scroll = QScrollArea()
        self.category_chips_scroll.setWidgetResizable(True)
        self.category_chips_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.category_chips_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.category_chips_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.category_chips_scroll.setFixedHeight(56 if self._maquis else 64)
        if not self._maquis:
            self.category_chips_scroll.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
                "QScrollArea > QWidget > QWidget { background: transparent; }"
                "QScrollBar:horizontal { height: 6px; background: transparent; margin: 0; }"
                "QScrollBar::handle:horizontal { background: #cbd5e1; border-radius: 3px; min-width: 30px; }"
                "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }")
        self.category_chips_host = QWidget()
        self.category_chips_layout = QHBoxLayout(self.category_chips_host)
        self.category_chips_layout.setContentsMargins(0, 0, 0, 0)
        self.category_chips_layout.setSpacing(8)
        self.category_chips_layout.addStretch(1)
        self.category_chips_scroll.setWidget(self.category_chips_host)
        layout.addWidget(self.category_chips_scroll)
        self.product_table = QTableWidget(0, 3)
        self.product_table.setHorizontalHeaderLabels(
            [t("pos.product"), t("pos.price"), t("pos.stock")]
        )
        self.product_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for col in (1, 2):
            self.product_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.product_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.product_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.product_table.clicked.connect(self._add_selected_product)  # un seul clic ajoute au panier
        layout.addWidget(self.product_table)
        self.product_grid_scroll = QScrollArea()
        self.product_grid_scroll.setWidgetResizable(True)
        self.product_grid_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.product_grid_host = QWidget()
        self.product_grid_layout = QGridLayout(self.product_grid_host)
        self.product_grid_layout.setContentsMargins(4, 4, 4, 4)
        self.product_grid_layout.setSpacing(10)
        self.product_grid_scroll.setWidget(self.product_grid_host)
        layout.addWidget(self.product_grid_scroll)
        self.add_to_cart_btn = QPushButton(t("pos.add_to_cart"))
        self.add_to_cart_btn.setObjectName("Primary")
        self.add_to_cart_btn.clicked.connect(self._add_selected_product)
        self.add_to_cart_btn.setVisible(False)  # remplacé par le clic sur le produit
        layout.addWidget(self.add_to_cart_btn)
        self._chip_buttons: list[QToolButton] = []
        self._grid_product_ids: list[int] = []
        self._on_before_add: Optional[Callable[[object], bool]] = None
        self._apply_catalog_mode()
        self._reload_categories()
        self._reload_products()

    def set_before_add_hook(self, hook: Optional[Callable[[object], bool]]) -> None:
        """Si le hook retourne False, l'ajout est annulé (ex. stock panier POS)."""
        self._on_before_add = hook

    def refresh(self) -> None:
        self._apply_catalog_mode()
        self._reload_categories()
        self._reload_products()
        self._apply_large_text()

    def selected_product(self):
        row = self.product_table.currentRow()
        if row >= 0:
            item = self.product_table.item(row, 0)
            if item is not None:
                pid = item.data(Qt.ItemDataRole.UserRole)
                return ProductController.get(pid) if pid else None
        return None

    def _apply_catalog_mode(self) -> None:
        use_chips = catalog_features.category_browser_enabled() or not self._maquis
        use_images = catalog_features.product_images_enabled()
        self.category_filter.setVisible(not use_chips)
        self.category_chips_scroll.setVisible(use_chips)
        self.product_table.setVisible(not use_images)
        self.product_grid_scroll.setVisible(use_images)
        # Tablette Maquis : tap carte = ajout (pas de bouton « Ajouter »)
        self.add_to_cart_btn.setVisible(False)  # un clic sur le produit l'ajoute
        self._barcode_row.setVisible(False)
        wholesale_on = wholesale_features.is_enabled()
        self._mode_row_widget.setVisible(wholesale_on)
        if not wholesale_on and self.sale_mode != 'detail':
            self._select_sale_mode('detail')

    def _select_sale_mode(self, mode: str) -> None:
        self.sale_mode = mode
        self.mode_detail_btn.setChecked(mode == 'detail')
        self.mode_gros_btn.setChecked(mode == 'gros')
        self._reload_products()

    def _reload_categories(self) -> None:
        from app.controllers.category_controller import CategoryController

        current = self.category_filter.currentData()
        self.category_filter.blockSignals(True)
        self.category_filter.clear()
        self.category_filter.addItem(t("pos.all_categories"), None)
        categories = CategoryController.list()
        for category in categories:
            self.category_filter.addItem(category.name, category.id)
        index = self.category_filter.findData(current)
        if index >= 0:
            self.category_filter.setCurrentIndex(index)
        self.category_filter.blockSignals(False)
        self._rebuild_category_chips(categories, current)

    def _rebuild_category_chips(self, categories, current) -> None:
        while self.category_chips_layout.count():
            item = self.category_chips_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._chip_buttons = []

        def make_chip(label: str, cat_id):
            btn = QToolButton()
            btn.setText(label)
            btn.setCheckable(True)
            btn.setChecked(cat_id == current)
            btn.setMinimumHeight(40)
            btn.setStyleSheet(
                "QToolButton { padding: 6px 16px; border-radius: 18px; font-weight: 600; "
                "border: 1px solid #d5dbe7; background: #ffffff; color: #44506b; }"
                f"QToolButton:checked {{ background: #eaf2ff; color: {self._accent}; "
                f"border-color: {self._accent}; }}"
            )
            btn.clicked.connect(lambda _=False, cid=cat_id: self._select_category_chip(cid))
            self.category_chips_layout.addWidget(btn)
            self._chip_buttons.append(btn)

        make_chip(t("pos.all_categories") if self._maquis else t("Tous"), None)
        for category in categories:
            make_chip(category.name, category.id)
        self.category_chips_layout.addStretch(1)

    def _select_category_chip(self, category_id) -> None:
        self.category_filter.blockSignals(True)
        index = self.category_filter.findData(category_id)
        if index >= 0:
            self.category_filter.setCurrentIndex(index)
        self.category_filter.blockSignals(False)
        from app.controllers.category_controller import CategoryController

        self._rebuild_category_chips(CategoryController.list(), category_id)
        self._reload_products()

    def _clear_product_grid(self) -> None:
        while self.product_grid_layout.count():
            item = self.product_grid_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._grid_product_ids = []

    def _make_product_card(self, product, currency: str) -> QFrame:
        card = QFrame()
        card.setObjectName("ProductCard")
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setFixedSize(148, 180)
        card.setStyleSheet(
            "#ProductCard { border: 1px solid #e2e8f0; border-radius: 10px; "
            "background: #ffffff; }"
            f"#ProductCard:hover {{ border: 2px solid {self._accent}; }}"
        )
        box = QVBoxLayout(card)
        box.setContentsMargins(8, 8, 8, 8)
        box.setSpacing(4)
        img = QLabel()
        img.setFixedSize(128, 96)
        img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        img.setStyleSheet("background: #f1f5f9; border-radius: 6px; color: #94a3b8;")
        path = str(getattr(product, "image_path", "") or "")
        pix = QPixmap(path) if path else QPixmap()
        if not pix.isNull():
            img.setPixmap(
                pix.scaled(
                    128,
                    96,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        else:
            img.setText("•")
        box.addWidget(img, alignment=Qt.AlignmentFlag.AlignCenter)
        name = QLabel(product.name)
        name.setWordWrap(True)
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Couleur explicite : la carte reste toujours blanche (claire), quel
        # que soit le thème choisi (clair/sombre) ; sans ceci, le thème sombre
        # applique un texte clair hérité, invisible sur fond blanc.
        name.setStyleSheet("color: #0f172a; font-weight: 600; font-size: 12px;")
        box.addWidget(name)
        if self.sale_mode == 'gros':
            price_txt = f"{format_money(getattr(product, 'wholesale_price', 0), currency)} (gros)"
        elif getattr(product, "free_amount_sale", False):
            price_txt = (
                f"réf. {format_money(product.sale_price, currency)}"
                if float(product.sale_price or 0) > 0
                else "montant libre"
            )
        else:
            price_txt = format_money(product.sale_price, currency)
        price = QLabel(price_txt)
        price.setAlignment(Qt.AlignmentFlag.AlignCenter)
        price.setStyleSheet("color: #0f172a; font-weight: 700;")
        box.addWidget(price)
        pid = product.id

        def _click(_event=None, product_id=pid):
            product_obj = ProductController.get(product_id)
            if product_obj:
                self._select_product(product_obj)

        card.mousePressEvent = _click
        return card

    def _reload_products(self) -> None:
        products = ProductController.list(
            search=self.search_input.text().strip(),
            category_id=self.category_filter.currentData(),
        )
        if self.sale_mode == 'gros':
            products = [p for p in products if float(getattr(p, 'wholesale_price', 0) or 0) > 0]
        currency = settings_service.get_currency()
        self.product_table.setRowCount(len(products))
        for row, product in enumerate(products):
            label = product.name
            if self.sale_mode == 'gros':
                label = f"{product.name} · gros"
            elif getattr(product, "free_amount_sale", False):
                label = f"{product.name} · montant libre"
            name_item = QTableWidgetItem(label)
            name_item.setData(Qt.ItemDataRole.UserRole, product.id)
            self.product_table.setItem(row, 0, name_item)
            if self.sale_mode == 'gros':
                price_txt = format_money(getattr(product, 'wholesale_price', 0), currency)
            elif getattr(product, "free_amount_sale", False):
                price_txt = (
                    f"réf. {format_money(product.sale_price, currency)}/kg"
                    if float(product.sale_price or 0) > 0
                    else "montant libre"
                )
            else:
                price_txt = format_money(product.sale_price, currency)
            price_item = QTableWidgetItem(price_txt)
            price_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.product_table.setItem(row, 1, price_item)
            stock_item = QTableWidgetItem(
                t('Sans stock') if getattr(product, 'sell_without_stock', False)
                else f"{format_quantity(product.quantity)} {product.unit_name}".strip()
            )
            if product.is_out_of_stock:
                stock_item.setForeground(Qt.GlobalColor.red)
            stock_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.product_table.setItem(row, 2, stock_item)
        self._clear_product_grid()
        cols = 3
        for index, product in enumerate(products):
            card = self._make_product_card(product, currency)
            self.product_grid_layout.addWidget(card, index // cols, index % cols)
            self._grid_product_ids.append(product.id)
        self.product_grid_layout.setRowStretch((len(products) + cols - 1) // cols, 1)
        self._apply_large_text()

    def _add_by_barcode(self) -> None:
        code = self.barcode_input.text().strip()
        if not code:
            return
        product = ProductController.find_by_barcode(code)
        self.barcode_input.clear()
        if not product:
            warn(self, f'Aucun produit avec le code-barres « {code} ».')
            return
        self._select_product(product)

    def _add_first_found(self) -> None:
        """Entrée dans la recherche : ajoute le premier produit trouvé."""
        text = self.search_input.text().strip()
        if text:
            product = ProductController.find_by_barcode(text)
            if product:  # code-barres scanné dans le même champ
                self.search_input.clear()
                self._select_product(product)
                return
        if self.product_table.rowCount() > 0 and text:
            self.product_table.selectRow(0)
            self._add_selected_product()
            self.search_input.selectAll()

    def _add_selected_product(self) -> None:
        product = self.selected_product()
        if product:
            self._select_product(product)

    def _select_product(self, product) -> None:
        """Sélection d'un produit : ajout direct, mise en attente de la quantité
        (Maquis), ou composition plat + accessoires si le produit en a."""
        if self._maquis and not getattr(product, 'free_amount_sale', False):
            accessories = getattr(product, 'accessories', None) or []
            if accessories:
                self._open_accessory_picker(product, accessories)
                return
            self._pending_product = product
            self.quantity_hint.setText(product.name)
            self.quantity_input.setText('1')
            self.quantity_input.selectAll()
            self.quantity_input.setFocus()
        else:
            self._emit_product(product)

    def _open_accessory_picker(self, product, accessories: list[dict]) -> None:
        """Plat de base avec accessoires rapides configurés (ex. attiéké, alloco,
        frites) : on coche ce qu'on veut, le plat seul reste possible aussi."""
        from app.ui.dialogs.accessory_picker_dialog import AccessoryPickerDialog

        currency = settings_service.get_currency()
        dialog = AccessoryPickerDialog(product.name, float(product.sale_price), accessories, currency, parent=self)
        if self._on_before_add is not None and not self._on_before_add(product):
            return
        if dialog.exec():
            self.product_combo_chosen.emit(product, dialog.selected, dialog.quantity)

    def _confirm_quantity(self) -> None:
        """Entrée dans le champ Quantité : valide l'ajout, ou finalise si rien n'est en attente."""
        if self._pending_product is None:
            self.finalize_requested.emit()
            return
        text = self.quantity_input.text().strip().replace(',', '.')
        try:
            quantity = float(text) if text else 1.0
        except ValueError:
            quantity = 1.0
        if quantity <= 0:
            quantity = 1.0
        product = self._pending_product
        self._pending_product = None
        self.quantity_input.setText('1')
        self.quantity_hint.setText(t('Cliquez un produit…'))
        if self._on_before_add is not None and not self._on_before_add(product):
            return
        self.product_quantity_chosen.emit(product, quantity)

    def _emit_product(self, product) -> None:
        if self._on_before_add is not None and not self._on_before_add(product):
            return
        self.product_chosen.emit(product)

    def _apply_large_text(self) -> None:
        large = settings_service.get_setting("pos_catalog_large_text", "0") == "1"
        size_key = settings_service.get_setting("pos_catalog_text_size", "large")
        if large:
            pt = 22 if size_key == "xlarge" else 18
            row_h = 46 if size_key == "xlarge" else 38
        else:
            pt = 14
            row_h = 30
        font = QFont()
        font.setPointSize(pt)
        font.setBold(large)
        price_font = QFont(font)
        if large:
            price_font.setPointSize(pt + 2)
        self.product_table.setFont(font)
        self.product_table.verticalHeader().setDefaultSectionSize(row_h)
        self.product_table.verticalHeader().setVisible(False)
        for row in range(self.product_table.rowCount()):
            item = self.product_table.item(row, 1)
            if item is not None:
                item.setFont(price_font)

    def apply_layout_profile(self, profile: LayoutProfile) -> None:
        """Ajuste la grille produits selon la largeur (comme la tablette)."""
        cols = 2 if profile.content_width < 700 or profile.stack_panels else 3
        if profile.content_width >= 1100:
            cols = 4
        # Rebuild grid with new column count when needed
        products = ProductController.list(
            search=self.search_input.text().strip(),
            category_id=self.category_filter.currentData(),
        )
        if self.sale_mode == 'gros':
            products = [p for p in products if float(getattr(p, 'wholesale_price', 0) or 0) > 0]
        if not catalog_features.product_images_enabled():
            return
        currency = settings_service.get_currency()
        self._clear_product_grid()
        for index, product in enumerate(products):
            card = self._make_product_card(product, currency)
            self.product_grid_layout.addWidget(card, index // cols, index % cols)
            self._grid_product_ids.append(product.id)
        self.product_grid_layout.setRowStretch((len(products) + cols - 1) // cols, 1)

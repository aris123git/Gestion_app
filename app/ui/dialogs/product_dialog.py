"""Dialogue de création / modification d'un produit."""
from __future__ import annotations
import shutil
import uuid
from pathlib import Path
from typing import Optional
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
from app import config
from app.controllers.category_controller import CategoryController
from app.controllers.unit_controller import UnitController
from app.i18n import t
from app.services import catalog_features, product_profile
from app.ui.widgets.helpers import dialog_header_banner, warn
from app.ui.widgets.money_spin import MoneySpinBox

class ProductDialog(QDialog):
    """Formulaire complet d'un produit (utilisé pour l'ajout et l'édition)."""

    def __init__(self, product=None, parent=None):
        super().__init__(parent)
        self.product = product
        self._maquis = product_profile.is_maquis()
        self.setWindowTitle(t('pos.product'))
        self.setModal(True)
        self.setMinimumWidth(480 if self._maquis else 520)
        self.data: Optional[dict] = None
        self._image_path = ''
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(dialog_header_banner(t('pos.product')))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 16, 20, 16)
        card = QFrame()
        card.setObjectName('Card')
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)
        self.name = QLineEdit()
        self.barcode = QLineEdit()
        self.reference = QLineEdit()
        self.category = QComboBox()
        self.category.addItem(t('— Aucune —'), None)
        for category in CategoryController.list():
            self.category.addItem(category.name, category.id)
        self.unit = QComboBox()
        self.unit.addItem(t('— Aucune —'), None)
        for unit in UnitController.list():
            self.unit.addItem(unit.name, unit.id)
        self.purchase_price = self._money_spin()
        self.sale_price = self._money_spin()
        self.wholesale_price = None
        from app.services import wholesale_features

        self._wholesale_enabled = wholesale_features.is_enabled()
        if self._wholesale_enabled:
            self.wholesale_price = self._money_spin()
            self.wholesale_price.setToolTip(t(
                "Prix de vente du carton/bidon/pack complet (ex. le bidon entier "
                "d'huile), en plus du prix au détail ci-dessus (ex. le litre). "
                "Vide ou 0 = pas de prix de gros pour ce produit : il n'apparaîtra "
                "que dans l'onglet « Détail » à la caisse."
            ))
        self.min_price = self._money_spin()
        self.tax_rate = MoneySpinBox()
        self.tax_rate.setRange(0, 100)
        self.tax_rate.setDecimals(3)
        self.tax_rate.setSuffix(' %')
        self.tax_rate.setToolTip(t('Taxe (TVA) déjà comprise dans le prix de vente. Le client paie le même montant ; la taxe est affichée sur le ticket et les rapports. 0 = aucune taxe.'))
        self.pack_content = self._qty_spin()
        self.pack_content.setToolTip(t(
            "Nombre d'unités de vente contenues dans un carton/pack (ex. 12 "
            "pour un carton de 12 bouteilles). Une fois renseigné, utilisez "
            "les champs « Prix du carton » ci-dessous : le prix unitaire se "
            "calcule tout seul, sans avoir à diviser vous-même."
        ))
        self.purchase_carton_price = self._money_spin()
        self.purchase_carton_price.setToolTip(t(
            "Aide au calcul (non enregistrée) : prix total payé pour un "
            "carton/pack entier. Rempli avec le contenu ci-dessus, le prix "
            "d'achat unitaire se calcule automatiquement."
        ))
        self.sale_carton_price = self._money_spin()
        self.sale_carton_price.setToolTip(t(
            "Aide au calcul (non enregistrée) : prix de vente d'un carton/"
            "pack entier. Rempli avec le contenu ci-dessus, le prix de "
            "vente unitaire se calcule automatiquement."
        ))
        self.purchase_carton_price.valueChanged.connect(self._recalc_purchase_unit_price)
        self.sale_carton_price.valueChanged.connect(self._recalc_sale_unit_price)
        self.pack_content.valueChanged.connect(self._recalc_unit_prices_from_cartons)
        self.quantity = self._qty_spin()
        self.min_stock = self._qty_spin()
        self.sell_without_stock = QCheckBox(t('Vente sans stock'))
        self.sell_without_stock.setToolTip(t("Si activé, ce produit n'a pas de stock : il se vend toujours, sans rupture, et son stock n'est ni suivi ni modifié. Désactivé : le stock est suivi et la vente est bloquée en rupture."))
        self.sell_without_stock.toggled.connect(self._toggle_no_stock)
        self.free_amount_sale = QCheckBox(t('Vente : montant libre'))
        self.free_amount_sale.setToolTip(t("Le caissier saisit un montant (ex. 300 F) au lieu d'une quantité. Le prix de vente sert à estimer la marge."))
        self.free_hint = QLabel(t('Exemple poissonnerie : achat 10 000 F/carton, contenu 10 kg, vente 1 500 F/kg → à la caisse on saisit « 300 F ».'))
        self.free_hint.setWordWrap(True)
        self.free_hint.setStyleSheet('color: #64748b; font-size: 12px;')
        self.free_amount_sale.toggled.connect(self._toggle_free_mode)
        self.is_active = QCheckBox(t('Produit actif'))
        self.is_active.setChecked(True)
        form.addRow(t('Nom *'), self.name)
        cat_row = QHBoxLayout()
        cat_row.setSpacing(8)
        cat_row.addWidget(self.category, 1)
        self._add_category_btn = QPushButton('+ ' + t('categories.new'))
        self._add_category_btn.setToolTip(t('product.add_category_tip'))
        self._add_category_btn.clicked.connect(self._add_category)
        cat_row.addWidget(self._add_category_btn)
        form.addRow(t('Catégorie'), cat_row)
        self.supplier = QComboBox()
        self.supplier.addItem('—', None)
        try:
            from app.controllers.supplier_controller import SupplierController
            for sp in SupplierController().list():
                self.supplier.addItem(sp.name, sp.id)
        except Exception:
            pass
        form.addRow(t('Fournisseur habituel'), self.supplier)
        # Maquis tablette : pas de code-barres / référence boutique
        self._barcode_label = QLabel(t('Code-barres'))
        self._ref_label = QLabel(t('Référence'))
        form.addRow(self._barcode_label, self.barcode)
        form.addRow(self._ref_label, self.reference)
        if self._maquis:
            buy_label = t("Prix d'achat")
            sale_label = t('Prix de vente')
            stock_label = t('Stock')
            pack_label = t('Contenu / pack')
        else:
            buy_label = t("Prix d'achat (ex. F / carton)")
            sale_label = t('Prix de vente (ex. F / kg)')
            stock_label = t('Stock (ex. cartons)')
            pack_label = t('Contenu par carton (ex. kg, ou 12 unités)')
        form.addRow(buy_label, self.purchase_price)
        form.addRow(t('↳ Prix du carton (achat)'), self.purchase_carton_price)
        form.addRow(pack_label, self.pack_content)
        form.addRow(sale_label, self.sale_price)
        form.addRow(t('↳ Prix du carton (vente)'), self.sale_carton_price)
        if self.wholesale_price is not None:
            form.addRow(t('Prix de vente en gros (carton/bidon entier)'), self.wholesale_price)
        form.addRow(t('Prix minimum'), self.min_price)
        form.addRow(t('Taxe incluse dans le prix de vente'), self.tax_rate)
        form.addRow(stock_label, self.quantity)
        self._by_location_label = None
        if product is not None:
            from app.services import warehouse_features

            if warehouse_features.is_enabled():
                self._by_location_label = QLabel(self._by_location_text(product.id))
                self._by_location_label.setWordWrap(True)
                self._by_location_label.setStyleSheet('color: #64748b; font-size: 12px;')
                form.addRow(t('Détail par lieu'), self._by_location_label)
        form.addRow(t('Stock minimum'), self.min_stock)
        form.addRow(t('Unité de stock'), self.unit)
        form.addRow(t('Mode de vente'), self.free_amount_sale)
        form.addRow('', self.sell_without_stock)
        form.addRow('', self.free_hint)
        if self._maquis:
            self.accessories_table = QTableWidget(0, 2)
            self.accessories_table.setHorizontalHeaderLabels([t('Nom'), t('Prix')])
            self.accessories_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.accessories_table.setMaximumHeight(140)
            acc_hint = QLabel(t("Pour composer un plat en un clic en caisse (ex. attiéké +300, alloco +200, frites +500). Le plat seul reste possible — laissez vide s'il n'y a pas d'accessoire."))
            acc_hint.setWordWrap(True)
            acc_hint.setStyleSheet('color: #64748b; font-size: 12px;')
            acc_btns = QHBoxLayout()
            add_acc = QPushButton('+ ' + t('Ajouter'))
            add_acc.clicked.connect(self._add_accessory_row)
            remove_acc = QPushButton(t('Supprimer la ligne'))
            remove_acc.clicked.connect(self._remove_accessory_row)
            acc_btns.addWidget(add_acc)
            acc_btns.addWidget(remove_acc)
            acc_btns.addStretch(1)
            form.addRow(t('Accessoires rapides'), self.accessories_table)
            form.addRow('', acc_hint)
            form.addRow('', acc_btns)
        form.addRow(t('Statut'), self.is_active)
        self._image_preview = QLabel(t('product.no_image'))
        self._image_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_preview.setFixedSize(120, 120)
        self._image_preview.setStyleSheet('border: 1px dashed #cbd5e1; border-radius: 8px; color: #94a3b8;')
        self._image_preview.setScaledContents(False)
        img_btns = QHBoxLayout()
        self._pick_image_btn = QPushButton(t('product.upload_image'))
        self._pick_image_btn.setObjectName('Primary')
        self._pick_image_btn.clicked.connect(self._pick_image)
        clear = QPushButton(t('product.clear_image'))
        clear.clicked.connect(self._clear_image)
        img_btns.addWidget(self._pick_image_btn)
        img_btns.addWidget(clear)
        img_wrap = QVBoxLayout()
        self._image_hint = QLabel('')
        self._image_hint.setWordWrap(True)
        self._image_hint.setStyleSheet('color: #64748b; font-size: 12px;')
        img_wrap.addWidget(self._image_preview, alignment=Qt.AlignmentFlag.AlignLeft)
        img_wrap.addLayout(img_btns)
        img_wrap.addWidget(self._image_hint)
        form.addRow(t('product.image'), img_wrap)
        self._apply_catalog_feature_ui()
        if self._maquis:
            self.barcode.setVisible(False)
            self.reference.setVisible(False)
            self._barcode_label.setVisible(False)
            self._ref_label.setVisible(False)
            # Masquer aussi les labels de ligne FormLayout
            self.barcode.hide()
            self.reference.hide()
        layout.addWidget(card)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(20, 10, 20, 16)
        cancel = QPushButton(t('common.cancel'))
        cancel.clicked.connect(self.reject)
        save = QPushButton(t('common.save'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addStretch()
        buttons.addWidget(save)
        outer.addLayout(buttons)
        if product:
            self._fill(product)
        self._toggle_free_mode(self.free_amount_sale.isChecked())

    def _toggle_no_stock(self, checked: bool) -> None:
        """Vente sans stock : les champs de stock ne s'appliquent plus."""
        self.quantity.setEnabled(not checked)
        self.min_stock.setEnabled(not checked)
        self._toggle_free_mode(self.free_amount_sale.isChecked())

    def _by_location_text(self, product_id: int) -> str:
        """Multi-entrepôt (optionnel) : résumé du stock par lieu (lecture seule)."""
        from app.controllers.warehouse_controller import WarehouseController
        from app.utils.helpers import format_quantity

        parts = []
        for location in WarehouseController.list_locations(include_inactive=True):
            qty = WarehouseController.quantity_at(product_id, location.id)
            if qty <= 0:
                continue
            parts.append(f'{location.name} : {format_quantity(qty)}')
        return ' · '.join(parts) if parts else t('Aucun stock réparti par lieu pour le moment.')

    def _money_spin(self) -> QDoubleSpinBox:
        spin = MoneySpinBox()
        spin.setRange(0, 1000000000)
        spin.setDecimals(3)  # virgule autorisée, jusqu'à 3 décimales
        spin.setSingleStep(100)
        spin.setStepType(QDoubleSpinBox.StepType.DefaultStepType)
        return spin

    def _qty_spin(self) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0, 10000000)
        spin.setDecimals(3)
        spin.setSingleStep(1)
        return spin

    def _toggle_free_mode(self, enabled: bool) -> None:
        self.free_hint.setVisible(bool(enabled))
        # Le contenu par carton sert aussi, hors montant libre, à calculer le
        # prix unitaire à partir du prix du carton : toujours modifiable.

    def _recalc_unit_prices_from_cartons(self, *_args) -> None:
        self._recalc_purchase_unit_price()
        self._recalc_sale_unit_price()

    def _recalc_purchase_unit_price(self, *_args) -> None:
        """Prix du carton (achat) ÷ contenu par carton → prix d'achat unitaire."""
        content = self.pack_content.value()
        carton_price = self.purchase_carton_price.value()
        if content > 0 and carton_price > 0:
            self.purchase_price.setValue(round(carton_price / content, 3))

    def _recalc_sale_unit_price(self, *_args) -> None:
        """Prix du carton (vente) ÷ contenu par carton → prix de vente unitaire."""
        content = self.pack_content.value()
        carton_price = self.sale_carton_price.value()
        if content > 0 and carton_price > 0:
            self.sale_price.setValue(round(carton_price / content, 3))

    def _add_accessory_row(self) -> None:
        row = self.accessories_table.rowCount()
        self.accessories_table.insertRow(row)
        self.accessories_table.setItem(row, 0, QTableWidgetItem(''))
        self.accessories_table.setItem(row, 1, QTableWidgetItem('0'))

    def _remove_accessory_row(self) -> None:
        row = self.accessories_table.currentRow()
        if row >= 0:
            self.accessories_table.removeRow(row)

    def _collect_accessories(self) -> list[dict]:
        items = []
        for row in range(self.accessories_table.rowCount()):
            name_item = self.accessories_table.item(row, 0)
            price_item = self.accessories_table.item(row, 1)
            name = name_item.text().strip() if name_item else ''
            if not name:
                continue
            try:
                price = float((price_item.text() if price_item else '0').replace(',', '.').strip() or 0)
            except ValueError:
                price = 0.0
            items.append({'name': name, 'price': price})
        return items

    def _apply_catalog_feature_ui(self) -> None:
        """Met en avant upload / catégorie si les options caisse sont actives."""
        images_on = catalog_features.product_images_enabled()
        cats_on = catalog_features.category_browser_enabled()
        self._add_category_btn.setVisible(True)
        if images_on:
            self._pick_image_btn.setText(t('product.upload_image'))
            self._pick_image_btn.setToolTip(t('settings.catalog_images_tip'))
            self._image_hint.setText(t('product.upload_enabled_hint'))
            self._image_preview.setStyleSheet(
                'border: 2px dashed #2563eb; border-radius: 8px; color: #64748b; background: #eff6ff;'
            )
        else:
            self._pick_image_btn.setText(t('product.choose_image'))
            self._pick_image_btn.setToolTip(t('settings.catalog_images_tip'))
            self._image_hint.setText(t('product.upload_disabled_hint'))
            self._image_preview.setStyleSheet(
                'border: 1px dashed #cbd5e1; border-radius: 8px; color: #94a3b8;'
            )
        if cats_on:
            self._add_category_btn.setToolTip(t('product.add_category_tip'))

    def _reload_categories(self, select_id: Optional[int] = None) -> None:
        current = select_id if select_id is not None else self.category.currentData()
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem(t('— Aucune —'), None)
        for category in CategoryController.list():
            self.category.addItem(category.name, category.id)
        if current is not None:
            idx = self.category.findData(current)
            if idx >= 0:
                self.category.setCurrentIndex(idx)
        self.category.blockSignals(False)

    def _add_category(self) -> None:
        from app.ui.dialogs.category_dialog import CategoryDialog

        dialog = CategoryDialog(parent=self)
        if not dialog.exec() or not dialog.data:
            return
        category = CategoryController.create(
            dialog.data['name'], dialog.data['description']
        )
        self._reload_categories(select_id=category.id)

    def _show_image_preview(self, path: str) -> None:
        if path and Path(path).is_file():
            pix = QPixmap(path)
            if not pix.isNull():
                self._image_preview.setPixmap(pix.scaled(116, 116, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                self._image_preview.setText('')
                return
        self._image_preview.setPixmap(QPixmap())
        self._image_preview.setText(t('product.no_image'))

    def _pick_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, t('product.choose_image'), '', 'Images (*.png *.jpg *.jpeg *.webp *.bmp)')
        if not path:
            return
        config.ensure_directories()
        src = Path(path)
        dest = config.PRODUCT_IMAGE_DIR / f'{uuid.uuid4().hex}{src.suffix.lower()}'
        try:
            shutil.copy2(src, dest)
        except OSError as exc:
            warn(self, str(exc))
            return
        self._image_path = str(dest)
        self._show_image_preview(self._image_path)

    def _clear_image(self) -> None:
        self._image_path = ''
        self._show_image_preview('')

    def _fill(self, product) -> None:
        self.name.setText(product.name)
        self.barcode.setText(product.barcode)
        self.reference.setText(product.reference)
        if getattr(product, 'supplier_id', None):
            si = self.supplier.findData(product.supplier_id)
            if si >= 0:
                self.supplier.setCurrentIndex(si)
        if product.category_id:
            idx = self.category.findData(product.category_id)
            if idx >= 0:
                self.category.setCurrentIndex(idx)
        if product.unit_id:
            idx = self.unit.findData(product.unit_id)
            if idx >= 0:
                self.unit.setCurrentIndex(idx)
        self.purchase_price.setValue(float(product.purchase_price))
        self.sale_price.setValue(float(product.sale_price))
        if self.wholesale_price is not None:
            self.wholesale_price.setValue(float(getattr(product, 'wholesale_price', 0) or 0))
        self.min_price.setValue(float(product.min_price))
        self.tax_rate.setValue(float(getattr(product, 'tax_rate', 0) or 0))
        self.pack_content.setValue(float(getattr(product, 'pack_content', 0) or 0))
        self.quantity.setValue(float(product.quantity))
        self.min_stock.setValue(float(product.min_stock))
        self.free_amount_sale.setChecked(bool(getattr(product, 'free_amount_sale', False)))
        self.sell_without_stock.setChecked(bool(getattr(product, 'sell_without_stock', False)))
        self.is_active.setChecked(bool(product.is_active))
        self._image_path = str(getattr(product, 'image_path', '') or '')
        self._show_image_preview(self._image_path)
        if self._maquis:
            for item in getattr(product, 'accessories', None) or []:
                row = self.accessories_table.rowCount()
                self.accessories_table.insertRow(row)
                self.accessories_table.setItem(row, 0, QTableWidgetItem(item['name']))
                self.accessories_table.setItem(row, 1, QTableWidgetItem(f"{item['price']:g}"))

    def _save(self) -> None:
        if not self.name.text().strip():
            warn(self, t('Le nom du produit est obligatoire.'))
            return
        if self.free_amount_sale.isChecked():
            if self.sale_price.value() <= 0:
                warn(self, t('En montant libre, le prix de vente (référence / kg) est obligatoire pour estimer la marge.'))
                return
            if self.pack_content.value() <= 0 and not self.sell_without_stock.isChecked():
                warn(self, t('Indiquez le contenu estimatif (ex. 10 kg par carton) pour convertir le stock et estimer le coût.'))
                return
        self.data = {'name': self.name.text().strip(), 'barcode': self.barcode.text().strip(), 'reference': self.reference.text().strip(), 'category_id': self.category.currentData(), 'supplier_id': self.supplier.currentData(), 'unit_id': self.unit.currentData(), 'purchase_price': self.purchase_price.value(), 'sale_price': self.sale_price.value(), 'min_price': self.min_price.value(), 'tax_rate': self.tax_rate.value(), 'pack_content': self.pack_content.value(), 'quantity': self.quantity.value(), 'min_stock': self.min_stock.value(), 'free_amount_sale': self.free_amount_sale.isChecked(), 'sell_without_stock': self.sell_without_stock.isChecked(), 'image_path': self._image_path, 'is_active': self.is_active.isChecked(), 'accessories': self._collect_accessories() if self._maquis else []}
        if self.wholesale_price is not None:
            # Clé absente si la fonctionnalité est désactivée : évite d'écraser
            # un prix de gros existant avec 0 lors d'une modification ailleurs.
            self.data['wholesale_price'] = self.wholesale_price.value()
        self.accept()

"""Page des paramètres : commerce, apparence, tickets, sauvegarde, journal."""
from __future__ import annotations
from app.i18n import LANGUAGE_LABELS, get_language, set_language, t
import shutil
from pathlib import Path
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QMessageBox, QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget
from app import config
from app.services import activation_service, audit_service, backup_service, permissions as perms, portal_service, product_profile, settings_service
from app.ui.setup_wizard import CURRENCIES, SHOP_TYPES
from app.ui.state import AppState
from app.ui.widgets.helpers import confirm, error, info, make_card, page_title, section_title, warn
from app.utils.helpers import format_datetime, format_money
DEFAULT_PRINTER_LABEL = '(Imprimante par défaut)'

class CollapsibleSection(QWidget):
    """Bloc dont le contenu s'ouvre et se referme d'un clic sur le titre."""

    def __init__(self, title: str, expanded: bool = False):
        super().__init__()
        from PySide6.QtWidgets import QToolButton
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setStyleSheet('QToolButton { border: none; font-weight: 700; font-size: 14px; text-align: left; padding: 2px 0; }')
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setSizePolicy(self.toggle.sizePolicy().horizontalPolicy(), self.toggle.sizePolicy().verticalPolicy())
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 4, 0, 0)
        root.addWidget(self.toggle)
        root.addWidget(self.content)
        self.form = None
        self.toggle.toggled.connect(self._apply)
        self.toggle.setChecked(expanded)
        self._apply(expanded)

    def _apply(self, open_: bool) -> None:
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if open_ else Qt.ArrowType.RightArrow)
        self.content.setVisible(open_)

    def has_content(self) -> bool:
        return self.form is None or self.form.rowCount() > 0


def _make_accordion_exclusive(sections: list) -> None:
    """Ouvrir un bloc en referme automatiquement les autres du même groupe
    (un seul bloc ouvert à la fois, comme une page principale qui change)."""

    def _on_toggled(section: CollapsibleSection, opened: bool) -> None:
        if not opened:
            return
        for other in sections:
            if other is not section and other.toggle.isChecked():
                other.toggle.setChecked(False)

    for sec in sections:
        sec.toggle.toggled.connect(lambda opened, sec=sec: _on_toggled(sec, opened))


class SettingsPage(QWidget):

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._logo_path = ''
        self._maquis_tables_cb = None
        self._maquis_kitchen_cb = None
        self._backup_paths: list[Path] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.addWidget(page_title(t('Paramètres')))
        tabs = QTabWidget()

        def add(widget: QWidget, title: str) -> QScrollArea:
            """Chaque onglet défile verticalement quand le contenu dépasse la fenêtre."""
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidget(widget)
            tabs.addTab(scroll, title)
            return scroll

        add(self._build_commerce_documents_tab(), t('Commerce & Documents'))
        add(self._build_caisse_tab(), t('Caisse'))
        add(self._build_security_tab(), t('Sécurité'))
        add(self._build_systeme_tab(), t('Système'))
        self._tabs = tabs
        self._apply_enterprise_visibility()
        layout.addWidget(tabs)

    def _build_commerce_documents_tab(self) -> QWidget:
        """Informations du commerce + tous les documents (ticket, designs,
        facture/proforma, bons), chacun dans un bloc repliable uniforme."""
        wrap = QWidget()
        wrap_layout = QVBoxLayout(wrap)
        wrap_layout.setSpacing(12)
        _group: list = []

        def section(title: str, widget: QWidget, expanded: bool = False) -> CollapsibleSection:
            sec = CollapsibleSection(title, expanded)
            sec.body.addWidget(widget)
            wrap_layout.addWidget(sec)
            _group.append(sec)
            return sec

        section(t('Informations commerce'), self._build_shop_tab(), True)
        section(t('Ticket de caisse'), self._build_appearance_tab())
        self._tab_designs = self._build_designs_tab()
        designs_sec = section(t('Designs des tickets'), self._tab_designs)
        designs_sec.toggle.toggled.connect(lambda opened: opened and self._load_designs_ui())
        section(t('Facture et proforma'), self._build_invoice_tab())
        self._tab_bon = section(t("Bon d'enlèvement"), self._build_bon_tab())
        self._tab_bl = section(t('Bon de livraison'), self._build_bl_tab())
        _make_accordion_exclusive(_group)
        wrap_layout.addStretch()
        return wrap

    def _build_caisse_tab(self) -> QWidget:
        """Contrôles caisse + fidélité bénéfices (si applicable)."""
        wrap = QWidget()
        wrap_layout = QVBoxLayout(wrap)
        wrap_layout.setSpacing(12)
        _group: list = []

        def section(title: str, widget: QWidget, expanded: bool = False) -> CollapsibleSection:
            sec = CollapsibleSection(title, expanded)
            sec.body.addWidget(widget)
            wrap_layout.addWidget(sec)
            _group.append(sec)
            return sec

        section(t('Contrôles caisse'), self._build_controls_tab(), True)
        if product_profile.supports_profit_loyalty():
            section(t('Fidélité bénéfices'), self._build_loyalty_tab())
        _make_accordion_exclusive(_group)
        wrap_layout.addStretch()
        return wrap

    def _build_systeme_tab(self) -> QWidget:
        """Sauvegarde + portail web, chacun dans un bloc repliable."""
        wrap = QWidget()
        wrap_layout = QVBoxLayout(wrap)
        wrap_layout.setSpacing(12)
        _group: list = []

        def section(title: str, widget: QWidget, expanded: bool = False) -> CollapsibleSection:
            sec = CollapsibleSection(title, expanded)
            sec.body.addWidget(widget)
            wrap_layout.addWidget(sec)
            _group.append(sec)
            return sec

        self._tab_backup = self._build_backup_tab()
        backup_sec = section(t('Sauvegarde'), self._tab_backup, True)
        backup_sec.toggle.toggled.connect(lambda opened: opened and self._refresh_backup_ui())
        self._refresh_backup_ui()
        self._tab_portal = self._build_portal_tab()
        portal_sec = section(t('Portail web'), self._tab_portal)
        portal_sec.toggle.toggled.connect(lambda opened: opened and self._load_portal_ui())
        _make_accordion_exclusive(_group)
        wrap_layout.addStretch()
        return wrap

    def _refresh_backup_ui(self) -> None:
        self._load_auto_options()
        self._reload_backups()

    def _build_shop_tab(self) -> QWidget:
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        sections: list = []

        def new_section(title: str):
            sec = CollapsibleSection(title, False)
            f = QFormLayout()
            f.setSpacing(10)
            sec.body.addLayout(f)
            sec.form = f
            sections.append(sec)
            return f

        self.name = QLineEdit()
        self.address = QLineEdit()
        self.phone = QLineEdit()
        self.email = QLineEdit()
        self.fax = QLineEdit()
        self.fax.setPlaceholderText(t('Affiché sur le ticket facture (optionnel)'))
        self.currency = QComboBox()
        self.currency.setEditable(True)
        self.currency.addItems(CURRENCIES)
        self.shop_type = QComboBox()
        self.shop_type.addItems(SHOP_TYPES)
        self.vat = QDoubleSpinBox()
        self.vat.setRange(0, 100)
        self.vat.setDecimals(2)
        self.vat.setSuffix(t(' %'))
        logo_row = QHBoxLayout()
        self.logo_label = QLineEdit()
        self.logo_label.setReadOnly(True)
        logo_button = QPushButton(t('Choisir…'))
        logo_button.clicked.connect(self._pick_logo)
        logo_type_btn = QPushButton(t('Logo du type'))
        logo_type_btn.setToolTip(t('Applique le logo fourni pour le type de commerce (poissonnerie, quincaillerie, pharmacie…).'))
        logo_type_btn.clicked.connect(self._apply_type_logo)
        logo_clear = QPushButton(t('Effacer'))
        logo_clear.clicked.connect(self._clear_logo)
        logo_row.addWidget(self.logo_label, 1)
        logo_row.addWidget(logo_button)
        logo_row.addWidget(logo_type_btn)
        logo_row.addWidget(logo_clear)
        form.addRow(t('Nom du commerce'), self.name)
        form.addRow(t('Adresse'), self.address)
        form.addRow(t('Téléphone'), self.phone)
        form.addRow(t('Fax'), self.fax)
        form.addRow(t('Email'), self.email)
        form.addRow(t('Devise'), self.currency)
        # Le type de commerce est choisi une fois pour toutes à l'installation
        # (assistant de démarrage) : pas de champ ici pour le modifier ensuite.
        # self.shop_type reste utilisé en interne (logo par défaut, visibilité
        # des onglets Bon/BL pour « Entreprise », sauvegarde) avec la valeur
        # chargée depuis la configuration initiale.
        form.addRow(t('TVA'), self.vat)
        form.addRow(t('Logo'), logo_row)
        from app.i18n import LANGUAGE_LABELS, get_language
        self.ui_language = QComboBox()
        for code, label in LANGUAGE_LABELS.items():
            self.ui_language.addItem(label, code)
        lang_idx = self.ui_language.findData(get_language())
        if lang_idx >= 0:
            self.ui_language.setCurrentIndex(lang_idx)
        form.addRow(t('common.language'), self.ui_language)
        lang_hint = QLabel(t('settings.language_hint'))
        lang_hint.setWordWrap(True)
        lang_hint.setStyleSheet('color: #64748b; font-size: 12px;')
        form.addRow('', lang_hint)
        form = new_section(t('Informations du poste'))
        # Normalement déterminé par le type de commerce (ci-dessous) ; 5 clics
        # sur ce libellé permettent de forcer un autre produit (démo/présentation).
        self.product_profile_label = QLabel(product_profile.product_label())
        self.product_profile_label.setStyleSheet('font-weight: 600;')
        self.product_profile_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.product_profile_label.setToolTip(t('Cliquez 5 fois pour changer de produit (démo/présentation).'))
        self.product_profile_label.installEventFilter(self)
        self._product_click_count = 0
        self._product_click_timer = QTimer(self)
        self._product_click_timer.setSingleShot(True)
        self._product_click_timer.timeout.connect(lambda: setattr(self, '_product_click_count', 0))
        form.addRow(t('Produit NexaGes (ce poste)'), self.product_profile_label)
        hint = QLabel(t('Choisi une seule fois sur un nouvel ordinateur (Gestion App ou Maquis Caisse). Impression et base sont communes.'))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #64748b; font-size: 12px;')
        form.addRow('', hint)
        from app import __version__ as _app_version
        update_btn = QPushButton(t('Vérifier les mises à jour'))
        update_btn.setToolTip(t("Compare la version installée à la dernière version publiée (connexion internet nécessaire). Rien n'est installé automatiquement."))
        update_btn.clicked.connect(self._check_updates)
        form.addRow(f"{t('Version installée')} : {_app_version}", update_btn)
        from app.services import catalog_features
        form = new_section(t('settings.catalog_section'))
        self.catalog_images = QCheckBox(t('settings.catalog_images'))
        self.catalog_images.setToolTip(t('settings.catalog_images_tip'))
        self.catalog_images.setChecked(catalog_features.product_images_enabled())
        self.catalog_categories = QCheckBox(t('settings.catalog_categories'))
        self.catalog_categories.setToolTip(t('settings.catalog_categories_tip'))
        self.catalog_categories.setChecked(catalog_features.category_browser_enabled())
        form.addRow('', self.catalog_images)
        form.addRow('', self.catalog_categories)
        catalog_hint = QLabel(t('settings.catalog_actions_hint'))
        catalog_hint.setWordWrap(True)
        catalog_hint.setStyleSheet('color: #64748b; font-size: 12px;')
        form.addRow('', catalog_hint)
        catalog_actions = QHBoxLayout()
        self._btn_add_category = QPushButton('+ ' + t('categories.new'))
        self._btn_add_category.clicked.connect(self._quick_add_category)
        self._btn_add_product_image = QPushButton(t('settings.catalog_add_product_image'))
        self._btn_add_product_image.setObjectName('Primary')
        self._btn_add_product_image.clicked.connect(self._quick_add_product_with_image)
        catalog_actions.addWidget(self._btn_add_category)
        catalog_actions.addWidget(self._btn_add_product_image)
        catalog_actions.addStretch()
        form.addRow('', catalog_actions)
        self.catalog_images.toggled.connect(self._sync_catalog_action_buttons)
        self.catalog_categories.toggled.connect(self._sync_catalog_action_buttons)
        self._sync_catalog_action_buttons()
        from app.services import product_profile as _pp

        form = new_section(t('Modules'))
        self._maquis_tables_cb = None
        self._maquis_kitchen_cb = None
        if _pp.is_maquis():
            from app.services import maquis_settings

            form.addRow(QLabel(f"<b>{t('Maquis Caisse (PC)')}</b>"))
            self._maquis_tables_cb = QCheckBox(t("Activer le plan de salle (tables)"))
            self._maquis_tables_cb.setChecked(maquis_settings.tables_enabled())
            self._maquis_kitchen_cb = QCheckBox(
                t("Proposer le bon serveur après enregistrement d'une commande")
            )
            self._maquis_kitchen_cb.setChecked(maquis_settings.kitchen_prompt_after_save())
            form.addRow("", self._maquis_tables_cb)
            form.addRow("", self._maquis_kitchen_cb)
        self._chantiers_sales_cb = None
        self._chantiers_rentals_cb = None
        if _pp.is_chantiers():
            from app.services import chantiers_nav

            form.addRow(QLabel(f"<b>{t('Chantier Pro')}</b>"))
            self._chantiers_sales_cb = QCheckBox(
                t("Activer la caisse (vendre aussi des produits : caisse, produits, stock, achats, dettes)")
            )
            self._chantiers_sales_cb.setChecked(chantiers_nav.sales_enabled())
            form.addRow("", self._chantiers_sales_cb)
            self._chantiers_rentals_cb = QCheckBox(t("Activer la location de matériel (parc, contrats, dates de retour, cautions)"))
            self._chantiers_rentals_cb.setChecked(chantiers_nav.rentals_enabled())
            form.addRow("", self._chantiers_rentals_cb)
        self._field_sales_cb = None
        if not _pp.is_maquis() and not _pp.is_chantiers():
            from app.services import field_sales_service

            form.addRow(QLabel(f"<b>{t('Ventes en tournée')}</b>"))
            self._field_sales_cb = QCheckBox(
                t("Activer les ventes en tournée (vendeurs qui sortent prospecter : sorties, retour du soir, commissions)")
            )
            self._field_sales_cb.setChecked(field_sales_service.enabled())
            form.addRow("", self._field_sales_cb)
        self._gas_cb = None
        if not _pp.is_maquis() and not _pp.is_chantiers():
            from app.services import gas_service as _gs

            form.addRow(QLabel(f"<b>{t('Gaz')}</b>"))
            self._gas_cb = QCheckBox(t("Contrôle gaz : menu Gaz avec détaillants, grossistes et camion, comptabilité à part"))
            self._gas_cb.setChecked(_gs.enabled())
            form.addRow("", self._gas_cb)
            self._gas_inc_cb = QCheckBox(t("Inclure le gaz dans le chiffre d'affaires, les bénéfices et les dettes générales"))
            self._gas_inc_cb.setChecked(_gs.include_in_totals())
            form.addRow("", self._gas_inc_cb)
        self._warehouse_cb = None
        self._wholesale_cb = None
        if not _pp.is_maquis() and not _pp.is_chantiers():
            from app.services import warehouse_features as _wf
            from app.services import wholesale_features as _whf

            form.addRow(QLabel(f"<b>{t('Multi-entrepôt')}</b>"))
            self._warehouse_cb = QCheckBox(
                t("Répartir le stock sur plusieurs lieux de stockage (local trop petit, dépôts séparés…)")
            )
            self._warehouse_cb.setChecked(_wf.is_enabled())
            form.addRow("", self._warehouse_cb)

            form.addRow(QLabel(f"<b>{t('Vente en gros')}</b>"))
            self._wholesale_cb = QCheckBox(
                t("Vendre aussi par carton/bidon/pack complet, en plus du détail (ex. bidon entier d'huile en plus du litre)")
            )
            self._wholesale_cb.setChecked(_whf.is_enabled())
            form.addRow("", self._wholesale_cb)
        identity = CollapsibleSection(t('Identité du commerce'), True)
        identity.body.addWidget(form_widget)
        outer.addWidget(make_card(identity))
        for sec in sections:
            if sec.has_content():
                outer.addWidget(make_card(sec))
        save = QPushButton(t('Enregistrer les informations'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_shop)
        outer.addWidget(save)
        outer.addStretch()
        return wrap

    def _sync_catalog_action_buttons(self, *_args) -> None:
        # Toujours disponibles : on prépare catégories / images puis on active l'affichage.
        self._btn_add_category.setEnabled(True)
        self._btn_add_product_image.setEnabled(True)

    def _persist_catalog_flags(self) -> None:
        from app.services import catalog_features

        catalog_features.set_product_images_enabled(self.catalog_images.isChecked())
        catalog_features.set_category_browser_enabled(self.catalog_categories.isChecked())

    def _quick_add_category(self) -> None:
        from app.controllers.category_controller import CategoryController
        from app.ui.dialogs.category_dialog import CategoryDialog

        self._persist_catalog_flags()
        dialog = CategoryDialog(parent=self)
        if dialog.exec() and dialog.data:
            CategoryController.create(dialog.data['name'], dialog.data['description'])
            self.state.notify_data_changed()
            info(self, t('settings.catalog_category_added'), t('categories.new'))

    def _quick_add_product_with_image(self) -> None:
        from app.controllers.product_controller import ProductController
        from app.services import permissions as perms
        from app.ui.dialogs.product_dialog import ProductDialog

        if not self.state.can(perms.MANAGE_PRODUCTS):
            warn(self, t("Vous n'avez pas l'autorisation d'ajouter un produit."))
            return
        self._persist_catalog_flags()
        dialog = ProductDialog(parent=self)
        if dialog.exec() and dialog.data:
            product = ProductController.create(dialog.data)
            audit_service.log_action(
                'Création produit',
                'Product',
                product.name,
                self.state.user_id,
                getattr(self.state.current_user, 'username', ''),
            )
            self.state.notify_data_changed()
            info(self, t('settings.catalog_product_added'), t('pos.product'))

    def _pick_logo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, 'Choisir un logo', '', 'Images (*.png *.jpg *.jpeg *.bmp)')
        if path:
            self._logo_path = path
            self.logo_label.setText(path)

    def _apply_type_logo(self) -> None:
        """Associe le logo livré pour le type de commerce sélectionné."""
        from app.printers.shop_logos import default_logo_path
        shop_type = self.shop_type.currentText()
        path = default_logo_path(shop_type)
        if path is None:
            warn(self, f'Aucun logo fourni pour « {shop_type} ».', t('Logo du type'))
            return
        self._logo_path = str(path)
        self.logo_label.setText(str(path))
        info(self, f'Logo « {shop_type} » sélectionné.\nCliquez sur Enregistrer les informations pour confirmer.', t('Logo du type'))

    def _clear_logo(self) -> None:
        self._logo_path = ''
        self.logo_label.clear()

    def _save_shop(self) -> None:
        from app.i18n import get_language, set_language
        from app.services import catalog_features
        logo_stored = self.logo_label.text()
        if self._logo_path:
            config.ensure_directories()
            dest = config.LOGO_DIR / f'logo{Path(self._logo_path).suffix}'
            try:
                shutil.copy2(self._logo_path, dest)
                logo_stored = str(dest)
            except OSError:
                logo_stored = self._logo_path
        previous_lang = get_language()
        new_lang = self.ui_language.currentData() or previous_lang
        from app.services.business_mode import is_enterprise, is_enterprise_type
        was_enterprise = is_enterprise()
        menu_before = self._menu_signature()
        settings_service.save_shop_info(name=self.name.text().strip(), address=self.address.text().strip(), phone=self.phone.text().strip(), email=self.email.text().strip(), currency=self.currency.currentText().strip() or 'FCFA', shop_type=self.shop_type.currentText(), vat_rate=self.vat.value(), logo_path=logo_stored, is_configured=True)
        settings_service.set_setting('shop_fax', self.fax.text().strip())
        catalog_features.set_product_images_enabled(self.catalog_images.isChecked())
        catalog_features.set_category_browser_enabled(self.catalog_categories.isChecked())
        if self._maquis_tables_cb is not None:
            from app.services import maquis_settings

            maquis_settings.set_tables_enabled(self._maquis_tables_cb.isChecked())
            maquis_settings.set_kitchen_prompt_after_save(self._maquis_kitchen_cb.isChecked())
        if getattr(self, '_chantiers_sales_cb', None) is not None:
            from app.services import chantiers_nav

            chantiers_nav.set_sales_enabled(self._chantiers_sales_cb.isChecked())
            chantiers_nav.set_rentals_enabled(self._chantiers_rentals_cb.isChecked())
        if getattr(self, '_field_sales_cb', None) is not None:
            from app.services import field_sales_service

            field_sales_service.set_enabled(self._field_sales_cb.isChecked())
        if getattr(self, '_gas_cb', None) is not None:
            from app.services import gas_service as _gs

            _gs.set_enabled(self._gas_cb.isChecked())
            _gs.set_include_in_totals(self._gas_inc_cb.isChecked())
        if getattr(self, '_warehouse_cb', None) is not None:
            from app.services import warehouse_features as _wf

            _wf.set_enabled(self._warehouse_cb.isChecked())
        if getattr(self, '_wholesale_cb', None) is not None:
            from app.services import wholesale_features as _whf

            _whf.set_enabled(self._wholesale_cb.isChecked())
        if getattr(self, '_proforma_cb', None) is not None:
            from app.services import proforma_service as _ps

            _ps.set_enabled(self._proforma_cb.isChecked())
            for key, w in ((_ps.SETTING_BANNER, self._pf_banner), (_ps.SETTING_RESPONSIBLE, self._pf_resp), (_ps.SETTING_RESPONSIBLE_PHONE, self._pf_resp_phone),
                           (_ps.SETTING_CITY, self._pf_city), (_ps.SETTING_TAGLINE, self._pf_tagline), (_ps.SETTING_HEADER_EXTRA, self._pf_extra)):
                settings_service.set_setting(key, w.text().strip())
        lang_changed = set_language(new_lang) != previous_lang
        audit_service.log_action('Paramètres commerce', 'ShopInfo', '', self.state.user_id, getattr(self.state.current_user, 'username', ''))
        if lang_changed:
            info(self, t('settings.language_saved', restart=t('common.restart_required')))
            from app.ui.relaunch import relaunch_application
            relaunch_application()
            return
        info(self, t('Informations enregistrées.'))
        self.state.notify_data_changed()
        if was_enterprise != is_enterprise_type(self.shop_type.currentText()) or menu_before != self._menu_signature():
            if confirm(self, t("Ce changement modifie les menus : l'application doit redémarrer pour l'appliquer.\n\nRedémarrer maintenant ?")):
                from app.ui.relaunch import relaunch_application
                relaunch_application()

    def _build_proforma_section(self):
        """Réglages des factures proforma (placés dans le bloc Facture et proforma) ; None pour Maquis / Chantier."""
        from app.services import product_profile as _pp
        self._proforma_cb = None
        if _pp.is_maquis() or _pp.is_chantiers():
            return None
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        from PySide6.QtWidgets import QFileDialog
        from app.services import proforma_service as _ps

        self._proforma_cb = QCheckBox(t("Activer les factures proforma (menu « Proformas »)"))
        self._proforma_cb.setChecked(_ps.enabled())
        form.addRow("", self._proforma_cb)
        g = settings_service.get_setting
        self._pf_banner = QLineEdit(g(_ps.SETTING_BANNER, ''))
        self._pf_banner.setPlaceholderText(t("Image d'en-tête (logo + nom + coordonnées), imprimée en haut"))
        browse = QPushButton(t("Choisir…"))
        def _choose_banner() -> None:
            from PySide6.QtWidgets import QDialog as _QD
            from app.ui.dialogs.image_crop_dialog import ImageCropDialog

            path = QFileDialog.getOpenFileName(self, t("Image d'en-tête"), "", "Images (*.png *.jpg *.jpeg)")[0]
            if not path:
                return
            dlg = ImageCropDialog(path, self)
            if dlg.exec() == _QD.DialogCode.Accepted and dlg.result_path:
                self._pf_banner.setText(str(dlg.result_path))

        browse.clicked.connect(_choose_banner)
        brow = QWidget()
        bl = QHBoxLayout(brow)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self._pf_banner)
        bl.addWidget(browse)
        form.addRow(t("En-tête image de la proforma"), brow)
        self._pf_tagline = QLineEdit(g(_ps.SETTING_TAGLINE, ''))
        self._pf_tagline.setPlaceholderText(t("ex. Vente de la viande – Poisson – Poulet (sans image d'en-tête)"))
        self._pf_extra = QLineEdit(g(_ps.SETTING_HEADER_EXTRA, ''))
        self._pf_extra.setPlaceholderText(t("ex. IFU | RCCM | Secteur 42 Bendogo | Tél. (« | » sépare les lignes ; sans image d'en-tête)"))
        self._pf_city = QLineEdit(g(_ps.SETTING_CITY, ''))
        self._pf_city.setPlaceholderText(t("ex. Ouagadougou (« Ouagadougou le 26/10/2026 »)"))
        self._pf_resp = QLineEdit(g(_ps.SETTING_RESPONSIBLE, ''))
        self._pf_resp_phone = QLineEdit(g(_ps.SETTING_RESPONSIBLE_PHONE, ''))
        for label, w in (("Slogan / activités", self._pf_tagline), ("Ligne d'en-tête supplémentaire", self._pf_extra), ("Ville de la proforma", self._pf_city),
                         ("Le Responsable (nom)", self._pf_resp), ("Le Responsable (téléphone)", self._pf_resp_phone)):
            form.addRow(t(label), w)
        return form_widget

    def _build_appearance_tab(self) -> QWidget:
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        self.theme = QComboBox()
        self.theme.clear()
        self.theme.addItem(t('Clair'), 'light')
        self.theme.addItem(t('Sombre'), 'dark')
        self.default_printer_kind = QComboBox()
        self.default_printer_kind.addItem(t('Thermique (ticket 58/80 mm)'), 'thermique')
        self.default_printer_kind.addItem(t('Encre / laser (facture A4)'), 'encre')
        self.default_printer_kind.setToolTip(t("Choix proposé par défaut après chaque vente. Le caissier peut toujours changer ticket ↔ facture à l'encaissement."))
        self.default_printer_kind.currentIndexChanged.connect(self._on_default_printer_kind_changed)
        self.thermal_width = QComboBox()
        self.thermal_width.addItem(t('Ticket 80 mm'), '80mm')
        self.thermal_width.addItem(t('Ticket 58 mm'), '58mm')
        self.thermal_width.setToolTip(t('Largeur du ticket thermique lorsque le type par défaut est Thermique.'))
        self.ticket_format = self.thermal_width
        from app.printers.printer_profile import list_profiles
        self.printer_profile = QComboBox()
        self.printer_profile.setMinimumWidth(320)
        for profile in list_profiles():
            self.printer_profile.addItem(t(profile.label), profile.id)
        self.printer_profile.setToolTip(t("Profil de l'imprimante thermique : largeur (58/80 mm) et codepage (CP850 recommandé pour le français, filets de tableau continus). Xprinter : profil « Xprinter … CP850 » (annule le mode chinois, traits continus)."))
        self.printer_profile.currentIndexChanged.connect(self._on_printer_profile_changed)
        self.pos_large_text = QCheckBox('Agrandir produits et prix en caisse (lecture rapide)')
        self.pos_large_text.setToolTip(t('Utile pour le serveur : voir rapidement quoi servir (noms et prix plus gros dans le catalogue et le panier).'))
        self.pos_text_size = QComboBox()
        self.pos_text_size.addItem(t('Grand'), 'large')
        self.pos_text_size.addItem(t('Très grand'), 'xlarge')
        self.pos_text_size.setEnabled(False)
        self.pos_large_text.toggled.connect(self.pos_text_size.setEnabled)
        self.printer = QComboBox()
        self.printer.setEditable(True)
        self.printer.setMinimumWidth(260)
        self.printer.setToolTip(t("Imprimante ticket thermique installée sous Windows (souvent POS 80C, POS-80, Epson TM…). Obligatoire : l'impression ticket n'utilise que cette sélection."))
        self.invoice_printer = QComboBox()
        self.invoice_printer.setEditable(True)
        self.invoice_printer.setMinimumWidth(260)
        self.invoice_printer.setToolTip(t("Imprimante facture (jet d'encre / laser) installée. Obligatoire pour les factures : pas d'envoi vers une autre file."))
        refresh_printers = QPushButton(t('Rechercher'))
        refresh_printers.setToolTip(t("Liste les imprimantes installées sur cet ordinateur (POS 80C, Epson TM, jet d'encre…)."))
        refresh_printers.clicked.connect(self._search_connected_printers)
        printer_row = QHBoxLayout()
        printer_row.addWidget(self.printer, 1)
        printer_row.addWidget(refresh_printers)
        self.printers_status = QLabel('')
        self.printers_status.setWordWrap(True)
        self.printers_status.setStyleSheet('color: #64748b; font-size: 12px;')
        self.printers_status.setToolTip(t("Résultat de la dernière recherche d'imprimantes sur ce poste."))
        from app.printers.invoice_a4 import INVOICE_FORMATS, INVOICE_STYLES, MAX_FONT, MIN_FONT
        self.invoice_format = QComboBox()
        for _fid, _flabel in INVOICE_FORMATS:
            self.invoice_format.addItem(t(_flabel), _fid)
        self.invoice_format.setToolTip(t("A4 : une facture par feuille entière. A4 coupé en deux : feuille A4 coupée en deux, facture de 210 × 148,5 mm (les modèles fidèles Services et Médical n'existent qu'en A4 entier)."))
        self.invoice_format.currentIndexChanged.connect(self._on_invoice_format_changed)
        self.invoice_style = QComboBox()
        for _style in INVOICE_STYLES:
            self.invoice_style.addItem(t(_style.label), _style.id)
        self.invoice_style.setToolTip(t('Modèle et couleur de la facture A4 (portrait, page remplie) imprimée sur l\'imprimante encre / laser. Chaque modèle existe en deux couleurs.'))
        self.invoice_font = QSpinBox()
        self.invoice_font.setRange(MIN_FONT, MAX_FONT)
        self.invoice_font.setSuffix(' pt')
        self.invoice_font.setToolTip(t('Taille du texte de la facture (désignations, prix, totaux). Plus grand = lecture plus facile.'))
        self.invoice_pin_bottom = QCheckBox(t('Remplir la page : totaux, signature et cachet tout en bas'))
        self.invoice_pin_bottom.setToolTip(t("Les totaux, la signature et le cachet restent en bas de la page, peu importe le nombre de lignes."))
        self.bon_fill_empty = QCheckBox(t('Ajouter des lignes vides pour remplir la page'))
        self.bl_fill_empty = QCheckBox(t('Ajouter des lignes vides pour remplir la page'))
        self.bon_pin_bottom = QCheckBox(t('Remplir la page : signature et cachet tout en bas'))
        self.bl_pin_bottom = QCheckBox(t('Remplir la page : signature et cachet tout en bas'))
        self.invoice_fill_empty = QCheckBox(t('Ajouter des lignes vides pour remplir la page'))
        self.invoice_fill_empty.setToolTip(t("Décoché (par défaut) : aucune ligne n'est ajoutée s'il n'y a pas de données. Coché : le tableau est complété par des lignes vides jusqu'en bas de la page (modèles dessinés ; les modèles Services et Médical n'ont jamais de lignes vides)."))
        self.bon_enabled = QCheckBox(t("Activer le bon d'enlèvement"))
        self.bon_enabled.setToolTip(t("Après une vente, des boutons permettent d'imprimer le bon d'enlèvement (produits au choix) en plus de la facture."))
        self.bon_in_all = QCheckBox(t("Inclure dans « Tout imprimer »"))
        self.bon_in_all.setToolTip(t("Décoché : le bon d'enlèvement ne s'imprime que par son propre bouton."))
        self.bl_enabled = QCheckBox(t('Activer le bon de livraison'))
        self.bl_enabled.setToolTip(t("Désactivé : aucun bouton de bon de livraison, rien n'est imprimé."))
        self.bl_in_all = QCheckBox(t("Inclure dans « Tout imprimer »"))
        self.bl_style = QComboBox()
        from app.printers.delivery_note import DELIVERY_STYLES
        for _st in DELIVERY_STYLES:
            self.bl_style.addItem(_st.label, _st.id)
        self.pickup_allow_billing = QCheckBox(t('Autoriser la facturation des pertes aux stations (à la clôture)'))
        self.pickup_bearer = QComboBox()
        self.pickup_bearer.addItem(t("Information seulement (rien n'est facturé)"), 'info')
        self.pickup_bearer.addItem(t('Le client (facturée aux stations)'), 'client')
        self.pickup_bearer.addItem(t("L'entreprise (charge)"), 'company')
        self.pickup_tolerance = QDoubleSpinBox()
        self.pickup_tolerance.setRange(0, 100)
        self.pickup_tolerance.setDecimals(2)
        self.pickup_tolerance.setSuffix(' %')
        self.pickup_tolerance.setToolTip(t("Au-delà de ce taux de perte, l'écart s'affiche en rouge dans les enlèvements."))
        from app.ui.widgets.name_list_editor import NameListEditor
        self.drivers_editor = NameListEditor('driver', t('Chauffeurs'), t('Nom du chauffeur'))
        self.trucks_editor = NameListEditor('truck', t('Camions'), t('N° du camion ou référence'))
        self.bl_legal = QLineEdit()
        self.bl_legal.setPlaceholderText(t('Mention facultative (réserves, conditions de réception…)'))
        self.bon_legal = QLineEdit()
        self.bon_legal.setPlaceholderText(t("Mention facultative (ex. référence d'un arrêté)"))
        self.bon_ac_label = QLineEdit()
        self.bon_ac_label.setPlaceholderText(t('Acompte'))
        self.bon_ac_rate = QDoubleSpinBox()
        self.bon_ac_rate.setRange(0, 100)
        self.bon_ac_rate.setDecimals(2)
        self.bon_ac_rate.setSuffix(' %')
        self.bon_ac_rate.setToolTip(t("0 = aucune ligne d'acompte sur le bon. Sinon l'acompte est ajouté au total (TOTAL GÉNÉRAL)."))
        self.bon_client_name = QLineEdit()
        self.bon_client_name.setPlaceholderText(t('Nom du client (par défaut : le commerce)'))
        self.bon_client_number = QLineEdit()
        self.bon_client_number.setPlaceholderText(t('N° client chez le fournisseur (ex. SONABHY)'))
        self.bon_client_phone = QLineEdit()
        self.bon_client_phone.setPlaceholderText(t('Contact'))
        self.bon_client_address = QLineEdit()
        self.bon_client_address.setPlaceholderText(t('Adresse'))
        self.pickup_tax_type = QComboBox()
        self.pickup_tax_type.setEditable(True)
        from app.services import pickup_service as _ps0
        self.pickup_tax_type.addItems(_ps0.TAX_TYPES)
        self.pickup_tax_rate = QDoubleSpinBox()
        self.pickup_tax_rate.setRange(0, 100)
        self.pickup_tax_rate.setDecimals(2)
        self.pickup_tax_rate.setSuffix(' %')
        self.pickup_tax_rate.setToolTip(t("Taux proposé par défaut sur chaque bon d'enlèvement ; modifiable bon par bon."))
        self.bon_commercial = QLineEdit()
        self.bon_commercial.setPlaceholderText(t('Nom du commercial'))
        self.shop_rccm = QLineEdit()
        self.shop_ifu = QLineEdit()
        self.shop_bank = QLineEdit()
        self.shop_bank.setPlaceholderText(t('Numéro de compte'))
        self.shop_bank_name = QLineEdit()
        self.shop_regime = QLineEdit()
        self.shop_regime.setPlaceholderText(t('ex. CMD'))
        self.shop_direction = QLineEdit()
        self.shop_direction.setPlaceholderText(t('ex. DCI-OUAGA 8'))
        self.shop_agrement = QLineEdit()
        self.shop_footer_extra = QLineEdit()
        self.shop_footer_extra.setPlaceholderText(t('Toute autre mention à imprimer au pied de la facture'))
        self.invoice_show_legal = QCheckBox(t('Afficher la TVA incluse et les mentions légales (RCCM, IFU, régime fiscal, agrément…) sur la facture'))
        self.invoice_show_bank = QCheckBox(t('Afficher la banque et le compte sur la facture'))
        self.bl_show_bank = QCheckBox(t('Afficher la banque et le compte sur le bon de livraison'))
        self.shop_bank_name.setPlaceholderText(t('Nom de la banque'))
        self.footer = QLineEdit()
        self.feed_lines = QSpinBox()
        self.feed_lines.setRange(0, 20)
        self.feed_lines.setSuffix(t(" lignes d'avance avant coupe"))
        self.cut_mode = QComboBox()
        self.cut_mode.addItem(t('Coupe complète'), 'full')
        self.cut_mode.addItem(t('Coupe partielle'), 'partial')
        self.cut_mode.addItem(t('Pas de coupe (déchirer)'), 'none')
        self.auto_print = QCheckBox(t("Imprimer directement après chaque vente (ticket ou facture selon l'imprimante par défaut), en affichant quand même l'écran"))
        self.auto_print.setChecked(False)
        self.auto_print.setToolTip(t("Après chaque vente, le ticket thermique ou la facture (selon « Type d'imprimante par défaut ») part tout de suite à l'imprimante, et la fenêtre du ticket s'affiche pour vérifier, réimprimer ou fermer. Si l'imprimante est éteinte, l'envoi est refusé et un message l'indique."))
        form.addRow(t('Thème'), self.theme)
        form.addRow(t("Type d'imprimante par défaut"), self.default_printer_kind)
        form.addRow(t('Largeur ticket thermique'), self.thermal_width)
        form.addRow(t('Profil imprimante thermique'), self.printer_profile)
        form.addRow(t('Lecture rapide caisse'), self.pos_large_text)
        form.addRow(t('Taille du texte'), self.pos_text_size)
        form.addRow(t('Imprimante ticket (thermique 58/80)'), printer_row)
        form.addRow('', self.printers_status)
        form.addRow(t('Avance papier'), self.feed_lines)
        form.addRow(t('Coupe'), self.cut_mode)
        form.addRow(t('Après vente'), self.auto_print)
        form.addRow(t('Message du ticket'), self.footer)
        outer.addWidget(make_card(form_widget))
        designs_hint = QLabel(t("Les designs visuels (Classique, Compact, Bon serveur…) se choisissent dans le bloc <b>Designs des tickets</b>. Le <b>profil imprimante</b> fixe le codepage ESC/POS (accents français) et la largeur en caractères. Sur <b>Xprinter</b>, utilisez le profil « Xprinter … CP850 » : annule le mode chinois et garde les filets de tableau continus (─ │)."))
        designs_hint.setWordWrap(True)
        designs_hint.setStyleSheet('color: #64748b;')
        outer.addWidget(designs_hint)
        actions = QHBoxLayout()
        save = QPushButton(t('Appliquer'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_appearance)
        test_print = QPushButton(t('Imprimer une page de test'))
        test_print.clicked.connect(self._print_test_page)
        accent_test = QPushButton(t('Test accents FR'))
        accent_test.setToolTip(t('Imprime é è ê à â ù û î ï ô ö ç œ É À avec le codepage du profil. À faire avant une vraie facture.'))
        accent_test.clicked.connect(self._print_encoding_test_page)
        purge = QPushButton(t("Vider la file d'attente"))
        purge.setToolTip(t("Annule les tickets en attente Windows (utile si plusieurs tickets sortent d'un coup après un rallumage)."))
        purge.clicked.connect(self._purge_printer_queue)
        actions.addWidget(save)
        actions.addWidget(test_print)
        actions.addWidget(accent_test)
        actions.addWidget(purge)
        actions.addStretch()
        outer.addLayout(actions)
        outer.addStretch()
        return wrap

    def _build_invoice_tab(self) -> QWidget:
        """Onglet « Facture » : imprimante, modèle, couleur, police et aperçu."""
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        find_printers = QPushButton(t('Rechercher'))
        find_printers.setToolTip(t("Liste les imprimantes installées sur cet ordinateur (jet d'encre, laser…)."))
        find_printers.clicked.connect(self._search_invoice_printers)
        printer_row = QHBoxLayout()
        printer_row.addWidget(self.invoice_printer, 1)
        printer_row.addWidget(find_printers)
        self.invoice_printers_status = QLabel('')
        self.invoice_printers_status.setWordWrap(True)
        self.invoice_printers_status.setStyleSheet('color: #64748b; font-size: 12px;')
        form.addRow(t('Imprimante facture (encre / laser)'), printer_row)
        form.addRow('', self.invoice_printers_status)
        form.addRow(t('Format de la facture'), self.invoice_format)
        form.addRow(t('Modèle et couleur de la facture'), self.invoice_style)
        form.addRow(t('Taille de police facture'), self.invoice_font)
        form.addRow(t('Lignes vides'), self.invoice_fill_empty)
        form.addRow(t('Bas de page'), self.invoice_pin_bottom)
        # Le reste (bons, légal, banque) est placé par _layout_bon_rows selon le type de commerce.
        self.bon_ac_row = QHBoxLayout()
        self.bon_ac_row.addWidget(self.bon_ac_label, 1)
        self.bon_ac_row.addWidget(self.bon_ac_rate)
        tail_widget = QWidget()
        self._facture_tail = QFormLayout(tail_widget)
        self._facture_tail.setContentsMargins(0, 0, 0, 0)
        self._facture_tail.setSpacing(10)
        form.addRow(tail_widget)
        self._invoice_form = form
        self.shop_type.currentTextChanged.connect(self._apply_enterprise_visibility)
        outer.addWidget(make_card(form_widget))
        pf = self._build_proforma_section()
        if pf is not None:
            pf_sec = CollapsibleSection(t('Factures proforma'), False)
            pf_sec.body.addWidget(pf)
            outer.addWidget(make_card(pf_sec))
        hint = QLabel(t("La facture remplit la page : A4 entier, ou A4 coupé en deux (210 × 148,5 mm). Le nom, l'adresse, le téléphone, l'e-mail et le logo viennent de l'onglet <b>Commerce</b> ; le message de bas de page est le <b>Message du ticket</b> (onglet Apparence du ticket). Le type par défaut (ticket ou facture) se règle dans l'onglet Apparence du ticket."))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #64748b;')
        outer.addWidget(hint)
        actions = QHBoxLayout()
        save = QPushButton(t('Appliquer'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_appearance)
        preview = QPushButton(t('Aperçu de la facture'))
        preview.setToolTip(t('Ouvre un exemple de facture avec le modèle, la couleur et la police choisis.'))
        preview.clicked.connect(self._preview_invoice)
        bon_preview = QPushButton(t("Aperçu du bon d'enlèvement"))
        self._enterprise_buttons = [bon_preview]
        bon_preview.clicked.connect(self._preview_bon)
        actions.addWidget(save)
        actions.addWidget(preview)
        actions.addWidget(bon_preview)
        bl_preview = QPushButton(t('Aperçu du bon de livraison'))
        bl_preview.clicked.connect(self._preview_bl)
        actions.addWidget(bl_preview)
        actions.addStretch()
        outer.addLayout(actions)
        outer.addStretch()
        return wrap

    def _run_integrity(self) -> None:
        from app.services import integrity_service
        issues = integrity_service.run_checks()
        text_ = integrity_service.summary(issues)
        if not issues:
            info(self, text_, t("Contrôle d'intégrité"))
            return
        box = QMessageBox(self)
        box.setWindowTitle(t("Contrôle d'intégrité"))
        box.setText(text_)
        fix = None
        if any(i.area == 'Clients' for i in issues):
            fix = box.addButton(t('Recalculer les soldes clients'), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(t('Fermer'), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if fix is not None and box.clickedButton() is fix:
            n = integrity_service.repair_client_balances()
            info(self, f'{n} solde(s) client corrigé(s).', t("Contrôle d'intégrité"))

    def eventFilter(self, obj, event) -> bool:
        if obj is getattr(self, 'product_profile_label', None) and event.type() == QEvent.Type.MouseButtonPress:
            self._product_click_count += 1
            self._product_click_timer.start(1500)
            if self._product_click_count >= 5:
                self._product_click_count = 0
                self._product_click_timer.stop()
                self._open_product_switcher()
            return True
        return super().eventFilter(obj, event)

    def _open_product_switcher(self) -> None:
        """Bascule démo/présentation : change le produit NexaGes (Gestion
        App / Maquis Caisse / Chantier Pro) sur ce poste, sans repasser par
        l'assistant de premier démarrage. Redémarre l'application pour que
        les menus se reconstruisent avec le nouveau produit."""
        if not self.state.can(perms.MANAGE_SETTINGS):
            warn(self, t("Vous n'avez pas l'autorisation de changer de produit."))
            return
        from app.services.product_profile import PRODUCT_LABELS

        current = product_profile.require_product()
        codes = list(PRODUCT_LABELS.keys())
        labels = [PRODUCT_LABELS[c] for c in codes]
        try:
            start_index = codes.index(current)
        except ValueError:
            start_index = 0
        label, ok = QInputDialog.getItem(
            self,
            t('Changer de produit (démo)'),
            t('Choisissez le produit NexaGes à utiliser sur ce poste :'),
            labels,
            start_index,
            False,
        )
        if not ok or not label:
            return
        code = codes[labels.index(label)]
        if code == current:
            return
        if not confirm(self, t("Changer pour « {label} » ? L'application va redémarrer pour appliquer les menus correspondants.").format(label=label)):
            return
        product_profile.set_product(code)
        audit_service.log_action('Changement de produit (démo)', 'Settings', code, self.state.user_id, getattr(self.state.current_user, 'username', ''))
        from app.ui.relaunch import relaunch_application
        relaunch_application()

    def _check_updates(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from app.services import update_service
        try:
            upd = update_service.check_for_update()
        except RuntimeError as exc:
            warn(self, str(exc), t('Mises à jour'))
            return
        if not upd.is_newer:
            info(self, t("Vous avez la dernière version ({v}).").format(v=upd.current), t('Mises à jour'))
            return
        if update_service.can_self_update() and upd.asset_url:
            if not confirm(self, f"{t('Nouvelle version disponible')} : {upd.latest} ({t('installée')} : {upd.current})\n\n{upd.notes}\n\n{t('Mettre à jour maintenant ? Le logiciel va se fermer puis se rouvrir tout seul. Vos données ne sont pas touchées.')}", t('Mises à jour')):
                return
            self._download_and_apply(upd)
            return
        if confirm(self, f"{t('Nouvelle version disponible')} : {upd.latest} ({t('installée')} : {upd.current})\n\n{upd.notes}\n\n{t('Ouvrir la page de téléchargement ? Vos données ne sont pas touchées.')}", t('Mises à jour')):
            QDesktopServices.openUrl(QUrl(upd.asset_url or upd.url))

    def _download_and_apply(self, upd) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication, QProgressDialog
        from app.services import backup_service, update_service
        try:
            backup_service.create_full_backup()          # filet de sécurité avant toute mise à jour
        except Exception:  # noqa: BLE001 — la sauvegarde ne doit pas bloquer la mise à jour
            pass
        dialog = QProgressDialog(t('Téléchargement de la mise à jour…'), t('Annuler'), 0, 100, self)
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)

        def progress(done: int, total: int) -> bool:
            dialog.setValue(int(done * 100 / total) if total else 0)
            QApplication.processEvents()
            return not dialog.wasCanceled()

        try:
            path = update_service.download(upd.asset_url, progress)
        except RuntimeError as exc:
            dialog.close()
            if 'annulé' not in str(exc):
                warn(self, str(exc), t('Mises à jour'))
            return
        dialog.close()
        update_service.apply_update(path)
        QApplication.quit()

    def _menu_signature(self) -> tuple:
        """Réglages qui changent le menu latéral (appliqués seulement au démarrage)."""
        from app.services import chantiers_nav, maquis_settings

        from app.services import field_sales_service

        from app.services import proforma_service as _pfs

        from app.services import gas_service as _gas
        from app.services import warehouse_features as _wf

        return (
            _gas.enabled(),
            _pfs.enabled(),
            field_sales_service.enabled(),
            chantiers_nav.sales_enabled(),
            chantiers_nav.rentals_enabled(),
            maquis_settings.tables_enabled() if product_profile.is_maquis() else None,
            _wf.is_enabled(),
        )

    def _apply_enterprise_visibility(self, *_args) -> None:
        """Bons d'enlèvement / de livraison : réglages visibles seulement pour le type « Entreprise »."""
        from app.services.business_mode import is_enterprise_type
        from app.services import product_profile as _pp
        show = is_enterprise_type(self.shop_type.currentText()) and not _pp.is_chantiers()
        if hasattr(self, '_tab_bon'):
            self._layout_bon_rows(show)
            for section in (self._tab_bon, self._tab_bl):
                section.setVisible(show)
        for button in getattr(self, '_enterprise_buttons', []):
            button.setVisible(show)

    # -- onglets « Bon d'enlèvement » / « Bon de livraison » (type Entreprise) ----
    def _mirror(self, src: QLineEdit) -> QLineEdit:
        """Copie d'un champ partagé (RCCM, banque…), synchronisée dans les deux sens."""
        mirror = QLineEdit()
        mirror.setPlaceholderText(src.placeholderText())
        mirror.setText(src.text())
        mirror.textChanged.connect(lambda txt, s=src: s.text() != txt and s.setText(txt))
        src.textChanged.connect(lambda txt, m=mirror: m.text() != txt and m.setText(txt))
        return mirror

    def _make_tab(self, form_attr: str, intro: str, previews: list) -> QWidget:
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        intro_label = QLabel(intro)
        intro_label.setWordWrap(True)
        intro_label.setStyleSheet('color: #64748b;')
        outer.addWidget(intro_label)
        holder = QWidget()
        form = QFormLayout(holder)
        form.setSpacing(10)
        setattr(self, form_attr, form)
        outer.addWidget(make_card(holder))
        actions = QHBoxLayout()
        save = QPushButton(t('Appliquer'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_appearance)
        actions.addWidget(save)
        for label, slot in previews:
            button = QPushButton(label)
            button.clicked.connect(slot)
            actions.addWidget(button)
        actions.addStretch()
        outer.addLayout(actions)
        outer.addStretch()
        return wrap

    def _build_bon_tab(self) -> QWidget:
        from app.printers.bon_enlevement import BON_STYLES
        self.bon_style = QComboBox()
        for _s in BON_STYLES:
            self.bon_style.addItem(t(_s.label), _s.id)
        self.bon_show_prices = QCheckBox(t('Afficher les prix et les totaux sur le bon'))
        self._mirrors_bon = [self._mirror(w) for w in (self.bon_commercial, self.shop_rccm, self.shop_ifu, self.shop_bank_name, self.shop_bank)]
        return self._make_tab('_bon_form', t("Modèle et informations du bon d'enlèvement (type Entreprise). Le client du bon est celui que le fournisseur (ex. SONABHY) connaît."), [(t("Aperçu du bon d'enlèvement"), self._preview_bon)])

    def _build_bl_tab(self) -> QWidget:
        self._mirrors_bl = [self._mirror(w) for w in (self.bon_commercial, self.shop_rccm, self.shop_ifu, self.shop_bank_name, self.shop_bank)]
        return self._make_tab('_bl_form', t('Modèle et informations du bon de livraison (type Entreprise).'), [(t('Aperçu du bon de livraison'), self._preview_bl)])

    @staticmethod
    def _fill_form(form: QFormLayout, rows: list) -> None:
        while form.rowCount():
            taken = form.takeRow(0)
            label = taken.labelItem.widget() if taken.labelItem is not None else None
            if label is not None:
                label.deleteLater()
        for label, field in rows:
            if label is None:
                form.addRow(field)
            else:
                form.addRow(label, field)
            if hasattr(field, 'show') and not isinstance(field, QHBoxLayout):
                field.show()

    def _layout_bon_rows(self, enterprise: bool) -> None:
        """Place les réglages des bons : onglet Facture (autres types) ou onglets dédiés (Entreprise)."""
        bl_rows = [(t('Bon de livraison'), self.bl_enabled), ('', self.bl_in_all), (t('Modèle du bon de livraison'), self.bl_style),
                   (t('Mention du bon de livraison'), self.bl_legal), ('', self.bl_show_bank), (t('Lignes vides'), self.bl_fill_empty), (t('Bas de page'), self.bl_pin_bottom)]
        transport_rows = [(t('Chauffeurs'), self.drivers_editor), (t('Camions'), self.trucks_editor)]
        common = [(t('Commercial (signature du bon)'), self.bon_commercial), (t('N° RCCM (pied du bon)'), self.shop_rccm), (t('N° IFU (pied du bon)'), self.shop_ifu),
                  (t('Banque (pied du bon)'), self.shop_bank_name), (t('Numéro de compte (pied du bon)'), self.shop_bank),
                  (t('Régime fiscal (pied de la facture)'), self.shop_regime), (t('Direction des impôts (pied de la facture)'), self.shop_direction),
                  (t("N° d'agrément (pied de la facture)"), self.shop_agrement), (t('Autres mentions (pied de la facture)'), self.shop_footer_extra)]
        legal = [('', self.invoice_show_legal), ('', self.invoice_show_bank)]
        mirror_labels = [t('Commercial (signature du bon)'), t('N° RCCM (pied du bon)'), t('N° IFU (pied du bon)'), t('Banque (pied du bon)'), t('Numéro de compte (pied du bon)')]
        only_enterprise = [self.bon_legal, self.bon_client_name, self.bon_client_number, self.bon_client_phone, self.bon_client_address,
                           self.pickup_allow_billing, self.pickup_bearer, self.pickup_tolerance, self.bon_style, self.bon_show_prices, self.bon_pin_bottom, self.bon_fill_empty, self.bon_ac_label, self.bon_ac_rate, self.pickup_tax_type, self.pickup_tax_rate]
        for form in (self._facture_tail, self._bon_form, self._bl_form):
            while form.rowCount():
                taken = form.takeRow(0)
                if taken.labelItem is not None and taken.labelItem.widget() is not None:
                    taken.labelItem.widget().deleteLater()
        if enterprise:
            self._fill_form(self._facture_tail, common + legal)
            self._fill_form(self._bon_form, [
                (t('Modèle du bon'), self.bon_style), ('', self.bon_show_prices), (t('Lignes vides'), self.bon_fill_empty), (t('Bas de page'), self.bon_pin_bottom),
                (t('Mention du bon (facultatif)'), self.bon_legal), (t('Type de taxe du bon'), self.pickup_tax_type), (t('Taux de la taxe (%)'), self.pickup_tax_rate),
                (t('Client du bon : nom'), self.bon_client_name), (t('Client du bon : numéro'), self.bon_client_number),
                (t('Client du bon : contact'), self.bon_client_phone), (t('Client du bon : adresse'), self.bon_client_address),
            ] + list(zip(mirror_labels, self._mirrors_bon)) + transport_rows + [
                ('', self.pickup_allow_billing), (t('Écart d’un enlèvement'), self.pickup_bearer), (t('Tolérance de perte (alerte)'), self.pickup_tolerance)])
            self._fill_form(self._bl_form, bl_rows + list(zip(mirror_labels, self._mirrors_bl)))
        else:
            self._fill_form(self._facture_tail, bl_rows + transport_rows + common + legal)
            for w in only_enterprise:
                w.hide()

    def _preview_bl(self) -> None:
        """Exemple de bon de livraison avec le modèle choisi (sans enregistrer)."""
        from datetime import datetime
        from types import SimpleNamespace as NS
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from app import config
        from app.printers import delivery_note as dn
        shop = settings_service.get_shop_info()
        overrides = {'bl_fill_empty': '1' if self.bl_fill_empty.isChecked() else '0', 'bl_pin_bottom': '1' if self.bl_pin_bottom.isChecked() else '0', dn.SETTING_LEGAL: self.bl_legal.text(), dn.SETTING_COMMERCIAL: self.bon_commercial.text(), 'shop_rccm': self.shop_rccm.text(),
                     'shop_ifu': self.shop_ifu.text(), 'shop_bank_account': self.shop_bank.text(), 'shop_bank_name': self.shop_bank_name.text(), 'bl_show_bank': '1' if self.bl_show_bank.isChecked() else '0'}
        try:
            items = [NS(product_name='Produit exemple 1', product_id=None, quantity=1000, unit_price=700, line_total=700000), NS(product_name='Produit exemple 2', product_id=None, quantity=500, unit_price=650, line_total=325000)]
            sale = NS(ticket_number='APERCU-0001', date=datetime.now(), client_id=1, client_name='Client exemple', client_phone='70000000', items=items, payments=[])
            config.ensure_directories()
            path = dn.build_delivery_note(sale, shop=shop, path=config.TICKET_DIR / 'apercu_bon_livraison.pdf', style_id=self.bl_style.currentData(), font_size=self.invoice_font.value(), overrides=overrides)
        except Exception as exc:
            warn(self, f"Impossible de générer l'aperçu : {exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _preview_bon(self) -> None:
        """Exemple de bon d'enlèvement avec les réglages saisis (sans les enregistrer)."""
        from datetime import datetime
        from types import SimpleNamespace as NS
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from app import config
        from app.printers import bon_enlevement as be
        shop = settings_service.get_shop_info()
        overrides = {'bon_fill_empty': '1' if self.bon_fill_empty.isChecked() else '0', 'bon_pin_bottom': '1' if self.bon_pin_bottom.isChecked() else '0', be.SETTING_STYLE: self.bon_style.currentData(), be.SETTING_LEGAL: self.bon_legal.text(), be.SETTING_ACOMPTE_LABEL: self.pickup_tax_type.currentText(), be.SETTING_ACOMPTE_RATE: str(self.pickup_tax_rate.value()),
                     be.SETTING_CLIENT_NAME: self.bon_client_name.text(), be.SETTING_CLIENT_NUMBER: self.bon_client_number.text(), be.SETTING_CLIENT_PHONE: self.bon_client_phone.text(), be.SETTING_CLIENT_ADDRESS: self.bon_client_address.text(),
                     be.SETTING_COMMERCIAL: self.bon_commercial.text(), be.SETTING_RCCM: self.shop_rccm.text(), be.SETTING_IFU: self.shop_ifu.text(), be.SETTING_BANK: self.shop_bank.text(), be.SETTING_BANK_NAME: self.shop_bank_name.text()}
        try:
            items = [NS(product_name='Produit exemple 1', product_id=None, quantity=1000, unit_price=700, line_total=700000), NS(product_name='Produit exemple 2', product_id=None, quantity=500, unit_price=650, line_total=325000)]
            sale = NS(ticket_number='APERCU-0001', date=datetime.now(), client_id=1, client_name='Client exemple', client_phone='70000000', items=items, payments=[NS(method='Espèces', amount=1025000)])
            config.ensure_directories()
            path = be.build_bon_enlevement(sale, shop=shop, path=config.TICKET_DIR / 'apercu_bon_enlevement.pdf', fmt=self.invoice_format.currentData(), font_size=self.invoice_font.value(), overrides=overrides)
        except Exception as exc:
            warn(self, f"Impossible de générer l'aperçu : {exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _on_invoice_format_changed(self, _index: int = 0) -> None:
        """En A4 coupé en deux, les modèles fidèles (A4 entier seulement) sont grisés."""
        from app.printers.invoice_a4 import FORMAT_HALF, INVOICE_STYLES
        half = self.invoice_format.currentData() == FORMAT_HALF
        model = self.invoice_style.model()
        for i, style in enumerate(INVOICE_STYLES):
            item = model.item(i)
            if item is not None and style.layout.startswith('tpl_'):
                item.setEnabled(not half)
        current = self.invoice_style.currentData() or ''
        if half and any(s.id == current and s.layout.startswith('tpl_') for s in INVOICE_STYLES):
            fallback = self.invoice_style.findData('recu')
            if fallback >= 0:
                self.invoice_style.setCurrentIndex(fallback)

    def _search_invoice_printers(self) -> None:
        self._search_connected_printers()
        self.invoice_printers_status.setText(self.printers_status.text())

    def _build_designs_tab(self) -> QWidget:
        from app.printers.ticket.options import DENSITIES
        from app.printers.ticket.registry import CLIENT_DESIGNS, KITCHEN_DESIGNS
        from app.ui.widgets.ticket_design_card import TicketDesignCard
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setSpacing(14)
        intro = QLabel(t('Choisissez indépendamment le design du <b>ticket client</b> et celui du <b>bon serveur / cuisine</b>. Les données restent identiques : seule la présentation change.'))
        intro.setWordWrap(True)
        body_layout.addWidget(intro)
        client_box = QGroupBox('Ticket client')
        client_layout = QVBoxLayout(client_box)
        self._client_cards: dict[str, TicketDesignCard] = {}
        self._client_group = QButtonGroup(self)
        self._client_group.setExclusive(True)
        client_grid = QGridLayout()
        client_grid.setSpacing(10)
        for i, design in enumerate(CLIENT_DESIGNS):
            card = TicketDesignCard(design.id, design.label, design.description)
            card.selected.connect(self._on_client_design_selected)
            self._client_cards[design.id] = card
            self._client_group.addButton(card.radio)
            client_grid.addWidget(card, i // 4, i % 4)
        client_layout.addLayout(client_grid)
        body_layout.addWidget(client_box)
        kitchen_box = QGroupBox('Bon serveur / cuisine')
        kitchen_layout = QVBoxLayout(kitchen_box)
        self.kitchen_enabled = QCheckBox('Activer le bon serveur / cuisine (impression séparée)')
        self.kitchen_enabled.setChecked(True)
        self.kitchen_enabled.setToolTip(t("Décochez pour masquer le bouton « Bon serveur » après une vente et désactiver l'impression cuisine."))
        self.kitchen_enabled.toggled.connect(self._on_kitchen_enabled_toggled)
        kitchen_layout.addWidget(self.kitchen_enabled)
        self._kitchen_cards_wrap = QWidget()
        kitchen_cards_layout = QVBoxLayout(self._kitchen_cards_wrap)
        kitchen_cards_layout.setContentsMargins(0, 0, 0, 0)
        self._kitchen_cards: dict[str, TicketDesignCard] = {}
        self._kitchen_group = QButtonGroup(self)
        self._kitchen_group.setExclusive(True)
        kitchen_grid = QGridLayout()
        kitchen_grid.setSpacing(10)
        for i, design in enumerate(KITCHEN_DESIGNS):
            card = TicketDesignCard(design.id, design.label, design.description)
            card.selected.connect(self._on_kitchen_design_selected)
            self._kitchen_cards[design.id] = card
            self._kitchen_group.addButton(card.radio)
            kitchen_grid.addWidget(card, i // 3, i % 3)
        kitchen_cards_layout.addLayout(kitchen_grid)
        kitchen_layout.addWidget(self._kitchen_cards_wrap)
        body_layout.addWidget(kitchen_box)
        opts_widget = QWidget()
        opts_form = QFormLayout(opts_widget)
        opts_form.setSpacing(8)
        self.ticket_density = QComboBox()
        self.ticket_density.addItem(t('Compact'), 'compact')
        self.ticket_density.addItem(t('Normal'), 'normal')
        self.ticket_density.addItem(t('Aéré'), 'airy')
        self.ticket_density.setToolTip(t('Modifie les espaces verticaux sans casser la structure du design.'))
        _ = DENSITIES
        self.header_align = QComboBox()
        self.header_align.addItem(t('Centré'), 'center')
        self.header_align.addItem(t('À gauche'), 'left')
        self.opt_show_name = QCheckBox('Nom du commerce')
        self.opt_show_phone = QCheckBox('Téléphone')
        self.opt_show_address = QCheckBox('Adresse')
        self.opt_show_logo = QCheckBox('Logo (si disponible)')
        self.opt_show_logo.setToolTip(t('Affiche le logo en tête du ticket. Personnalisé (Commerce → Logo) ou, à défaut, logo du type (poissonnerie, quincaillerie, pharmacie…). Bouton « Logo du type » pour appliquer le pictogramme livré.'))
        self.opt_show_number = QCheckBox('N° ticket')
        self.opt_show_date = QCheckBox('Date')
        self.opt_show_time = QCheckBox('Heure')
        self.opt_show_cashier = QCheckBox('Caissier')
        self.opt_show_subtotal = QCheckBox('Sous-total')
        self.opt_show_discount = QCheckBox('Remise (si présente)')
        self.opt_show_tax = QCheckBox('Taxes (si TVA > 0)')
        self.opt_show_total = QCheckBox('Total')
        self.opt_show_received = QCheckBox('Montant reçu')
        self.opt_show_change = QCheckBox('Monnaie')
        self.opt_hide_zero_change = QCheckBox('Masquer monnaie à 0')
        self.opt_show_payment = QCheckBox('Mode de paiement')
        self.opt_show_footer = QCheckBox('Message de fin')
        self.opt_bold_prices = QCheckBox('Prix des produits en gras (impression thermique)')
        self.opt_bold_total = QCheckBox('Total en gras (impression thermique)')
        self.opt_bold_prices.setToolTip(t("Appliqué notamment au design Facture tableau (lignes d'articles)."))
        self.opt_bold_total.setToolTip(t('Met en gras la ligne TOTAL et le montant en lettres.'))
        opts_form.addRow(t('Densité'), self.ticket_density)
        opts_form.addRow(t('Alignement en-tête'), self.header_align)
        opts_form.addRow(section_title(t('En-tête')))
        for w in (self.opt_show_name, self.opt_show_phone, self.opt_show_address, self.opt_show_logo):
            opts_form.addRow('', w)
        opts_form.addRow(section_title(t('Informations')))
        for w in (self.opt_show_number, self.opt_show_date, self.opt_show_time, self.opt_show_cashier):
            opts_form.addRow('', w)
        opts_form.addRow(section_title(t('Totaux')))
        for w in (self.opt_show_subtotal, self.opt_show_discount, self.opt_show_tax, self.opt_show_total, self.opt_show_received, self.opt_show_change, self.opt_hide_zero_change, self.opt_show_payment, self.opt_show_footer, self.opt_bold_prices, self.opt_bold_total):
            opts_form.addRow('', w)
        body_layout.addWidget(make_card(opts_widget))
        actions = QHBoxLayout()
        save = QPushButton(t('Enregistrer les designs'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_designs)
        test_btn = QPushButton(t('Imprimer un ticket de test'))
        test_btn.setToolTip(t('Imprime un aperçu du design client actuellement sélectionné.'))
        test_btn.clicked.connect(self._print_design_test)
        test_kitchen = QPushButton(t('Tester bon serveur / cuisine'))
        test_kitchen.clicked.connect(self._print_kitchen_design_test)
        self._test_kitchen_btn = test_kitchen
        actions.addWidget(save)
        actions.addWidget(test_btn)
        actions.addWidget(test_kitchen)
        actions.addStretch()
        body_layout.addLayout(actions)
        body_layout.addStretch()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        return wrap

    def _on_kitchen_enabled_toggled(self, enabled: bool) -> None:
        self._kitchen_cards_wrap.setEnabled(enabled)
        if hasattr(self, '_test_kitchen_btn'):
            self._test_kitchen_btn.setEnabled(enabled)

    def _on_client_design_selected(self, design_id: str) -> None:
        for did, card in self._client_cards.items():
            card.set_checked(did == design_id)

    def _on_kitchen_design_selected(self, design_id: str) -> None:
        for did, card in self._kitchen_cards.items():
            card.set_checked(did == design_id)

    def _selected_client_design(self) -> str:
        for did, card in self._client_cards.items():
            if card.is_checked():
                return did
        return 'classic'

    def _selected_kitchen_design(self) -> str:
        for did, card in self._kitchen_cards.items():
            if card.is_checked():
                return did
        return 'serveur'

    def _save_designs(self, silent: bool=False) -> None:
        from app.printers.ticket.options import TicketOptions, save_ticket_options, set_kitchen_ticket_enabled
        client_id = self._selected_client_design()
        kitchen_id = self._selected_kitchen_design()
        settings_service.set_setting('ticket_client_design', client_id)
        settings_service.set_setting('ticket_kitchen_design', kitchen_id)
        settings_service.set_setting('ticket_layout', client_id)
        set_kitchen_ticket_enabled(self.kitchen_enabled.isChecked())
        opts = TicketOptions(density=self.ticket_density.currentData() or 'normal', show_shop_name=self.opt_show_name.isChecked(), show_phone=self.opt_show_phone.isChecked(), show_address=self.opt_show_address.isChecked(), show_logo=self.opt_show_logo.isChecked(), header_align=self.header_align.currentData() or 'center', show_number=self.opt_show_number.isChecked(), show_date=self.opt_show_date.isChecked(), show_time=self.opt_show_time.isChecked(), show_cashier=self.opt_show_cashier.isChecked(), show_subtotal=self.opt_show_subtotal.isChecked(), show_discount=self.opt_show_discount.isChecked(), show_tax=self.opt_show_tax.isChecked(), show_total=self.opt_show_total.isChecked(), show_received=self.opt_show_received.isChecked(), show_change=self.opt_show_change.isChecked(), hide_zero_change=self.opt_hide_zero_change.isChecked(), show_payment=self.opt_show_payment.isChecked(), show_footer=self.opt_show_footer.isChecked(), bold_prices=self.opt_bold_prices.isChecked(), bold_total=self.opt_bold_total.isChecked())
        save_ticket_options(opts)
        self.state.notify_data_changed()
        if not silent:
            info(self, t("Designs et options d'affichage enregistrés."))

    def _print_design_test(self) -> None:
        self._save_designs(silent=True)
        from app.printers import thermal_printer
        result = thermal_printer.print_design_test(self._selected_client_design())
        if result.printed:
            info(self, f'Ticket de test envoyé.\n{result.message}', t('Test design'))
        else:
            warn(self, f'Impression impossible.\n{result.message}\n\nAperçu enregistré :\n{result.file_path}', t('Test design'))

    def _print_kitchen_design_test(self) -> None:
        from app.printers.ticket.options import is_kitchen_ticket_enabled
        if not is_kitchen_ticket_enabled() and (not self.kitchen_enabled.isChecked()):
            warn(self, t('Le bon serveur / cuisine est désactivé.'), t('Test cuisine'))
            return
        self._save_designs(silent=True)
        from app.printers import thermal_printer
        result = thermal_printer.print_design_test(self._selected_kitchen_design())
        if result.printed:
            info(self, f'Bon de test envoyé.\n{result.message}', t('Test cuisine'))
        else:
            warn(self, f'Impression impossible.\n{result.message}\n\nAperçu enregistré :\n{result.file_path}', t('Test cuisine'))

    def _load_designs_ui(self) -> None:
        from app.printers.ticket.options import is_kitchen_ticket_enabled, load_ticket_options
        from app.printers.ticket.registry import resolve_client_design_id, resolve_kitchen_design_id
        client_id = resolve_client_design_id()
        kitchen_id = resolve_kitchen_design_id()
        for did, card in self._client_cards.items():
            card.set_checked(did == client_id)
        for did, card in self._kitchen_cards.items():
            card.set_checked(did == kitchen_id)
        enabled = is_kitchen_ticket_enabled()
        self.kitchen_enabled.blockSignals(True)
        self.kitchen_enabled.setChecked(enabled)
        self.kitchen_enabled.blockSignals(False)
        self._on_kitchen_enabled_toggled(enabled)
        opts = load_ticket_options()
        dens_idx = self.ticket_density.findData(opts.density)
        if dens_idx >= 0:
            self.ticket_density.setCurrentIndex(dens_idx)
        align_idx = self.header_align.findData(opts.header_align)
        if align_idx >= 0:
            self.header_align.setCurrentIndex(align_idx)
        self.opt_show_name.setChecked(opts.show_shop_name)
        self.opt_show_phone.setChecked(opts.show_phone)
        self.opt_show_address.setChecked(opts.show_address)
        self.opt_show_logo.setChecked(opts.show_logo)
        self.opt_show_number.setChecked(opts.show_number)
        self.opt_show_date.setChecked(opts.show_date)
        self.opt_show_time.setChecked(opts.show_time)
        self.opt_show_cashier.setChecked(opts.show_cashier)
        self.opt_show_subtotal.setChecked(opts.show_subtotal)
        self.opt_show_discount.setChecked(opts.show_discount)
        self.opt_show_tax.setChecked(opts.show_tax)
        self.opt_show_total.setChecked(opts.show_total)
        self.opt_show_received.setChecked(opts.show_received)
        self.opt_show_change.setChecked(opts.show_change)
        self.opt_hide_zero_change.setChecked(opts.hide_zero_change)
        self.opt_show_payment.setChecked(opts.show_payment)
        self.opt_show_footer.setChecked(opts.show_footer)
        self.opt_bold_prices.setChecked(opts.bold_prices)
        self.opt_bold_total.setChecked(opts.bold_total)

    def _purge_printer_queue(self) -> None:
        self._save_appearance(silent=True)
        from app.printers import thermal_printer
        result = thermal_printer.purge_printer_queue(self._printer_value())
        if result.printed:
            info(self, result.message, t("File d'attente"))
        else:
            warn(self, result.message, t("File d'attente"))

    def _on_default_printer_kind_changed(self, _index: int=0) -> None:
        """Active la largeur thermique seulement si le défaut est Thermique."""
        is_thermal = self.default_printer_kind.currentData() == 'thermique'
        self.thermal_width.setEnabled(is_thermal)
        self.printer_profile.setEnabled(is_thermal)

    def _on_printer_profile_changed(self, _index: int=0) -> None:
        """Aligne la largeur 58/80 mm sur le profil (si défaut = thermique)."""
        from app.printers.printer_profile import get_profile
        if self.default_printer_kind.currentData() != 'thermique':
            return
        pid = self.printer_profile.currentData()
        if not pid:
            return
        profile = get_profile(pid)
        current_fmt = self.thermal_width.currentData()
        if current_fmt in ('58mm', '80mm') and current_fmt != profile.paper_width:
            idx = self.thermal_width.findData(profile.paper_width)
            if idx >= 0:
                self.thermal_width.blockSignals(True)
                self.thermal_width.setCurrentIndex(idx)
                self.thermal_width.blockSignals(False)

    def _print_test_page(self) -> None:
        self._save_appearance(silent=True)
        from app.printers import thermal_printer
        result = thermal_printer.print_test_page()
        if result.printed:
            info(self, f'Page de test envoyée.\n{result.message}', t("Test d'impression"))
        else:
            warn(self, f"Impression de test impossible.\n{result.message}\n\nVérifiez le nom de l'imprimante et les réglages ci-dessus.", t("Test d'impression"))

    def _print_encoding_test_page(self) -> None:
        """Test des accents français avec le codepage du profil actif."""
        self._save_appearance(silent=True)
        from app.printers import thermal_printer
        result = thermal_printer.print_encoding_test_page()
        if result.printed:
            info(self, f'Test accents envoyé.\n{result.message}\n\nVérifiez é è à ç œ sur le ticket. Si caractères chinois : profil « Xprinter … CP850 », puis réessayez. Les filets restent continus avec CP850.', t('Test accents FR'))
        else:
            warn(self, f"Test accents impossible.\n{result.message}\n\nVérifiez l'imprimante et le profil ESC/POS.", t('Test accents FR'))

    def _search_connected_printers(self) -> None:
        """Scanne les imprimantes installées sur le poste et affiche le résultat."""
        from app.printers import thermal_printer
        self._reload_printers()
        detailed = thermal_printer.list_printers_detailed()
        available = [p.name for p in detailed]
        online = [p.name for p in detailed if p.online]
        offline = [p.name for p in detailed if not p.online]
        ticket_names = thermal_printer.printers_for_ticket_combo(online)
        invoice_names = thermal_printer.printers_for_invoice_combo(online)
        virtual = [n for n in online if thermal_printer.is_virtual_printer(n)]
        if not available:
            self.printers_status.setText("Aucune imprimante détectée sur cet ordinateur. La base du logiciel ne conserve pas d'anciennes imprimantes : seules celles installées dans Windows apparaissent.")
            warn(self, t("Aucune imprimante trouvée sur cet ordinateur.\n\nLe logiciel ne lit pas une vieille liste en base : il interroge Windows à chaque recherche.\n\n1. Allumez l'imprimante (ex. POS 80C)\n2. Branchez le câble USB\n3. Vérifiez qu'elle apparaît dans Windows (Paramètres → Bluetooth et appareils → Imprimantes)\n4. Revenez ici et cliquez à nouveau sur « Rechercher »"), t("Recherche d'imprimantes"))
            return
        if not self._printer_value() and ticket_names:
            suggested = thermal_printer.suggest_thermal_printer(ticket_names) or ticket_names[0]
            idx = self.printer.findData(suggested)
            if idx >= 0:
                self.printer.setCurrentIndex(idx)
        lines = [f'Listes réduites : {len(ticket_names)} ticket(s), {len(invoice_names)} facture(s)' + (f', {len(virtual)} virtuelle(s) masquée(s)' if virtual else '') + (f', {len(offline)} hors ligne' if offline else '') + '.']
        if ticket_names:
            lines.append('Tickets / POS : ' + ', '.join(ticket_names[:8]))
        if invoice_names:
            preview = ', '.join(invoice_names[:5])
            if len(invoice_names) > 5:
                preview += '…'
            lines.append('Facture / encre : ' + preview)
        lines.append('PDF, Fax, XPS et doublons ne sont plus proposés. Choisissez puis Appliquer.')
        self.printers_status.setText(' '.join(lines))
        detail = 'Imprimantes proposées dans le logiciel\n(détection live Windows — pas une liste en base) :\n\n'
        if ticket_names:
            detail += '• Pour les tickets (thermique) :\n'
            for name in ticket_names:
                detail += f'  - {name}\n'
            detail += '\n'
        if invoice_names:
            detail += '• Pour les factures (encre / laser) :\n'
            for name in invoice_names:
                detail += f'  - {name}\n'
        if virtual:
            detail += '\n• Masquées (PDF / Fax / virtuelles) :\n'
            for name in virtual:
                detail += f'  - {name}\n'
        if offline:
            detail += '\n• Hors ligne (non proposées) :\n'
            for name in offline:
                detail += f'  - {name}\n'
        info(self, detail.strip(), t("Recherche d'imprimantes"))

    def _reload_printers(self, select=None, select_invoice=None) -> None:
        """Détecte les imprimantes installées et remplit les listes (ticket + facture)."""
        from app.printers import thermal_printer
        if select is None:
            select = self._printer_value()
        if select_invoice is None:
            select_invoice = self._invoice_printer_value()
        detailed = thermal_printer.list_printers_detailed()
        installed = [p.name for p in detailed]
        online = [p.name for p in detailed if p.online]
        offline_names = {p.name for p in detailed if not p.online}
        select, cleared_thermal = self._sanitize_printer_selection((select or '').strip(), installed, setting_key='printer_name')
        select_invoice, cleared_invoice = self._sanitize_printer_selection((select_invoice or '').strip(), installed, setting_key='invoice_printer_name')
        ticket_names = thermal_printer.printers_for_ticket_combo(online)
        invoice_names = thermal_printer.printers_for_invoice_combo(online)
        self._fill_printer_combo(self.printer, select, ticket_names, offline_names=offline_names, extra_keep=installed)
        self._fill_printer_combo(self.invoice_printer, select_invoice, invoice_names, offline_names=offline_names, extra_keep=installed)
        if installed:
            status = f'Ticket : {len(ticket_names)} proposée(s) · Facture : {len(invoice_names)} proposée(s) (live Windows/CUPS, sans PDF/Fax)'
            if ticket_names:
                status += ' — ' + ', '.join(ticket_names[:4])
                if len(ticket_names) > 4:
                    status += '…'
            skipped_virtual = sum((1 for n in online if thermal_printer.is_virtual_printer(n)))
            if skipped_virtual:
                status += f' — {skipped_virtual} virtuelle(s) masquée(s)'
            if offline_names:
                status += f' — {len(offline_names)} hors ligne non proposée(s)'
            self.printers_status.setText(status + '.')
        else:
            self.printers_status.setText("Aucune imprimante détectée. Cliquez « Rechercher » après avoir branché / installé l'imprimante (ex. POS 80C).")
        if (cleared_thermal or cleared_invoice) and (not getattr(self, '_printer_invalid_warned', False)):
            self._printer_invalid_warned = True
            warn(self, t("Une imprimante enregistrée n'existe plus sur ce poste (ou a été désinstallée / désactivée dans Windows).\nElle a été retirée de la sélection.\nCliquez « Rechercher », choisissez POS 80C (ou similaire), puis Appliquer."), t('Imprimante introuvable'))

    def _sanitize_printer_selection(self, select: str, available: list, *, setting_key: str) -> tuple[str, bool]:
        """Valide un nom d'imprimante pour l'affichage Paramètres.

        On n'efface le réglage que si l'absence est **prouvée** :
        - chemin périphérique inexistant, ou
        - liste système non vide et nom absent.

        Si la détection renvoie une liste vide (lpstat / EnumPrinters HS),
        on conserve le nom enregistré pour ne pas retomber sur
        « (Imprimante par défaut) » à chaque ouverture des paramètres.
        """
        from app.printers import thermal_printer
        if not select:
            return ('', False)
        if thermal_printer.is_device_path(select):
            if not Path(select).exists():
                settings_service.set_setting(setting_key, '')
                return ('', True)
            return (select, False)
        matched = thermal_printer.match_printer_in_list(select, available)
        if available:
            if matched:
                return (matched, False)
            settings_service.set_setting(setting_key, '')
            return ('', True)
        return (select, False)

    def _fill_printer_combo(self, combo: QComboBox, select: str, available: list, *, offline_names: set | None=None, extra_keep: list | None=None) -> None:
        """Remplit le combo avec une liste filtrée (`available`).

        - Pas de réinjection d'un fantôme uniquement en base.
        - Réglage courant hors ligne encore installé → une entrée marquée.
        - Réglage courant physique hors filtre (ex. non-thermique) → conservé.
        """
        from app.printers import thermal_printer
        offline_names = offline_names or set()
        extra_keep = extra_keep or []
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(t(DEFAULT_PRINTER_LABEL), '')
        for name in available:
            combo.addItem(name, name)
        select = (select or '').strip()
        if select:
            index = combo.findData(select)
            if index < 0:
                matched = thermal_printer.match_printer_in_list(select, available)
                if matched:
                    index = combo.findData(matched)
                    select = matched
            if index >= 0:
                combo.setCurrentIndex(index)
            elif select in offline_names:
                combo.addItem(f'{select} (hors ligne)', select)
                combo.setCurrentIndex(combo.count() - 1)
            elif thermal_printer.match_printer_in_list(select, list(extra_keep)) and (not thermal_printer.is_virtual_printer(select)):
                kept = thermal_printer.match_printer_in_list(select, list(extra_keep))
                combo.addItem(kept, kept)
                combo.setCurrentIndex(combo.count() - 1)
            elif available or extra_keep:
                combo.setCurrentIndex(0)
            elif thermal_printer.is_device_path(select):
                combo.setEditText(select)
            else:
                combo.setEditText(select)
        else:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def _printer_value(self) -> str:
        """Imprimante ticket thermique ('' = imprimante par défaut)."""
        return self._combo_printer_value(self.printer)

    def _invoice_printer_value(self) -> str:
        """Imprimante facture encre ('' = même que ticket / défaut système)."""
        return self._combo_printer_value(self.invoice_printer)

    def _combo_printer_value(self, combo: QComboBox) -> str:
        text = (combo.currentText() or '').strip()
        idx0 = combo.currentIndex()
        if idx0 == 0 and combo.itemData(0) in ('', None):
            return ''
        if not text or text in (DEFAULT_PRINTER_LABEL, t(DEFAULT_PRINTER_LABEL)):
            return ''
        idx = combo.currentIndex()
        if idx > 0:
            data = combo.itemData(idx)
            if data:
                return str(data).strip()
        return text

    def _save_appearance(self, silent: bool=False) -> None:
        from app.printers.printer_profile import save_printer_profile_id
        from app.printers.printer_targets import set_default_print_preference
        dark = self.theme.currentData() == 'dark' or self.theme.currentText() in (t('Sombre'), 'Sombre')
        self.state.set_dark(dark)
        set_default_print_preference(self.default_printer_kind.currentData() or 'thermique', self.thermal_width.currentData() or '80mm')
        pid = self.printer_profile.currentData()
        if pid and self.default_printer_kind.currentData() == 'thermique':
            save_printer_profile_id(pid)
        settings_service.set_setting('pos_catalog_large_text', '1' if self.pos_large_text.isChecked() else '0')
        settings_service.set_setting('pos_catalog_text_size', self.pos_text_size.currentData() or 'large')
        settings_service.set_setting('printer_name', self._printer_value())
        settings_service.set_setting('invoice_printer_name', self._invoice_printer_value())
        settings_service.set_setting('invoice_format', self.invoice_format.currentData() or 'a4')
        settings_service.set_setting('invoice_style', self.invoice_style.currentData() or 'recu')
        settings_service.set_setting('invoice_font_size', str(self.invoice_font.value()))
        settings_service.set_setting('invoice_pin_bottom', '1' if self.invoice_pin_bottom.isChecked() else '0')
        settings_service.set_setting('bon_fill_empty', '1' if self.bon_fill_empty.isChecked() else '0')
        settings_service.set_setting('bl_fill_empty', '1' if self.bl_fill_empty.isChecked() else '0')
        settings_service.set_setting('bon_pin_bottom', '1' if self.bon_pin_bottom.isChecked() else '0')
        settings_service.set_setting('bl_pin_bottom', '1' if self.bl_pin_bottom.isChecked() else '0')
        settings_service.set_setting('invoice_fill_empty', '1' if self.invoice_fill_empty.isChecked() else '0')
        settings_service.set_setting('bon_enabled', '1' if self.bon_enabled.isChecked() else '0')
        settings_service.set_setting('bon_legal_text', self.bon_legal.text().strip())
        settings_service.set_setting('bon_in_all', '1' if self.bon_in_all.isChecked() else '0')
        settings_service.set_setting('bl_enabled', '1' if self.bl_enabled.isChecked() else '0')
        settings_service.set_setting('bl_in_all', '1' if self.bl_in_all.isChecked() else '0')
        settings_service.set_setting('bl_style', self.bl_style.currentData() or 'bandeau_bleu')
        settings_service.set_setting('bl_legal_text', self.bl_legal.text().strip())
        settings_service.set_setting('pickup_allow_billing', '1' if self.pickup_allow_billing.isChecked() else '0')
        _bearer = self.pickup_bearer.currentData() or 'info'
        if _bearer == 'client' and not self.pickup_allow_billing.isChecked():
            _bearer = 'info'
        settings_service.set_setting('pickup_loss_bearer', _bearer)
        settings_service.set_setting('pickup_loss_tolerance', str(self.pickup_tolerance.value()))
        settings_service.set_setting('bon_acompte_label', self.bon_ac_label.text().strip())
        settings_service.set_setting('bon_acompte_rate', str(self.bon_ac_rate.value()))
        settings_service.set_setting('bon_commercial', self.bon_commercial.text().strip())
        settings_service.set_setting('pickup_tax_label', self.pickup_tax_type.currentText().strip() or 'BIC')
        settings_service.set_setting('pickup_tax_rate', str(self.pickup_tax_rate.value()))
        settings_service.set_setting('bon_style', self.bon_style.currentData() or 'classique')
        settings_service.set_setting('bon_show_prices', '1' if self.bon_show_prices.isChecked() else '0')
        for _key, _w in (('bon_client_name', self.bon_client_name), ('bon_client_number', self.bon_client_number), ('bon_client_phone', self.bon_client_phone), ('bon_client_address', self.bon_client_address)):
            settings_service.set_setting(_key, _w.text().strip())
        settings_service.set_setting('shop_rccm', self.shop_rccm.text().strip())
        settings_service.set_setting('shop_ifu', self.shop_ifu.text().strip())
        settings_service.set_setting('shop_bank_account', self.shop_bank.text().strip())
        settings_service.set_setting('shop_bank_name', self.shop_bank_name.text().strip())
        for key, w in (('shop_regime', self.shop_regime), ('shop_direction', self.shop_direction), ('shop_agrement', self.shop_agrement), ('shop_footer_extra', self.shop_footer_extra)):
            settings_service.set_setting(key, w.text().strip())
        settings_service.set_setting('invoice_show_legal', '1' if self.invoice_show_legal.isChecked() else '0')
        settings_service.set_setting('invoice_show_bank', '1' if self.invoice_show_bank.isChecked() else '0')
        settings_service.set_setting('bl_show_bank', '1' if self.bl_show_bank.isChecked() else '0')
        settings_service.set_setting('ticket_feed_lines', str(self.feed_lines.value()))
        settings_service.set_setting('ticket_cut_mode', self.cut_mode.currentData())
        settings_service.set_setting('auto_print_ticket', '1' if self.auto_print.isChecked() else '0')
        settings_service.save_shop_info(ticket_footer=self.footer.text().strip())
        self.state.notify_data_changed()
        if not silent:
            info(self, t('Préférences appliquées.'))

    def _preview_invoice(self) -> None:
        """Génère un exemple de facture avec le modèle / la police choisis et l'ouvre."""
        from datetime import datetime
        from types import SimpleNamespace as NS
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from app import config
        from app.printers.invoice_a4 import build_invoice_a4
        shop = settings_service.get_shop_info()
        items = [NS(product_name='Article exemple 1', quantity=2, unit_price=1500, line_total=3000, tax_rate=0), NS(product_name='Article exemple 2', quantity=1, unit_price=12500.5, line_total=12500.5, tax_rate=0), NS(product_name='Article exemple 3', quantity=10, unit_price=250, line_total=2500, tax_rate=0)]
        sale = NS(ticket_number='APERCU-0001', date=datetime.now(), cashier_name='Caissier', client_name='Client exemple', client_phone='', items=items, subtotal=18000.5, discount=0, total=18000.5, amount_received=20000, change_due=1999.5, payments=[NS(method='Espèces', amount=18000.5)])
        try:
            config.ensure_directories()
            path = build_invoice_a4(sale, shop=shop, path=config.TICKET_DIR / 'apercu_facture.pdf', style_id=self.invoice_style.currentData(), font_size=self.invoice_font.value(), fmt=self.invoice_format.currentData(), fill_empty=self.invoice_fill_empty.isChecked(), pin_bottom=self.invoice_pin_bottom.isChecked())
        except Exception as exc:
            warn(self, f'Impossible de générer l\'aperçu : {exc}')
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _build_security_tab(self) -> QWidget:
        from app.services import device_login
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        card = QWidget()
        form = QVBoxLayout(card)
        form.setSpacing(8)
        title = section_title(t('Connexion rapide sur cet ordinateur'))
        hint = QLabel(t("Un code court propre à cet ordinateur, à la place du mot de passe complet. Il ne fonctionne que sur ce poste et peut être désactivé ici."))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #64748b;')
        self.device_login_status = QLabel('')
        form.addWidget(title)
        form.addWidget(hint)
        form.addWidget(self.device_login_status)
        row = QHBoxLayout()
        self.device_login_disable = QPushButton(t('Désactiver sur cet ordinateur'))
        self.device_login_disable.setObjectName('DangerOutline')
        self.device_login_disable.clicked.connect(self._disable_device_login)
        row.addWidget(self.device_login_disable)
        row.addStretch()
        form.addLayout(row)
        outer.addWidget(make_card(card))
        outer.addStretch()
        self._refresh_device_login_status()
        return wrap

    def _refresh_device_login_status(self) -> None:
        from app.services import device_login
        info = device_login.get_device_login()
        if info:
            self.device_login_status.setText(t('Activée pour le compte') + f" <b>{info['username']}</b>.")
        else:
            self.device_login_status.setText(t('Non activée. Proposée après la prochaine connexion par mot de passe.'))
        self.device_login_disable.setVisible(bool(info))

    def _disable_device_login(self) -> None:
        from app.services import device_login
        if not confirm(self, t('Désactiver la connexion rapide sur cet ordinateur ?')):
            return
        device_login.clear_device_login()
        self._refresh_device_login_status()

    def _build_controls_tab(self) -> QWidget:
        from app.services import cash_controls
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        hint = QLabel(t('Plafonds appliqués uniquement au rôle <b>Caissier</b> (Administrateur et Gestionnaire : sans limite).'))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #64748b;')
        outer.addWidget(hint)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        self.max_discount_pct = QDoubleSpinBox()
        self.max_discount_pct.setRange(0, 100)
        self.max_discount_pct.setDecimals(0)
        self.max_discount_pct.setSuffix(t(' %'))
        self.max_discount_pct.setValue(cash_controls.get_max_discount_percent())
        self.variance_threshold = QDoubleSpinBox()
        self.variance_threshold.setRange(0, 1000000000)
        self.variance_threshold.setDecimals(0)
        self.variance_threshold.setValue(cash_controls.get_variance_note_threshold())
        form.addRow(t('Remise max caissier'), self.max_discount_pct)
        form.addRow(t('Écart caisse → note obligatoire'), self.variance_threshold)
        outer.addWidget(make_card(form_widget))

        presets_box = QWidget()
        presets_layout = QVBoxLayout(presets_box)
        presets_layout.setContentsMargins(0, 0, 0, 0)
        presets_layout.setSpacing(8)
        presets_title = section_title(t('Raccourcis montant libre (caisse)'))
        presets_layout.addWidget(presets_title)
        presets_hint = QLabel(t('Ces boutons apparaissent quand on vend un produit en montant libre. Ajoutez les montants que vos clients demandent le plus souvent.'))
        presets_hint.setWordWrap(True)
        presets_hint.setStyleSheet('color: #64748b;')
        presets_layout.addWidget(presets_hint)
        self.free_presets_list = QListWidget()
        self.free_presets_list.setMinimumHeight(140)
        self.free_presets_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        presets_layout.addWidget(self.free_presets_list)
        add_row = QHBoxLayout()
        currency = settings_service.get_currency()
        self.free_preset_input = QDoubleSpinBox()
        self.free_preset_input.setRange(1, 1000000000)
        self.free_preset_input.setDecimals(0)
        self.free_preset_input.setSingleStep(50)
        self.free_preset_input.setSuffix(f' {currency}')
        self.free_preset_input.setValue(250)
        add_btn = QPushButton(t('Ajouter'))
        add_btn.clicked.connect(self._add_free_preset)
        remove_btn = QPushButton(t('Retirer'))
        remove_btn.clicked.connect(self._remove_free_preset)
        add_row.addWidget(self.free_preset_input, 1)
        add_row.addWidget(add_btn)
        add_row.addWidget(remove_btn)
        presets_layout.addLayout(add_row)
        outer.addWidget(make_card(presets_box))
        self._reload_free_presets_list(cash_controls.get_free_amount_presets())

        save = QPushButton(t('Enregistrer les plafonds'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_controls)
        outer.addWidget(save)
        outer.addStretch()
        return wrap

    def _reload_free_presets_list(self, amounts) -> None:
        currency = settings_service.get_currency()
        self.free_presets_list.clear()
        for value in amounts:
            item = QListWidgetItem(format_money(value, currency))
            item.setData(Qt.ItemDataRole.UserRole, float(value))
            self.free_presets_list.addItem(item)

    def _current_free_presets(self) -> list[float]:
        values: list[float] = []
        for index in range(self.free_presets_list.count()):
            item = self.free_presets_list.item(index)
            raw = item.data(Qt.ItemDataRole.UserRole)
            try:
                amount = float(raw)
            except (TypeError, ValueError):
                continue
            if amount > 0:
                values.append(amount)
        return values

    def _add_free_preset(self) -> None:
        amount = float(self.free_preset_input.value())
        if amount <= 0:
            warn(self, t('Saisissez un montant supérieur à 0.'))
            return
        current = self._current_free_presets()
        if any(abs(existing - amount) < 0.009 for existing in current):
            warn(self, t('Ce montant est déjà dans la liste.'))
            return
        current.append(amount)
        self._reload_free_presets_list(sorted(current))
        self.free_preset_input.setValue(250)

    def _remove_free_preset(self) -> None:
        item = self.free_presets_list.currentItem()
        if item is None:
            warn(self, t('Sélectionnez un montant à retirer.'))
            return
        row = self.free_presets_list.row(item)
        self.free_presets_list.takeItem(row)

    def _save_controls(self) -> None:
        from app.services import cash_controls
        cash_controls.set_limits(self.max_discount_pct.value(), variance_threshold=self.variance_threshold.value())
        saved_presets = cash_controls.set_free_amount_presets(self._current_free_presets())
        self._reload_free_presets_list(saved_presets)
        audit_service.log_action('Plafonds caisse', 'Setting', f'remise={self.max_discount_pct.value()}% écart_note={self.variance_threshold.value()} raccourcis={saved_presets}', self.state.user_id, getattr(self.state.current_user, 'username', ''))
        info(self, t('Plafonds caissier enregistrés.'))

    def _build_loyalty_tab(self) -> QWidget:
        from app.services.profit_loyalty_service import ProfitLoyaltyService
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        hint = QLabel(t("Lorsque le <b>bénéfice cumulé</b> rapporté par un client atteint le seuil fixé, il reçoit un crédit égal au <b>pourcentage</b> de ce seuil. En caisse, ce crédit sert <b>uniquement</b> à offrir un <b>produit de la boutique</b> (boisson, frite…) — <b>pas d'argent / pas de remise monétaire</b>. Le reste de crédit n'apparaît sur le ticket que s'il est strictement positif.<br/>Disponible sur <b>Gestion App</b> et <b>Maquis Caisse</b> — <i>réglages réservés à l'administrateur.</i>"))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #64748b;')
        outer.addWidget(hint)
        cfg = ProfitLoyaltyService.get_config()
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        self.loyalty_enabled = QCheckBox('Activer la remise fidélité sur bénéfices')
        self.loyalty_enabled.setChecked(bool(cfg['enabled']))
        form.addRow(self.loyalty_enabled)
        self.loyalty_threshold = QDoubleSpinBox()
        self.loyalty_threshold.setRange(1, 1000000000)
        self.loyalty_threshold.setDecimals(0)
        self.loyalty_threshold.setSingleStep(1000)
        self.loyalty_threshold.setValue(float(cfg['threshold'] or 50000))
        form.addRow(t('Seuil de bénéfice'), self.loyalty_threshold)
        self.loyalty_percent = QDoubleSpinBox()
        self.loyalty_percent.setRange(0, 100)
        self.loyalty_percent.setDecimals(1)
        self.loyalty_percent.setSuffix(t(' %'))
        self.loyalty_percent.setValue(float(cfg['percent'] or 10))
        form.addRow(t('Pourcentage de remise'), self.loyalty_percent)
        example = QLabel(t("Exemple : seuil 50 000, 10 % → crédit de 5 000 pour offrir un produit boutique (ex. boisson), pas pour retirer de l'argent."))
        example.setWordWrap(True)
        example.setStyleSheet('color: #475569; font-size: 12px;')
        form.addRow(example)
        outer.addWidget(make_card(form_widget))
        save = QPushButton(t('Enregistrer la fidélité bénéfices'))
        save.setObjectName('Primary')
        save.clicked.connect(self._save_loyalty)
        if getattr(self.state.current_user, 'role', '') != perms.ROLE_ADMIN:
            save.setEnabled(False)
            self.loyalty_enabled.setEnabled(False)
            self.loyalty_threshold.setEnabled(False)
            self.loyalty_percent.setEnabled(False)
            save.setToolTip(t("Seul l'administrateur peut modifier ces réglages."))
        outer.addWidget(save)
        outer.addStretch()
        return wrap

    def _save_loyalty(self) -> None:
        from app.services.profit_loyalty_service import ProfitLoyaltyService
        if getattr(self.state.current_user, 'role', '') != perms.ROLE_ADMIN:
            warn(self, t("Seul l'administrateur peut fixer ces paramètres."))
            return
        ProfitLoyaltyService.set_config(enabled=self.loyalty_enabled.isChecked(), threshold=self.loyalty_threshold.value(), percent=self.loyalty_percent.value(), user_id=self.state.user_id, username=getattr(self.state.current_user, 'username', ''))
        info(self, t('Réglages de fidélité bénéfices enregistrés.'))

    def _build_backup_tab(self) -> QWidget:
        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setSpacing(12)
        info_widget = QWidget()
        info_layout = QVBoxLayout(info_widget)
        info_layout.setContentsMargins(4, 4, 4, 4)
        info_layout.addWidget(section_title(t('Dernière sauvegarde')))
        self.last_backup_label = QLabel(t('Aucune sauvegarde pour le moment.'))
        self.last_backup_label.setWordWrap(True)
        info_layout.addWidget(self.last_backup_label)
        layout.addWidget(make_card(info_widget))
        buttons = QHBoxLayout()
        create = QPushButton(t('Créer une sauvegarde'))
        create.setObjectName('Primary')
        create.clicked.connect(self._create_backup)
        create_here = QPushButton(t('Sauvegarde rapide (dossier par défaut)'))
        create_here.clicked.connect(self._create_backup_default)
        restore_file = QPushButton(t('Restaurer une sauvegarde…'))
        restore_file.setObjectName('Danger')
        restore_file.clicked.connect(self._restore_from_file)
        buttons.addWidget(create)
        buttons.addWidget(create_here)
        buttons.addWidget(restore_file)
        self.integrity_button = QPushButton(t("Contrôle d'intégrité"))
        self.integrity_button.setToolTip(t('Vérifie la base, le stock, les dettes, les numéros et les écritures comptables.'))
        self.integrity_button.clicked.connect(self._run_integrity)
        buttons.addWidget(self.integrity_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        auto_widget = QWidget()
        auto_form = QFormLayout(auto_widget)
        auto_form.setSpacing(10)
        self.auto_enabled = QCheckBox('Activer la sauvegarde automatique')
        self.auto_frequency = QComboBox()
        self.auto_frequency.addItems(['Quotidienne', 'Hebdomadaire', 'Mensuelle'])
        self.auto_interval = QSpinBox()
        self.auto_interval.setRange(1, 24 * 365)
        self.auto_interval.setSuffix(t(' heures'))
        self.retention = QSpinBox()
        self.retention.setRange(1, 200)
        self.retention.setValue(backup_service.DEFAULT_RETENTION)
        self.retention.setSuffix(t(' sauvegardes conservées'))
        auto_form.addRow(self.auto_enabled)
        auto_form.addRow(t('Fréquence'), self.auto_frequency)
        auto_form.addRow(t('Intervalle'), self.auto_interval)
        auto_form.addRow(t('Rétention'), self.retention)
        self.copy_dir = QLineEdit()
        self.copy_dir.setPlaceholderText(t('Ex. E:\\Sauvegardes (clé USB, disque externe)'))
        self.copy_dir.setText(backup_service.get_copy_dir())
        pick_copy = QPushButton(t('Parcourir…'))
        pick_copy.clicked.connect(self._pick_copy_dir)
        copy_row = QHBoxLayout()
        copy_row.addWidget(self.copy_dir, 1)
        copy_row.addWidget(pick_copy)
        auto_form.addRow(t('Copie sur un autre support'), copy_row)
        save_auto = QPushButton(t('Enregistrer les options'))
        save_auto.setObjectName('Primary')
        save_auto.clicked.connect(self._save_auto_options)
        auto_form.addRow(save_auto)
        layout.addWidget(make_card(auto_widget))
        layout.addWidget(section_title(t('Sauvegardes disponibles')))
        self.backup_table = QTableWidget(0, 3)
        self.backup_table.setHorizontalHeaderLabels([t('Fichier'), t('Date'), t('Taille')])
        self.backup_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.backup_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.backup_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.backup_table)
        table_actions = QHBoxLayout()
        table_actions.addStretch()
        restore_selected = QPushButton(t('Restaurer la sélection'))
        restore_selected.setObjectName('Danger')
        restore_selected.clicked.connect(self._restore_selected)
        table_actions.addWidget(restore_selected)
        layout.addLayout(table_actions)
        return wrap

    def _pick_copy_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, t('Dossier de copie des sauvegardes'), self.copy_dir.text() or self._default_documents_dir())
        if folder:
            self.copy_dir.setText(folder)

    def _default_documents_dir(self) -> str:
        documents = Path.home() / 'Documents'
        return str(documents if documents.exists() else Path.home())

    def _create_backup(self) -> None:
        """Crée une sauvegarde à l'emplacement choisi par l'utilisateur."""
        default_name = f'Sauvegarde_{__import__('datetime').datetime.now():%Y-%m-%d_%H-%M-%S}.zip'
        path, _ = QFileDialog.getSaveFileName(self, 'Enregistrer la sauvegarde', str(Path(self._default_documents_dir()) / default_name), 'Archives ZIP (*.zip)')
        if not path:
            return
        target = Path(path)
        try:
            result = backup_service.create_full_backup(destination_dir=target.parent, manual=True)
            if target.name and target.name != result.name:
                final = target.with_suffix('.zip')
                result.replace(final)
                result = final
        except backup_service.BackupError as exc:
            error(self, str(exc), t('Sauvegarde'))
            return
        audit_service.log_action('Sauvegarde', 'Backup', str(result), self.state.user_id, getattr(self.state.current_user, 'username', ''))
        info(self, f'Sauvegarde créée :\n{result}')
        self._reload_backups()

    def _create_backup_default(self) -> None:
        """Sauvegarde rapide dans le dossier géré (BACKUP_DIR)."""
        try:
            result = backup_service.create_full_backup(manual=True)
        except backup_service.BackupError as exc:
            error(self, str(exc), t('Sauvegarde'))
            return
        audit_service.log_action('Sauvegarde', 'Backup', str(result), self.state.user_id, getattr(self.state.current_user, 'username', ''))
        info(self, f'Sauvegarde créée :\n{result}')
        self._reload_backups()

    def _perform_restore(self, zip_path) -> None:
        if not self.state.can(perms.MANAGE_SETTINGS):
            warn(self, t('Seul un administrateur peut restaurer une sauvegarde.'))
            return
        if not confirm(self, t("Restaurer cette sauvegarde remplacera TOUTES les données actuelles (base, logos, tickets, exports).\n\nUne sauvegarde de sécurité de l'état actuel sera créée automatiquement.\n\nContinuer ?")):
            return
        try:
            backup_service.restore_backup(zip_path)
        except backup_service.BackupError as exc:
            error(self, str(exc), t('Restauration'))
            return
        audit_service.log_action('Restauration', 'Backup', str(zip_path), self.state.user_id, getattr(self.state.current_user, 'username', ''))
        info(self, t("Restauration effectuée avec succès.\n\nL'application va redémarrer automatiquement pour utiliser les données restaurées."), t('Restauration terminée'))
        from app.ui.relaunch import relaunch_application
        relaunch_application()

    def _restore_from_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, 'Choisir une sauvegarde à restaurer', self._default_documents_dir(), 'Archives ZIP (*.zip)')
        if path:
            self._perform_restore(path)

    def _restore_selected(self) -> None:
        row = self.backup_table.currentRow()
        if row < 0 or row >= len(self._backup_paths):
            warn(self, t('Sélectionnez une sauvegarde dans la liste.'))
            return
        self._perform_restore(self._backup_paths[row])

    def _save_auto_options(self) -> None:
        settings_service.set_setting(backup_service.SETTING_AUTO_ENABLED, '1' if self.auto_enabled.isChecked() else '0')
        settings_service.set_setting(backup_service.SETTING_AUTO_FREQUENCY, self.auto_frequency.currentText().lower())
        settings_service.set_setting(backup_service.SETTING_AUTO_INTERVAL_HOURS, str(self.auto_interval.value()))
        settings_service.set_setting(backup_service.SETTING_RETENTION, str(self.retention.value()))
        settings_service.set_setting(backup_service.SETTING_COPY_DIR, self.copy_dir.text().strip())
        backup_service.prune_backups(self.retention.value())
        info(self, t('Options de sauvegarde enregistrées.'))
        self._reload_backups()

    def _load_auto_options(self) -> None:
        self.auto_enabled.setChecked(backup_service.is_auto_enabled())
        self.auto_frequency.setCurrentText(backup_service.get_frequency().capitalize())
        self.auto_interval.setValue(backup_service.get_interval_hours())
        self.retention.setValue(backup_service.get_retention())

    def _reload_backups(self) -> None:
        infos = backup_service.backup_infos()
        self._backup_paths = [i.path for i in infos]
        self.backup_table.setRowCount(len(infos))
        for row, item in enumerate(infos):
            self.backup_table.setItem(row, 0, QTableWidgetItem(item.path.name))
            self.backup_table.setItem(row, 1, QTableWidgetItem(format_datetime(item.created_at)))
            self.backup_table.setItem(row, 2, QTableWidgetItem(item.size_human))
        last = backup_service.latest_backup()
        if last:
            self.last_backup_label.setText(f'Date : {format_datetime(last.created_at)}\nEmplacement : {last.path}\nTaille : {last.size_human}')
        else:
            self.last_backup_label.setText('Aucune sauvegarde pour le moment.')

    def _build_portal_tab(self) -> QWidget:
        wrap = QWidget()
        layout = QVBoxLayout(wrap)
        layout.setSpacing(12)
        intro = QLabel(t("Associez ce logiciel à un site web pour consulter les indicateurs de l'entreprise (CA, dettes, trésorerie…) en lecture seule.\nIdentifiants machine : identifiant entreprise + clé API. Sur le site, connectez-vous avec les mêmes identifiants."))
        intro.setWordWrap(True)
        intro.setStyleSheet('color: #64748b;')
        layout.addWidget(intro)
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(10)
        self.portal_enabled = QCheckBox("Activer l'association au portail web")
        self.portal_url = QLineEdit()
        self.portal_url.setPlaceholderText(portal_service.DEFAULT_PORTAL_URL)
        self.portal_enterprise_id = QLineEdit()
        self.portal_enterprise_id.setPlaceholderText(t('ENT-XXXXXXXX'))
        self.portal_api_key = QLineEdit()
        self.portal_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.portal_api_key.setPlaceholderText(t('Clé API secrète'))
        self.portal_show_key = QCheckBox('Afficher la clé API')
        self.portal_show_key.toggled.connect(lambda checked: self.portal_api_key.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
        self.portal_owner_email = QLineEdit()
        self.portal_owner_email.setPlaceholderText(t('email@entreprise.com (optionnel)'))
        self.portal_status = QLabel('')
        self.portal_status.setWordWrap(True)
        self.portal_status.setStyleSheet('color: #64748b; font-size: 12px;')
        form.addRow(self.portal_enabled)
        form.addRow(t('URL du site'), self.portal_url)
        form.addRow(t('Identifiant entreprise'), self.portal_enterprise_id)
        form.addRow(t('Clé API'), self.portal_api_key)
        form.addRow('', self.portal_show_key)
        form.addRow(t('E-mail gérant'), self.portal_owner_email)
        form.addRow(self.portal_status)
        layout.addWidget(make_card(form_widget))
        actions = QHBoxLayout()
        save_btn = QPushButton(t('Enregistrer'))
        save_btn.setObjectName('Primary')
        save_btn.clicked.connect(self._save_portal_settings)
        gen_btn = QPushButton(t('Générer identifiants'))
        gen_btn.clicked.connect(self._generate_portal_credentials)
        regen_btn = QPushButton(t('Nouvelle clé API'))
        regen_btn.clicked.connect(self._regenerate_portal_api_key)
        test_btn = QPushButton(t('Tester la connexion'))
        test_btn.clicked.connect(self._test_portal_connection)
        assoc_btn = QPushButton(t('Associer'))
        assoc_btn.setObjectName('Primary')
        assoc_btn.clicked.connect(self._associate_portal)
        sync_btn = QPushButton(t('Synchroniser maintenant'))
        sync_btn.clicked.connect(self._sync_portal_now)
        open_btn = QPushButton(t('Ouvrir le portail'))
        open_btn.clicked.connect(self._open_portal_in_browser)
        actions.addWidget(save_btn)
        actions.addWidget(gen_btn)
        actions.addWidget(regen_btn)
        actions.addWidget(test_btn)
        actions.addWidget(assoc_btn)
        actions.addWidget(sync_btn)
        actions.addWidget(open_btn)
        actions.addStretch()
        layout.addLayout(actions)
        hint = QLabel(f'Démarrer le portail (serveur / PC bureau) :\n  python -m portal\nURL par défaut : {portal_service.DEFAULT_PORTAL_URL}\n• Mode bureau : totaux de tous les magasins, puis clic pour le détail (lecture seule, comme la caisse).\n• Mot de passe bureau : affiché au 1er démarrage du portail (ou variable NEXAPOS_PORTAL_BUREAU_PASSWORD).\n• Une fois associé, la synchronisation se fait automatiquement toutes les 10 minutes en arrière-plan ; « Synchroniser maintenant » reste disponible pour forcer un envoi immédiat.')
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #64748b; font-size: 12px;')
        layout.addWidget(hint)
        layout.addStretch()
        return wrap

    def _load_portal_ui(self) -> None:
        portal_service.ensure_credentials()
        self.portal_enabled.setChecked(portal_service.is_enabled())
        self.portal_url.setText(portal_service.get_portal_url())
        self.portal_enterprise_id.setText(portal_service.get_enterprise_id())
        self.portal_api_key.setText(portal_service.get_api_key())
        self.portal_owner_email.setText(portal_service.get_owner_email())
        self.portal_status.setText(portal_service.status_summary())

    def _save_portal_settings(self) -> None:
        portal_service.save_portal_settings(enabled=self.portal_enabled.isChecked(), url=self.portal_url.text().strip(), owner_email=self.portal_owner_email.text().strip(), enterprise_id=self.portal_enterprise_id.text().strip() or None)
        key = self.portal_api_key.text().strip()
        if key:
            settings_service.set_setting(portal_service.SETTING_API_KEY, key)
        self._load_portal_ui()
        audit_service.log_action(getattr(self.state.current_user, 'username', '') or 'system', 'Portail', 'Réglages portail enregistrés')
        info(self, t('Réglages du portail enregistrés.'))

    def _generate_portal_credentials(self) -> None:
        has_existing = bool(portal_service.get_enterprise_id() and portal_service.get_api_key())
        if has_existing:
            if not confirm(self, t('Des identifiants existent déjà. Générer un nouvel identifiant entreprise et une nouvelle clé ?'), t('Identifiants portail')):
                self._load_portal_ui()
                return
            settings_service.set_setting(portal_service.SETTING_ENTERPRISE_ID, '')
            settings_service.set_setting(portal_service.SETTING_API_KEY, '')
            settings_service.set_setting(portal_service.SETTING_ASSOCIATED, '0')
        eid, key = portal_service.ensure_credentials()
        self.portal_enterprise_id.setText(eid)
        self.portal_api_key.setText(key)
        self.portal_status.setText(portal_service.status_summary())
        info(self, f'Identifiants créés.\n\nEntreprise : {eid}\nConservez la clé API : elle sert aussi à se connecter au site.')

    def _regenerate_portal_api_key(self) -> None:
        if not confirm(self, t("Générer une nouvelle clé API ? L'ancienne ne fonctionnera plus sur le portail jusqu'à une nouvelle association."), t('Nouvelle clé API')):
            return
        key = portal_service.regenerate_api_key()
        self.portal_api_key.setText(key)
        self.portal_status.setText(portal_service.status_summary())
        info(self, t('Nouvelle clé API générée. Ré-associez le logiciel au portail.'))

    def _test_portal_connection(self) -> None:
        self._save_portal_settings_silent()
        result = portal_service.test_connection()
        self.portal_status.setText(portal_service.status_summary())
        if result.ok:
            info(self, result.message or 'Portail joignable.')
        else:
            error(self, result.message, t('Portail web'))

    def _associate_portal(self) -> None:
        self._save_portal_settings_silent()
        if not self.portal_enabled.isChecked():
            warn(self, t("Cochez « Activer l'association » puis Enregistrer."))
            return
        result = portal_service.associate()
        self.portal_status.setText(portal_service.status_summary())
        if result.ok:
            audit_service.log_action(getattr(self.state.current_user, 'username', '') or 'system', 'Portail', f'Association {portal_service.get_enterprise_id()}')
            info(self, result.message)
        else:
            error(self, result.message, t('Association portail'))

    def _sync_portal_now(self) -> None:
        self._save_portal_settings_silent()
        result = portal_service.sync_now()
        self.portal_status.setText(portal_service.status_summary())
        if result.ok:
            audit_service.log_action(getattr(self.state.current_user, 'username', '') or 'system', 'Portail', 'Synchronisation indicateurs')
            info(self, result.message)
        else:
            error(self, result.message, t('Synchronisation portail'))

    def _save_portal_settings_silent(self) -> None:
        portal_service.save_portal_settings(enabled=self.portal_enabled.isChecked(), url=self.portal_url.text().strip(), owner_email=self.portal_owner_email.text().strip(), enterprise_id=self.portal_enterprise_id.text().strip() or None)
        key = self.portal_api_key.text().strip()
        if key:
            settings_service.set_setting(portal_service.SETTING_API_KEY, key)

    def _open_portal_in_browser(self) -> None:
        import webbrowser
        url = (self.portal_url.text().strip() or portal_service.get_portal_url()).rstrip('/')
        eid = self.portal_enterprise_id.text().strip() or portal_service.get_enterprise_id()
        target = f'{url}/login'
        if eid:
            from urllib.parse import quote
            target = f'{url}/login?enterprise_id={quote(eid)}'
        webbrowser.open(target)

    def refresh(self) -> None:
        shop = settings_service.get_shop_info()
        self.name.setText(shop.name)
        self.address.setText(shop.address)
        self.phone.setText(shop.phone)
        self.email.setText(shop.email)
        self.fax.setText(settings_service.get_setting('shop_fax', ''))
        self.currency.setCurrentText(shop.currency)
        idx = self.shop_type.findText(shop.shop_type)
        if idx >= 0:
            self.shop_type.setCurrentIndex(idx)
        self.vat.setValue(float(shop.vat_rate or 0))
        self.logo_label.setText(shop.logo_path)
        self.footer.setText(shop.ticket_footer)
        idx = self.theme.findData('dark' if self.state.dark else 'light')
        if idx >= 0:
            self.theme.setCurrentIndex(idx)
        else:
            self.theme.setCurrentText(t('Sombre') if self.state.dark else t('Clair'))
        from app.printers.half_a4_invoice import is_half_a4
        from app.printers.printer_targets import get_default_paper
        fmt = get_default_paper()
        kind = 'encre' if is_half_a4(fmt) else 'thermique'
        kind_index = self.default_printer_kind.findData(kind)
        if kind_index >= 0:
            self.default_printer_kind.blockSignals(True)
            self.default_printer_kind.setCurrentIndex(kind_index)
            self.default_printer_kind.blockSignals(False)
        width = '58mm' if fmt == '58mm' else '80mm'
        width_index = self.thermal_width.findData(width)
        if width_index >= 0:
            self.thermal_width.setCurrentIndex(width_index)
        self._on_default_printer_kind_changed()
        from app.printers.printer_profile import DEFAULT_PROFILE_ID_58, DEFAULT_PROFILE_ID_80, SETTING_PRINTER_PROFILE
        pid = settings_service.get_setting(SETTING_PRINTER_PROFILE, '')
        if not pid:
            pid = DEFAULT_PROFILE_ID_58 if fmt == '58mm' else DEFAULT_PROFILE_ID_80
        p_index = self.printer_profile.findData(pid)
        if p_index >= 0:
            self.printer_profile.blockSignals(True)
            self.printer_profile.setCurrentIndex(p_index)
            self.printer_profile.blockSignals(False)
        large = settings_service.get_setting('pos_catalog_large_text', '0') == '1'
        self.pos_large_text.setChecked(large)
        self.pos_text_size.setEnabled(large)
        from app.printers.invoice_a4 import get_font_size, get_style
        _si = self.invoice_style.findData(get_style().id)
        if _si >= 0:
            self.invoice_style.setCurrentIndex(_si)
        self.invoice_font.setValue(get_font_size())
        from app.printers.invoice_a4 import get_fill_empty

        self.invoice_fill_empty.setChecked(get_fill_empty())
        self.invoice_pin_bottom.setChecked(settings_service.get_setting('invoice_pin_bottom', '0') == '1')
        self.bon_fill_empty.setChecked(settings_service.get_setting('bon_fill_empty', '0') == '1')
        self.bl_fill_empty.setChecked(settings_service.get_setting('bl_fill_empty', '0') == '1')
        self.bon_pin_bottom.setChecked(settings_service.get_setting('bon_pin_bottom', '0') == '1')
        self.bl_pin_bottom.setChecked(settings_service.get_setting('bl_pin_bottom', '0') == '1')
        from app.printers import bon_enlevement as _be
        self.bon_enabled.setChecked(_be.is_enabled())
        self.bon_in_all.setChecked(_be.in_print_all())
        from app.printers import delivery_note as _dn
        self.bl_enabled.setChecked(_dn.is_enabled())
        self.bl_in_all.setChecked(_dn.in_print_all())
        _i = self.bl_style.findData(_dn.get_style().id)
        self.bl_style.setCurrentIndex(max(0, _i))
        self.bl_legal.setText(settings_service.get_setting(_dn.SETTING_LEGAL, ''))
        from app.services import pickup_service as _ps
        self.pickup_allow_billing.setChecked(_ps.billing_allowed())
        self.pickup_bearer.setCurrentIndex(max(0, self.pickup_bearer.findData(_ps.default_bearer())))
        self.pickup_tolerance.setValue(_ps.tolerance_percent())
        self.bon_legal.setText(settings_service.get_setting(_be.SETTING_LEGAL, ''))
        self.bon_ac_label.setText(settings_service.get_setting(_be.SETTING_ACOMPTE_LABEL, ''))
        self.bon_ac_rate.setValue(_be.get_acompte()[1])
        self.bon_commercial.setText(settings_service.get_setting(_be.SETTING_COMMERCIAL, ''))
        self.bon_style.setCurrentIndex(max(0, self.bon_style.findData(_be.get_style().id)))
        self.pickup_tax_type.setCurrentText(_ps.default_tax_label())
        self.pickup_tax_rate.setValue(_ps.default_tax_rate())
        self.bon_show_prices.setChecked(settings_service.get_setting(_be.SETTING_SHOW_PRICES, '1') == '1')
        self.bon_client_name.setText(settings_service.get_setting(_be.SETTING_CLIENT_NAME, ''))
        self.bon_client_number.setText(settings_service.get_setting(_be.SETTING_CLIENT_NUMBER, ''))
        self.bon_client_phone.setText(settings_service.get_setting(_be.SETTING_CLIENT_PHONE, ''))
        self.bon_client_address.setText(settings_service.get_setting(_be.SETTING_CLIENT_ADDRESS, ''))
        self.shop_rccm.setText(settings_service.get_setting(_be.SETTING_RCCM, ''))
        self.shop_ifu.setText(settings_service.get_setting(_be.SETTING_IFU, ''))
        self.shop_bank.setText(settings_service.get_setting(_be.SETTING_BANK, ''))
        self.shop_bank_name.setText(settings_service.get_setting(_be.SETTING_BANK_NAME, ''))
        for key, w in (('shop_regime', self.shop_regime), ('shop_direction', self.shop_direction), ('shop_agrement', self.shop_agrement), ('shop_footer_extra', self.shop_footer_extra)):
            w.setText(settings_service.get_setting(key, ''))
        self.invoice_show_legal.setChecked(settings_service.get_setting('invoice_show_legal', '0') == '1')
        self.invoice_show_bank.setChecked(settings_service.get_setting('invoice_show_bank', '1') == '1')
        self.bl_show_bank.setChecked(settings_service.get_setting('bl_show_bank', '1') == '1')
        from app.printers.invoice_a4 import get_format
        _fi = self.invoice_format.findData(get_format())
        if _fi >= 0:
            self.invoice_format.setCurrentIndex(_fi)
        self._on_invoice_format_changed()
        size_index = self.pos_text_size.findData(settings_service.get_setting('pos_catalog_text_size', 'large'))
        if size_index >= 0:
            self.pos_text_size.setCurrentIndex(size_index)
        self._reload_printers(select=settings_service.get_setting('printer_name', ''), select_invoice=settings_service.get_setting('invoice_printer_name', ''))
        try:
            self.feed_lines.setValue(int(settings_service.get_setting('ticket_feed_lines', '5')))
        except (TypeError, ValueError):
            self.feed_lines.setValue(5)
        cut_index = self.cut_mode.findData(settings_service.get_setting('ticket_cut_mode', 'full'))
        if cut_index >= 0:
            self.cut_mode.setCurrentIndex(cut_index)
        self.auto_print.setChecked(settings_service.get_setting('auto_print_ticket', '0') == '1')
        self._load_designs_ui()
        self._load_auto_options()
        self._reload_backups()

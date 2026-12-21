"""Fenêtre principale : barre latérale de navigation + pages empilées."""
from __future__ import annotations
from app.i18n import t
import logging
import time
from typing import Optional
from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from app.ui.icons import nav_icon
from app.ui.widgets.helpers import plainify
from PySide6.QtWidgets import QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget
from app import __version__
from app.services import permissions as perms
from app.services import nav_state, product_profile, settings_service
from app.ui.pages.assistant_page import AssistantPage
from app.ui.pages.audit_page import AuditPage
from app.ui.pages.categories_page import CategoriesPage
from app.ui.pages.clients_page import ClientsPage
from app.ui.pages.dashboard_page import DashboardPage
from app.ui.pages.chantiers_page import ChantiersPage
from app.ui.pages.expenses_page import ExpensesPage
from app.ui.pages.orders_page import OrdersPage
from app.ui.pages.pos_page import POSPage
from app.ui.pages.products_page import ProductsPage
from app.ui.pages.accounting_page import AccountingPage
from app.ui.pages.treasury_page import TreasuryPage
from app.ui.pages.reports_page import ReportsPage
from app.ui.pages.settings_page import SettingsPage
from app.ui.pages.stock_page import StockPage
from app.ui.pages.suppliers_page import SuppliersPage
from app.ui.pages.tables_page import TablesPage
from app.ui.pages.users_page import UsersPage
from app.ui.dialogs.global_search_dialog import GlobalSearchDialog
from app.ui.responsive import SIDEBAR_DRAWER, SIDEBAR_FULL, SIDEBAR_ICONS, SIDEBAR_WIDTH_FULL, SIDEBAR_WIDTH_ICONS, LayoutProfile
from app.ui.state import AppState
logger = logging.getLogger(__name__)

def build_nav_items():
    """Navigation selon le produit NexaGes (Gestion App | Maquis Caisse)."""
    from app.i18n import t

    if product_profile.is_maquis():
        from app.services.maquis_nav import build_maquis_nav_items

        return build_maquis_nav_items()
    if product_profile.is_chantiers():
        from app.services.chantiers_nav import build_chantiers_nav_items

        return build_chantiers_nav_items()
    from app.services import field_sales_service

    field_sales = []
    if field_sales_service.enabled():
        from app.ui.pages.field_sales_page import FieldSalesPage

        field_sales = [(t("Tournées"), "🛵", FieldSalesPage, perms.MANAGE_FIELD_SALES)]
    from app.services import proforma_service

    proformas = []
    if proforma_service.enabled():
        from app.ui.pages.proformas_page import ProformasPage

        proformas = [(t("Proformas"), "📄", ProformasPage, perms.MANAGE_PROFORMAS)]
    from app.services import gas_service

    gas = []
    if gas_service.enabled():
        from app.ui.pages.gas_page import GasPage

        gas = [(t("Gaz"), "🔥", GasPage, perms.MANAGE_GAS)]
    from app.services import warehouse_features

    warehouses = []
    if warehouse_features.is_enabled():
        from app.ui.pages.warehouses_page import WarehousesPage

        warehouses = [(t("Entrepôts"), "🏬", WarehousesPage, perms.MANAGE_STOCK)]
    return [
        (t("nav.pos"), "🛒", POSPage, perms.SELL),
        *field_sales,
        *gas,
        *proformas,
        (t("nav.products"), "📦", ProductsPage, perms.VIEW_PRODUCTS),
        (t("nav.stock"), "📥", StockPage, perms.MANAGE_STOCK),
        *warehouses,
        (t("nav.clients"), "👥", ClientsPage, perms.MANAGE_CLIENTS),
        (t("nav.suppliers"), "🚚", SuppliersPage, perms.MANAGE_SUPPLIERS),
        (t("nav.expenses"), "💸", ExpensesPage, perms.MANAGE_EXPENSES),
        (t("nav.reports"), "📈", ReportsPage, perms.VIEW_REPORTS),
        (t("nav.treasury"), "🏦", TreasuryPage, perms.VIEW_PROFITS),
        (t("nav.accounting"), "🧮", AccountingPage, perms.VIEW_PROFITS),
        (t("nav.users"), "🔐", UsersPage, perms.MANAGE_USERS),
        (t("nav.audit"), "📝", AuditPage, perms.VIEW_AUDIT),
        (t("nav.assistant"), "💡", AssistantPage, perms.VIEW_ASSISTANT),
        (t("nav.dashboard"), "📊", DashboardPage, perms.VIEW_DASHBOARD),
        (t("nav.settings"), "⚙️", SettingsPage, perms.MANAGE_SETTINGS),
    ]


def nav_group_of(page_class) -> Optional[str]:
    """Groupe repliable du menu (produit « Gestion App » seulement) ; None : entrée toujours visible."""
    if product_profile.is_maquis() or product_profile.is_chantiers():
        return None
    from app.ui.pages.warehouses_page import WarehousesPage

    groups = {
        ProductsPage: "Catalogue et stock", StockPage: "Catalogue et stock", WarehousesPage: "Catalogue et stock",
        ClientsPage: "Tiers", SuppliersPage: "Tiers",
        ExpensesPage: "Finances", ReportsPage: "Finances", AccountingPage: "Finances", TreasuryPage: "Finances",
        UsersPage: "Administration", AuditPage: "Administration", AssistantPage: "Administration",
    }
    return groups.get(page_class)


NAV_ITEMS: list = []  # calculé au bon moment dans MainWindow.__init__, une fois la base initialisée

class MainWindow(QWidget):

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        global NAV_ITEMS
        NAV_ITEMS = build_nav_items()
        self.setWindowTitle(product_profile.window_title())
        self.setObjectName('MainWindow')
        self.setMinimumSize(640, 480)
        from app.ui.widgets.dialog_fit import available_screen_size
        sw, sh = available_screen_size(self)
        self.resize(max(640, min(sw, 1600)), max(480, min(sh, 900)))
        self._idle_timeout_seconds = 120 * 60
        self._last_activity = time.monotonic()
        self._idle_logging_out = False
        self._drawer_open = False
        self._sidebar_mode = SIDEBAR_FULL
        self._applying_layout = False
        self._viewport_timer = QTimer(self)
        self._viewport_timer.setSingleShot(True)
        self._viewport_timer.setInterval(0)
        self._viewport_timer.timeout.connect(self._publish_viewport)
        self.pages: list[Optional[QWidget]] = []
        self._nav_buttons: list[Optional[QPushButton]] = []
        self._nav_meta: list[tuple[str, str]] = []
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self._topbar = self._build_topbar()
        shell.addWidget(self._topbar)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._body_layout = body
        self._sidebar = self._build_sidebar()
        body.addWidget(self._sidebar)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        shell.addLayout(body, 1)
        self._build_pages()
        self.state.data_changed.connect(self._refresh_current)
        self.state.layout_changed.connect(self._apply_layout)
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(60000)
        self._idle_timer.timeout.connect(self._check_idle_timeout)
        self._idle_timer.timeout.connect(self._refresh_auth_user)
        self._idle_timer.start()
        self._backup_timer = QTimer(self)
        self._backup_timer.setInterval(30 * 60000)
        self._backup_timer.timeout.connect(self._run_periodic_backup)
        self._backup_timer.start()
        # Portail web : synchronisation automatique en arrière-plan toutes les
        # 2 minutes (ne fait rien si le portail n'est pas activé dans Paramètres).
        self._portal_sync_timer = QTimer(self)
        self._portal_sync_timer.setInterval(2 * 60000)
        self._portal_sync_timer.timeout.connect(self._run_periodic_portal_sync)
        self._portal_sync_timer.start()
        QTimer.singleShot(20000, self._run_periodic_portal_sync)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.select_page(0)
        self._viewport_timer.start()
        self._alerts_timer = QTimer(self)
        self._alerts_timer.setInterval(5 * 60000)
        self._alerts_timer.timeout.connect(self._refresh_alert_badge)
        self._alerts_timer.start()
        self.state.data_changed.connect(self._refresh_alert_badge)
        QTimer.singleShot(0, self._refresh_alert_badge)

    def _build_topbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName('TopBar')
        bar.setFixedHeight(48)
        bar.hide()
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 4, 12, 4)
        row.setSpacing(10)
        self._menu_button = QPushButton(t('☰'))
        self._menu_button.setObjectName('TopBarButton')
        self._menu_button.setFixedSize(40, 36)
        self._menu_button.setToolTip(t('Menu'))
        self._menu_button.clicked.connect(self._toggle_drawer)
        row.addWidget(self._menu_button)
        self._topbar_title = QLabel(product_profile.PARENT_NAME)
        self._topbar_title.setObjectName('TopBarTitle')
        row.addWidget(self._topbar_title, 1)
        self._topbar_user = QLabel('')
        self._topbar_user.setObjectName('TopBarMeta')
        row.addWidget(self._topbar_user)
        self._bell_top = QPushButton('')
        self._bell_top.setObjectName('TopBarButton')
        self._bell_top.setFixedHeight(36)
        self._bell_top.clicked.connect(self._open_alerts)
        row.addWidget(self._bell_top)
        return bar

    def _refresh_alert_badge(self) -> None:
        try:
            from app.services import notification_service as ns

            n = ns.count(self.state.can)
        except Exception:  # noqa: BLE001 - une alerte ne doit jamais bloquer l'application
            return
        full = getattr(self, '_bell_full', True)
        self._bell_top.setText(str(n) if n else '')
        self._bell_btn.setText(t('Alertes') + (f' ({n})' if n else '') if full else (str(n) if n else ''))
        if not hasattr(self, '_bell_anim'):
            from app.ui.widgets.bell import BellAnimator

            self._bell_anim = BellAnimator([self._bell_btn, self._bell_top], self)
        self._bell_anim.set_active(n > 0)
        style = 'font-weight: 700; color: #fca5a5;' if n else ''
        self._bell_btn.setStyleSheet(style)
        self._bell_top.setStyleSheet(style)

    def _open_alerts(self) -> None:
        from app.ui.dialogs.alerts_dialog import AlertsDialog

        dialog = AlertsDialog(self, self.state.can)
        dialog.exec()
        self._refresh_alert_badge()
        if dialog.target is not None:
            page_name, ref = dialog.target
            self._select_page_by_class(page_name)
            page = self.stack.currentWidget()
            if ref is not None and hasattr(page, 'select_product'):
                page.select_product(ref)
            elif page_name == 'ClientsPage' and hasattr(page, 'show_unpaid'):
                page.show_unpaid()      # alerte « dette échue » : ouvre l'onglet Dettes

    def _select_page_by_class(self, class_name: str) -> Optional[QWidget]:
        for index, (_label, _icon, page_class, _permission) in enumerate(NAV_ITEMS):
            if page_class.__name__ == class_name:
                return self.select_page(index)
        return None

    def _allowed(self, permission: Optional[str], nav_index: Optional[int] = None) -> bool:
        if permission is None:
            return True
        if not self.state.can(permission):
            return False
        if nav_index is not None and product_profile.is_maquis():
            from app.services.maquis_nav import maquis_nav_visible

            if nav_index < len(NAV_ITEMS):
                return maquis_nav_visible(self.state, NAV_ITEMS[nav_index])
        return True

    def _run_periodic_portal_sync(self) -> None:
        """Synchronisation portail automatique (toutes les 2 min) — ne bloque
        pas l'interface, s'exécute dans un thread séparé."""
        try:
            from app.services import portal_service
            portal_service.sync_in_background()
        except Exception:
            logger.exception("Synchronisation portail automatique : échec au déclenchement.")

    def _run_periodic_backup(self) -> None:
        """Déclenche une sauvegarde automatique si la fréquence est échue."""
        try:
            from app.services import backup_service
            backup_service.run_startup_auto_backup()
        except Exception:
            logger.exception('Échec de la sauvegarde automatique périodique.')
        try:
            from app.services import integrity_service
            found = integrity_service.run_checks()
            if found:
                logger.warning('Contrôle d\'intégrité : %d anomalie(s)\n%s', len(found), integrity_service.summary(found))
        except Exception:
            logger.exception("Contrôle d'intégrité impossible.")

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName('Sidebar')
        sidebar.setFixedWidth(SIDEBAR_WIDTH_FULL)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 18, 14, 18)
        layout.setSpacing(6)
        self._sidebar_layout = layout
        shop = settings_service.get_shop_info()
        title = QLabel(shop.name or product_profile.PARENT_NAME)
        title.setObjectName('SidebarTitle')
        title.setWordWrap(True)
        product_bit = product_profile.product_label()
        subtitle = QLabel(f'{product_bit} · {shop.shop_type or 'Commerce'}')
        subtitle.setObjectName('SidebarSubtitle')
        layout.addWidget(title)
        layout.addWidget(subtitle)
        self._bell_btn = QPushButton(t('Alertes'))
        self._bell_btn.setObjectName('NavButton')
        self._bell_btn.setToolTip(t('Alertes et rappels'))
        self._bell_btn.setAccessibleName(t('Alertes et rappels'))
        self._bell_btn.clicked.connect(self._open_alerts)
        layout.addWidget(self._bell_btn)
        layout.addSpacing(8)
        self._title_label = title
        self._subtitle_label = subtitle
        nav_scroll = QScrollArea()
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.Shape.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_scroll.setStyleSheet('QScrollArea { background: transparent; }')
        nav_host = QWidget()
        nav_host.setObjectName('Sidebar')
        nav_layout = QVBoxLayout(nav_host)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(4)
        self._nav_layout = nav_layout
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._groups: dict[str, dict] = {}
        self._persisted_open_groups = nav_state.get_open_groups()
        self._nav_icons: dict[int, object] = {}
        for index, (label, icon, _page, permission) in enumerate(NAV_ITEMS):
            self._nav_meta.append((label, icon))
            if not self._allowed(permission, nav_index=index):
                self._nav_buttons.append(None)
                continue
            group = nav_group_of(_page)
            if group is not None and group not in self._groups:
                header = QPushButton()
                header.setObjectName('NavGroup')
                header.setCursor(Qt.CursorShape.PointingHandCursor)
                header.clicked.connect(lambda _=False, g=group: self._toggle_group(g))
                nav_layout.addWidget(header)
                self._groups[group] = {'header': header, 'buttons': [], 'open': group in self._persisted_open_groups}
            nav_ic = nav_icon(icon)
            self._nav_icons[index] = nav_ic
            button = QPushButton(label if nav_ic is not None else f'{icon}  {label}')
            if nav_ic is not None:
                button.setIcon(nav_ic)
                button.setIconSize(QSize(20, 20))
            button.setObjectName('NavButton')
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, i=index: self._on_nav_clicked(i))
            nav_layout.addWidget(button)
            if group is not None:
                self._groups[group]['buttons'].append(button)
                button.setProperty('navGroup', group)
            self._nav_group.addButton(button)
            self._nav_buttons.append(button)
        nav_layout.addStretch()
        self._install_nav_shortcuts()
        self._groups_full = True
        self._refresh_groups()
        nav_scroll.setWidget(nav_host)
        layout.addWidget(nav_scroll, 1)
        self._search_btn: Optional[QPushButton] = None
        if self._can_search():
            search_btn = QPushButton(t('🔎  Recherche'))
            search_btn.setObjectName('NavButton')
            search_btn.setToolTip(t('Recherche'))
            search_btn.setAccessibleName(t('Recherche'))
            search_btn.clicked.connect(self._open_search)
            layout.addWidget(search_btn)
            self._search_btn = search_btn
        user = self.state.current_user
        self._user_label = QLabel(f'👤 {user.full_name or user.username}\n{user.role}' if user else '')
        self._user_label.setObjectName('SidebarUser')
        layout.addWidget(self._user_label)
        logout = QPushButton(t('Se déconnecter'))
        logout.setObjectName('NavButton')
        logout.setToolTip(t('Se déconnecter'))
        logout.setAccessibleName(t('Se déconnecter'))
        logout.clicked.connect(self._logout)
        layout.addWidget(logout)
        self._logout_btn = logout
        self._close_cash_btn: Optional[QPushButton] = None
        if self.state.can(perms.SELL):
            close_cash = QPushButton(t('Fermer la caisse'))
            close_cash.setObjectName('NavButton')
            close_cash.setToolTip(t('Fermer la caisse'))
            close_cash.setAccessibleName(t('Fermer la caisse'))
            close_cash.clicked.connect(self._close_cash_session)
            layout.addWidget(close_cash)
            self._close_cash_btn = close_cash
        version = QLabel(f'v{__version__}')
        version.setObjectName('SidebarVersion')
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)
        self._version_label = version
        return sidebar

    def _toggle_group(self, group: str) -> None:
        opening = not self._groups[group]['open']
        self._groups[group]['open'] = opening
        if opening:
            # Accordéon : ouvrir un groupe referme automatiquement les
            # autres (sinon le menu s'allonge indéfiniment sans jamais se
            # refermer tout seul).
            for other, info in self._groups.items():
                if other != group:
                    info['open'] = False
        self._refresh_groups()
        self._save_open_groups()

    def _refresh_groups(self) -> None:
        """Titres de groupe : visibles en menu complet (pages visibles si le groupe est ouvert) ; en menu à icônes, tout est visible."""
        for title, info in self._groups.items():
            header = info['header']
            header.setVisible(self._groups_full)
            header.setText(f"{'▾' if info['open'] else '▸'}  {t(title)}")
            for button in info['buttons']:
                button.setVisible(info['open'] or not self._groups_full)

    def _open_group_of(self, button) -> None:
        group = button.property('navGroup') if button is not None else None
        if group and group in self._groups and not self._groups[group]['open']:
            self._groups[group]['open'] = True
            for other, info in self._groups.items():
                if other != group:
                    info['open'] = False
            self._refresh_groups()
            self._save_open_groups()

    def _save_open_groups(self) -> None:
        nav_state.set_open_groups({g for g, info in self._groups.items() if info['open']})

    def _install_nav_shortcuts(self) -> None:
        """Ctrl+1…9 : aller directement à la n-ième rubrique visible du menu."""
        from PySide6.QtGui import QKeySequence, QShortcut

        self._nav_shortcuts = []
        visible = [i for i, b in enumerate(self._nav_buttons) if b is not None]
        for n, index in enumerate(visible[:9], start=1):
            sc = QShortcut(QKeySequence(f"Ctrl+{n}"), self)
            sc.activated.connect(lambda i=index: self._nav_buttons[i].click())
            self._nav_shortcuts.append(sc)

    def _on_nav_clicked(self, index: int) -> None:
        self.select_page(index)
        if self._sidebar_mode == SIDEBAR_DRAWER:
            self._drawer_open = False
            self._sidebar.hide()

    def _toggle_drawer(self) -> None:
        self._drawer_open = not self._drawer_open
        self._sidebar.setVisible(self._drawer_open)
        if self._drawer_open:
            self._sidebar.setFixedWidth(SIDEBAR_WIDTH_FULL)
            self._set_nav_labels(full=True)

    def _publish_viewport(self) -> None:
        if self._applying_layout:
            return
        self.state.update_viewport(self.width(), self.height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._viewport_timer.start()

    def _apply_layout(self, profile: LayoutProfile) -> None:
        if self._applying_layout:
            return
        self._applying_layout = True
        try:
            mode = profile.sidebar_mode
            self._sidebar_mode = mode
            self.setProperty('widthMode', profile.width_mode)
            self.setProperty('heightMode', profile.height_mode)
            self.setProperty('density', profile.density)
            self.setProperty('sidebarMode', mode)
            if mode == SIDEBAR_DRAWER:
                self._topbar.show()
                shop = settings_service.get_shop_info()
                self._topbar_title.setText(shop.name or product_profile.PARENT_NAME)
                user = self.state.current_user
                if user:
                    self._topbar_user.setText(user.full_name or user.username)
                if not self._drawer_open:
                    self._sidebar.hide()
                else:
                    self._sidebar.show()
                    self._sidebar.setFixedWidth(SIDEBAR_WIDTH_FULL)
                    self._set_nav_labels(full=True)
            elif mode == SIDEBAR_ICONS:
                self._topbar.hide()
                self._drawer_open = False
                self._sidebar.show()
                self._sidebar.setFixedWidth(SIDEBAR_WIDTH_ICONS)
                self._set_nav_labels(full=False)
                margins = 6 if profile.density == 'compact' else 8
                self._sidebar_layout.setContentsMargins(margins, 10, margins, 10)
                for button in self._nav_buttons:
                    if button is not None:
                        button.setFixedHeight(40)
                        button.setFixedWidth(SIDEBAR_WIDTH_ICONS - 12)
                        button.setStyleSheet('')
                for extra in (self._search_btn, self._bell_btn, self._logout_btn, self._close_cash_btn):
                    if extra is not None:
                        extra.setFixedHeight(40)
                        extra.setFixedWidth(SIDEBAR_WIDTH_ICONS - 12)
                        extra.setStyleSheet('')
            else:
                self._topbar.hide()
                self._drawer_open = False
                self._sidebar.show()
                self._sidebar.setFixedWidth(SIDEBAR_WIDTH_FULL)
                self._set_nav_labels(full=True)
                self._sidebar_layout.setContentsMargins(14, 18, 14, 18)
                for button in self._nav_buttons:
                    if button is not None:
                        button.setMinimumWidth(0)
                        button.setMaximumWidth(16777215)
                        button.setFixedHeight(40)
                        button.setStyleSheet('')
                for extra in (self._search_btn, self._bell_btn, self._logout_btn, self._close_cash_btn):
                    if extra is not None:
                        extra.setMinimumWidth(0)
                        extra.setMaximumWidth(16777215)
                        extra.setStyleSheet('')
            self.style().unpolish(self)
            self.style().polish(self)
            if profile.is_short and mode != SIDEBAR_DRAWER:
                self._sidebar_layout.setSpacing(4)
        finally:
            self._applying_layout = False

    def _set_nav_labels(self, *, full: bool) -> None:
        self._groups_full = full
        self._refresh_groups()
        self._title_label.setVisible(full)
        self._subtitle_label.setVisible(full)
        self._user_label.setVisible(full)
        self._version_label.setVisible(full)
        for index, button in enumerate(self._nav_buttons):
            if button is None:
                continue
            label, icon = self._nav_meta[index]
            has_icon = self._nav_icons.get(index) is not None
            if full:
                button.setText(label if has_icon else f'{icon}  {label}')
            else:
                button.setText('' if has_icon else icon)
            button.setToolTip(label)
        if self._search_btn is not None:
            if full:
                self._search_btn.setText('🔎  Recherche')
            else:
                self._search_btn.setText('🔎')
                self._search_btn.setToolTip(t('Recherche'))
        if full:
            self._logout_btn.setText('Se déconnecter')
        else:
            self._logout_btn.setText('🚪')
            self._logout_btn.setToolTip(t('Se déconnecter'))
        self._bell_full = full
        if hasattr(self, '_bell_top'):
            self._refresh_alert_badge()
        if self._close_cash_btn is not None:
            if full:
                self._close_cash_btn.setText('Fermer la caisse')
            else:
                self._close_cash_btn.setText('🧾')
                self._close_cash_btn.setToolTip(t('Fermer la caisse'))

    def _build_pages(self) -> None:
        for index, (label, _icon, page_class, permission) in enumerate(NAV_ITEMS):
            if not self._allowed(permission, nav_index=index):
                self.pages.append(None)
                continue
            page = page_class(self.state)
            plainify(page)
            self.pages.append(page)
            self.stack.addWidget(page)
            if product_profile.is_maquis() and hasattr(page, "set_order_opener"):
                page.set_order_opener(self.open_maquis_order)
        self._maquis_order_detail = None
        if product_profile.is_maquis():
            from app.ui.pages.order_detail_page import OrderDetailPage

            self._maquis_order_detail = OrderDetailPage(self.state)
            self._maquis_order_detail.set_back_handler(self._close_maquis_order)
            self.stack.addWidget(self._maquis_order_detail)

    def select_page(self, index: int, refresh_auth: bool=True) -> Optional[QWidget]:
        if refresh_auth and (not self._refresh_auth_user()):
            return None
        if index >= len(NAV_ITEMS):
            return None
        if not self._allowed(NAV_ITEMS[index][3], nav_index=index):
            return None
        page = self.pages[index] if index < len(self.pages) else None
        if page is None:
            return None
        self.stack.setCurrentWidget(page)
        button = self._nav_buttons[index]
        if button is not None:
            button.setChecked(True)
            self._open_group_of(button)
        label = NAV_ITEMS[index][0]
        self._topbar_title.setText(label)
        if hasattr(page, 'refresh'):
            page.refresh()
        return page

    def open_maquis_order(self, order_id: int) -> None:
        if self._maquis_order_detail is None:
            return
        self._maquis_order_detail.load(order_id)
        self.stack.setCurrentWidget(self._maquis_order_detail)

    def _close_maquis_order(self) -> None:
        self._select_page_by_label("Commandes")

    def _select_page_by_label(self, label: str) -> Optional[QWidget]:
        for index, (item_label, _icon, _page, _permission) in enumerate(NAV_ITEMS):
            if item_label == label:
                return self.select_page(index)
        return None

    def _refresh_current(self) -> None:
        if not self._refresh_auth_user():
            return
        current = self.stack.currentWidget()
        if current and hasattr(current, 'refresh'):
            current.refresh()
        shop = settings_service.get_shop_info()
        self._title_label.setText(shop.name or product_profile.PARENT_NAME)
        self._subtitle_label.setText(f'{product_profile.product_label()} · {shop.shop_type or 'Commerce'}')
        if self._topbar.isVisible():
            self._topbar_title.setText(shop.name or product_profile.PARENT_NAME)

    def _open_search(self) -> None:
        if not self._can_search():
            return
        dialog = GlobalSearchDialog(self)
        if dialog.exec() and dialog.selected_hit is not None:
            self._navigate_search_hit(dialog.selected_hit)

    def _navigate_search_hit(self, hit) -> None:
        page_label_by_kind = {'client': 'Clients', 'dette': 'Clients', 'produit': 'Produits', 'facture': 'Rapports', 'fournisseur': 'Fournisseurs'}
        page = self._select_page_by_label(page_label_by_kind.get(hit.kind, ''))
        if page is None:
            return
        selector_by_kind = {'client': 'select_client', 'produit': 'select_product', 'facture': 'select_sale', 'fournisseur': 'select_supplier'}
        selector_name = selector_by_kind.get(hit.kind)
        selector = getattr(page, selector_name, None) if selector_name else None
        if selector:
            selector(hit.entity_id)

    def _can_search(self) -> bool:
        return any((self.state.can(permission) for permission in (perms.VIEW_REPORTS, perms.VIEW_PRODUCTS, perms.MANAGE_PRODUCTS, perms.MANAGE_CLIENTS, perms.MANAGE_SUPPLIERS)))

    def _refresh_auth_user(self) -> bool:
        """Recharge l'utilisateur courant et invalide les accès retirés."""
        if self._idle_logging_out:
            return False
        had_user = self.state.current_user is not None
        user = self.state.auth.refresh_current_user()
        if had_user and user is None:
            self._idle_logging_out = True
            self._logout()
            return False
        if user and hasattr(self, '_user_label'):
            self._user_label.setText(f'👤 {user.full_name or user.username}\n{user.role}')
            if hasattr(self, '_topbar_user'):
                self._topbar_user.setText(user.full_name or user.username)
        for index, button in enumerate(self._nav_buttons):
            if button is not None:
                button.setEnabled(self._allowed(NAV_ITEMS[index][3]))
        current = self.stack.currentWidget()
        current_index = next((i for i, page in enumerate(self.pages) if page is current), None)
        if current_index is not None and (not self._allowed(NAV_ITEMS[current_index][3])):
            for index, page in enumerate(self.pages):
                if page is not None and self._allowed(NAV_ITEMS[index][3]):
                    self.select_page(index, refresh_auth=False)
                    break
        return True

    def eventFilter(self, obj, event) -> bool:
        if event.type() in {QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel, QEvent.Type.TouchBegin}:
            self._last_activity = time.monotonic()
        return super().eventFilter(obj, event)

    def _check_idle_timeout(self) -> None:
        if self._idle_logging_out or not self.state.current_user:
            return
        if time.monotonic() - self._last_activity >= self._idle_timeout_seconds:
            self._idle_logging_out = True
            self._logout()

    def _logout(self) -> None:
        if self.state.can(perms.SELL) and self.state.current_user:
            from app.services.cash_session_service import CashSessionService
            from app.ui.dialogs.cash_session_dialog import close_cash_session_flow
            if CashSessionService.get_open(self.state.current_user.id):
                if not close_cash_session_flow(self, self.state):
                    self._idle_logging_out = False
                    return
        self.state.auth.logout()
        self.close()
        from app.ui.app import restart_login
        restart_login()

    def _close_cash_session(self) -> None:
        from app.ui.dialogs.cash_session_dialog import close_cash_session_flow
        close_cash_session_flow(self, self.state)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._viewport_timer.start()
        if not getattr(self, '_cash_session_prompted', False):
            self._cash_session_prompted = True
            QTimer.singleShot(50, self._ensure_cash_session)

    def _windowed_size(self) -> None:
        """Repasse en fenêtre à ~90 % de l'écran disponible."""
        from app.ui.widgets.dialog_fit import available_screen_size
        sw, sh = available_screen_size(self)
        self.resize(max(800, int(sw * 0.9)), max(560, int(sh * 0.9)))

    def _ensure_cash_session(self) -> None:
        if not self.state.can(perms.SELL) or not self.state.current_user:
            return
        from app.ui.dialogs.cash_session_dialog import ensure_cash_session_open
        if not ensure_cash_session_open(self, self.state):
            self._idle_logging_out = True
            self.state.auth.logout()
            self.close()
            from app.ui.app import restart_login
            restart_login()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_F11:
            if self.isFullScreen():
                self.showNormal()
                self._windowed_size()
            else:
                self.showFullScreen()
            self._viewport_timer.start()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()
            self._windowed_size()
            self._viewport_timer.start()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self._idle_timer.stop()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().closeEvent(event)

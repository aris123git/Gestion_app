"""Orchestration de l'interface : thème, produit, activation, connexion, fenêtre.

Gère aussi le cycle de connexion/déconnexion (retour à l'écran de login sans
quitter l'application).
"""

from __future__ import annotations

import logging
from typing import Optional

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from app import config
from app.database.connection import init_database
from app.database.seed import seed_all
from app.services import activation_service, backup_service, product_profile
from app.startup_log import install_startup_excepthook, write_startup_error
from app.ui.activation_dialog import ActivationDialog
from app.ui.login_dialog import LoginDialog

try:
    from app.ui.main_window import MainWindow
except ModuleNotFoundError as exc:  # pragma: no cover - garde bundle incomplet
    raise ModuleNotFoundError(
        "Module app.ui.main_window introuvable dans cet EXE. "
        "Téléchargez l'artefact CI GestionCommerciale-Windows "
        "(GestionCommerciale.exe) et ajoutez une exclusion antivirus "
        "sur le fichier si besoin."
    ) from exc
from app.ui.product_choice_dialog import ProductChoiceDialog
from app.ui.setup_wizard import SetupWizard
from app.ui.state import AppState
from app.ui.theme import apply_theme

logger = logging.getLogger(__name__)

_controller: Optional["AppController"] = None
_instance_lock_file = None  # référence gardée ouverte le temps du process (verrou OS).


def _acquire_single_instance_lock() -> bool:
    """Empêche deux lancements simultanés d'écrire sur la même base SQLite.

    Deux process créant tous les deux une base toute neuve en même temps
    peuvent se marcher dessus pendant ``create_all`` (« table X already
    exists ») : le verrou de fichier (relâché automatiquement par l'OS même
    en cas de plantage) évite la course. Renvoie ``False`` si une autre
    instance tient déjà le verrou.
    """
    import sys

    global _instance_lock_file

    lock_path = config.DATA_DIR / "instance.lock"
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+")
        if sys.platform.startswith("win"):
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            handle.close()
        except Exception:
            pass
        return False
    _instance_lock_file = handle  # noqa: F841 - garde la référence (et donc le verrou) en vie.
    return True


class AppController:
    """Contrôleur de haut niveau du cycle de vie de l'interface."""

    def __init__(self, app: QApplication):
        self.app = app
        self.state = AppState()
        self.window: Optional[MainWindow] = None
        self.state.theme_changed.connect(self._on_theme_changed)
        apply_theme(self.app, self.state.dark)

    def _on_theme_changed(self, dark: bool) -> None:
        apply_theme(self.app, dark)

    def ensure_product_chosen(self) -> bool:
        """Sur nouvel ordinateur : choix Gestion App / Maquis Caisse."""
        if product_profile.is_product_chosen():
            return True
        # Migration : déjà activé (fichier activation.dat) sans profil → Gestion App.
        from app.services.activation_service import ACTIVATION_FILE

        if ACTIVATION_FILE.exists():
            product_profile.set_product(product_profile.PRODUCT_GESTION)
            return True
        dialog = ProductChoiceDialog()
        dialog.exec()
        ok = bool(dialog.selected)
        dialog.deleteLater()
        if ok:
            apply_theme(self.app, self.state.dark)
        self.app.processEvents()
        return ok

    def ensure_activated(self) -> bool:
        """Affiche l'activation au premier démarrage. Retourne True si activé."""
        if activation_service.is_activated():
            return True
        dialog = ActivationDialog()
        dialog.exec()
        if dialog.activated:
            dialog.deleteLater()
            self.app.processEvents()
            return True
        return False

    def run_first_start_if_needed(self) -> bool:
        from app.services import settings_service

        if not settings_service.is_configured():
            wizard = SetupWizard()
            wizard.exec()
            wizard.deleteLater()
            self.app.processEvents()
            return settings_service.is_configured()
        return True

    def show_login(self) -> bool:
        from app.services import device_login
        info = device_login.get_device_login()
        if info:
            from app.ui.quick_login_dialog import QuickLoginDialog
            quick = QuickLoginDialog(self.state, info)
            if quick.exec():
                return True
            if not quick.use_password:
                return False
        dialog = LoginDialog(self.state)
        return bool(dialog.exec())

    def show_main(self) -> None:
        if product_profile.is_maquis():
            try:
                from app.services import catalog_features
                from app.services.table_service import TableService

                catalog_features.ensure_maquis_tablet_defaults()
                TableService.ensure_defaults()
            except Exception:
                logger.exception("Initialisation tables Maquis impossible")
        self.window = MainWindow(self.state)
        self.window.showMaximized()
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, self.window._publish_viewport)

    def restart_login(self) -> None:
        if self.show_login():
            self.show_main()
        else:
            self.app.quit()


def restart_login() -> None:
    if _controller is not None:
        _controller.restart_login()


def run() -> int:
    """Démarre l'application complète et retourne le code de sortie."""
    global _controller

    install_startup_excepthook()

    if not _acquire_single_instance_lock():
        app = QApplication.instance() or QApplication([])
        from PySide6.QtWidgets import QMessageBox

        from app.i18n import t

        QMessageBox.warning(
            None,
            product_profile.PARENT_NAME,
            t(
                "Une autre fenêtre de NexaGes est déjà ouverte sur ce poste.\n"
                "Fermez-la avant d'en relancer une nouvelle (deux instances en "
                "même temps peuvent corrompre les données)."
            ),
        )
        return 0

    try:
        init_database()
        seed_all()
        try:
            backup_service.run_startup_auto_backup()
        except Exception:
            logger.exception("Échec de la sauvegarde automatique au démarrage.")

        # Charge la langue UI (fr / en / zh) avant de construire les écrans.
        from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

        from app.i18n import LANG_EN, LANG_ZH, get_language

        lang = get_language()
        if lang == LANG_ZH:
            QLocale.setDefault(
                QLocale(QLocale.Language.Chinese, QLocale.Country.China)
            )
        elif lang == LANG_EN:
            QLocale.setDefault(
                QLocale(QLocale.Language.English, QLocale.Country.UnitedStates)
            )
        else:
            QLocale.setDefault(
                QLocale(QLocale.Language.French, QLocale.Country.France)
            )

        # Échelle proportionnelle de toute l'interface (avant QApplication).
        from app.ui.scaling import apply_ui_scale

        apply_ui_scale()

        app = QApplication.instance() or QApplication([])
        app.setApplicationName(product_profile.PARENT_NAME)
        app.setOrganizationName(product_profile.PARENT_VENDOR)

        icon_path = config.ASSETS_DIR / "icon.ico"
        if icon_path.is_file():
            app.setWindowIcon(QIcon(str(icon_path)))

        # Boutons système Qt (Oui / Non…) dans la langue choisie si disponible.
        qt_translator = QTranslator(app)
        translations_path = QLibraryInfo.path(
            QLibraryInfo.LibraryPath.TranslationsPath
        )
        if qt_translator.load(QLocale(), "qtbase", "_", translations_path):
            app.installTranslator(qt_translator)

        _controller = AppController(app)
        _controller._qt_translator = qt_translator

        # 1) Nouveau PC → choix produit  2) Activation  3) Commerce  4) Login
        if not _controller.ensure_product_chosen():
            return 0
        if not _controller.ensure_activated():
            return 0
        if not _controller.run_first_start_if_needed():
            return 0
        if not _controller.show_login():
            return 0

        _controller.show_main()
        return app.exec()
    except Exception as exc:
        write_startup_error(exc, note="Échec fatal au démarrage de NexaGes.")
        logger.exception("Échec fatal au démarrage.")
        raise

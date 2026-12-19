"""Bascule « vente en gros » (prix de gros optionnel par produit + onglet
Gros / Détail à la caisse). Désactivée par défaut : rien ne change pour les
commerces qui ne vendent qu'au détail. Même schéma que
``app.services.warehouse_features``."""

from __future__ import annotations

from app.services import settings_service

SETTING_WHOLESALE = "wholesale_enabled"


def is_enabled() -> bool:
    return settings_service.get_setting(SETTING_WHOLESALE, "0") == "1"


def set_enabled(enabled: bool) -> None:
    settings_service.set_setting(SETTING_WHOLESALE, "1" if enabled else "0")

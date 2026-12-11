"""Bascule « multi-entrepôt » (plusieurs lieux de stockage pour un même
commerce). Désactivée par défaut : rien ne change pour les commerces à un
seul lieu. Même schéma que ``app.services.catalog_features``."""

from __future__ import annotations

from app.services import settings_service

SETTING_MULTI_WAREHOUSE = "multi_warehouse_enabled"


def is_enabled() -> bool:
    return settings_service.get_setting(SETTING_MULTI_WAREHOUSE, "0") == "1"


def set_enabled(enabled: bool) -> None:
    settings_service.set_setting(SETTING_MULTI_WAREHOUSE, "1" if enabled else "0")

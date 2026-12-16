"""Stockage Supabase (Postgres) pour le portail web NexaPOS.

Remplace les fichiers JSON locaux (``portal/data/*.json``) quand le portail
est déployé en ligne : chaque boutique garde sa base SQLite locale (hors
ligne, inchangé) mais la synchronisation alimente désormais des tables
Supabase partagées, consultables depuis n'importe où par le propriétaire.

Activé automatiquement dès que les variables d'environnement
``SUPABASE_URL`` et ``SUPABASE_SERVICE_KEY`` sont définies (clé
``service_role``, jamais la clé publique ``anon`` : les tables ont RLS
activé sans policy, donc seule ``service_role`` peut lire/écrire — voir le
script SQL fourni). Sans ces variables, le portail continue d'utiliser les
fichiers JSON locaux (``portal/__main__.py``), inchangé.

Les tables attendues (créées via le script SQL Supabase fourni par
l'utilisateur) : ``portal_bureau``, ``portal_enterprises``, ``portal_sales``,
``portal_debts``, ``portal_products`` + la fonction
``portal_replace_snapshot(p_enterprise_id, p_snapshot)``.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Optional

BUREAU_PASSWORD_ENV = "NEXAPOS_PORTAL_BUREAU_PASSWORD"


def _supabase_url() -> str:
    return (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")


def _supabase_key() -> str:
    return (os.environ.get("SUPABASE_SERVICE_KEY") or "").strip()


def is_configured() -> bool:
    """Vrai si le portail doit utiliser Supabase plutôt que les fichiers JSON."""
    return bool(_supabase_url() and _supabase_key())


def _hash_key(value: str) -> str:
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def _rest(
    method: str,
    path: str,
    *,
    params: Optional[dict[str, str]] = None,
    body: Any = None,
    prefer: str = "",
    timeout: float = 15.0,
) -> Any:
    """Appel REST (PostgREST) à Supabase. Lève RuntimeError en cas d'échec."""
    base = _supabase_url()
    key = _supabase_key()
    if not base or not key:
        raise RuntimeError(
            "Supabase non configuré (SUPABASE_URL / SUPABASE_SERVICE_KEY manquants)."
        )
    url = f"{base}/rest/v1/{path.lstrip('/')}"
    if params:
        query = "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{url}?{query}"
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    data = (
        json.dumps(body, ensure_ascii=False).encode("utf-8")
        if body is not None
        else None
    )
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(
            f"Supabase {method} {path} : HTTP {exc.code} — {detail[:300]}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Supabase injoignable : {exc.reason}") from exc


def bureau_ensure() -> dict:
    """Retourne (en la créant si besoin) la ligne du mot de passe bureau."""
    rows = _rest(
        "GET",
        "portal_bureau",
        params={"id": "eq.1", "select": "password_hash,created_at"},
    )
    if rows:
        return dict(rows[0])
    password = os.environ.get(BUREAU_PASSWORD_ENV) or secrets.token_urlsafe(10)
    row = {
        "id": 1,
        "password_hash": _hash_key(password),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _rest(
        "POST",
        "portal_bureau",
        body=row,
        prefer="resolution=merge-duplicates,return=minimal",
    )
    print(f"Clé bureau portail (à conserver) : {password}", flush=True)
    return {**row, "password_plain_once": password}


def bureau_check(password: str) -> bool:
    data = bureau_ensure()
    return _hash_key(password) == data.get("password_hash")


def _fetch_rows(table: str, eid: str, order: str = "") -> list[dict]:
    params = {"enterprise_id": f"eq.{eid}", "select": "*"}
    if order:
        params["order"] = order
    return _rest("GET", table, params=params) or []


def load_enterprise(eid: str) -> Optional[dict]:
    """Reconstruit le même format de dict que l'ancien stockage JSON."""
    rows = _rest(
        "GET",
        "portal_enterprises",
        params={"enterprise_id": f"eq.{eid}", "select": "*"},
    )
    if not rows:
        return None
    ent = rows[0]
    sales = _fetch_rows("portal_sales", eid, order="sale_date.desc")
    debts = _fetch_rows("portal_debts", eid, order="debt_date.desc")
    products = _fetch_rows("portal_products", eid, order="name.asc")
    snapshot = {
        "shop": ent.get("shop_info") or {},
        "metrics": ent.get("metrics") or {},
        "sales": [
            {
                "ticket": s.get("ticket") or "",
                "date": s.get("sale_date") or "",
                "cashier": s.get("cashier") or "",
                "client": s.get("client") or "",
                "payment": s.get("payment") or "",
                "total": s.get("total") or 0,
                "profit": s.get("profit") or 0,
                "status": s.get("status") or "",
            }
            for s in sales
        ],
        "debts": [
            {
                "date": d.get("debt_date") or "",
                "client": d.get("client") or "",
                "phone": d.get("phone") or "",
                "initial": d.get("amount_initial") or 0,
                "remaining": d.get("amount_remaining") or 0,
                "due_date": d.get("due_date") or "",
                "status": d.get("status") or "",
                "ticket": d.get("ticket") or "",
                "note": d.get("note") or "",
            }
            for d in debts
        ],
        "products": [
            {
                "name": p.get("name") or "",
                "category": p.get("category") or "",
                "barcode": p.get("barcode") or "",
                "sale_price": p.get("sale_price") or 0,
                "quantity": p.get("quantity") or 0,
                "min_stock": p.get("min_stock") or 0,
                "unit": p.get("unit") or "",
            }
            for p in products
        ],
        "generated_at": ent.get("generated_at") or "",
    }
    return {
        "enterprise_id": eid,
        "api_key_hash": ent.get("api_key_hash") or "",
        "shop_name": ent.get("shop_name") or "",
        "owner_email": ent.get("owner_email") or "",
        "currency": ent.get("currency") or "FCFA",
        "shop_type": ent.get("shop_type") or "",
        "associated_at": ent.get("associated_at") or "",
        "synced_at": ent.get("synced_at") or "",
        "snapshot": snapshot,
    }


def list_enterprises() -> list[dict]:
    """Version allégée (sans ventes/dettes/stock détaillés) pour le mode bureau."""
    rows = (
        _rest(
            "GET",
            "portal_enterprises",
            params={"select": "*", "order": "shop_name.asc"},
        )
        or []
    )
    result = []
    for ent in rows:
        result.append(
            {
                "enterprise_id": ent.get("enterprise_id") or "",
                "shop_name": ent.get("shop_name") or "",
                "synced_at": ent.get("synced_at") or "",
                "currency": ent.get("currency") or "FCFA",
                "snapshot": {
                    "shop": ent.get("shop_info") or {},
                    "metrics": ent.get("metrics") or {},
                },
            }
        )
    return result


def associate_enterprise(
    eid: str,
    api_key: str,
    *,
    shop_name: str,
    owner_email: str,
    currency: str,
    shop_type: str,
) -> dict:
    body = {
        "enterprise_id": eid,
        "api_key_hash": _hash_key(api_key),
        "shop_name": shop_name or "",
        "owner_email": owner_email or "",
        "currency": currency or "FCFA",
        "shop_type": shop_type or "",
        "associated_at": datetime.now(timezone.utc).isoformat(),
    }
    _rest(
        "POST",
        "portal_enterprises",
        body=body,
        prefer="resolution=merge-duplicates,return=minimal",
    )
    return body


def check_api_key(eid: str, api_key: str) -> bool:
    rows = _rest(
        "GET",
        "portal_enterprises",
        params={"enterprise_id": f"eq.{eid}", "select": "api_key_hash"},
    )
    if not rows:
        return False
    return rows[0].get("api_key_hash") == _hash_key(api_key)


def sync_snapshot(eid: str, snapshot: dict) -> str:
    """Remplace atomiquement le snapshot d'un magasin (fonction SQL fournie)."""
    _rest(
        "POST",
        "rpc/portal_replace_snapshot",
        body={"p_enterprise_id": eid, "p_snapshot": snapshot},
    )
    return datetime.now(timezone.utc).isoformat()

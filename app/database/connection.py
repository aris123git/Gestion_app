"""Connexion et session SQLAlchemy vers la base SQLite locale.

Le moteur est configuré pour de bonnes performances hors ligne :
- ``WAL`` (journalisation en écriture anticipée) pour la concurrence lecture/écriture ;
- ``foreign_keys=ON`` pour l'intégrité référentielle ;
- un cache mémoire élargi.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app import config


class Base(DeclarativeBase):
    """Classe de base déclarative pour tous les modèles ORM."""


config.ensure_directories()

engine: Engine = create_engine(
    config.database_url(),
    echo=False,
    future=True,
    connect_args={"check_same_thread": False},
)

SessionFactory = sessionmaker(bind=engine, expire_on_commit=False, future=True)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):
    """Active les optimisations SQLite à chaque nouvelle connexion."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA cache_size=-16000")
    cursor.close()


def get_session() -> Session:
    """Retourne une nouvelle session (à fermer par l'appelant)."""
    return SessionFactory()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Fournit une session transactionnelle (commit/rollback automatique)."""
    session = SessionFactory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_database() -> None:
    """Crée toutes les tables si elles n'existent pas encore."""
    # Import tardif pour enregistrer les modèles sur ``Base.metadata``.
    from app import models  # noqa: F401

    config.ensure_directories()
    _backup_before_migration()
    try:
        Base.metadata.create_all(engine)
    except OperationalError as exc:
        # Deux lancements de l'app au même instant sur une base toute neuve
        # peuvent se chevaucher pendant la création des tables (la vérification
        # « la table existe déjà ? » et la création ne sont pas atomiques entre
        # deux process) : si l'autre process a bien créé les tables, on continue.
        if "already exists" not in str(exc).lower():
            raise
    _migrate_schema()
    _backfill_client_debts()
    _backfill_stock_locations()
    _set_schema_version(SCHEMA_VERSION)


# Version du schéma : à incrémenter à chaque ajout de colonne dans ``_migrate_schema``.
SCHEMA_VERSION = 15
_PRE_MIGRATION_KEEP = 3


def get_schema_version() -> int:
    """Version du schéma enregistrée dans la base (PRAGMA user_version)."""
    with engine.connect() as conn:
        return int(conn.execute(text("PRAGMA user_version")).scalar() or 0)


def _set_schema_version(version: int) -> None:
    with engine.begin() as conn:
        conn.execute(text(f"PRAGMA user_version = {int(version)}"))


def _backup_before_migration() -> None:
    """Copie la base existante avant de la migrer (si sa version est plus ancienne).

    La copie (``pre_migration_vN_<date>.db``) est placée dans le dossier des
    sauvegardes ; seules les plus récentes sont conservées.
    """
    import sqlite3
    from datetime import datetime

    db_file = config.DATABASE_FILE
    if not db_file.exists() or db_file.stat().st_size == 0:
        return
    try:
        current = get_schema_version()
        if current >= SCHEMA_VERSION:
            return
        config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        target = config.BACKUP_DIR / f"pre_migration_v{current}_{datetime.now():%Y%m%d_%H%M%S}.db"
        src = sqlite3.connect(str(db_file))
        try:
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        for old in sorted(config.BACKUP_DIR.glob("pre_migration_v*.db"), key=lambda f: f.stat().st_mtime, reverse=True)[_PRE_MIGRATION_KEEP:]:
            old.unlink(missing_ok=True)
    except Exception:
        import logging

        logging.getLogger(__name__).warning("Sauvegarde avant migration impossible.", exc_info=True)


def _table_exists(conn, table: str) -> bool:
    row = conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name=:t"),
        {"t": table},
    ).fetchone()
    return row is not None


def _existing_columns(conn, table: str) -> set[str]:
    return {
        row[1]
        for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    }


def _migrate_schema() -> None:
    """Ajoute les colonnes manquantes (idempotent, sans perte de données)."""
    alterations = {
        "proformas": {"sale_id": "INTEGER"},
        "gas_movements": {"trip_id": "INTEGER"},
        "stock_movements": {
            "comment": "TEXT DEFAULT ''",
            "invoice_number": "VARCHAR(80) DEFAULT ''",
            "supplier_id": "INTEGER",
            "team_name": "VARCHAR(120) DEFAULT ''",
        },
        "clients": {
            "phone2": "VARCHAR(80) DEFAULT ''",
            "ifu": "VARCHAR(80) DEFAULT ''",
            "rccm": "VARCHAR(120) DEFAULT ''",
            "regime": "VARCHAR(120) DEFAULT ''",
            "division": "VARCHAR(120) DEFAULT ''",
            "last_visit": "VARCHAR(40) DEFAULT ''",
            "purchase_count": "INTEGER DEFAULT 0",
            "no_marketing": "BOOLEAN DEFAULT 0",
        },
        "products": {
            "supplier_id": "INTEGER",
            "is_active": "BOOLEAN DEFAULT 1",
            "free_amount_sale": "BOOLEAN DEFAULT 0",
            "pack_content": "NUMERIC(14, 3) DEFAULT 0",
            "image_path": "VARCHAR(500) DEFAULT ''",
            "tax_rate": "NUMERIC(6, 3) DEFAULT 0",
            "sell_without_stock": "BOOLEAN DEFAULT 0",
            "accessories_json": "TEXT DEFAULT ''",
            "wholesale_price": "NUMERIC(14, 3) DEFAULT 0",
        },
        "sale_items": {
            "tax_rate": "NUMERIC(6, 3) DEFAULT 0",
            "location_id": "INTEGER",
        },
        "purchases": {
            "status": "VARCHAR(20) DEFAULT 'completed'",
        },
        "purchase_items": {
            "location_id": "INTEGER",
        },
        "sales": {
            "status": "VARCHAR(20) DEFAULT 'completed'",
            "cancel_reason": "VARCHAR(500) DEFAULT ''",
            "invoice_number": "VARCHAR(20) DEFAULT ''",
            "pickup_number": "VARCHAR(20) DEFAULT ''",
            "delivery_number": "VARCHAR(20) DEFAULT ''",
            "bon_number": "VARCHAR(20) DEFAULT ''",
            "driver_name": "VARCHAR(120) DEFAULT ''",
            "truck_ref": "VARCHAR(60) DEFAULT ''",
        },
        "debts": {
            "due_date": "DATE",
            "status": "VARCHAR(40) DEFAULT 'en_cours'",
            "created_by": "INTEGER",
        },
        "supplier_debts": {
            "due_date": "DATE",
            "status": "VARCHAR(40) DEFAULT 'en_cours'",
        },
        "open_orders": {
            "waitress_id": "INTEGER",
            "waitress_name": "VARCHAR(150) DEFAULT ''",
            "table_label": "VARCHAR(120) DEFAULT ''",
            "paid_amount": "NUMERIC(14, 2) DEFAULT 0",
            "sale_id": "INTEGER",
        },
        "users": {
            "is_waitress": "BOOLEAN DEFAULT 0",
            "commission_rate": "NUMERIC(6, 3) DEFAULT 0",
        },
        "pickups": {
            "loss_bearer": "VARCHAR(20) DEFAULT ''",
            "tax_rate": "NUMERIC(6, 3) DEFAULT 0",
            "tax_label": "VARCHAR(30) DEFAULT ''",
            "driver": "VARCHAR(120) DEFAULT ''",
            "truck": "VARCHAR(60) DEFAULT ''",
            "reference": "VARCHAR(80) DEFAULT ''",
        },
        "pickup_items": {
            "billed_loss": "NUMERIC(14, 3) DEFAULT 0",
        },
        "expenses": {
            "purchase_id": "INTEGER",
        },
    }
    with engine.begin() as conn:
        for table, columns in alterations.items():
            if not _table_exists(conn, table):
                continue
            existing = _existing_columns(conn, table)
            for name, definition in columns.items():
                if name not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
                    )
    _ensure_unique_numbers()


def _ensure_unique_numbers() -> None:
    """Index uniques (partiels) : deux ventes ne peuvent pas partager un même numéro."""
    import logging

    for column in ("invoice_number", "pickup_number", "delivery_number"):
        try:
            with engine.begin() as conn:
                if not _table_exists(conn, "sales") or column not in _existing_columns(conn, "sales"):
                    continue
                conn.execute(text(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS ux_sales_{column} ON sales({column}) WHERE {column} <> ''"
                ))
        except Exception:
            logging.getLogger(__name__).warning("Index unique %s non créé (doublons existants ?).", column, exc_info=True)


def _backfill_client_debts() -> None:
    """Crée une dette d'ouverture pour les soldes ``Client.debt`` sans ledger.

    Idempotent : ne crée rien si le client a déjà au moins une dette, ou si
    le solde est nul.
    """
    from sqlalchemy import func, select

    from app.models.client import Client
    from app.models.debt import ACTIVE_DEBT_STATUSES, STATUS_OPEN, Debt
    from app.services.debt_service import DebtService

    with session_scope() as session:
        if not _table_exists(session.connection(), "debts"):
            return
        clients = list(session.scalars(select(Client)).all())
        for client in clients:
            balance = float(client.debt or 0)
            existing = session.scalar(
                select(func.count()).select_from(Debt).where(Debt.client_id == client.id)
            )
            if balance > 0 and not existing:
                session.add(
                    Debt(
                        client_id=client.id,
                        sale_id=None,
                        amount_initial=balance,
                        amount_remaining=balance,
                        status=STATUS_OPEN,
                        note="Solde repris à la migration (Sprint 1)",
                    )
                )
                session.flush()
            ledger_balance = session.scalar(
                select(func.coalesce(func.sum(Debt.amount_remaining), 0)).where(
                    Debt.client_id == client.id,
                    Debt.status.in_(ACTIVE_DEBT_STATUSES),
                )
            )
            if abs(float(ledger_balance or 0) - float(client.debt or 0)) >= 0.01:
                DebtService.sync_client_debt_cache(session, client.id)


def _backfill_stock_locations() -> None:
    """Crée le lieu de stockage par défaut et aligne son stock sur
    ``Product.quantity`` (multi-entrepôt, fonctionnalité optionnelle —
    désactivée par défaut, voir ``app.services.warehouse_features``).

    Idempotent : ne touche pas aux produits qui ont déjà une ligne de stock
    pour le lieu par défaut.
    """
    from sqlalchemy import select

    from app.models.product import Product
    from app.models.warehouse import DEFAULT_LOCATION_NAME, ProductStock, StockLocation

    with session_scope() as session:
        if not _table_exists(session.connection(), "stock_locations") or not _table_exists(
            session.connection(), "product_stocks"
        ):
            return
        default_location = session.scalars(
            select(StockLocation).where(StockLocation.is_default.is_(True))
        ).first()
        if default_location is None:
            default_location = session.scalars(
                select(StockLocation).where(StockLocation.name == DEFAULT_LOCATION_NAME)
            ).first()
        if default_location is None:
            default_location = StockLocation(name=DEFAULT_LOCATION_NAME, is_active=True, is_default=True)
            session.add(default_location)
            session.flush()
        elif not default_location.is_default:
            default_location.is_default = True
            session.flush()
        products = list(session.scalars(select(Product)).all())
        for product in products:
            existing = session.scalars(
                select(ProductStock).where(
                    ProductStock.product_id == product.id,
                    ProductStock.location_id == default_location.id,
                )
            ).first()
            if existing is None:
                session.add(
                    ProductStock(
                        product_id=product.id,
                        location_id=default_location.id,
                        quantity=product.quantity,
                    )
                )

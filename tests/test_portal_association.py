"""Tests association / sync portail web."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

_DATA_DIR = tempfile.mkdtemp(prefix="gestion_portal_")
os.environ["GESTION_DATA_DIR"] = _DATA_DIR
os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import config  # noqa: E402
from app.database.connection import engine, init_database  # noqa: E402
from app.database.seed import seed_all  # noqa: E402
from app.services import portal_service, settings_service  # noqa: E402


class PortalAssociationTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        init_database()
        seed_all()
        cls.portal_data = Path(tempfile.mkdtemp(prefix="nexapos_portal_data_"))
        os.environ["NEXAPOS_PORTAL_DATA"] = str(cls.portal_data)
        os.environ["NEXAPOS_PORTAL_PORT"] = "18787"
        os.environ["NEXAPOS_PORTAL_HOST"] = "127.0.0.1"
        # Recharger le module portail avec le bon DATA_DIR.
        import importlib

        import portal.__main__ as portal_main

        importlib.reload(portal_main)
        cls.portal_main = portal_main
        cls.server = portal_main.ThreadingHTTPServer(
            ("127.0.0.1", 18787), portal_main.PortalHandler
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        time.sleep(0.2)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        engine.dispose()
        shutil.rmtree(config.DATA_DIR, ignore_errors=True)
        shutil.rmtree(cls.portal_data, ignore_errors=True)

    def setUp(self) -> None:
        settings_service.set_setting(portal_service.SETTING_ENABLED, "0")
        settings_service.set_setting(portal_service.SETTING_ASSOCIATED, "0")
        settings_service.set_setting(portal_service.SETTING_ENTERPRISE_ID, "")
        settings_service.set_setting(portal_service.SETTING_API_KEY, "")
        settings_service.set_setting(portal_service.SETTING_LAST_SYNC, "")
        settings_service.set_setting(portal_service.SETTING_LAST_ERROR, "")
        settings_service.set_setting(
            portal_service.SETTING_URL, "http://127.0.0.1:18787"
        )

    def test_ensure_credentials(self) -> None:
        eid, key = portal_service.ensure_credentials()
        self.assertTrue(eid.startswith("ENT-"))
        self.assertGreaterEqual(len(key), 20)
        eid2, key2 = portal_service.ensure_credentials()
        self.assertEqual(eid, eid2)
        self.assertEqual(key, key2)

    def test_health(self) -> None:
        portal_service.save_portal_settings(
            enabled=True, url="http://127.0.0.1:18787"
        )
        result = portal_service.test_connection()
        self.assertTrue(result.ok, result.message)

    def test_associate_and_sync(self) -> None:
        portal_service.save_portal_settings(
            enabled=True,
            url="http://127.0.0.1:18787",
            owner_email="boss@example.com",
        )
        eid, key = portal_service.ensure_credentials()
        assoc = portal_service.associate()
        self.assertTrue(assoc.ok, assoc.message)
        self.assertTrue(portal_service.is_associated())
        sync = portal_service.sync_now()
        self.assertTrue(sync.ok, sync.message)
        self.assertTrue(portal_service.get_last_sync())

        record = self.portal_main._load(eid)
        self.assertIsNotNone(record)
        self.assertEqual(record["api_key_hash"], self.portal_main._hash_key(key))
        self.assertIn("metrics", record.get("snapshot") or {})
        self.assertIn("revenue_today", (record["snapshot"].get("metrics") or {}))
        self.assertIn("sales", record["snapshot"])
        self.assertIn("debts", record["snapshot"])
        self.assertIn("products", record["snapshot"])

    def test_bureau_login_and_totals_page(self) -> None:
        import urllib.request
        from http.cookiejar import CookieJar

        # Force known bureau password
        bureau_path = self.portal_data / "_bureau.json"
        bureau_path.write_text(
            json.dumps({"password_hash": self.portal_main._hash_key("bureau-secret")}),
            encoding="utf-8",
        )
        # Repartir d'un portail vide : les autres tests (ou une base partagée) ont pu y enregistrer des boutiques.
        for other in self.portal_data.glob("*.json"):
            if other.name != "_bureau.json":
                other.unlink()
        # Seed two shops with snapshots
        for eid, name, ca in (
            ("ENT-A", "Magasin A", 1000),
            ("ENT-B", "Magasin B", 2500),
        ):
            self.portal_main._save(
                eid,
                {
                    "enterprise_id": eid,
                    "api_key_hash": self.portal_main._hash_key("k"),
                    "shop_name": name,
                    "synced_at": "2026-01-01",
                    "snapshot": {
                        "shop": {"name": name, "currency": "FCFA"},
                        "metrics": {
                            "revenue_today": ca,
                            "profit_net_today": ca / 10,
                            "client_debts": 50,
                            "sales_today": 2,
                        },
                        "sales": [],
                        "debts": [],
                        "products": [],
                    },
                },
            )

        jar = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        data = urllib.parse.urlencode({"password": "bureau-secret"}).encode()
        req = urllib.request.Request(
            "http://127.0.0.1:18787/login/bureau", data=data, method="POST"
        )
        with opener.open(req, timeout=5) as resp:
            # follow redirect manually if needed
            html = resp.read().decode()
            url = resp.geturl()
        if "bureau" not in url and "totaux" not in html.lower():
            with opener.open("http://127.0.0.1:18787/bureau", timeout=5) as resp2:
                html = resp2.read().decode()
        self.assertIn("totaux", html.lower())
        self.assertIn("Magasin A", html)
        self.assertIn("Magasin B", html)
        # 1000+2500 = 3500 displayed somehow
        self.assertTrue("3 500" in html or "3500" in html)
    def test_sync_rejects_bad_key(self) -> None:
        portal_service.save_portal_settings(
            enabled=True, url="http://127.0.0.1:18787"
        )
        portal_service.ensure_credentials()
        self.assertTrue(portal_service.associate().ok)
        settings_service.set_setting(portal_service.SETTING_API_KEY, "wrong-key")
        bad = portal_service.sync_now()
        # associate may succeed again with wrong key re-registering — sync uses auth
        # After regenerate path: force associated + wrong key without re-associate
        settings_service.set_setting(portal_service.SETTING_ASSOCIATED, "1")
        settings_service.set_setting(portal_service.SETTING_API_KEY, "totally-wrong")
        bad = portal_service._request(
            "POST",
            "/api/v1/sync",
            {
                "enterprise_id": portal_service.get_enterprise_id(),
                "snapshot": {"shop": {}, "metrics": {}},
            },
            auth=True,
        )
        self.assertFalse(bad.ok)

    def test_sync_in_background_does_nothing_when_disabled(self) -> None:
        portal_service.save_portal_settings(enabled=False, url="http://127.0.0.1:18787")
        settings_service.set_setting(portal_service.SETTING_LAST_SYNC, "")
        portal_service.sync_in_background()
        time.sleep(0.2)
        self.assertEqual(portal_service.get_last_sync(), "")

    def test_sync_in_background_runs_and_updates_last_sync(self) -> None:
        portal_service.save_portal_settings(enabled=True, url="http://127.0.0.1:18787")
        portal_service.ensure_credentials()
        self.assertTrue(portal_service.associate().ok)
        settings_service.set_setting(portal_service.SETTING_LAST_SYNC, "")
        portal_service.sync_in_background()
        for _ in range(50):
            if portal_service.get_last_sync():
                break
            time.sleep(0.1)
        self.assertTrue(portal_service.get_last_sync())

    def test_sync_in_background_ignores_overlapping_call(self) -> None:
        """Un deuxième appel pendant qu'une synchro est en cours ne doit pas
        planter ni démarrer un second thread concurrent."""
        portal_service.save_portal_settings(enabled=True, url="http://127.0.0.1:18787")
        portal_service.ensure_credentials()
        self.assertTrue(portal_service.associate().ok)
        acquired = portal_service._sync_lock.acquire(blocking=False)
        self.assertTrue(acquired)
        try:
            # Le verrou est déjà pris : l'appel doit simplement ne rien faire.
            portal_service.sync_in_background()
        finally:
            portal_service._sync_lock.release()


if __name__ == "__main__":
    unittest.main()

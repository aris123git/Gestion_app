"""Tests du stockage Supabase du portail web (mock HTTP — aucun accès réseau)."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXAPOS_SKIP_ACTIVATION", "1")

from portal import supabase_store  # noqa: E402


class _FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8") if payload is not None else b""

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class SupabaseStoreConfigTest(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_not_configured_without_env(self):
        os.environ.pop("SUPABASE_URL", None)
        os.environ.pop("SUPABASE_SERVICE_KEY", None)
        self.assertFalse(supabase_store.is_configured())

    def test_configured_with_env(self):
        os.environ["SUPABASE_URL"] = "https://example.supabase.co"
        os.environ["SUPABASE_SERVICE_KEY"] = "service-role-key"
        self.assertTrue(supabase_store.is_configured())

    def test_rest_raises_when_not_configured(self):
        os.environ.pop("SUPABASE_URL", None)
        os.environ.pop("SUPABASE_SERVICE_KEY", None)
        with self.assertRaises(RuntimeError):
            supabase_store._rest("GET", "portal_enterprises")

    def test_rest_builds_authenticated_request(self):
        os.environ["SUPABASE_URL"] = "https://example.supabase.co"
        os.environ["SUPABASE_SERVICE_KEY"] = "service-role-key"
        captured = {}

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["method"] = req.get_method()
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            return _FakeResponse([{"ok": True}])

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            result = supabase_store._rest(
                "GET", "portal_enterprises", params={"select": "*"}
            )
        self.assertEqual(result, [{"ok": True}])
        self.assertIn("portal_enterprises", captured["url"])
        self.assertIn("select=*", captured["url"])
        self.assertEqual(captured["headers"].get("apikey"), "service-role-key")
        self.assertEqual(
            captured["headers"].get("authorization"), "Bearer service-role-key"
        )


class SupabaseStoreLogicTest(unittest.TestCase):
    def setUp(self):
        self._env = dict(os.environ)
        os.environ["SUPABASE_URL"] = "https://example.supabase.co"
        os.environ["SUPABASE_SERVICE_KEY"] = "service-role-key"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_bureau_ensure_creates_when_missing(self):
        calls = []

        def fake_rest(method, path, **kwargs):
            calls.append((method, path, kwargs))
            if method == "GET":
                return []
            return None

        with mock.patch.object(supabase_store, "_rest", side_effect=fake_rest):
            data = supabase_store.bureau_ensure()
        self.assertIn("password_plain_once", data)
        self.assertTrue(data["password_hash"])
        post_calls = [c for c in calls if c[0] == "POST"]
        self.assertEqual(len(post_calls), 1)
        self.assertEqual(post_calls[0][1], "portal_bureau")

    def test_bureau_ensure_reuses_existing_row(self):
        existing = {"password_hash": supabase_store._hash_key("secret")}
        with mock.patch.object(supabase_store, "_rest", return_value=[existing]):
            data = supabase_store.bureau_ensure()
        self.assertEqual(data["password_hash"], existing["password_hash"])
        self.assertNotIn("password_plain_once", data)

    def test_bureau_check(self):
        existing = {"password_hash": supabase_store._hash_key("secret")}
        with mock.patch.object(supabase_store, "_rest", return_value=[existing]):
            self.assertTrue(supabase_store.bureau_check("secret"))
            self.assertFalse(supabase_store.bureau_check("wrong"))

    def test_load_enterprise_assembles_snapshot(self):
        def fake_rest(method, path, params=None, **kwargs):
            if path == "portal_enterprises":
                return [
                    {
                        "enterprise_id": "ENT-A",
                        "api_key_hash": "hash",
                        "shop_name": "Magasin A",
                        "currency": "FCFA",
                        "shop_info": {"name": "Magasin A", "currency": "FCFA"},
                        "metrics": {"revenue_month": 1000},
                        "synced_at": "2026-01-01T00:00:00+00:00",
                    }
                ]
            if path == "portal_sales":
                return [
                    {
                        "ticket": "T1",
                        "sale_date": "2026-01-01T10:00:00+00:00",
                        "cashier": "Awa",
                        "client": "",
                        "payment": "Espèces",
                        "total": 500,
                        "profit": 100,
                        "status": "payee",
                    }
                ]
            if path == "portal_debts":
                return []
            if path == "portal_products":
                return []
            return []

        with mock.patch.object(supabase_store, "_rest", side_effect=fake_rest):
            record = supabase_store.load_enterprise("ENT-A")
        self.assertIsNotNone(record)
        self.assertEqual(record["shop_name"], "Magasin A")
        self.assertEqual(record["snapshot"]["metrics"]["revenue_month"], 1000)
        self.assertEqual(len(record["snapshot"]["sales"]), 1)
        self.assertEqual(record["snapshot"]["sales"][0]["ticket"], "T1")

    def test_load_enterprise_missing_returns_none(self):
        with mock.patch.object(supabase_store, "_rest", return_value=[]):
            self.assertIsNone(supabase_store.load_enterprise("ENT-X"))

    def test_list_enterprises(self):
        rows = [
            {
                "enterprise_id": "ENT-A",
                "shop_name": "Magasin A",
                "currency": "FCFA",
                "shop_info": {"name": "Magasin A"},
                "metrics": {"revenue_month": 1000},
                "synced_at": "2026-01-01",
            },
            {
                "enterprise_id": "ENT-B",
                "shop_name": "Magasin B",
                "currency": "FCFA",
                "shop_info": {"name": "Magasin B"},
                "metrics": {"revenue_month": 2500},
                "synced_at": "2026-01-02",
            },
        ]
        with mock.patch.object(supabase_store, "_rest", return_value=rows):
            shops = supabase_store.list_enterprises()
        self.assertEqual(len(shops), 2)
        self.assertEqual(shops[0]["snapshot"]["metrics"]["revenue_month"], 1000)

    def test_associate_enterprise_upserts(self):
        captured = {}

        def fake_rest(method, path, body=None, prefer="", **kwargs):
            captured["method"] = method
            captured["path"] = path
            captured["body"] = body
            captured["prefer"] = prefer
            return None

        with mock.patch.object(supabase_store, "_rest", side_effect=fake_rest):
            record = supabase_store.associate_enterprise(
                "ENT-A",
                "api-key",
                shop_name="Magasin A",
                owner_email="boss@example.com",
                currency="FCFA",
                shop_type="Maquis",
            )
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["path"], "portal_enterprises")
        self.assertIn("merge-duplicates", captured["prefer"])
        self.assertEqual(captured["body"]["api_key_hash"], supabase_store._hash_key("api-key"))
        self.assertEqual(record["shop_name"], "Magasin A")

    def test_check_api_key(self):
        rows = [{"api_key_hash": supabase_store._hash_key("good-key")}]
        with mock.patch.object(supabase_store, "_rest", return_value=rows):
            self.assertTrue(supabase_store.check_api_key("ENT-A", "good-key"))
            self.assertFalse(supabase_store.check_api_key("ENT-A", "bad-key"))
        with mock.patch.object(supabase_store, "_rest", return_value=[]):
            self.assertFalse(supabase_store.check_api_key("ENT-X", "any"))

    def test_sync_snapshot_calls_rpc(self):
        captured = {}

        def fake_rest(method, path, body=None, **kwargs):
            captured["method"] = method
            captured["path"] = path
            captured["body"] = body
            return None

        snapshot = {"shop": {"name": "Magasin A"}, "metrics": {}, "sales": []}
        with mock.patch.object(supabase_store, "_rest", side_effect=fake_rest):
            synced_at = supabase_store.sync_snapshot("ENT-A", snapshot)
        self.assertTrue(synced_at)
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["path"], "rpc/portal_replace_snapshot")
        self.assertEqual(captured["body"]["p_enterprise_id"], "ENT-A")
        self.assertEqual(captured["body"]["p_snapshot"], snapshot)


class PortalComparisonChartTest(unittest.TestCase):
    """Le graphique comparé (CA / bénéfice par établissement) sur la page bureau."""

    @classmethod
    def setUpClass(cls):
        import importlib

        import portal.__main__ as portal_main

        importlib.reload(portal_main)
        cls.portal_main = portal_main

    def _shop(self, name, eid, revenue_month, profit_today):
        return {
            "enterprise_id": eid,
            "shop_name": name,
            "synced_at": "2026-01-01",
            "snapshot": {
                "shop": {"name": name, "currency": "FCFA"},
                "metrics": {
                    "revenue_month": revenue_month,
                    "profit_net_today": profit_today,
                },
            },
        }

    def test_no_chart_with_single_shop(self):
        shops = [self._shop("Magasin A", "ENT-A", 1000, 100)]
        html = self.portal_main._comparison_charts(shops, "FCFA")
        self.assertEqual(html, "")

    def test_chart_with_multiple_shops(self):
        shops = [
            self._shop("Magasin A", "ENT-A", 1000, 100),
            self._shop("Magasin B", "ENT-B", 2500, 300),
        ]
        html = self.portal_main._comparison_charts(shops, "FCFA")
        self.assertIn("<svg", html)
        self.assertIn("Magasin A", html)
        self.assertIn("Magasin B", html)
        self.assertIn("comparaison", html.lower())

    def test_bar_chart_svg_empty_without_items(self):
        html = self.portal_main._bar_chart_svg("Titre", [], "FCFA", "#38bdf8")
        self.assertEqual(html, "")


if __name__ == "__main__":
    unittest.main()

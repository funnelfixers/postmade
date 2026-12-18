import importlib.util
import pathlib
import types
import unittest
from unittest.mock import patch
import app


class AIError(Exception):
    pass


class DailyIdeaTests(unittest.TestCase):
    def setUp(self):
        self.payload = {}
        self.parts = []
        def generate(system, parts, **kwargs):
            self.parts = parts
            return self.payload
        ai = types.SimpleNamespace(claude_json=generate, AIError=AIError)
        config = types.SimpleNamespace(CLAUDE_MODEL="test")
        planner = types.SimpleNamespace(brand_text=lambda b, **kwargs: "brand", RULES="rules")
        path = pathlib.Path(__file__).resolve().parents[1] / "app" / "partner.py"
        spec = importlib.util.spec_from_file_location("app._partner_test", path)
        self.partner = importlib.util.module_from_spec(spec)
        with patch.object(app, "ai", ai, create=True), patch.object(app, "config", config, create=True), patch.object(app, "planner", planner, create=True):
            spec.loader.exec_module(self.partner)
        self.brand = {"mix": "60% AI\n40% Growth"}

    def test_exact_pillar_order_and_dedup(self):
        self.payload = {"ideas": [
            {"title":"Growth experiment","start":"Tell a moment","pillar":"Growth","hook":"Small things count"},
            {"title":"Previous title","start":"Repeat","pillar":"AI"},
            {"title":"Build experiment","start":"What did I try?","pillar":"ai","format":"reel"},
            {"title":"Unknown","start":"Other","pillar":"not configured"}]}
        ideas = self.partner.today(self.brand, ["Earlier"], ["AI", "Growth"], ["Previous title"])
        self.assertEqual([x["pillar"] for x in ideas], ["AI", "Growth"])
        self.assertEqual([x["title"] for x in ideas], ["Build experiment", "Growth experiment"])
        self.assertTrue(any("exact order" in part for part in self.parts))
        self.assertTrue(any("Previous title" in part for part in self.parts))

    def test_no_matching_pillar(self):
        self.payload = {"ideas":[{"title":"Unknown","start":"Other","pillar":"Unknown"}]}
        with self.assertRaises(AIError):
            self.partner.today(self.brand, [], ["AI"])

    def test_legacy_fallback(self):
        self.payload = {"ideas":[{"title":"Original","start":"Tell a moment"}]}
        self.assertEqual(self.partner.today({}, [])[0]["title"], "Original")

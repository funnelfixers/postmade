import unittest
from app import strategy

BRAND = {"mix": "40% AI\n30% Business\n20% Growth\n10% Freedom"}
NOW = 100 * strategy.DAY


def post(label, status="posted", days=0, **extra):
    return {"kind": "reel", "pillar": label, "publish": {"status": status, "at": NOW + days * strategy.DAY}, **extra}


class StrategyTests(unittest.TestCase):
    def test_summary_windows_unknown_and_archived(self):
        items = [post("AI"), post("business", "planned", 5), post("", days=-2),
                 post("AI", days=-31), post("AI", "planned", 8), post("Business", "planned", -1),
                 post("Growth", "planned", 2, archived=True), post("Freedom", archived=True),
                 post("AI", kind="concept"), {"kind": "reel", "pillar": "AI"}]
        s = strategy.summary(BRAND, items, NOW)
        self.assertEqual((s["posted"], s["planned"], s["classified"], s["unclassified"]), (3, 1, 3, 1))
        self.assertEqual([p["count"] for p in s["pillars"]], [1, 1, 0, 1])
        self.assertEqual(s["pillars"][0]["actual"], 33.3)

    def test_actual_post_date_overrides_schedule(self):
        item = post("AI", days=-31)
        item["publish"]["at_done"] = NOW
        self.assertEqual(strategy.summary(BRAND, [item], NOW)["posted"], 1)

    def test_deficit_and_variety(self):
        s = strategy.summary(BRAND, [post("AI") for _ in range(10)], NOW)
        chosen = strategy.next_pillars(s)
        self.assertEqual(chosen, ["Business", "Growth", "Freedom"])
        self.assertEqual(strategy.next_pillars(strategy.summary(BRAND, [], NOW)), ["AI", "Business", "Growth"])
        self.assertEqual(strategy.next_pillars(strategy.summary({"mix": "100% AI"}, [], NOW)), ["AI"] * 3)

    def test_legacy_and_empty(self):
        self.assertEqual(strategy.next_pillars(strategy.summary({}, [], NOW)), [])
        self.assertEqual(strategy.pillars({"mix": "40% AI"}), [])
        self.assertIsNone(strategy.summary(BRAND, [], NOW)["pillars"][0]["actual"])
        self.assertEqual(strategy.label_instruction({}), "")

    def test_normalize_and_keep_explicit_pillar(self):
        self.assertEqual(strategy.choose_label(BRAND, " ai ", "Growth"), "AI")
        self.assertEqual(strategy.choose_label(BRAND, "", "Growth"), "Growth")
        self.assertEqual(strategy.choose_label(BRAND, "unknown", "bad"), "")
        self.assertEqual(strategy.normalize(BRAND, []), "")
        self.assertIn('"AI"', strategy.label_instruction(BRAND))

    def test_fingerprint(self):
        self.assertEqual(strategy.fingerprint(BRAND), strategy.fingerprint({**BRAND, "updated": NOW}))
        self.assertNotEqual(strategy.fingerprint(BRAND), strategy.fingerprint({"mix":"100% AI"}))

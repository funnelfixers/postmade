import unittest
from datetime import date, datetime, timezone
from app import brand_dna, strategy, week_strategy


class WeekStrategyTests(unittest.TestCase):
    def setUp(self):
        self.brand = {"mix": "70% Build\n30% Journey", "series": "Build Log | show a real project\nField Notes | lessons", "mission": "Create freely"}

    def slot(self, day=0, title="Demo", **kwargs):
        return {"day": day, "title": title, "brief": "Show what the creator actually tested",
                "format": "reel", "pillar": "build", "goal": "trust", "series": "build log", **kwargs}

    def test_strategy_fields_are_optional_and_reach_writer(self):
        brand_dna.validate(self.brand)
        self.assertIn("Create freely", brand_dna.guidance(self.brand))
        self.assertIn("Build Log", brand_dna.guidance(self.brand))
        self.assertNotEqual(strategy.fingerprint(self.brand), strategy.fingerprint({**self.brand, "mission": "New"}))
        self.assertEqual(brand_dna.series_names(self.brand), ["Build Log", "Field Notes"])

    def test_review_only_whitelisted_changes(self):
        raw = {"mission": "Create better", "private": "reveal me", "audience_pains": "Overthinking"}
        self.assertEqual(brand_dna.changes(raw, self.brand), {"mission": "Create better", "audience_pains": "Overthinking"})
        self.assertEqual(brand_dna.changes({"mix": "10% Build"}, self.brand), {})
        self.assertEqual(brand_dna.changes({"mission": "a"*2001}, self.brand), {})
        self.assertEqual(brand_dna.changes({"mission": "Create freely"}, self.brand), {})

    def test_week_dates_order_and_validation(self):
        plan = week_strategy.clean_plan([
            self.slot(4, "Later"), self.slot(0, "First"), self.slot(0, "Duplicate day"),
            self.slot(1, "First"), self.slot(2, "Unconfigured", pillar="fake"),
            self.slot(3, "Unsupported", format="email"), self.slot(6, "Sell", goal="conversion"),
            self.slot(True, "Invalid"), self.slot(7, "Outside"),
        ], self.brand, date(2027, 1, 1))
        self.assertEqual([x["date"] for x in plan], ["2027-01-01", "2027-01-05"])
        self.assertEqual(plan[0]["pillar"], "Build")
        self.assertEqual(plan[0]["series"], "Build Log")
        self.assertEqual(week_strategy.active_slots({"slots": plan}, date(2027, 1, 2)), plan[1:])

    def test_existing_schedule_and_conversion(self):
        at = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()
        occupied = week_strategy.scheduled_dates([{"publish": {"status": "planned", "at": at}}], timezone.utc)
        self.assertEqual(occupied, {"2027-01-01"})
        self.assertEqual(week_strategy.clean_plan([self.slot()], self.brand, date(2027, 1, 1), occupied), [])
        self.assertEqual(week_strategy.goal_for(self.brand, "conversion"), "")
        offer = {**self.brand, "offer": "A real workshop"}
        self.assertEqual(week_strategy.goal_for(offer, "conversion"), "conversion")
        self.assertEqual(week_strategy.clean_plan([self.slot(goal="conversion", series="Made up")], offer, date(2027, 1, 1))[0]["series"], "")


if __name__ == "__main__":
    unittest.main()

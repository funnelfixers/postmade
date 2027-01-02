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

    def test_full_calendar_week_includes_sunday(self):
        today = date(2027, 1, 1)
        start = week_strategy.plan_start(None, today)
        self.assertEqual(start, date(2027, 1, 4))
        slots = week_strategy.clean_plan([self.slot(d, str(d), shotlist=["Desk close-up", "Screen recording"], publish_time="17:30") for d in (0, 2, 4, 6)], self.brand, start)
        self.assertEqual([x["date"] for x in slots], ["2027-01-04", "2027-01-06", "2027-01-08", "2027-01-10"])
        self.assertEqual(slots[-1]["shotlist"], ["Desk close-up", "Screen recording"])
        self.assertEqual(slots[-1]["publish_time"], "17:30")

    def test_explicit_start_and_invalid_draft_metadata(self):
        today = date(2027, 1, 1)
        self.assertEqual(week_strategy.plan_start("2027-01-11", today), date(2027, 1, 11))
        for value in ("bad", "2026-12-31", "2027-04-01", True):
            self.assertEqual(week_strategy.plan_start(value, today), date(2027, 1, 4))
        slots = week_strategy.clean_plan([self.slot(shotlist=["valid", {}, "", 123], publish_time="25:30")], self.brand, today)
        self.assertEqual(slots[0]["shotlist"], ["valid"])
        self.assertEqual(slots[0]["publish_time"], "")

    def test_production_uses_only_selected_footage_and_no_publish(self):
        slot = week_strategy.clean_plan([self.slot(shotlist=["Real screen capture"], ask="What changed?")], self.brand, date(2027, 1, 1))[0]
        ready = {"id": "clip1", "kind": "video", "status": "ready", "file": "clip.mp4"}
        draft = week_strategy.build_draft(slot, [ready], "The demo ran successfully", "card:2027-01-01")
        self.assertEqual(draft["request"]["footage_ids"], ["clip1"])
        self.assertEqual(draft["request"]["footage_fixed"], ["clip1"])
        self.assertIn("The demo ran successfully", draft["request"]["text"])
        self.assertIn("Real screen capture", draft["request"]["text"])
        self.assertFalse(draft["request"]["sound_auto"])
        self.assertNotIn("publish", draft)
        self.assertEqual(draft["status"], "queued")
        with self.assertRaises(ValueError):
            week_strategy.build_draft(slot, [], "", "key")
        with self.assertRaises(ValueError):
            week_strategy.build_draft(slot, [{**ready, "status": "working"}], "", "key")
        with self.assertRaises(ValueError):
            week_strategy.build_draft({**slot, "format": "carousel"}, [ready], "", "key")
        self.assertEqual(week_strategy.selected_ids(["x", "x", "y"]), ["x", "y"])
        with self.assertRaises(ValueError):
            week_strategy.selected_ids([str(i) for i in range(21)])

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

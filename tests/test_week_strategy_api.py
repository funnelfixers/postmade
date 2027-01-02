"""Integration with the existing Cue cards and authenticated FastAPI routes."""
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import main, db, posh, posh_ai, config, jobs


class WeekStrategyAPI(unittest.TestCase):
    def setUp(self):
        self.brand = {"content_strategy_v2": True, "mix": "70% Build\n30% Journey", "mission": "Old",
                      "series": "Build Log | real demo", "private": "keep private"}
        self.old = db.get("settings", "brand")
        self.old_week = db.get("settings", "editorial_week")
        db.put("settings", "brand", self.brand)
        db.delete("settings", "editorial_week")
        self.flags = patch.multiple(config, POSH=True, APP_PASSWORD="")
        self.flags.start()
        self.client = TestClient(main.app)
        self.tids = []

    def tearDown(self):
        for tid in self.tids:
            db.delete(posh.COLLECTION, tid)
        for key, old in [("brand", self.old), ("editorial_week", self.old_week)]:
            if old is None:
                db.delete("settings", key)
            else:
                db.put("settings", key, old)
        self.client.close()
        self.flags.stop()

    def propose(self, proposal):
        tid = posh.create_thread(mode="talk")["id"]
        self.tids.append(tid)
        posh.append_message(tid, "t1", "user", "Please update my strategy")
        cards = posh_ai.clean_cards([proposal], jobs.brand(), lambda _: False)
        self.assertEqual(len(cards), 1)
        posh.append_message(tid, "t1", "assistant", "Review this.", cards=cards)
        return f"/api/posh/threads/{tid}/cards/{cards[0]['id']}/save-strategy", cards[0]

    def test_brand_changes_only_on_save_and_preserve_existing(self):
        url, _ = self.propose({"type": "brand_strategy", "changes": {"mission": "New", "private": "bad"}})
        self.assertEqual(jobs.brand()["mission"], "Old")
        self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(jobs.brand()["mission"], "New")
        self.assertEqual(jobs.brand()["private"], "keep private")
        self.assertEqual(self.client.post(url).status_code, 200)

    def test_stale_review_refused(self):
        url, _ = self.propose({"type": "brand_strategy", "changes": {"mission": "New"}})
        db.update("settings", "brand", mission="Changed elsewhere")
        self.assertEqual(self.client.post(url).status_code, 409)
        self.assertEqual(jobs.brand()["mission"], "Changed elsewhere")

    def test_week_save_does_not_create_or_publish(self):
        pre = db.all("items")
        url, card = self.propose({"type": "week_plan", "slots": [
            {"day": 0, "title": "Product demo", "format": "reel", "brief": "Show the actual feature",
             "pillar": "Build", "goal": "trust", "series": "Build Log", "ask": "Which feature?"}
        ]})
        self.assertEqual(self.client.get("/api/strategy/week").json()["slots"], [])
        self.assertEqual(self.client.post(url).status_code, 200)
        saved = self.client.get("/api/strategy/week").json()
        self.assertEqual([{k:v for k,v in x.items() if k != "production"} for x in saved["slots"]], card["payload"]["slots"])
        self.assertEqual(db.all("items"), pre)
        self.assertEqual(self.client.post(url).status_code, 200)

    def test_week_production_attachment_and_idempotent_creation(self):
        url, card = self.propose({"type": "week_plan", "slots": [
            {"day": 0, "title": "Product demo", "format": "reel", "brief": "Show the actual feature",
             "pillar": "Build", "goal": "trust", "series": "Build Log", "ask": "Which feature?"}
        ]})
        self.assertEqual(self.client.post(url).status_code, 200)
        day = card["payload"]["slots"][0]["date"]
        body = {"card_id": card["id"], "date": day}
        endpoint = "/api/strategy/week/production"
        clip = db.new_id()
        key = card["id"] + ":" + day
        item_id = None
        try:
            db.put("library", clip, {"kind": "video", "status": "working", "name": "Demo.mp4"})
            self.assertEqual(self.client.post(endpoint, json={**body, "action":"attach", "clip_ids":[clip]}).status_code, 200)
            self.assertEqual(self.client.post(endpoint, json={**body, "action":"create"}).status_code, 409)
            db.update("library", clip, status="ready", file="/tmp/demo.mp4")
            with patch.object(jobs, "enqueue") as enqueue:
                response = self.client.post(endpoint, json={**body, "action":"create", "note":"Actual test"})
                self.assertEqual(response.status_code, 200)
                item_id = response.json()["item_id"]
                item = db.get("items", item_id)
                self.assertEqual(item["request"]["footage_ids"], [clip])
                self.assertNotIn("publish", item)
                self.assertEqual(self.client.post(endpoint, json={**body, "action":"create"}).json()["item_id"], item_id)
                enqueue.assert_called_once_with("create", item_id)
                self.assertEqual(self.client.post(endpoint, json={**body, "action":"remove", "clip_id":clip}).status_code, 409)
        finally:
            db.delete("library", clip)
            db.delete("week_production", key)
            if item_id: db.delete("items", item_id)


if __name__ == "__main__":
    unittest.main()

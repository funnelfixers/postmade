import os
import sqlite3
from unittest.mock import patch
import unittest
from datetime import date

from app import muse_connector as muse, db, posh

class ConnectorTests(unittest.TestCase):
    def setUp(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("create table docs (coll text, id text, created real, updated real, data text, primary key (coll, id))")
        self.addCleanup(conn.close)
        db_patch = patch.object(db, "_db", conn)
        db_patch.start()
        self.addCleanup(db_patch.stop)
        self.today = date(2027, 1, 4)
        self.brand = {"mix":"100% Building"}
        self.raw = {"request_id": db.new_id(), "week_start": self.today.isoformat(),
                    "slots":[{"day":i, "title": f"Post {i}", "brief":"Show real footage",
                              "content_format":f, "goal":"reach", "pillar":"Building"}
                             for i, f in enumerate(muse.FORMATS)]}
    def test_auth_disabled_and_scoped(self):
        with patch.dict(os.environ, {"MUSE_CONNECTOR_TOKEN":""}):
            self.assertFalse(muse.authorized("Bearer "))
        with patch.dict(os.environ, {"MUSE_CONNECTOR_TOKEN":"a"*32}):
            self.assertTrue(muse.authorized("Bearer "+"a"*32))
            self.assertFalse(muse.authorized("Bearer "+"b"*32))
        self.assertNotIn("/api/items", muse.PATHS)
    def test_proposal_and_retry(self):
        result = muse.propose(self.raw,self.brand,[],self.today)
        self.assertEqual(result,muse.propose(self.raw,self.brand,[],self.today))
        card = posh.find_card(result["thread_id"],result["card_id"])
        self.assertEqual(card["status"],"proposed")
        self.assertEqual(len(card["payload"]["slots"]),4)
        self.assertEqual(card["payload"]["source"],"meta_muse")
        self.assertIsNone(db.get("settings","editorial_week"))
        self.raw["slots"][0]["title"]="Changed"
        with self.assertRaises(ValueError):
            muse.propose(self.raw,self.brand,[],self.today)
    def test_reject_duplicate_day(self):
        self.raw["slots"][1]["day"]=0
        with self.assertRaises(ValueError):
            muse.propose(self.raw,self.brand,[],self.today)
    def test_reject_invalid_format(self):
        self.raw["slots"][0]["content_format"]="lifestyle"
        with self.assertRaises(ValueError):
            muse.propose(self.raw,self.brand,[],self.today)

if __name__ == "__main__":
    unittest.main()

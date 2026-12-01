"""Verify pagination and retention of the last successful restriction list."""

import os
import tempfile
import time
import unittest
from unittest.mock import patch

from app import banlists, storage


class TestBanLists(unittest.TestCase):
    def test_paged_cards_are_grouped_and_use_front_face_image(self):
        image = "https://cards.scryfall.io/normal/front/0/0/example.jpg"
        blur = {"name": "Blur // After", "card_faces": [{"image_uris": {"normal": image}}],
                "legalities": {"vintage": "restricted", "pauper": "not_legal"}}
        other = {"name": "Other", "legalities": {"vintage": "legal", "pauper": "banned"}}
        pages = [
            {"data": [blur], "has_more": True,
             "next_page": "https://api.scryfall.com/cards/search?page=2"},
            {"data": [other, blur], "has_more": False},
        ]
        with patch("app.banlists.requests.Session") as session:
            client = session.return_value.__enter__.return_value
            client.get.return_value.json.side_effect = pages
            result = banlists.fetch_lists(["vintage", "pauper"])
        self.assertEqual(len(result["vintage"]), 1)
        self.assertEqual(result["vintage"][0]["image"], image)
        self.assertEqual(result["vintage"][0]["status"], "restricted")
        self.assertEqual(result["pauper"][0]["name"], "Other")
        self.assertEqual(client.get.call_count, 2)

    def test_failed_refresh_leaves_stale_snapshot_available(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "banlists.json")
            storage.save_json(path, {
                "schema": 1, "checked": time.time() - banlists.REFRESH_SECONDS - 1,
                "lists": {"pauper": [{"name": "Example"}]},
            })
            read = banlists.BanLists()
            with patch.object(banlists, "fetch_lists", side_effect=ValueError("truncated")):
                read._refresh(path, ["pauper"])
            result = read.get(folder, ["pauper"], "pauper")
        self.assertTrue(result["refresh_failed"])
        self.assertFalse(result["refreshing"])
        self.assertEqual(result["cards"], [{"name": "Example"}])

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import event_bot as bot


CURRENT = datetime(2026, 9, 26, 18, tzinfo=timezone.utc)


class ProcessLockTests(unittest.TestCase):
    def test_active_lock_rejected_and_released_after_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.lock"
            with self.assertRaisesRegex(ValueError, "interrupted"):
                with bot.process_lock(path):
                    self.assertEqual(path.read_text(), str(os.getpid()))
                    with self.assertRaisesRegex(bot.AlreadyRunning, "PID"):
                        with bot.process_lock(path):
                            self.fail("Admitió una segunda instancia")
                    raise ValueError("interrupted")
            with bot.process_lock(path):
                self.assertEqual(path.read_text(), str(os.getpid()))

    def test_stale_file_does_not_block_start(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.lock"
            path.write_text("99999999")
            with bot.process_lock(path):
                self.assertEqual(path.read_text(), str(os.getpid()))


def feature(start="2026-09-26T14:00:00", end="2026-09-26T16:00:00"):
    return {"id": "event-1", "properties": {
        "name": "Community concert", "start_date": start, "end_date": end,
        "is_approved": True, "event_status": "SCHEDULED", "tags": ["Fayetteville"],
        "timezone": "America/Chicago", "description": "<p>Local performers.</p>",
        "vibemap_images": [{"original": "https://example.org/image.jpg"}]}}


def normalize(item):
    return bot.normalize(item, CURRENT, CURRENT + timedelta(days=90))


class EventTests(unittest.TestCase):
    def test_local_time_and_expiration(self):
        event = normalize(feature())
        self.assertEqual(event["start"], "2026-09-26T14:00:00-05:00")
        self.assertIsNone(normalize(feature(end="2026-09-26T13:00:00")))
        self.assertIsNone(normalize(feature(start="2026-09-26T10:00:00", end="2026-09-26T13:00:00")))

    def test_ongoing_and_missing_end(self):
        self.assertIsNotNone(normalize(feature(start="2026-09-26T12:00:00")))
        self.assertIsNone(normalize(feature(start="2026-09-26T12:00:00", end=None)))
        self.assertIsNotNone(normalize(feature(end=None)))

    def test_all_day(self):
        item = feature(start="2026-09-26", end="2026-09-26")
        item["properties"]["is_all_day"] = True
        self.assertEqual(normalize(item)["end"], "2026-09-27T00:00:00-05:00")

    def test_cancelled_and_unapproved(self):
        for field, value in [("event_status", "CANCELLED"), ("is_approved", False),
                             ("is_out_of_boundary", True), ("tags", ["Chicago"])]:
            item = feature()
            item["properties"][field] = value
            self.assertIsNone(normalize(item))

    def test_bad_dates_and_horizon(self):
        with self.assertRaises(ValueError):
            normalize(feature(start="unknown"))
        self.assertIsNone(normalize(feature(start="2027-09-26T14:00:00", end="2027-09-26T16:00:00")))

    def test_occurrence_keys_and_stable_slug(self):
        first = normalize(feature())
        second = normalize(feature(start="2026-09-27T14:00:00", end="2026-09-27T16:00:00"))
        self.assertNotEqual(bot.slug_for(first), bot.slug_for(second))
        changed = {**first, "title": "New title"}
        self.assertEqual(bot.slug_for(first), bot.slug_for(changed))

    @patch.object(bot, "now", return_value=CURRENT)
    @patch.object(bot.time, "sleep")
    def test_pagination(self, *_):
        client = Mock()
        first = {"results": {"features": [feature()]}, "next": "page2"}
        second = {"results": {"features": [feature("2026-09-27T14:00:00", "2026-09-27T16:00:00")]}, "next": None}
        client.get.side_effect = [Mock(json=lambda: first), Mock(json=lambda: second)]
        self.assertEqual(len(bot.fetch_events(client)), 2)
        self.assertEqual(client.get.call_args.kwargs["params"]["page"], 2)

    @patch.object(bot, "now", return_value=CURRENT)
    @patch.object(bot.time, "sleep")
    def test_repeated_page_fails(self, *_):
        client = Mock()
        client.get.return_value.json.return_value = {"results": {"features": [feature()]}, "next": "page2"}
        with self.assertRaises(RuntimeError):
            bot.fetch_events(client)

    def test_html_sanitization(self):
        value = bot.clean_html('<script>alert(1)</script><p onclick="evil()">Hello <a href="javascript:x">there</a></p>')
        self.assertEqual(value, "<p>Hello there</p>")

    @patch.object(bot, "prepare_image", return_value=b"clean-image")
    @patch.object(bot, "upload_image", return_value="/static/media/clean.webp")
    def test_remote_draft_contract(self, upload, prepare):
        publisher = bot.DraftClient(Path("unused"))
        publisher.client = Mock()
        publisher.client.post.return_value.status_code = 201
        publisher.client.post.return_value.json.return_value = {"data": {"id": 17, "published": False}}
        draft = {key: "test" for key in ["title", "title_2", "subtitle", "tag_1", "tag_2", "content_html"]}
        result = publisher.send(normalize(feature()), draft)
        self.assertEqual(result["id"], 17)
        call = publisher.client.post.call_args
        self.assertEqual(call.args[0], bot.SITE + "/api/v1/posts")
        self.assertNotIn("published", call.kwargs["json"])
        publisher.client.post.return_value.json.return_value["data"]["published"] = True
        with self.assertRaises(RuntimeError):
            publisher.send(normalize(feature()), draft)
        publisher.client.post.return_value.status_code = 409
        self.assertEqual(publisher.send(normalize(feature()), draft)["status"], "conflict")

    @patch.object(bot, "now", return_value=CURRENT)
    @patch.object(bot, "make_article", return_value={"title": "Example"})
    @patch.object(bot, "fetch_events")
    def test_restart_local_to_remote_and_no_duplicates(self, fetch, generate, *_):
        event = normalize(feature())
        fetch.return_value = [event]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(scan_only=False, local_only=True, event_days=90, limit=10, output=root / "drafts")
            db = bot.database(root / "state.db")
            bot.scan(Mock(), None, db, args)
            db.close()
            db = bot.database(root / "state.db")
            bot.scan(Mock(), None, db, args)
            generate.assert_called_once()
            args.local_only = False
            publisher = Mock()
            publisher.send.return_value = {"status": "sent", "id": 9, "published": False}
            bot.scan(Mock(), publisher, db, args)
            bot.scan(Mock(), publisher, db, args)
            publisher.send.assert_called_once()
            generate.assert_called_once()
            db.close()

    @patch.object(bot, "now", return_value=CURRENT)
    @patch.object(bot, "make_article", return_value={"title": "Example"})
    @patch.object(bot, "fetch_events")
    def test_retry_keeps_cached_article(self, fetch, generate, *_):
        fetch.return_value = [normalize(feature())]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            args = argparse.Namespace(scan_only=False, local_only=False, event_days=90, limit=10, output=root / "drafts")
            db = bot.database(root / "state.db")
            publisher = Mock()
            publisher.send.side_effect = [bot.requests.Timeout("Timeout"), {"status": "conflict"}]
            bot.scan(Mock(), publisher, db, args)
            bot.scan(Mock(), publisher, db, args)
            self.assertEqual(publisher.send.call_count, 1)
            db.execute("UPDATE events SET next_retry=NULL")
            db.commit()
            bot.scan(Mock(), publisher, db, args)
            generate.assert_called_once()
            self.assertEqual(db.execute("SELECT status FROM events").fetchone()[0], "conflict")
            db.close()


if __name__ == "__main__":
    unittest.main()

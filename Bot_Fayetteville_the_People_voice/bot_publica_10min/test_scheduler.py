import tempfile
import unittest
from pathlib import Path
from scheduler import Draft, PublicationNotAttempted, Scheduler, UncertainPublication

class Panel:
    def __init__(self):
        self.items = [Draft(f"{c}-{i}", c) for c in ("community", "Events", "Health", "Politics") for i in range(3)]
        self.published = set()
    def drafts(self, category):
        return [d for d in self.items if d.category == category and d.id not in self.published]
    def is_draft(self, post_id):
        return post_id not in self.published
    def publish(self, post_id):
        self.published.add(post_id)
        return True

class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "state.sqlite3"
        self.now = 10000
        self.categories = ("community", "Events", "Health", "Politics")
        self.bot = Scheduler(self.path, clock=lambda: self.now, categories=self.categories)
        self.panel = Panel()
    def tearDown(self):
        self.bot.close()
        self.temp.cleanup()
    def test_one_per_category_every_600_seconds(self):
        self.assertEqual(len(self.bot.cycle(self.panel)), 4)
        self.now += 599
        self.assertEqual(self.bot.cycle(self.panel), [])
        self.now += 1
        self.assertEqual(len(self.bot.cycle(self.panel)), 4)
    def test_restart_preserves_interval(self):
        self.bot.cycle(self.panel)
        self.bot.close()
        self.bot = Scheduler(self.path, clock=lambda: self.now, categories=self.categories)
        self.assertEqual(self.bot.cycle(self.panel), [])
    def test_empty_category_does_not_transfer_quota(self):
        self.panel.items = [d for d in self.panel.items if d.category != "Events"]
        self.assertEqual(len(self.bot.cycle(self.panel)), 3)
    def test_new_category(self):
        self.bot.cycle(self.panel)
        self.bot.categories += ("Library",)
        self.panel.items.append(Draft("new", "Library"))
        self.assertEqual(self.bot.cycle(self.panel), ["new"])
    def test_uncertain_blocks(self):
        self.panel.publish = lambda post_id: False
        with self.assertRaises(UncertainPublication):
            self.bot.cycle(self.panel)
        self.now += 600
        with self.assertRaises(UncertainPublication):
            self.bot.cycle(Panel())
    def test_preflight_failure_does_not_block_restart(self):
        self.panel.publish = lambda post_id: (_ for _ in ()).throw(PublicationNotAttempted("sesión caducada"))
        with self.assertRaises(PublicationNotAttempted):
            self.bot.cycle(self.panel)
        self.assertEqual(self.bot.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)
        self.assertEqual(len(self.bot.cycle(Panel())), 4)
    def test_reconcile_pending_from_live_panel(self):
        self.panel.publish = lambda post_id: False
        with self.assertRaises(UncertainPublication):
            self.bot.cycle(self.panel)
        class Post:
            category = "community"
            unpublished = False
        class LivePanel:
            posts = {"community-0": Post()}
            def current(self, post_id):
                return self.posts[post_id]
        live = LivePanel()
        self.assertEqual(self.bot.reconcile(live), [("community-0", "publicado")])
        self.assertEqual(self.bot.db.execute("SELECT status FROM attempts WHERE post_id='community-0'").fetchone()[0], "published")
    def test_stale_inventory_does_not_repeat(self):
        self.bot.cycle(self.panel)
        self.now += 600
        result = self.bot.cycle(Panel())
        self.assertTrue(all(x.endswith("-1") for x in result))

import tempfile
import unittest
from pathlib import Path
from scheduler import Draft, Scheduler, UncertainPublication


class FakePanel:
    def __init__(self, community=10, events=10):
        self.items = [Draft(f"{cat}-{i}", cat) for cat, count in
                      (("community", community), ("Events", events)) for i in range(count)]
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
        self.bot = Scheduler(self.path, clock=lambda: self.now)

    def tearDown(self):
        self.bot.close()
        self.temp.cleanup()

    def test_three_per_category_and_hour(self):
        panel = FakePanel()
        self.assertEqual(len(self.bot.cycle(panel)), 6)
        self.now += 3599
        self.assertEqual(self.bot.cycle(panel), [])
        self.now += 1
        self.assertEqual(len(self.bot.cycle(panel)), 6)

    def test_no_transfer_of_quota(self):
        result = self.bot.cycle(FakePanel(0, 10))
        self.assertEqual(len(result), 3)
        self.assertTrue(all(x.startswith("Events-") for x in result))

    def test_partial_category(self):
        self.assertEqual(len(self.bot.cycle(FakePanel(2, 10))), 5)

    def test_empty(self):
        self.assertEqual(self.bot.cycle(FakePanel(0, 0)), [])

    def test_single_category_six(self):
        self.bot.close()
        self.bot = Scheduler(self.path, clock=lambda: self.now, categories=["community"])
        panel = FakePanel()
        result = self.bot.cycle(panel)
        self.assertEqual(len(result), 6)
        self.assertTrue(all(x.startswith("community-") for x in result))
        self.assertEqual(self.bot.cycle(panel), [])

    def test_change_to_single_keeps_previous_quota(self):
        panel = FakePanel(events=0)
        self.assertEqual(len(self.bot.cycle(panel)), 3)
        self.bot.close()
        self.bot = Scheduler(self.path, clock=lambda: self.now, categories=["community"])
        self.assertEqual(len(self.bot.cycle(panel)), 3)
        self.assertEqual(self.bot.cycle(panel), [])

    def test_config_change_never_exceeds_six_total(self):
        panel = FakePanel()
        self.assertEqual(len(self.bot.cycle(panel)), 6)
        self.bot.close()
        self.bot = Scheduler(self.path, clock=lambda: self.now, categories=["community"])
        self.assertEqual(self.bot.cycle(panel), [])

    def test_restart_keeps_limit(self):
        panel = FakePanel()
        self.bot.cycle(panel)
        self.bot.close()
        self.bot = Scheduler(self.path, clock=lambda: self.now)
        self.assertEqual(self.bot.cycle(panel), [])

    def test_uncertain_attempt_blocks_even_after_hour(self):
        panel = FakePanel()
        panel.publish = lambda post_id: False
        with self.assertRaises(UncertainPublication):
            self.bot.cycle(panel)
        self.now += 3600
        with self.assertRaises(UncertainPublication):
            self.bot.cycle(FakePanel())

    def test_published_article_not_repeated(self):
        panel = FakePanel(1, 0)
        self.bot.cycle(panel)
        self.now += 3600
        # Incluso si un listado obsoleto vuelve a ofrecer el mismo artículo.
        self.assertEqual(self.bot.cycle(FakePanel(1, 0)), [])


if __name__ == "__main__":
    unittest.main()

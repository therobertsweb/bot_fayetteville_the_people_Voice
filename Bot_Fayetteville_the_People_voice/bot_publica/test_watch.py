import unittest
from unittest.mock import Mock, patch
import bot

class WatchTests(unittest.TestCase):
    def test_run_keeps_polling_empty_inventory(self):
        adapter = Mock()
        adapter.refresh.return_value = {"community": 0}
        scheduler = Mock(limit=6)
        scheduler.cycle.return_value = []
        with patch("sys.argv", ["bot.py", "--run"]), patch.object(bot, "Scheduler", return_value=scheduler), patch.object(bot, "SiteAdapter", return_value=adapter), patch.object(bot, "Client"), patch.object(bot.fcntl, "flock"), patch.object(bot.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                bot.main()
        adapter.refresh.assert_called_once()
        scheduler.close.assert_called_once()

if __name__ == "__main__":
    unittest.main()

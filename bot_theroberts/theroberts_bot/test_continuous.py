import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import continuous


class ContinuousTests(unittest.TestCase):
    def test_cycles_publish_at_most_one_article(self):
        args = continuous.cycle_command()
        self.assertIn("--auto-publish", args)
        self.assertEqual(args[args.index("--limit") + 1], "1")
        self.assertEqual(continuous.INTERVAL_SECONDS, 300)

    def test_supervisor_runs_another_cycle_after_a_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            stop = Mock()
            stop.is_set.side_effect = [False, False, False, True]
            processes = [Mock(stdout=[], wait=Mock(return_value=2)), Mock(stdout=[], wait=Mock(return_value=0))]
            with patch.object(continuous, "ROOT", Path(directory)), patch.object(continuous.threading, "Event", return_value=stop), patch.object(continuous.threading, "Thread"), patch.object(continuous.signal, "signal"), patch.object(continuous.logging, "basicConfig"), patch.object(continuous, "RotatingFileHandler"), patch.object(continuous.subprocess, "Popen", side_effect=processes) as spawn:
                self.assertEqual(continuous.main(), 0)
                self.assertEqual(spawn.call_count, 2)
                stop.wait.assert_called_once()


if __name__ == "__main__":
    unittest.main()

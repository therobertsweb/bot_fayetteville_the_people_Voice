from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import bot
from reviewed_adapter import AdminAccessError
from scheduler import UncertainPublication


class AccessRetryTests(unittest.TestCase):
    def test_unconfirmed_send_is_reconciled_before_the_next_cycle(self):
        scheduler, adapter = Mock(), Mock()
        adapter.refresh.return_value = {'news': 1}
        adapter.categories = ('news',)
        scheduler.reconcile.side_effect = [[], [('7', 'publicado')]]
        scheduler.cycle.side_effect = [UncertainPublication('response lost'), []]
        with tempfile.TemporaryDirectory() as root, patch.object(bot, 'PRIVATE', Path(root)), \
             patch.object(sys, 'argv', ['bot.py', '--run']), \
             patch('copyright_guard.require_runtime_clearance'), \
             patch.object(bot, 'Scheduler', return_value=scheduler), \
             patch.object(bot, 'SiteAdapter', return_value=adapter), patch.object(bot, 'Client'), \
             patch.object(bot, 'log'), \
             patch.object(bot.time, 'sleep', side_effect=[None] * 10 + [KeyboardInterrupt()]):
            with self.assertRaises(KeyboardInterrupt):
                bot.main()
        self.assertEqual(scheduler.reconcile.call_count, 2)
        self.assertEqual(scheduler.cycle.call_count, 2)
        scheduler.close.assert_called_once()

    def test_failed_reconciliation_blocks_further_sends(self):
        scheduler, adapter = Mock(), Mock()
        adapter.refresh.return_value = {'news': 1}
        scheduler.reconcile.side_effect = UncertainPublication('article missing')
        with tempfile.TemporaryDirectory() as root, patch.object(bot, 'PRIVATE', Path(root)), \
             patch.object(sys, 'argv', ['bot.py', '--run']), \
             patch('copyright_guard.require_runtime_clearance'), \
             patch.object(bot, 'Scheduler', return_value=scheduler), \
             patch.object(bot, 'SiteAdapter', return_value=adapter), patch.object(bot, 'Client'), \
             patch.object(bot, 'log'), patch.object(bot.time, 'sleep', side_effect=KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                bot.main()
        scheduler.cycle.assert_not_called()

    def test_watch_recovers_access_and_continues_without_restarting(self):
        scheduler, adapter = Mock(), Mock()
        scheduler.reconcile.return_value = []
        adapter.refresh.side_effect = [AdminAccessError('expired access'), {'news': 1}]
        adapter.categories = ('news',)
        scheduler.cycle.return_value = ['7']
        with tempfile.TemporaryDirectory() as root, patch.object(bot, 'PRIVATE', Path(root)), \
             patch.object(sys, 'argv', ['bot.py', '--run']), \
             patch('copyright_guard.require_runtime_clearance'), \
             patch.object(bot, 'Scheduler', return_value=scheduler), \
             patch.object(bot, 'SiteAdapter', return_value=adapter), \
             patch.object(bot, 'Client'), patch.object(bot, 'log'), \
             patch.object(bot.time, 'sleep', side_effect=[None] * 10 + [KeyboardInterrupt()]):
            with self.assertRaises(KeyboardInterrupt):
                bot.main()
        self.assertEqual(adapter.refresh.call_count, 2)
        scheduler.cycle.assert_called_once_with(adapter)
        scheduler.close.assert_called_once()

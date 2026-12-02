import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from monitor import Monitor, safe_error, control

class MonitorTests(unittest.TestCase):
    def test_start_refuses_duplicate(self):
        with tempfile.TemporaryDirectory() as directory, patch('monitor.REGISTRY', Path(directory)/'bots.json'), patch('monitor.registry_read', return_value={'example': {}}), patch('monitor.bot_processes', return_value=[123]), patch('monitor.subprocess.run') as run:
            self.assertIn('ya está ejecutándose', control('start', 'example'))
            run.assert_not_called()

    def test_stop_signals_only_matching_bot(self):
        with tempfile.TemporaryDirectory() as directory, patch('monitor.REGISTRY', Path(directory)/'bots.json'), patch('monitor.registry_read', return_value={'example': {}}), patch('monitor.bot_processes', side_effect=[[123], [123], [], []]), patch('monitor.os.kill') as kill:
            self.assertIn('detenido', control('stop', 'example'))
            self.assertEqual(kill.call_args.args[0], 123)

    def test_unknown_bot_is_rejected(self):
        with patch('monitor.registry_read', return_value={}):
            with self.assertRaisesRegex(RuntimeError, 'no registrado'): control('start', 'missing')

    def test_does_not_recount_old_errors_and_detects_dead_bot(self):
        text = ['ERROR HTTP 429\n', 'ERROR HTTP 429\n', 'ERROR HTTP 429\nPUBLICADO\n']
        def run(args):
            if 'list-panes' in args: return 'bot\t%0\t10\t/tmp/bot\t0\n'
            return text.pop(0)
        with tempfile.TemporaryDirectory() as directory, patch('monitor.sockets', return_value=['/tmp/socket']), patch('monitor.processes', return_value={11:dict(parent=10, name='python3', cpu=0, memory=1)}), patch('monitor.command', side_effect=run):
            m = Monitor({}, Path(directory))
            self.assertEqual(len(m.scan()['issues']), 0)
            self.assertEqual(len(m.scan()['issues']), 0)
            self.assertEqual(m.scan()['bots'][0]['new_successes'], 1)
            self.assertEqual(len(m.events), 0)
        with tempfile.TemporaryDirectory() as directory, patch('monitor.sockets', return_value=['/tmp/socket']), patch('monitor.processes', return_value={}), patch('monitor.command', return_value='bot\t%0\t10\t/tmp/bot\t0\n'):
            self.assertEqual(Monitor({}, Path(directory)).scan()['bots'][0]['status'], 'DETENIDO')

    def test_errors_never_expose_original_text(self):
        self.assertEqual(safe_error('ERROR password=secret HTTP 429 https://private'), 'HTTP 429: límite de solicitudes alcanzado')

    def test_new_rate_limit_is_reported(self):
        captures = iter(['normal\n', 'normal\nERROR HTTP 429\n'])
        def run(args):
            return 'bot\t%0\t10\t/tmp/bot\t0\n' if 'list-panes' in args else next(captures)
        with tempfile.TemporaryDirectory() as directory, patch('monitor.sockets', return_value=['/tmp/socket']), patch('monitor.processes', return_value={}), patch('monitor.command', side_effect=run):
            m = Monitor({}, Path(directory))
            m.scan()
            self.assertIn('1 señales nuevas', m.scan()['issues'][0])

if __name__ == '__main__': unittest.main()

"""One bounded scheduled cycle; launchd handles the next run."""
import fcntl
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime, timezone


def cycle(data):
    from bot import ROOT, run
    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    with (data / 'worker.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        logger = logging.getLogger('gazette.worker')
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = RotatingFileHandler(data / 'worker.log', maxBytes=2_000_000,
                                      backupCount=3, encoding='utf-8')
        logger.addHandler(handler)
        state = {'started_at': datetime.now(timezone.utc).isoformat(), 'status': 'running'}

        def save():
            temp = data / 'worker-status.tmp'
            temp.write_text(json.dumps(state, ensure_ascii=False, indent=2))
            temp.replace(data / 'worker-status.json')

        try:
            save()
            config = json.loads((ROOT / 'config.json').read_text())
            result = run(config, data)
            state.update(result)
            state['finished_at'] = datetime.now(timezone.utc).isoformat()
            save()
            logger.info('Cycle finished: %s; created=%s', state['status'], len(result['created_keys']))
            return 1 if state['status'] == 'delivery_errors' else 0
        except Exception as exc:
            state.update(status='error', finished_at=datetime.now(timezone.utc).isoformat(),
                         error=type(exc).__name__)
            if isinstance(exc, ValueError) and type(exc) is ValueError:
                state['error'] = str(exc)
            save()
            logger.error('Cycle failed: %s', state['error'])
            return 1
        finally:
            logger.removeHandler(handler)
            handler.close()

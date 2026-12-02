"""One scheduled cycle. launchd controls the interval and login startup."""
import fcntl
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sqlite3
from datetime import datetime, timedelta, timezone


def deliver_batch(connection, ids, config):
    from draft_api import send_draft
    from publisher import SiteError
    results = []
    for draft_id in ids:
        from recency import exclusion_reason
        article_row = connection.execute('SELECT article FROM drafts WHERE id=?', (draft_id,)).fetchone()
        if article_row:
            reason = exclusion_reason(json.loads(article_row[0]), config)
            if reason:
                results.append({'draft_id': draft_id, 'status': 'excluded_by_recency', 'reason': reason})
                continue
        exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='draft_deliveries'").fetchone()
        if exists:
            row = connection.execute('''SELECT d.draft_id, d.remote_id, d.state FROM draft_deliveries d
                JOIN drafts a ON a.case_key=d.case_key WHERE a.id=?''', (draft_id,)).fetchone()
            if row and row[0] != draft_id:
                results.append({'draft_id': draft_id, 'status': 'case_already_registered', 'remote_id': row[1]})
                continue
        try:
            results.append(send_draft(connection, draft_id, config))
        except (SiteError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
            # Do not put arbitrary server responses or secrets in unattended logs.
            results.append({'draft_id': draft_id, 'status': 'delivery_error',
                            'error': str(exc) if isinstance(exc, SiteError) else type(exc).__name__})
    return results


def retry_candidates(connection):
    """Retry recent local drafts only; never re-send a confirmed case."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='draft_deliveries'").fetchone()
    deliveries = dict((row[0], row[1:]) for row in connection.execute(
        'SELECT case_key, draft_id, state FROM draft_deliveries')) if exists else {}
    seen, ids = set(), []
    for draft_id, case_key in connection.execute('SELECT id, case_key FROM drafts WHERE created_at>=? ORDER BY created_at DESC', (cutoff,)):
        if case_key in seen:
            continue
        seen.add(case_key)
        prior = deliveries.get(case_key)
        if prior:
            if prior[1] == 'pending':
                # Only reconcile the exact original payload, never a rewritten version.
                original = connection.execute('SELECT created_at FROM drafts WHERE id=?', (prior[0],)).fetchone()
                if original and original[0] >= cutoff:
                    ids.append(prior[0])
        else:
            ids.append(draft_id)
    return ids


def cycle(data):
    from bot import ROOT, db, now, run
    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    with (data / 'worker.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        logger = logging.getLogger('nwa.worker')
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = RotatingFileHandler(data / 'worker.log', maxBytes=2_000_000, backupCount=3, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        logger.addHandler(handler)
        state = {'started_at': now(), 'status': 'running'}

        def save_state():
            temporary = data / 'worker-status.tmp'
            temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2))
            temporary.replace(data / 'worker-status.json')

        try:
            save_state()
            logger.info('Cycle started')
            config = json.loads((ROOT / 'config.json').read_text())
            with db(data / 'bot.sqlite3') as connection:
                retry = deliver_batch(connection, retry_candidates(connection), config)
            state['retry_deliveries'] = retry
            result = run(config, data, emit=False)
            state.update(status=result['status'], research=result['research'], deliveries=result['deliveries'])
            if any(x['status'] == 'delivery_error' for x in retry):
                state['status'] = 'delivery_errors'
            state['finished_at'] = now()
            save_state()
            logger.info('Cycle finished: %s; drafts=%s', state['status'], len(result['draft_ids']))
            return 1 if state['status'] == 'delivery_errors' else 0
        except Exception as exc:
            state.update(status='error', finished_at=now(), error=type(exc).__name__)
            # Known application errors have already been sanitized at the API boundary.
            if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
                state['error'] = str(exc)
            save_state()
            logger.error('Cycle failed: %s. Next attempt at the scheduled interval.', state['error'])
            return 1
        finally:
            logger.removeHandler(handler)
            handler.close()

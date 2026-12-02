from datetime import datetime, timedelta
import json
import re
from urllib.parse import quote

from .common import UTC, atomic_write, now


def safe_text(text):
    return re.sub(r'([\\`*_{}\[\]<>#|])', r'\\\1', ' '.join(text.split()))


def link(text, url):
    return '[' + safe_text(text) + '](' + quote(url, safe=':/?=&%+@,;~.-_') + ')'


def english_news(item):
    item['scope'] = 'Arkansas' if item.get('scope') == 'Arkansas' else 'Election context; location unverified'
    item['result_status'] = 'Unclassified; not a certified result'
    return item


def english_event(item):
    item['title'] = item['title'].replace('Cambio detectado: ', 'Change detected: ').replace('Seguimiento iniciado: ', 'Monitoring started: ')
    item['note'] = 'Check the source. A page change does not confirm figures, dates or winners.'
    return item


def generate(store, config, output):
    stamp = now()
    sources = {s['id']: s for s in config['sources']}
    statuses = []
    for source in config['sources']:
        state = store.state(source['id'])
        statuses.append(dict(id=source['id'], name=source['name'], enabled=source['enabled'],
                             last_attempt=state.get('last_attempt'), last_success=state.get('last_success'),
                             error=state.get('error'), note=source.get('note')))
    cutoff = (datetime.now(UTC) - timedelta(days=config['max_age_days'])).isoformat()
    items = [dict(row) for row in store.db.execute(
        'SELECT * FROM items WHERE published_at>=? OR published_at IS NULL ORDER BY COALESCE(published_at, first_seen) DESC LIMIT 100', (cutoff,))]
    events = [dict(row) for row in store.db.execute(
        "SELECT * FROM events WHERE kind IN ('cambio_oficial','inicio_seguimiento') ORDER BY id DESC LIMIT 30")]
    report = dict(generated_at=stamp, sources=statuses,
                  news=[dict(source=sources[row['source_id']]['name'], first_seen=row['first_seen'],
                             **english_news(json.loads(row['payload']))) for row in items if row['source_id'] in sources],
                  official=[dict(kind=row['kind'], observed_at=row['observed_at'],
                                 **english_event(json.loads(row['payload']))) for row in events])
    lines = ['# Arkansas Election Monitor', '', 'Generated: ' + stamp,
             '', 'English-language election coverage and official source monitoring.',
             'Publication dates and discovery dates are distinct. No winners are projected.',
             '', '## Source status', '']
    for state in statuses:
        status = ('disabled: ' + (state['note'] or 'configuration')) if not state['enabled'] else (
            'ERROR: ' + state['error'] if state['error'] else 'not checked' if not state['last_success'] else 'OK')
        lines.append('- ' + safe_text(state['name']) + ': ' + safe_text(status) + '. Last successful check: ' + str(state['last_success'] or 'none'))
    lines += ['', '## Recent news', '']
    for item in report['news']:
        lines += ['- ' + link(item['title'], item['url']),
                  '  - Source: ' + safe_text(item['source']) + '. Published: ' + str(item['published_at'] or 'publication date unavailable') +
                  '. Discovered: ' + item['first_seen'] + '. Scope: ' + item['scope'] + '.']
    if not report['news']:
        lines.append('No recent election stories collected. See source status.')
    lines += ['', '## Official source changes', '']
    for event in report['official']:
        lines += ['- ' + link(event['title'], event['url']) + ' — ' + event['observed_at'],
                  '  - ' + event['note']]
        for url in event['added_links'][:10]:
            lines.append('  - Added link: ' + link(url, url))
    atomic_write(output / 'boletin.md', '\n'.join(lines) + '\n')
    atomic_write(output / 'boletin.json', json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    return len(report['news'])

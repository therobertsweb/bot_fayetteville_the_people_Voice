"""Original English election briefs from dated metadata and official links.

No source article bodies or photographs are republished. News headlines are
short attributed quotations; observations never establish results or winners.
"""
from datetime import datetime, timedelta
from html import escape
import json
import re

from .common import UTC, digest

DISCLOSURE = ('Prepared by the automated Arkansas Election Desk from the linked sources. '
              'This is a source-monitoring brief, not an independent confirmation of election results.')


def anchor(label, url):
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def headline(value):
    # Limit quotations to 20 words and drop markup from feeds.
    from .common import plain
    words = plain(value).split()
    return ' '.join(words[:20]) + (' …' if len(words) > 20 else '')


def news_section(item, source):
    return (f'<h2>{escape(source["name"])}</h2>'
            f'<p>{escape(source["name"])} covered “{escape(headline(item["title"]))}” '
            f'on {escape(item["published_at"][:10])}.</p>'
            '<p>Follow the link for the full story, its sources and any updates. '
            'The date above refers to the original coverage.</p>'
            f'<p>{anchor("Read the source report", item["url"])}</p>')


def build(store, config, desk, clock=None):
    stamp = clock or datetime.now(UTC)
    cutoff = (stamp - timedelta(days=config['max_age_days'])).isoformat()
    sources = {s['id']: s for s in config['sources'] if s['enabled']}
    healthy = {sid for sid in sources if not store.state(sid).get('error')
               and store.state(sid).get('last_success', '') >= (stamp - timedelta(hours=26)).isoformat()}
    # Undated stories and disabled/stale sources cannot trigger remote articles.
    news = [dict(r) for r in store.db.execute(
        'SELECT * FROM items WHERE published_at>=? AND published_at<=? ORDER BY published_at DESC',
        (cutoff, stamp.isoformat())) if r['source_id'] in healthy]
    officials = [s for sid, s in sources.items() if sid in healthy and s['type'] == 'official']
    result = []
    if desk == 'noticias':
        for row in news:
            item = json.loads(row['payload'])
            title = 'Arkansas election news: ' + headline(item['title'])
            # A short source title is the only quotation used in the article.
            result.append(article(desk, 'news:' + row['key'], title[:100].rstrip(),
                                  news_section(item, sources[row['source_id']]),
                                  [item['url']], stamp, row['published_at']))
    elif desk == 'oficial':
        if officials:
            body = ('<p>Arkansas voters can consult the official resources below for election administration, '
                    'published results and voter education. These pages serve different purposes; '
                    'a link to a results page does not mean a new count or certified result has been released.</p>')
            body += ''.join(f'<p>{anchor(s["name"], s["url"])}</p>' for s in officials)
            body += ('<p>Read the date and status shown on the underlying document before relying on a figure '
                     'or deadline. This directory records available resources and does not announce a change '
                     'to voting rules, a winner or a certification.</p>')
            result.append(article(desk, 'official-resources-v1', 'Arkansas elections: official resources for voters',
                                  body, [s['url'] for s in officials], stamp, stamp.isoformat()))
        for row in store.db.execute("SELECT * FROM events WHERE kind='cambio_oficial' AND observed_at>=? ORDER BY id DESC", (cutoff,)):
            if row['source_id'] not in healthy:
                continue
            event = json.loads(row['payload'])
            # A text-only page change may be a counter or formatting: require a changed link.
            if not event['added_links'] and not event['removed_links']:
                continue
            source = sources[row['source_id']]
            body = (f'<p>Monitoring detected a change in the links on {escape(source["name"])} '
                    f'on {escape(row["observed_at"])}. This timestamp records when the change was observed, '
                    'not when an election event occurred.</p>'
                    f'<p>{len(event["added_links"])} links were added and {len(event["removed_links"])} were removed. '
                    'A link change alone does not establish a new deadline, vote total, result or winner.</p>'
                    f'<p>{anchor("Review the official page", source["url"])}</p>')
            for url in event['added_links'][:5]:
                body += f'<p>{anchor("Newly linked resource", url)}</p>'
            result.append(article(desk, f'official-event:{row["id"]}',
                                  'Arkansas election resource update: ' + source['name'].split(' · ')[-1],
                                  body, [source['url']], stamp, row['observed_at']))
    elif desk == 'boletin' and news:
        # One headline per publisher avoids accumulating quotations from a single source.
        selected, used = [], set()
        for row in news:
            if row['source_id'] not in used:
                selected.append(row)
                used.add(row['source_id'])
        signature = digest('|'.join(r['key'] for r in selected))
        body = ('<p>This edition brings together recent election coverage from the sources listed below. '
                'Stories retain their original publication dates, so inclusion today does not imply that '
                'the reported event happened today.</p>')
        for row in selected:
            body += news_section(json.loads(row['payload']), sources[row['source_id']])
        body += '<h2>Official election information</h2>'
        for source in officials:
            body += f'<p>{anchor(source["name"], source["url"])}</p>'
        result.append(article(desk, 'digest:' + signature, 'Arkansas election briefing — ' + stamp.date().isoformat(),
                              body, [r['url'] for r in selected], stamp, stamp.isoformat()))
    return result


def article(desk, key, title, body, urls, stamp, source_date):
    return dict(key=key, desk=desk, language='en', source_urls=urls, source_date=source_date,
                generated_at=stamp.isoformat(), text_origin='original-template-and-short-attributed-headlines',
                image_origin='none',
                payload=dict(url='election-' + digest(key)[:40], title=title[:100].rstrip(), title_2=title[:90],
                             subtitle='English-language election source monitoring',
                             subtitle_2='English-language election source monitoring',
                             tag_1='Arkansas', tag_2='Elections', categories='news',
                             info='Arkansas Election Desk', photo_link='',
                             content=body + f'<p><em>{escape(DISCLOSURE)}</em></p>'))

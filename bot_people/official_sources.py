"""Read the public JSON used by Never Forgotten's official web application."""
import base64
import binascii
import json
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = 'https://www.neverforgotten.ar.gov'
API = BASE + '/MissingPersons/'
MAX_BYTES = 8_000_000
MAX_PHOTO_BYTES = 5 * 1024 * 1024
FIELDS = ('name', 'caseNumber', 'city', 'dateMissing', 'age', 'gender',
          'height', 'weight', 'eyeColor', 'hairColor', 'originatingAgencyName',
          'originatingAgencyNamePhoneNumber')


def fetch_json(url):
    request = Request(url, headers={'Accept': 'application/json',
                                   'User-Agent': 'NWA-Missing-Persons/1.0'})
    with urlopen(request, timeout=20) as response:
        if not response.geturl().startswith(API):
            raise ValueError('Unexpected source redirect')
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError('Source response too large')
    return json.loads(body)


def parse_date(value):
    return datetime.strptime(value, '%m/%d/%Y').date()


def official_photo(article):
    """Return a photo only when its official case matches this article exactly."""
    detail_urls = sorted({url for url in article.get('source_urls', [])
                          if re.fullmatch(re.escape(API) + r'MissingPersonDetail/[1-9][0-9]*', url)})
    if not detail_urls:
        return None
    matches = []
    for url in detail_urls:
        detail = fetch_json(url)
        same_name = ' '.join(detail.get('name', '').split()).casefold() == \
                    ' '.join(article['person_name'].split()).casefold()
        same_date = parse_date(detail['dateMissing']).isoformat() == article['last_seen_date']
        same_reference = not article.get('case_reference') or \
                         detail.get('caseNumber', '').strip().casefold() == article['case_reference'].strip().casefold()
        if same_name and same_date and same_reference:
            matches.append(detail)
    if len(matches) != 1:
        raise ValueError('La identidad de la foto oficial no coincide de forma única con el artículo.')
    photos = matches[0].get('base64Photos') or []
    if not photos:
        return None
    if not isinstance(photos, list) or not isinstance(photos[0], str):
        raise ValueError('La ficha oficial devolvió una fotografía inválida.')
    if len(photos[0]) > MAX_PHOTO_BYTES * 4 // 3 + 8:
        raise ValueError('La fotografía oficial supera el límite de tamaño.')
    try:
        image = base64.b64decode(photos[0], validate=True)
    except (ValueError, binascii.Error):
        raise ValueError('La fotografía oficial no está codificada correctamente.') from None
    if not image or len(image) > MAX_PHOTO_BYTES:
        raise ValueError('La fotografía oficial supera el límite de tamaño.')
    signatures = [('image/jpeg', 'jpg', image.startswith(b'\xff\xd8\xff')),
                  ('image/png', 'png', image.startswith(b'\x89PNG\r\n\x1a\n')),
                  ('image/gif', 'gif', image.startswith((b'GIF87a', b'GIF89a'))),
                  ('image/webp', 'webp', image.startswith(b'RIFF') and image[8:12] == b'WEBP')]
    for mime, extension, valid in signatures:
        if valid:
            return f'missing-person.{extension}', mime, image
    raise ValueError('La ficha oficial no devolvió un formato de imagen admitido.')


def collect(config, today=None):
    today = today or datetime.now(timezone.utc).date()
    report = {'source': BASE, 'retrieved_at': datetime.now(timezone.utc).isoformat(),
              'coverage': [], 'cases': [], 'urls': []}
    try:
        options = fetch_json(API + 'AllOptions')
        counties = {row['description'].casefold(): row['id'] for row in options['counties']}
    except (OSError, URLError, ValueError, KeyError, TypeError):
        report['coverage'].append({'status': 'unavailable', 'stage': 'county_options'})
        return report
    for county in config['counties']:
        coverage = {'county': county, 'status': 'unavailable', 'recent_details': 0,
                    'excluded_dates': 0, 'detail_errors': 0}
        report['coverage'].append(coverage)
        try:
            county_id = int(counties[county.casefold()])
            url = API + f'MissingPersonsSearch?countyId={county_id}'
            listing = fetch_json(url)
            rows = listing['results']
            if not isinstance(rows, list) or listing['resultsCount'] != len(rows):
                raise ValueError('Incomplete source listing')
            coverage.update(status='ok', records=len(rows), url=url)
            for row in rows:
                try:
                    date = parse_date(row.get('lastContactDate', ''))
                    if not 0 <= (today - date).days <= config.get('max_case_age_days', 30):
                        raise ValueError('Outside date window')
                except (TypeError, ValueError):
                    coverage['excluded_dates'] += 1
                    continue
                try:
                    person_id = int(row['personId'])
                    detail_url = API + f'MissingPersonDetail/{person_id}'
                    detail = fetch_json(detail_url)
                    if parse_date(detail['dateMissing']) != date or detail['name'].casefold() != row['name'].casefold():
                        raise ValueError('Listing and detail disagree')
                    public_url = BASE + f'/details/{person_id}'
                    report['cases'].append({'county': county, 'person_id': person_id,
                        'last_seen_date': date.isoformat(), 'source_urls': [detail_url, public_url, url],
                        'facts': {k: detail[k] for k in FIELDS if k in detail},
                        'status_note': 'Public detail retrieved now; publication date and resolution status require separate verification.'})
                    report['urls'].extend([detail_url, public_url, url])
                    coverage['recent_details'] += 1
                except (OSError, URLError, ValueError, KeyError, TypeError):
                    coverage['detail_errors'] += 1
                    coverage['status'] = 'partial'
        except (OSError, URLError, ValueError, KeyError, TypeError):
            coverage['status'] = 'unavailable'
    report['urls'] = sorted(set(report['urls']))
    return report

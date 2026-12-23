"""Author and licence for every P18 row, from Commons extmetadata.

A P18 row is somebody's photograph. Most Commons licences require the author's
name, so a row without a creditable author and licence cannot be shown: the
credit is fetched here and written beside the file name, and the rows that
cannot be credited are listed so they can be dropped.

    python scripts/fetch_p18_credits.py [--write]
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(HERE, 'data', 'place_images.json')
UA = 'SmartTravellerPhotoAudit/1.0 (credit lookup; contact: dev@smart-ai.runasp.net)'


def strip_html(text):
    value = re.sub(r'<[^>]+>', '', str(text or ''))
    value = value.replace('&amp;', '&').replace('&quot;', '"').replace('&#039;', "'")
    return re.sub(r'\s+', ' ', value).strip()


def fetch(titles):
    url = ('https://commons.wikimedia.org/w/api.php?action=query&format=json'
           '&prop=imageinfo&iiprop=extmetadata&titles=' + urllib.parse.quote('|'.join(titles)))
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=60) as handle:
        return json.loads(handle.read())


def main(write=False):
    data = json.load(open(PATH, encoding='utf-8'))
    images = data['images']
    credits = {}
    files = sorted({name for name in images.values() if name})
    print('%d files' % len(files))

    for start in range(0, len(files), 50):
        chunk = files[start:start + 50]
        titles = ['File:' + name for name in chunk]
        try:
            payload = fetch(titles)
        except Exception as error:
            print('batch %d failed: %s' % (start, type(error).__name__))
            time.sleep(1.5)
            continue
        for page in ((payload.get('query') or {}).get('pages') or {}).values():
            title = page.get('title', '')
            name = title[5:] if title.startswith('File:') else title
            meta = ((page.get('imageinfo') or [{}])[0] or {}).get('extmetadata') or {}
            author = strip_html((meta.get('Artist') or {}).get('value'))
            license_name = strip_html((meta.get('LicenseShortName') or {}).get('value'))
            license_url = strip_html((meta.get('LicenseUrl') or {}).get('value'))
            credits[name] = {
                'author': author,
                'license': license_name,
                'license_url': license_url,
            }
        time.sleep(0.3)

    uncredited = []
    for place_id, name in images.items():
        info = credits.get(name) or {}
        if not info.get('author') or not info.get('license'):
            uncredited.append((place_id, name, info))

    print('credited %d of %d files, uncredited %d' % (
        sum(1 for n in files if (credits.get(n) or {}).get('author') and (credits.get(n) or {}).get('license')),
        len(files), len(uncredited)))

    if write:
        data['credits'] = {place_id: credits.get(name) or {}
                           for place_id, name in images.items()}
        data['meta']['credits_fetched_utc'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        open(PATH, 'w', encoding='utf-8').write(json.dumps(data, ensure_ascii=False))
        print('written')

    for place_id, name, info in uncredited[:20]:
        print('  uncredited', place_id, name[:60], info.get('license') or '-')


if __name__ == '__main__':
    main('--write' in sys.argv)

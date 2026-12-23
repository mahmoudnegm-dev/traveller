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


def clean_credit(text):
    """A Credit line as a credit, not as a paragraph.

    Some archives write a sentence there ("This file was donated to Wikimedia
    Commons as part of a project by the Metropolitan Museum of Art. See the
    Image and Data..."). The card needs the archive's name, so the sentence is
    cut to its first clause and the institution named inside it is kept.
    """
    value = strip_html(text)
    if not value:
        return ''
    if 'donated to wikimedia commons' in value.lower():
        match = re.search(r'\bby the ([^.,;]+)', value, re.I)
        if match:
            return match.group(1).strip()
    if len(value) > 90:
        value = re.split(r'(?<=[.!?])\s', value)[0]
    value = value[:120].strip()

    # An archive that writes its Credit in lower case ("british egyptology
    # school") would print that way under a photograph on a public page. When
    # the whole line has no capital in it, it is presented in title case; small
    # words stay lower case unless they open the name.
    if value and value == value.lower() and not any(ch.isdigit() for ch in value):
        small = {'of', 'the', 'and', 'for', 'at', 'in', 'on', 'de', 'del', 'la', 'le'}
        words = value.split()
        value = ' '.join(
            word if index and word in small else word[:1].upper() + word[1:]
            for index, word in enumerate(words))

    return value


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

    failed = 0

    for start in range(0, len(files), 50):
        chunk = files[start:start + 50]
        titles = ['File:' + name for name in chunk]
        try:
            payload = fetch(titles)
        except Exception as error:
            print('batch %d failed: %s' % (start, type(error).__name__))
            failed += 1
            time.sleep(1.5)
            continue
        for page in ((payload.get('query') or {}).get('pages') or {}).values():
            title = page.get('title', '')
            name = title[5:] if title.startswith('File:') else title
            meta = ((page.get('imageinfo') or [{}])[0] or {}).get('extmetadata') or {}
            artist = strip_html((meta.get('Artist') or {}).get('value'))
            # Commons often carries the archive in Credit and leaves Artist
            # empty: the Museo Egizio photographs are CC0 with only a Credit
            # line. A row with an empty Artist is not an uncredited row until
            # Credit has been read too.
            credit = clean_credit((meta.get('Credit') or {}).get('value'))
            author = artist or credit
            license_name = strip_html((meta.get('LicenseShortName') or {}).get('value'))
            license_url = strip_html((meta.get('LicenseUrl') or {}).get('value'))
            credits[name] = {
                'author': author,
                'author_from': 'Artist' if artist else ('Credit' if credit else ''),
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

    if write and failed:
        print('not written: %d batches failed, the map would be incomplete' % failed)
        return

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

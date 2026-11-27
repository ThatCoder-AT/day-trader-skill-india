"""Bounded official-source HTTP requests. No credentials or access-control bypass."""
import gzip
import http.cookiejar
import io
import json
from pathlib import Path
import time
import urllib.error
import urllib.request
import zipfile

from nse_bse_ticker import EXCHANGES, source_url

DOMAINS = EXCHANGES['NSE'] + EXCHANGES['BSE'] + ('niftyindices.com',)


def fetch(url, attempts=3):
    source_url(url, DOMAINS)
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    headers = {'User-Agent': 'Mozilla/5.0', 'Accept': '*/*',
               'Accept-Language': 'en-IN,en;q=0.9'}
    error = None
    for n in range(attempts):
        try:
            with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as response:
                source_url(response.geturl(), DOMAINS)
                data = response.read()
            if data[:2] == b'\x1f\x8b':
                data = gzip.decompress(data)
            if data[:2] == b'PK':
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    files = [f for f in z.namelist() if f.lower().endswith('.csv')]
                    if len(files) != 1:
                        raise ValueError('expected one CSV in exchange archive')
                    data = z.read(files[0])
            text = data.decode('utf-8-sig')
            if '<html' in text[:500].lower() or '<!doctype' in text[:500].lower():
                raise ValueError('exchange returned an HTML access page instead of data')
            return text
        except (OSError, ValueError) as exc:
            error = exc
            if n + 1 < attempts:
                time.sleep(2 ** n)
    raise ValueError('Official fetch failed for %s: %s; no data fabricated' % (url, error))


def write_json(path, doc):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(doc, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    tmp.replace(path)

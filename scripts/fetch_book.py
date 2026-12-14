"""Fetch an NDL book by its numeric persistent ID, through IIIF."""
import io
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from PIL import Image

PROJECT = Path(__file__).resolve().parents[1]


def validate_book_id(pid):
    pid = str(pid).strip()
    if not re.fullmatch(r'[1-9][0-9]{0,19}', pid):
        raise ValueError('Enter the numeric NDL book ID, for example 2555035.')
    return pid


def _get(session, url):
    for _ in range(6):
        parsed = urlparse(url)
        if parsed.scheme != 'https' or parsed.hostname not in ('dl.ndl.go.jp', 'www.dl.ndl.go.jp') or parsed.port not in (None, 443):
            raise ValueError('The book contains an unsupported image URL.')
        response = session.get(url, timeout=(15, 90), allow_redirects=False)
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get('Location')
            response.close()
            if not location:
                raise ValueError('NDL returned a redirect without a destination.')
            url = urljoin(url, location)
            continue
        try:
            response.raise_for_status()
        except requests.HTTPError as error:
            response.close()
            raise ValueError('NDL could not provide this book or page. Check the ID and whether its images are publicly accessible.') from error
        return response
    raise ValueError('NDL returned too many redirects.')


def _label(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return _label(value.get('@value') or value.get('ja') or value.get('en') or value.get('none') or next(iter(value.values()), ''))
    if isinstance(value, list):
        return ' '.join(filter(None, (_label(item) for item in value)))
    return ''


def _images(manifest):
    try:
        if manifest.get('sequences'):
            return [canvas['images'][0]['resource']['@id'] for canvas in manifest['sequences'][0]['canvases']]
        return [canvas['items'][0]['items'][0]['body']['id'] for canvas in manifest['items']]
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError('This NDL record has no supported public IIIF page images.') from error


def _valid_image(path):
    try:
        with Image.open(path) as image:
            image.load()
        return True
    except (OSError, ValueError):
        return False


def fetch_book(pid, output_root=None, progress=None, session=None):
    """Return title and ordered images; retry reuses completed page downloads."""
    pid = validate_book_id(pid)
    progress = progress or print
    own_session = session is None
    session = session or requests.Session()
    try:
        manifest_url = f'https://dl.ndl.go.jp/api/iiif/{pid}/manifest.json'
        progress('Fetching book information...')
        response = _get(session, manifest_url)
        try:
            manifest = response.json()
        except (ValueError, TypeError) as error:
            raise ValueError('NDL did not return a readable IIIF manifest for this ID.') from error
        finally:
            response.close()
        urls = _images(manifest)
        if not urls:
            raise ValueError('This book has no downloadable pages.')
        output_dir = Path(output_root or PROJECT / 'data/raw').resolve() / pid
        output_dir.mkdir(parents=True, exist_ok=True)
        pages = []
        for number, url in enumerate(urls, 1):
            path = output_dir / f'page_{number:03}.jpg'
            progress(f'Downloading page {number}/{len(urls)}...')
            if not _valid_image(path):
                response = _get(session, url)
                try:
                    content = response.content
                finally:
                    response.close()
                try:
                    with Image.open(io.BytesIO(content)) as image:
                        image.load()
                except (OSError, ValueError) as error:
                    raise ValueError(f'NDL did not return a valid image for page {number}. Retry to resume the download.') from error
                temporary = path.with_suffix('.part')
                temporary.write_bytes(content)
                temporary.replace(path)
            pages.append(path)
        temporary = output_dir / 'manifest.part'
        temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(output_dir / 'manifest.json')
        return dict(book_id=pid, title=_label(manifest.get('label')) or pid, pages=pages, manifest_url=manifest_url)
    except requests.RequestException as error:
        raise ValueError('The download was interrupted. Check the connection and retry the same ID; completed pages will be reused.') from error
    finally:
        if own_session:
            session.close()


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python scripts/fetch_book.py <NDL_ID>')
    try:
        book = fetch_book(sys.argv[1])
    except ValueError as error:
        raise SystemExit(str(error))
    print(f"Downloaded {len(book['pages'])} pages to {book['pages'][0].parent}")

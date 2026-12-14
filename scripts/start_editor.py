"""Shared first-run setup, called by the Windows and Mac Start files."""
import argparse
from contextlib import contextmanager
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
STARTER_BOOKS = ('1183081', '1187580', '2555035', '2555036')
MODEL_COMMIT = '0f80dcef7a605032ec1c784689c69969013a43ae'
MODELS = {
    'parseq-ndl-32x384-tiny-10.onnx': 'fd75b2c435d053fab9f9e563393ee5b6654a41434b2358b50fb63498a2c85b79',
    'rtmdet-s-1280x1280.onnx': 'f46267754d406431f6e035f9e20b8552af8ff1ab5ca13bcac8f4b1abbd02090c',
}


def app_home():
    if os.environ.get('KIBYOSHI_HOME'):
        return Path(os.environ['KIBYOSHI_HOME']).expanduser().resolve()
    if sys.platform == 'win32':
        return Path(os.environ['LOCALAPPDATA']) / 'KibyoshiOCR'
    return Path.home() / 'Library/Application Support/KibyoshiOCR'


@contextmanager
def setup_lock(home):
    """Serialize setup in two Start windows; the OS releases the lock on exit."""
    home.mkdir(parents=True, exist_ok=True)
    with (home / 'setup.lock').open('a+b') as handle:
        handle.write(b'0')
        handle.flush()
        if os.name == 'nt':
            import msvcrt
            for attempt in range(900):
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if not attempt:
                        print('Another Start window is setting up. Waiting...', flush=True)
                    time.sleep(1)
            else:
                raise RuntimeError('Another setup is still running. Wait for it to finish and try again.')
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def install_dependencies(uv):
    requirements = PROJECT / 'requirements-editor.txt'
    fingerprint = hashlib.sha256(requirements.read_bytes()).hexdigest()
    stamp = Path(sys.prefix) / 'kibyoshi-requirements.sha256'
    if stamp.exists() and stamp.read_text(encoding='ascii') == fingerprint:
        return
    print('First-time setup: installing the OCR and viewer dependencies...', flush=True)
    subprocess.run([str(uv), '--no-config', 'pip', 'install', '--python', sys.executable,
                    '--only-binary', ':all:', '-r', str(requirements)], check=True)
    stamp.write_text(fingerprint, encoding='ascii')


def ensure_models():
    import requests
    directory = PROJECT / 'ndlkotenocr-lite/src/model'
    directory.mkdir(parents=True, exist_ok=True)
    for name, expected in MODELS.items():
        target = directory / name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
            continue
        print(f'Downloading OCR model: {name}...', flush=True)
        temporary = target.with_suffix('.downloading')
        url = f'https://raw.githubusercontent.com/ndl-lab/ndlkotenocr-lite/{MODEL_COMMIT}/src/model/{name}'
        try:
            with requests.get(url, stream=True, timeout=(20, 120)) as response:
                response.raise_for_status()
                with temporary.open('wb') as handle:
                    for chunk in response.iter_content(1024 * 1024):
                        handle.write(chunk)
            if hashlib.sha256(temporary.read_bytes()).hexdigest() != expected:
                raise RuntimeError(f'The {name} download was incomplete or changed. Run Start again.')
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def initialize_books(home):
    """Resume an interrupted first run; never replace an existing user manifest."""
    from kibyoshi_eval.corpus import FIELDS, load_manifest
    from kibyoshi_editor.store import TITLES
    from scripts.fetch_book import fetch_book
    manifest = home / 'config/corpus.csv'
    if manifest.exists():
        return manifest
    rows = []
    source_manifest = PROJECT / 'config/corpus.csv'
    source_drafts = PROJECT / 'data/editor'
    # Carry the maintainer's existing local work forward, without shipping it.
    if source_manifest.exists() and any(source_drafts.glob('*/*.json')):
        pages = load_manifest(source_manifest)
        if all(page['image'].is_file() for page in pages):
            print('Keeping your existing local books and corrections...', flush=True)
            for page in pages:
                book, pid = page['book_id'], page['page_id']
                target = home / 'data/raw' / book / (pid + page['image'].suffix)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(page['image'], target)
                rows.append(dict(book_id=book, page_id=pid, image='../' + target.relative_to(home).as_posix(), title=page.get('title') or TITLES.get(book, book)))
            shutil.copytree(source_drafts, home / 'data/editor', dirs_exist_ok=True)
    if not rows:
        for book_id in STARTER_BOOKS:
            print(f'Downloading starter book {book_id}...', flush=True)
            book = fetch_book(book_id, output_root=home / 'data/raw', progress=lambda message: print(message, flush=True))
            for number, image in enumerate(book['pages'], 1):
                rows.append(dict(book_id=book_id, page_id=f'page_{number:03}', image='../' + image.relative_to(home).as_posix(), title=TITLES[book_id]))
    manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary = manifest.with_suffix('.installing')
    with temporary.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS + ['title'])
        writer.writeheader()
        for row in rows:
            writer.writerow(dict.fromkeys(FIELDS, '') | row)
    temporary.replace(manifest)
    return manifest


def prepare_drafts(store):
    from kibyoshi_editor.engine import Engine, open_image, provenance
    missing = [page for page in store.pages if not store.path(page['book_id'], page['page_id']).exists()]
    if not missing:
        return
    engine, info = Engine(), provenance()
    engine.load()
    for number, page in enumerate(missing, 1):
        print(f'Preparing transcription {number}/{len(missing)}: {page["book_id"]}/{page["page_id"]}...', flush=True)
        try:
            lines = engine.run(open_image(page['image']))
        except Exception as error:
            # A difficult imported page must not block access to all saved books.
            print(f'Could not recognize this page: {error}. Open it in the viewer to use the lasso or add lines manually.', flush=True)
            continue
        store.install_draft(page['book_id'], page['page_id'], lines, info)


def choose_port(manifest, preferred):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for port in range(preferred, min(preferred + 20, 65536)):
        try:
            with opener.open(f'http://127.0.0.1:{port}/api/health', timeout=.5) as response:
                info = json.load(response)
            if info.get('app') == 'KibyoshiOCR' and Path(info['manifest']).resolve() == manifest.resolve():
                return port, True
        except (OSError, ValueError, KeyError):
            pass
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', port))
                return port, False
            except OSError:
                pass
    raise RuntimeError('No local port is available. Close an older editor window and try again.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uv', required=True, type=Path)
    parser.add_argument('--setup-only', action='store_true')
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Port must be between 1 and 65535.')
    home = app_home()
    with setup_lock(home):
        install_dependencies(args.uv)
        ensure_models()
        manifest = initialize_books(home)
        from kibyoshi_editor.store import Store
        store = Store(manifest, home / 'data/editor')
        prepare_drafts(store)
    if args.setup_only:
        print(f'Setup complete. Saved work: {home}', flush=True)
        return
    port, running = choose_port(manifest, args.port)
    if running:
        if not args.no_browser:
            webbrowser.open(f'http://127.0.0.1:{port}')
        print('Opened the running editor.', flush=True)
        return
    print(f'Saved work: {home}\nKeep this window open while using the viewer. Close it to stop.', flush=True)
    from kibyoshi_editor.__main__ import serve
    serve(store, port, open_browser=not args.no_browser)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nEditor stopped.')
    except Exception as error:
        print(f'\nCould not start: {error}\nCheck your connection and run the same Start file again. Completed downloads and saved edits are kept.', file=sys.stderr)
        raise SystemExit(1)

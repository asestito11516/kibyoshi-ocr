"""Run with .venv/Scripts/python.exe -m kibyoshi_editor [--batch]."""
import argparse
import io
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from .engine import Engine, ROOT, open_image, provenance
from .store import Store
from .books import BookImporter
from .native_save import save_with_dialog


def serve(store, port, open_browser=False):
    if open_browser:
        import urllib.request
        import webbrowser
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/pages', timeout=2) as response:
                existing = response.headers.get('X-Kibyoshi-Editor') == '1'
        except (OSError, ValueError):
            existing = False
        if existing:
            webbrowser.open(f'http://127.0.0.1:{port}')
            print('Opened the running Kibyoshi editor.', flush=True)
            return
    engine = Engine()
    imports = BookImporter(store, engine)
    pool = ThreadPoolExecutor(max_workers=1)
    jobs = {}

    class Handler(BaseHTTPRequestHandler):
        def send(self, value, status=200, mime='application/json; charset=utf-8'):
            body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Kibyoshi-Editor', '1')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                parts = urlparse(self.path).path.strip('/').split('/')
                if parts == ['']:
                    return self.send((ROOT / 'kibyoshi_editor/static/index.html').read_bytes(), mime='text/html; charset=utf-8')
                if parts == ['app.js']:
                    return self.send((ROOT / 'kibyoshi_editor/static/app.js').read_bytes(), mime='text/javascript; charset=utf-8')
                if parts == ['api', 'pages']:
                    return self.send(store.catalog())
                if parts == ['api', 'health']:
                    return self.send(dict(app='KibyoshiOCR', manifest=str(store.manifest)))
                if len(parts) == 4 and parts[:3] == ['api', 'books', 'jobs']:
                    return self.send(imports.get(parts[3]))
                if parts == ['api', 'export']:
                    threshold = float(parse_qs(urlparse(self.path).query).get('threshold', ['.8'])[0])
                    if not 0 <= threshold <= 1:
                        raise ValueError('Threshold must be between 0 and 1.')
                    return self.send(store.export(threshold), mime='application/zip')
                if len(parts) == 3 and parts[:2] == ['api', 'jobs']:
                    future = jobs.get(parts[2])
                    if future is None:
                        raise ValueError('Unknown OCR job.')
                    return self.send(dict(status='complete', result=future.result()) if future.done() else dict(status='running'))
                if len(parts) == 4 and parts[:2] == ['api', 'page']:
                    return self.send(store.get(*parts[2:]))
                if len(parts) == 4 and parts[:2] == ['api', 'image']:
                    source = store.source(*parts[2:])
                    stream = io.BytesIO()
                    open_image(source['image']).save(stream, format='JPEG', quality=94)
                    return self.send(stream.getvalue(), mime='image/jpeg')
                self.send({'error': 'Not found'}, 404)
            except Exception as error:
                self.send({'error': str(error)}, 400)

        def do_POST(self):
            try:
                # Reject requests from other origins; bind only to loopback.
                if self.headers.get('Origin') not in (None, f'http://127.0.0.1:{port}', f'http://localhost:{port}'):
                    return self.send({'error': 'Origin rejected'}, 403)
                if not self.headers.get('Content-Type', '').startswith('application/json'):
                    raise ValueError('JSON required.')
                size = int(self.headers.get('Content-Length', 0))
                if not 0 < size <= 10_000_000:
                    raise ValueError('Invalid request size.')
                body = json.loads(self.rfile.read(size))
                parts = urlparse(self.path).path.strip('/').split('/')
                if parts == ['api', 'books']:
                    return self.send({'job': imports.start(body.get('book_id', ''))}, 202)
                if parts == ['api', 'save-text']:
                    return self.send(save_with_dialog(body))
                if len(parts) == 4 and parts[:2] == ['api', 'page']:
                    return self.send(store.save(*parts[2:], body, body['revision']))
                if len(parts) == 4 and parts[:2] == ['api', 'ocr']:
                    source = store.source(*parts[2:])
                    points, mode = body.get('polygon'), body.get('mode', 'block')
                    if not points:
                        raise ValueError('Select a region first.')
                    def run():
                        lines = engine.run(open_image(source['image']), points, mode)
                        return dict(lines=lines, provenance=provenance())
                    if sum(not f.done() for f in jobs.values()) >= 4:
                        raise ValueError('OCR queue is full; wait for the current job.')
                    job = uuid.uuid4().hex
                    # Retain only recent completed jobs, preserving in-flight work.
                    if len(jobs) > 100:
                        for key in list(jobs):
                            if jobs[key].done():
                                del jobs[key]
                                if len(jobs) <= 50:
                                    break
                    jobs[job] = pool.submit(run)
                    return self.send({'job': job}, 202)
                self.send({'error': 'Not found'}, 404)
            except RuntimeError as error:
                self.send({'error': str(error)}, 409)
            except Exception as error:
                self.send({'error': str(error)}, 400)

    class LocalServer(ThreadingHTTPServer):
        # Windows SO_REUSEADDR otherwise permits competing listeners on one port.
        allow_reuse_address = False

    server = LocalServer(('127.0.0.1', port), Handler)
    port = server.server_address[1]
    print(f'Kibyoshi editor: http://127.0.0.1:{port}', flush=True)
    if open_browser:
        import webbrowser
        threading.Timer(.5, lambda: webbrowser.open(f'http://127.0.0.1:{port}')).start()
    try:
        server.serve_forever()
    finally:
        server.server_close()
        pool.shutdown(wait=False, cancel_futures=True)
        imports.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true', help='Open the desk in your default browser.')
    parser.add_argument('--manifest')
    parser.add_argument('--output')
    parser.add_argument('--batch', action='store_true', help='Generate fresh scored drafts for missing pages; never overwrite editorial work.')
    parser.add_argument('--export', help='Write a ZIP of all current drafts.')
    args = parser.parse_args()
    store = Store(args.manifest, args.output)
    if args.batch:
        engine = Engine()
        info = provenance()
        failed = []
        for n, page in enumerate(store.pages, 1):
            book, pid = page['book_id'], page['page_id']
            if store.path(book, pid).exists():
                print(f'{n}/{len(store.pages)} {book}/{pid}: retained', flush=True)
                continue
            try:
                lines = engine.run(open_image(page['image']))
                store.install_draft(book, pid, lines, info)
                print(f'{n}/{len(store.pages)} {book}/{pid}: {len(lines)} lines', flush=True)
            except Exception as error:
                failed.append(f'{book}/{pid}: {error}')
                print(f'FAILED {failed[-1]}', flush=True)
        if failed:
            raise SystemExit('\n'.join(failed))
    if args.export:
        from pathlib import Path
        Path(args.export).write_bytes(store.export())
        print(f'Exported {args.export}', flush=True)
    elif not args.batch:
        serve(store, args.port, args.open)


if __name__ == '__main__':
    main()

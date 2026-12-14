import csv
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

import requests
from PIL import Image

from scripts.fetch_book import fetch_book, validate_book_id
from kibyoshi_editor.books import BookImporter
from kibyoshi_editor.store import Store


def image_bytes():
    stream = io.BytesIO()
    Image.new('RGB', (24, 48), 'white').save(stream, format='JPEG')
    return stream.getvalue()


class Response:
    def __init__(self, data=None, content=b'', status=200, headers=None):
        self.data, self.content, self.status_code, self.headers = data, content, status, headers or {}

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def close(self):
        pass


class Session:
    def __init__(self, responses):
        self.responses, self.calls = responses, []

    def get(self, url, **kwargs):
        self.calls.append(url)
        return self.responses[url]


class BookTests(unittest.TestCase):
    def make_store(self, root):
        manifest = root / 'corpus.csv'
        (root / 'old.jpg').write_bytes(image_bytes())
        manifest.write_text('book_id,page_id,image,reference,ndl_text,ndl_json,kuronet_text,kuronet_json,annotations,notes\nold,page_001,old.jpg,,,,,,,keep me\n', encoding='utf-8')
        return Store(manifest, root / 'drafts')

    def book(self, root, count=2):
        paths = []
        for number in range(count):
            path = root / f'new{number}.jpg'
            path.write_bytes(image_bytes())
            paths.append(path)
        return dict(book_id='12345', title='新しい本', pages=paths)

    def test_download_retry_reuses_complete_images_and_preserves_manifest(self):
        base = 'https://dl.ndl.go.jp/api/iiif/12345/'
        urls = [base + '1.jpg', base + '2.jpg']
        manifest = {'label': '本', 'license': 'source terms', 'sequences': [{'canvases': [{'images': [{'resource': {'@id': url}}]} for url in urls]}]}
        session = Session({base + 'manifest.json': Response(manifest), urls[0]: Response(content=image_bytes()), urls[1]: Response(content=b'not an image')})
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, 'valid image'):
                fetch_book('12345', directory, lambda _: None, session)
            self.assertTrue((Path(directory) / '12345/page_001.jpg').is_file())
            self.assertFalse((Path(directory) / '12345/page_002.jpg').exists())
            session.responses[urls[1]] = Response(content=image_bytes())
            result = fetch_book('12345', directory, lambda _: None, session)
            self.assertEqual(result['title'], '本')
            self.assertEqual(len(result['pages']), 2)
            self.assertEqual(session.calls.count(urls[0]), 1)
            self.assertEqual(json.loads((Path(directory) / '12345/manifest.json').read_text(encoding='utf-8'))['license'], 'source terms')

    def test_invalid_ids_rejected_before_any_request(self):
        for value in ('', '../123', 'https://example.com', '1/2', '-1', '0', '1' * 21, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_book_id(value)
        self.assertEqual(validate_book_id(' 12345 '), '12345')

    def test_restricted_book_and_redirect_to_other_host_fail_cleanly(self):
        base = 'https://dl.ndl.go.jp/api/iiif/12345/manifest.json'
        for response in (Response(status=403), Response(status=302, headers={'Location': 'http://127.0.0.1/private'})):
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(ValueError):
                fetch_book('12345', directory, lambda _: None, Session({base: response}))
            
    def test_presentation_three_and_language_label(self):
        base = 'https://dl.ndl.go.jp/api/iiif/12345/'
        manifest = {'label': {'ja': ['本の題名']}, 'items': [{'items': [{'items': [{'body': {'id': base + 'scan.jpg'}}]}]}]}
        with tempfile.TemporaryDirectory() as directory:
            result = fetch_book('12345', directory, lambda _: None, Session({base + 'manifest.json': Response(manifest), base + 'scan.jpg': Response(content=image_bytes())}))
            self.assertEqual(result['title'], '本の題名')

    def test_registration_preserves_rows_columns_titles_and_duplicate_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = self.make_store(root)
            original = store.manifest.read_bytes()
            book = self.book(root)
            store.register_book(book)
            with store.manifest.open(encoding='utf-8', newline='') as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]['notes'], 'keep me')
            self.assertEqual(store.manifest.with_suffix('.csv.bak').read_bytes(), original)
            doc = store.get('12345', 'page_001')
            doc['lines'] = [dict(id='human', text='校正済み')]
            store.save('12345', 'page_001', doc, 0)
            before = store.manifest.read_bytes()
            store.register_book(book)
            self.assertEqual(store.manifest.read_bytes(), before)
            restarted = Store(store.manifest, store.output)
            self.assertEqual(restarted.catalog()[1]['title'], '新しい本')
            self.assertEqual(restarted.get('12345', 'page_001')['lines'][0]['text'], '校正済み')

    def test_background_ocr_preserves_edit_and_reports_partial_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = self.make_store(root)
            book = self.book(root)

            class Engine:
                calls = 0

                def run(self, image):
                    self.calls += 1
                    if self.calls == 2:
                        raise ValueError('test OCR failure')
                    doc = store.get('12345', 'page_001')
                    doc['lines'] = [dict(id='human', text='Human correction')]
                    store.save('12345', 'page_001', doc, 0)
                    return [dict(text='Machine text')]

            importer = BookImporter(store, Engine(), fetcher=lambda *a, **k: book, describe=lambda: {'engine': 'test'})
            job = importer.start('12345')
            importer.pool.shutdown(wait=True)
            state = importer.get(job)
            self.assertEqual(state['status'], 'complete')
            self.assertEqual(state['result']['ocr_failed'][0]['page_id'], 'page_002')
            self.assertEqual(store.get('12345', 'page_001')['lines'][0]['text'], 'Human correction')
            # Duplicate IDs open the registered book without fetching or rerunning OCR.
            duplicate = importer.start('12345')
            self.assertEqual(importer.get(duplicate)['status'], 'complete')

    def test_failed_download_does_not_register_book_and_active_job_reconnects(self):
        with tempfile.TemporaryDirectory() as directory:
            store = self.make_store(Path(directory))
            original = store.manifest.read_bytes()
            entered, release = threading.Event(), threading.Event()

            def fail(*args, **kwargs):
                entered.set()
                release.wait(3)
                raise ValueError('Download interrupted')

            importer = BookImporter(store, object(), fetcher=fail, describe=lambda: {})
            try:
                job = importer.start('12345')
                self.assertTrue(entered.wait(2))
                self.assertEqual(importer.start('12345'), job)
                with self.assertRaisesRegex(ValueError, 'Another book'):
                    importer.start('67890')
            finally:
                release.set()
                importer.pool.shutdown(wait=True)
            self.assertEqual(importer.get(job)['status'], 'failed')
            self.assertEqual(store.manifest.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()

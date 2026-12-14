"""Background NDL download and OCR; progress is polled by the local viewer."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from scripts.fetch_book import fetch_book, validate_book_id
from .engine import ROOT, open_image, provenance


class BookImporter:
    def __init__(self, store, engine, raw_root=None, fetcher=fetch_book, describe=provenance):
        self.store, self.engine = store, engine
        self.raw_root = raw_root or (store.manifest.parent.parent / 'data/raw' if store.manifest.parent.name == 'config' else store.manifest.parent / 'books')
        self.fetcher, self.describe = fetcher, describe
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='book-import')
        self.lock = threading.RLock()
        self.jobs = {}
        self.active = None

    def start(self, book_id):
        book_id = validate_book_id(book_id)
        with self.lock:
            if self.active and self.jobs[self.active]['status'] == 'running':
                if self.jobs[self.active]['book_id'] == book_id:
                    return self.active
                raise ValueError('Another book is loading. Wait for it to finish.')
            job = uuid.uuid4().hex
            self.jobs[job] = dict(book_id=book_id, status='running', message='Starting download...')
            existing = [p for p in self.store.catalog() if p['book_id'] == book_id]
            if existing:
                self.jobs[job].update(status='complete', result=dict(book_id=book_id, page_id=existing[0]['page_id'], page_count=len(existing), ocr_failed=[]))
                return job
            self.active = job
            # Completed job records are only short progress summaries.
            if len(self.jobs) > 50:
                for old in list(self.jobs)[:-25]:
                    if self.jobs[old]['status'] != 'running':
                        del self.jobs[old]
            self.pool.submit(self._run, job, book_id)
            return job

    def get(self, job):
        with self.lock:
            if job not in self.jobs:
                raise ValueError('Unknown book import. Enter the book ID again to reconnect or retry.')
            return dict(self.jobs[job])

    def _update(self, job, **values):
        with self.lock:
            self.jobs[job].update(values)

    def _run(self, job, book_id):
        try:
            book = self.fetcher(book_id, output_root=self.raw_root, progress=lambda message: self._update(job, message=message))
            pages = self.store.register_book(book)
            info = self.describe()
            failed = []
            for number, page in enumerate(pages, 1):
                self._update(job, message=f'Recognizing page {number}/{len(pages)}...')
                if self.store.path(book_id, page['page_id']).exists():
                    continue
                try:
                    lines = self.engine.run(open_image(page['image']))
                    self.store.install_draft(book_id, page['page_id'], lines, info)
                except Exception as error:
                    failed.append(dict(page_id=page['page_id'], error=str(error)))
            self._update(job, status='complete', message='Book loaded.', result=dict(book_id=book_id, page_id=pages[0]['page_id'], title=book['title'], page_count=len(pages), ocr_failed=failed))
        except Exception as error:
            self._update(job, status='failed', error=str(error), message='Book import failed.')

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

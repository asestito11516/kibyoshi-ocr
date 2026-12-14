"""Versioned, atomic drafts and editor-friendly exports. Baselines stay untouched."""
import csv
import datetime
import io
import json
import os
import tempfile
import threading
import uuid
import zipfile
from pathlib import Path

from .engine import ROOT, open_image
from kibyoshi_eval.corpus import load_manifest, read_prediction, sha256

TITLES = {'1183081': "Master Flashgold’s Dream · Vol. 1", '1187580': "Master Flashgold’s Dream · Vol. 2", '2555035': 'Little Miss Cupcap · Vol. 1', '2555036': 'Little Miss Cupcap · Vol. 2'}


class Store:
    def __init__(self, manifest=None, output=None):
        self.manifest = Path(manifest or ROOT / 'config/corpus.csv').resolve()
        self.pages = load_manifest(self.manifest)
        self.output = Path(output or ROOT / 'data/editor')
        self.lock = threading.RLock()
        self.index = {(p['book_id'], p['page_id']): p for p in self.pages}

    def title(self, page):
        return page.get('title') or TITLES.get(page['book_id'], page['book_id'])

    def register_book(self, book):
        """Append a downloaded book atomically, retaining all existing CSV columns."""
        from scripts.fetch_book import validate_book_id
        book_id = validate_book_id(book['book_id'])
        with self.lock:
            original = self.manifest.read_bytes()
            reader = csv.DictReader(io.StringIO(original.decode('utf-8-sig'), newline=''))
            fields, rows = list(reader.fieldnames), list(reader)
            if not any(row['book_id'] == book_id for row in rows):
                if not book['pages'] or any(not Path(path).is_file() for path in book['pages']):
                    raise ValueError('The book download is incomplete. Retry the ID.')
                if 'title' not in fields:
                    fields.append('title')
                for number, image in enumerate(book['pages'], 1):
                    row = dict.fromkeys(fields, '')
                    try:
                        relative = Path(os.path.relpath(Path(image).resolve(), self.manifest.parent)).as_posix()
                    except ValueError:
                        relative = str(Path(image).resolve())
                    row.update(book_id=book_id, page_id=f'page_{number:03}', image=relative, title=book['title'])
                    rows.append(row)
                with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='', dir=self.manifest.parent, suffix='.csv', delete=False) as handle:
                    temporary = Path(handle.name)
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
                try:
                    load_manifest(temporary)
                    self.manifest.with_suffix('.csv.bak').write_bytes(original)
                    temporary.replace(self.manifest)
                finally:
                    temporary.unlink(missing_ok=True)
            self.pages = load_manifest(self.manifest)
            self.index = {(p['book_id'], p['page_id']): p for p in self.pages}
            return [p for p in self.pages if p['book_id'] == book_id]

    def source(self, book, page):
        try:
            return self.index[book, page]
        except KeyError:
            raise ValueError('Unknown book or page.')

    def path(self, book, page):
        self.source(book, page)
        return self.output / book / (page + '.json')

    def get(self, book, page):
        with self.lock:
            path = self.path(book, page)
            if path.exists():
                return json.loads(path.read_text(encoding='utf-8'))
            source = self.source(book, page)
            image = open_image(source['image'])
            try:
                _, raw, _ = read_prediction(source, 'ndl')
            except FileNotFoundError:
                raw = []
            lines = []
            for n in raw:
                box = n.get('bbox')
                if box is None and n.get('boundingBox'):
                    xs, ys = zip(*n['boundingBox'])
                    box = [min(xs), min(ys), max(xs)-min(xs), max(ys)-min(ys)]
                lines.append(dict(id=uuid.uuid4().hex, text=n['text'], machine_text=n['text'], characters=[], bbox=box, reviewed=False, detection_confidence=n.get('confidence'), region_id=None))
            return dict(schema_version=1, book_id=book, page_id=page, title=self.title(source), width=image.width, height=image.height, revision=0, regions=[], lines=lines, reviewed=False, provenance={'engine': 'Existing NDL baseline; character confidence unavailable'}, image_sha256=sha256(source['image']))

    def save(self, book, page, data, expected):
        with self.lock:
            current = self.get(book, page)
            if current['revision'] != expected:
                raise RuntimeError('This page changed in another tab or process. Reload before saving; your local edits remain visible.')
            # Restrict editable fields; source identity and provenance are immutable here.
            for key in ('lines', 'regions'):
                if not isinstance(data.get(key), list):
                    raise ValueError('Draft requires lines and regions.')
            ids = set()
            for line in data['lines']:
                if not isinstance(line.get('text'), str) or '\n' in line['text'] or '\r' in line['text'] or not isinstance(line.get('id'), str) or line['id'] in ids:
                    raise ValueError('Each line needs unique identity and single-line text.')
                ids.add(line['id'])
            current.update(lines=data['lines'], regions=data['regions'], reviewed=bool(data.get('reviewed')), revision=expected+1, updated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
            path = self.path(book, page)
            path.parent.mkdir(parents=True, exist_ok=True)
            encoded = json.dumps(current, ensure_ascii=False, indent=2, allow_nan=False)
            if path.exists():
                history = path.parent / 'history' / page
                history.mkdir(parents=True, exist_ok=True)
                (history / f'{expected:06d}.json').write_bytes(path.read_bytes())
            temp = path.with_suffix('.tmp')
            temp.write_text(encoded, encoding='utf-8')
            temp.replace(path)
            return current

    def install_draft(self, book, page, lines, provenance):
        with self.lock:
            if self.path(book, page).exists():
                return False
            data = self.get(book, page)
            for line in lines:
                line.update(id=uuid.uuid4().hex, region_id=None)
            data.update(lines=lines, provenance=provenance)
            # First draft stores engine provenance alongside normal edit fields.
            saved = self.save(book, page, data, 0)
            saved['provenance'] = provenance
            path = self.path(book, page)
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(path)
            return True

    def catalog(self):
        with self.lock:
            result = []
            for p in self.pages:
                book, page = p['book_id'], p['page_id']
                path = self.path(book, page)
                data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
                result.append(dict(book_id=book, page_id=page, title=self.title(p), ready=path.exists(), reviewed=data.get('reviewed', False), lines=len(data.get('lines', []))))
            return result

    def export(self, threshold=.8):
        stream = io.BytesIO()
        rows = io.StringIO(newline='')
        writer = csv.writer(rows)
        writer.writerow(['book_id', 'page_id', 'line', 'text', 'machine_text', 'low_confidence_positions_1based', 'confidence_unknown', 'reviewed', 'bbox_xywh', 'region_id'])
        with self.lock, zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            for source in self.pages:
                data = self.get(source['book_id'], source['page_id'])
                base = f"{data['book_id']}/{data['page_id']}"
                archive.writestr(base + '.json', json.dumps(data, ensure_ascii=False, indent=2))
                archive.writestr(base + '.txt', '\n'.join(l['text'] for l in data['lines']))
                flagged = []
                for i, line in enumerate(data['lines'], 1):
                    chars = line.get('characters', [])
                    positions = [str(j) for j, c in enumerate(chars, 1) if c['confidence'] < threshold]
                    marked = ''.join('⟦' + c['char'] + '⟧' if c['confidence'] < threshold else c['char'] for c in chars)
                    flagged.append(f'{i:03d}\t{marked if chars else line.get("machine_text", line["text"])}')
                    writer.writerow([data['book_id'], data['page_id'], i, line['text'], line.get('machine_text', ''), ' '.join(positions), not bool(chars), line.get('reviewed', False), json.dumps(line.get('bbox')), line.get('region_id')])
                archive.writestr(base + '.machine-flagged.txt', '\n'.join(flagged))
            archive.writestr('lines.csv', '\ufeff' + rows.getvalue())
            archive.writestr('README.txt', f'UTF-8 editorial drafts. One scan per page_id (a scan may be a spread). TXT: current editor text, one source line per line. JSON: machine text, character scores, source-pixel boxes, polygon regions, corrections and review status. CSV low-confidence positions refer to MACHINE text Unicode code points, starting at 1; not corrected text. machine-flagged.txt marks original machine characters below {threshold} with ⟦ ⟧. Empty character arrays mean unknown confidence. Scores are uncalibrated model scores, not measured accuracy. No automatic modernization. Drafts require human review. Region order is manual; block line order uses NDL XY-cut. Page images remain in data/raw. NDL software: https://github.com/ndl-lab/ndlkotenocr-lite (CC BY 4.0).')
        return stream.getvalue()

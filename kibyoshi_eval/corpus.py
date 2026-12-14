"""Manifest paths are relative to the manifest, never the caller's directory."""
import csv
import hashlib
import json
import re
from pathlib import Path

ENGINES = ('ndl', 'kuronet')
FIELDS = ['book_id', 'page_id', 'image', 'reference', 'ndl_text', 'ndl_json', 'kuronet_text', 'kuronet_json', 'annotations']


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_manifest(path):
    path = Path(path).resolve()
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        if not set(FIELDS) <= set(reader.fieldnames or []):
            raise ValueError(f'Manifest requires columns {FIELDS}')
        pages = list(reader)
    seen = set()
    for page in pages:
        for key in ('book_id', 'page_id'):
            if not re.fullmatch(r'[A-Za-z0-9_-]+', page[key]):
                raise ValueError(f'Unsafe or empty {key}: {page[key]!r}')
        identity = page['book_id'], page['page_id']
        if identity in seen:
            raise ValueError(f'Duplicate page: {identity}')
        seen.add(identity)
        for field in FIELDS[2:]:
            page[field] = (path.parent / page[field]).resolve() if page[field] else None
    if not pages:
        raise ValueError('Manifest contains no pages')
    return pages


def read_prediction(page, engine):
    """Prefer structured output to avoid NDL's added 'Page:' text footer.

    Supported: native NDL JSON or canonical {lines:[{text,bbox?}]} in reading
    order. Plain text remains verbatim; no hidden regex cleans machine output.
    """
    structured, plain = page[f'{engine}_json'], page[f'{engine}_text']
    if structured and structured.is_file():
        data = load_json(structured)
        if 'lines' in data:
            lines = data['lines']
        elif 'contents' in data:
            lines = [line for group in data['contents'] for line in group]
        else:
            raise ValueError(f'Unsupported OCR JSON schema: {structured}')
        if not isinstance(lines, list) or any(not isinstance(line.get('text'), str) for line in lines):
            raise ValueError(f'Invalid OCR lines: {structured}')
        return '\n'.join(line['text'] for line in lines), lines, structured
    if plain and plain.is_file():
        return plain.read_text(encoding='utf-8-sig'), [], plain
    raise FileNotFoundError(f'No {engine} prediction for {page["book_id"]}/{page["page_id"]}')


def load_regions(page, line_count):
    path = page['annotations']
    if not path or not path.is_file():
        return []
    data = load_json(path)
    regions, used = data.get('regions', []), set()
    for region in regions:
        if not isinstance(region.get('id'), str) or not region['id'] or region['id'] == 'unannotated':
            raise ValueError(f'Region needs a nonempty id other than unannotated: {path}')
        lines = region.get('ref_lines', [])
        if not lines or any(type(line) is not int or not 1 <= line <= line_count for line in lines):
            raise ValueError(f'Invalid reference lines in {path}: {region}')
        if len(set(lines)) != len(lines) or used.intersection(lines):
            raise ValueError(f'Overlapping reference-line regions in {path}')
        used.update(lines)
        box = region.get('bbox')
        if box is not None and (not isinstance(box, list) or len(box) != 4 or any(type(v) not in (int, float) for v in box)):
            raise ValueError(f'bbox must be [x,y,width,height]: {path}')
        if not isinstance(region.get('tags', []), list) or any(not isinstance(t, str) for t in region.get('tags', [])):
            raise ValueError(f'Invalid tags in {path}')
    if len({r['id'] for r in regions}) != len(regions):
        raise ValueError(f'Duplicate region ids: {path}')
    return regions

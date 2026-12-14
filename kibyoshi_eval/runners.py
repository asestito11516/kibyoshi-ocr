"""Local NDL runner and configurable KuroNet local/export adapter.

No undocumented web API is assumed. A KuroNet wrapper must produce ordered
result.json in the documented canonical schema, or result.txt.
"""
import datetime
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .corpus import load_json, load_manifest, sha256, write_json


def import_predictions(manifest, engine, source, output, model_label):
    """Import untouched engine exports named BOOK/PAGE.json or BOOK/PAGE.txt."""
    from .corpus import read_prediction
    source, output = Path(source).resolve(), Path(output).resolve()
    records = []
    for page in load_manifest(manifest):
        candidate = source / page['book_id'] / (page['page_id'] + '.json')
        if not candidate.is_file():
            candidate = candidate.with_suffix('.txt')
        if not candidate.is_file():
            records.append(dict(book_id=page['book_id'], page_id=page['page_id'], status='missing_export'))
            continue
        target = output / engine / page['book_id'] / page['page_id']
        if (target / 'result.json').exists():
            raise ValueError(f'Result exists: {target}; use a fresh output directory')
        dummy = dict(page)
        dummy[f'{engine}_json'] = candidate if candidate.suffix == '.json' else None
        dummy[f'{engine}_text'] = candidate if candidate.suffix == '.txt' else None
        text, lines, _ = read_prediction(dummy, engine)
        if not lines:
            lines = [dict(text=line) for line in text.split('\n')]
        target.mkdir(parents=True, exist_ok=True)
        (target / ('raw_export' + candidate.suffix)).write_bytes(candidate.read_bytes())
        record = dict(book_id=page['book_id'], page_id=page['page_id'], engine=engine, model_label=model_label,
                      status='imported', export_sha256=sha256(candidate), source=str(candidate),
                      imported_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        write_json(target / 'result.json', dict(lines=lines, engine=engine, model_label=model_label))
        write_json(target / 'run.json', record)
        records.append(record)
    write_json(output / f'{engine}_import.json', records)
    return records


def run(manifest, engine, output, ndl_root=None, adapter=None, model_label=None, timeout=600, limit=None, resume=False):
    if not model_label:
        raise ValueError('--model-label is required: record actual model/version, especially RURI vs historical KuroNet')
    pages = load_manifest(manifest)
    if limit:
        pages = pages[:limit]
    output = Path(output).resolve()
    config = load_json(adapter) if adapter else None
    if engine == 'kuronet' and (not config or not isinstance(config.get('argv'), list) or not config['argv']):
        raise ValueError('KuroNet requires --adapter pointing to an argv configuration; alternatively import web-service exports')
    records = []
    for page in pages:
        target = output / engine / page['book_id'] / page['page_id']
        target.mkdir(parents=True, exist_ok=True)
        # Prevent consumers from silently reading a stale result after a failed rerun.
        result_path = target / 'result.json'
        if result_path.exists():
            if resume:
                previous = load_json(target / 'run.json')
                if previous.get('status') != 'complete' or previous.get('model_label') != model_label or previous.get('image_sha256') != sha256(page['image']):
                    raise ValueError(f'Resume provenance mismatch: {target}; use a fresh output directory')
                if engine == 'ndl':
                    root = Path(ndl_root).resolve() / 'src'
                    same_code = previous.get('implementation_sha256') == sha256(root / 'ocr.py')
                    same_models = previous.get('model_sha256') == {p.name: sha256(p) for p in (root / 'model').glob('*.onnx')}
                    if not same_code or not same_models:
                        raise ValueError(f'NDL implementation or models changed: {target}')
                elif previous.get('adapter_sha256') != sha256(adapter):
                    raise ValueError(f'KuroNet adapter changed: {target}')
                records.append(previous)
                print(f'{engine} {page["book_id"]}/{page["page_id"]}: reused verified result', flush=True)
                continue
            raise ValueError(f'Result exists: {result_path}. Use a fresh --output run directory.')
        started = time.monotonic()
        record = dict(book_id=page['book_id'], page_id=page['page_id'], engine=engine,
                      model_label=model_label, started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        try:
            from PIL import Image
            with Image.open(page['image']) as image:
                image.verify()
            record['image_sha256'] = sha256(page['image'])
            with tempfile.TemporaryDirectory(prefix='kibyoshi-') as temporary:
                raw = Path(temporary)
                if engine == 'ndl':
                    root = Path(ndl_root).resolve()
                    command = [sys.executable, str(root / 'src' / 'ocr.py'), '--sourceimg', str(page['image']), '--output', str(raw), '--device', 'cpu']
                    cwd = root / 'src'
                    record['implementation_sha256'] = sha256(cwd / 'ocr.py')
                    record['model_sha256'] = {p.name: sha256(p) for p in (cwd / 'model').glob('*.onnx')}
                else:
                    command = [arg.replace('{image}', str(page['image'])).replace('{output}', str(raw)).replace('{book_id}', page['book_id']).replace('{page_id}', page['page_id']) for arg in config['argv']]
                    cwd = (Path(adapter).resolve().parent / config.get('cwd', '.')).resolve()
                    record['adapter_sha256'] = sha256(adapter)
                record['command'] = command
                completed = subprocess.run(command, cwd=cwd, capture_output=True, timeout=timeout)
                (target / 'stdout.log').write_bytes(completed.stdout)
                (target / 'stderr.log').write_bytes(completed.stderr)
                if completed.returncode:
                    raise RuntimeError(f'Engine exit code {completed.returncode}; see stderr.log')
                candidate = raw / (page['image'].stem + '.json') if engine == 'ndl' else raw / 'result.json'
                if candidate.is_file():
                    data = load_json(candidate)
                    if engine == 'ndl':
                        lines = [line for group in data['contents'] for line in group]
                    else:
                        lines = data['lines']
                    if not isinstance(lines, list) or any(not isinstance(line.get('text'), str) for line in lines):
                        raise ValueError('Engine returned invalid lines')
                elif engine == 'kuronet' and (raw / 'result.txt').is_file():
                    lines = [dict(text=line) for line in (raw / 'result.txt').read_text(encoding='utf-8-sig').split('\n')]
                else:
                    raise ValueError('Engine did not produce its required output file')
                for file in raw.iterdir():
                    if file.is_file():
                        (target / ('raw_' + file.name)).write_bytes(file.read_bytes())
                write_json(result_path, dict(lines=lines, engine=engine, model_label=model_label))
            record['status'] = 'complete'
        except Exception as error:
            record.update(status='failed', error=str(error))
        record['elapsed_seconds'] = time.monotonic() - started
        write_json(target / 'run.json', record)
        records.append(record)
        print(f'{engine} {page["book_id"]}/{page["page_id"]}: {record["status"]}', flush=True)
    write_json(output / f'{engine}_run.json', records)
    return records

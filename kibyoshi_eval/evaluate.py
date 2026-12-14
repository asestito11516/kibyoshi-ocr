"""Tables, auditable alignments and line-region error attribution."""
import csv
from collections import Counter, defaultdict
from pathlib import Path

from .corpus import ENGINES, load_json, load_manifest, load_regions, read_prediction, sha256, write_json
from .scoring import policy_digest, score, validate_policy


def write_csv(path, rows, fields):
    with Path(path).open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def evaluate(manifest, policy_path, output):
    policy = load_json(policy_path)
    validate_policy(policy)
    pages = load_manifest(manifest)
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError(f'Report directory is not empty: {output}. Use a fresh output directory to avoid stale alignments.')
    output.mkdir(parents=True, exist_ok=True)
    results, errors, region_rows, line_rows = [], [], [], []
    confusions, exposures, char_errors = Counter(), Counter(), Counter()
    source_hashes = {str(Path(manifest).resolve()): sha256(manifest)}
    for page in pages:
        for engine in ENGINES:
            row = dict(book_id=page['book_id'], page_id=page['page_id'], engine=engine)
            reference_path = page['reference']
            if not reference_path or not reference_path.is_file():
                results.append(dict(row, status='missing_reference'))
                continue
            reference = reference_path.read_text(encoding='utf-8-sig')
            source_hashes[str(reference_path)] = sha256(reference_path)
            try:
                prediction, _, source = read_prediction(page, engine)
            except FileNotFoundError:
                results.append(dict(row, status='missing_prediction'))
                continue
            source_hashes[str(source)] = sha256(source)
            if (source.parent / 'run.json').is_file():
                source_hashes[str(source.parent / 'run.json')] = sha256(source.parent / 'run.json')
            regions = load_regions(page, len(reference.splitlines()) or 1)
            if page['annotations'] and page['annotations'].is_file():
                source_hashes[str(page['annotations'])] = sha256(page['annotations'])
            scored = score(reference, prediction, policy)
            results.append(dict(row, status='scored' if scored['reference_length'] else 'empty_reference',
                                **{key: value for key, value in scored.items() if key not in ('operations', 'reference', 'hypothesis', 'reference_line_lengths')}))
            write_json(output / 'alignments' / engine / page['book_id'] / f'{page["page_id"]}.json', dict(row, **scored))
            line_to_region = {line: region for region in regions for line in region['ref_lines']}
            by_line = defaultdict(Counter)
            for char in scored['reference']:
                exposures[engine, char] += 1
            for op in scored['operations']:
                if op['op'] == 'equal':
                    continue
                by_line[op['ref_line']][op['op']] += 1
                region = line_to_region.get(op['ref_line'], {})
                errors.append(dict(row, **op, region_id=region.get('id', ''), tags=';'.join(region.get('tags', ['unannotated']))))
                confusions[engine, op['op'], op['ref'], op['hyp']] += 1
                if op['ref']:
                    char_errors[engine, op['ref']] += 1
            for line, length in scored['reference_line_lengths'].items():
                counts = by_line[line]
                line_rows.append(dict(row, ref_line=line, reference_length=length, edits=sum(counts.values()),
                                      cer=sum(counts.values()) / length))
            # One row per reviewed region, plus an unannotated remainder. Include
            # correct regions: error-only circles cannot provide a denominator.
            remaining = set(scored['reference_line_lengths']) - set(line_to_region)
            groups = [(r['id'], r['ref_lines'], r.get('tags', [])) for r in regions]
            groups.append(('unannotated', remaining, ['unannotated']))
            for region_id, lines, tags in groups:
                length = sum(scored['reference_line_lengths'].get(line, 0) for line in lines)
                counts = sum((by_line[line] for line in lines), Counter())
                region_rows.append(dict(row, region_id=region_id, tags=';'.join(tags), reference_length=length,
                                        edits=sum(counts.values()), cer=sum(counts.values()) / length if length else None))
    metrics = ['reference_length', 'hypothesis_length', 'edits', 'substitutions', 'deletions', 'insertions', 'cer']
    write_csv(output / 'pages.csv', results, ['book_id', 'page_id', 'engine', 'status'] + metrics)
    write_csv(output / 'errors.csv', errors, ['book_id', 'page_id', 'engine', 'op', 'ref', 'hyp', 'ref_pos', 'hyp_pos', 'ref_line', 'hyp_line', 'region_id', 'tags'])
    write_csv(output / 'lines.csv', line_rows, ['book_id', 'page_id', 'engine', 'ref_line', 'reference_length', 'edits', 'cer'])
    write_csv(output / 'regions.csv', region_rows, ['book_id', 'page_id', 'engine', 'region_id', 'tags', 'reference_length', 'edits', 'cer'])
    write_csv(output / 'confusions.csv', [dict(engine=e, op=o, reference=r, hypothesis=h, count=c) for (e, o, r, h), c in confusions.most_common()], ['engine', 'op', 'reference', 'hypothesis', 'count'])
    write_csv(output / 'characters.csv', [dict(engine=e, character=c, occurrences=n, errors=char_errors[e, c], error_rate=char_errors[e, c] / n) for (e, c), n in sorted(exposures.items())], ['engine', 'character', 'occurrences', 'errors', 'error_rate'])
    summary = []
    for engine in ENGINES:
        for book in ['ALL'] + sorted({p['book_id'] for p in pages}):
            subset = [r for r in results if r['engine'] == engine and (book == 'ALL' or r['book_id'] == book)]
            available = [r for r in subset if r['status'] in ('scored', 'empty_reference')]
            length = sum(r['reference_length'] for r in available)
            edits = sum(r['edits'] for r in available)
            summary.append(dict(engine=engine, book_id=book, expected_pages=len(subset), scored_pages=len(available), reference_length=length, edits=edits, cer=edits / length if length else None))
    write_csv(output / 'summary.csv', summary, ['engine', 'book_id', 'expected_pages', 'scored_pages', 'reference_length', 'edits', 'cer'])
    tag_totals = defaultdict(lambda: [0, 0, 0])
    for r in region_rows:
        for tag in set(r['tags'].split(';')) - {''}:
            totals = tag_totals[r['engine'], tag]
            totals[0] += r['reference_length']
            totals[1] += r['edits']
            totals[2] += 1
    write_csv(output / 'categories.csv', [dict(engine=e, tag=t, reference_length=n, edits=d, regions=k, cer=d/n if n else None) for (e, t), (n, d, k) in sorted(tag_totals.items())], ['engine', 'tag', 'regions', 'reference_length', 'edits', 'cer'])
    # Paired comparison excludes pages lacking either engine. Full coverage remains
    # visible above; unequal subsets must never masquerade as a fair comparison.
    paired_ids = {(r['book_id'], r['page_id']) for r in results if r['engine'] == 'ndl' and r['status'] == 'scored'} & {(r['book_id'], r['page_id']) for r in results if r['engine'] == 'kuronet' and r['status'] == 'scored'}
    paired = []
    for engine in ENGINES:
        subset = [r for r in results if r['engine'] == engine and (r['book_id'], r['page_id']) in paired_ids]
        n, d = sum(r['reference_length'] for r in subset), sum(r['edits'] for r in subset)
        paired.append(dict(engine=engine, pages=len(subset), reference_length=n, edits=d, cer=d/n if n else None))
    write_csv(output / 'paired.csv', paired, ['engine', 'pages', 'reference_length', 'edits', 'cer'])
    code_hashes = {path.name: sha256(path) for path in Path(__file__).parent.glob('*.py')}
    write_json(output / 'provenance.json', dict(policy=policy, policy_sha256=policy_digest(policy), inputs=source_hashes, evaluator_sha256=code_hashes))
    render_examples(pages, region_rows, output)
    return summary


def render_examples(pages, region_rows, output, limit=3):
    """Draw reviewed reference regions, never approximate character boxes."""
    from PIL import Image, ImageDraw, ImageOps
    lookup = {(p['book_id'], p['page_id']): p for p in pages}
    groups = defaultdict(list)
    for row in region_rows:
        if row['region_id'] != 'unannotated':
            groups[row['engine'], row['book_id'], row['page_id']].append(row)
    rendered = 0
    for (engine, book, page_id), rows in sorted(groups.items(), key=lambda pair: -sum(r['edits'] for r in pair[1])):
        if rendered >= limit:
            break
        page = lookup[book, page_id]
        if not page['image'] or not page['image'].is_file():
            continue
        regions = {r['id']: r for r in load_regions(page, 10**9)}
        if not any(regions[row['region_id']].get('bbox') for row in rows):
            continue
        with Image.open(page['image']) as source:
            image = ImageOps.exif_transpose(source).convert('RGB')
        draw = ImageDraw.Draw(image)
        legend = []
        for index, row in enumerate(rows, 1):
            box = regions[row['region_id']].get('bbox')
            if not box:
                continue
            x, y, w, h = box
            if w <= 0 or h <= 0 or x < 0 or y < 0 or x+w > image.width or y+h > image.height:
                raise ValueError(f'Annotation bbox outside EXIF-oriented image: {book}/{page_id} {box}')
            color = '#d33b2f' if row['edits'] else '#007d90'
            draw.rectangle((x,y,x+w,y+h), outline=color, width=max(2,image.width//500))
            draw.text((x+3,y+3), str(index), fill=color, stroke_width=2, stroke_fill='white')
            legend.append(f'{index}: {row["region_id"]}; {row["tags"]}; {row["edits"]}/{row["reference_length"]} edits/reference characters')
        image.thumbnail((1400,1400))
        folder = output / 'examples'
        folder.mkdir(exist_ok=True)
        filename = f'{engine}_{book}_{page_id}.jpg'
        image.save(folder / filename, quality=90)
        (folder / f'{Path(filename).stem}.txt').write_text(
            'Red: region with edits. Teal: region without edits. Boxes identify reference regions.\n'
            + '\n'.join(legend) + '\n', encoding='utf-8')
        rendered += 1

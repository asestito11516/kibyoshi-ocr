import argparse
import sys
from pathlib import Path

from .corpus import ENGINES, FIELDS, load_manifest, read_prediction
from .evaluate import evaluate, write_csv
from .runners import import_predictions, run


def initialize(raw, destination):
    import os
    raw, destination = Path(raw).resolve(), Path(destination).resolve()
    if destination.exists():
        raise ValueError(f'Refusing to overwrite {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    root = raw.parent.parent
    rows = []
    def relative(path):
        return os.path.relpath(path, destination.parent).replace('\\', '/')
    for image in sorted(raw.glob('*/*')):
        if image.suffix.lower() not in ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.jp2'):
            continue
        book, page = image.parent.name, image.stem
        row = dict.fromkeys(FIELDS, '')
        row.update(book_id=book, page_id=page, image=relative(image),
                   reference=relative(root / 'data' / 'reference' / book / f'{page}.txt'),
                   annotations=relative(root / 'data' / 'annotations' / book / f'{page}.json'))
        for engine in ENGINES:
            row[f'{engine}_json'] = relative(root / 'data' / 'runs' / 'available' / engine / book / page / 'result.json')
        rows.append(row)
    write_csv(destination, rows, FIELDS)
    print(f'Created {destination} with {len(rows)} pages. Book IDs are source folders, not confirmed work identities.')


def audit(manifest, output):
    from PIL import Image
    rows = []
    for page in load_manifest(manifest):
        row = dict(book_id=page['book_id'], page_id=page['page_id'])
        try:
            with Image.open(page['image']) as image:
                row.update(width=image.width, height=image.height)
                image.verify()
            row['image_status'] = 'readable'
        except Exception as error:
            row['image_status'] = str(error)
        row['reference_status'] = 'available' if page['reference'] and page['reference'].is_file() else 'missing'
        for engine in ENGINES:
            try:
                _, _, source = read_prediction(page, engine)
                row[engine] = str(source)
            except Exception as error:
                row[engine] = str(error)
        rows.append(row)
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    write_csv(output, rows, ['book_id', 'page_id', 'width', 'height', 'image_status', 'reference_status', 'ndl', 'kuronet'])
    print(f'Audited {len(rows)} pages; {sum(r["image_status"] == "readable" for r in rows)} readable, {sum(r["reference_status"] == "available" for r in rows)} references')


def main():
    parser = argparse.ArgumentParser(description='Kibyoshi OCR baseline and gold-standard evaluation')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='Discover source images into an editable manifest')
    init.add_argument('--raw', default='data/raw')
    init.add_argument('--manifest', default='config/corpus.csv')
    check = commands.add_parser('audit', help='Check images, reference and engine coverage without scoring')
    check.add_argument('--manifest', default='config/corpus.csv')
    check.add_argument('--output', default='data/reports/coverage.csv')
    scorer = commands.add_parser('score', help='Score only with researcher-approved normalization')
    scorer.add_argument('--manifest', default='config/corpus.csv')
    scorer.add_argument('--policy', default='config/normalization.json')
    scorer.add_argument('--output', default='data/reports/baseline')
    runner = commands.add_parser('run', help='Run an engine; keep raw results and provenance')
    runner.add_argument('engine', choices=ENGINES)
    runner.add_argument('--manifest', default='config/corpus.csv')
    runner.add_argument('--output', default='data/runs/available')
    runner.add_argument('--ndl-root', default='ndlkotenocr-lite')
    runner.add_argument('--adapter')
    runner.add_argument('--model-label', required=True)
    runner.add_argument('--timeout', type=int, default=600)
    runner.add_argument('--limit', type=int)
    runner.add_argument('--resume', action='store_true', help='Reuse completed results only if recorded inputs/model/code match')
    importer = commands.add_parser('import', help='Import uncorrected engine text or ordered JSON exports')
    importer.add_argument('engine', choices=ENGINES)
    importer.add_argument('--manifest', default='config/corpus.csv')
    importer.add_argument('--source', required=True)
    importer.add_argument('--output', default='data/runs/available')
    importer.add_argument('--model-label', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'init':
            initialize(args.raw, args.manifest)
        elif args.command == 'audit':
            audit(args.manifest, args.output)
        elif args.command == 'score':
            evaluate(args.manifest, args.policy, args.output)
            print(f'Reports written to {args.output}')
        elif args.command == 'run':
            records = run(args.manifest, args.engine, args.output, args.ndl_root, args.adapter, args.model_label, args.timeout, args.limit, args.resume)
            return int(any(record['status'] == 'failed' for record in records))
        elif args.command == 'import':
            records = import_predictions(args.manifest, args.engine, args.source, args.output, args.model_label)
            print(f'Imported {sum(r["status"] == "imported" for r in records)} / {len(records)} pages')
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.exit(2, f'Error: {error}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())

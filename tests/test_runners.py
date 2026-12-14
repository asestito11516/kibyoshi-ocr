import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from kibyoshi_eval.corpus import FIELDS, load_json, write_json
from kibyoshi_eval.evaluate import write_csv
from kibyoshi_eval.runners import import_predictions, run


class RunnerTests(unittest.TestCase):
    def test_external_adapter_import_and_failure_are_auditable(self):
        with tempfile.TemporaryDirectory(prefix='ocr test ') as temporary:
            root = Path(temporary)
            Image.new('RGB', (80,80), 'white').save(root/'scan with spaces.png')
            row = dict.fromkeys(FIELDS, '')
            row.update(book_id='book', page_id='page_001', image='scan with spaces.png')
            write_csv(root/'corpus.csv', [row], FIELDS)
            write_json(root/'adapter.json', {'argv':[sys.executable, '-c', 'import json,sys; from pathlib import Path; Path(sys.argv[1], "result.json").write_text(json.dumps({"lines":[{"text":"abc"}]}))', '{output}']})
            records = run(root/'corpus.csv', 'kuronet', root/'run', adapter=root/'adapter.json', model_label='synthetic adapter fixture')
            self.assertEqual(records[0]['status'], 'complete')
            canonical = load_json(root/'run/kuronet/book/page_001/result.json')
            self.assertEqual(canonical['lines'][0]['text'], 'abc')
            (root/'exports/book').mkdir(parents=True)
            (root/'exports/book/page_001.txt').write_text('abc\n', encoding='utf-8')
            imported = import_predictions(root/'corpus.csv', 'kuronet', root/'exports', root/'imported', 'test export')
            self.assertEqual(imported[0]['status'], 'imported')
            write_json(root/'bad.json', {'argv':[sys.executable,'-c','import sys; print("failure", file=sys.stderr); sys.exit(7)']})
            failed = run(root/'corpus.csv','kuronet', root/'failed', adapter=root/'bad.json',model_label='test failure')
            self.assertEqual(failed[0]['status'],'failed')
            self.assertIn('7', failed[0]['error'])
            self.assertFalse((root/'failed/kuronet/book/page_001/result.json').exists())


if __name__ == '__main__':
    unittest.main()

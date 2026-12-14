import copy
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from kibyoshi_editor.engine import decode_logits, masked_region, validate_polygon
from kibyoshi_editor.store import Store


class EditorTests(unittest.TestCase):
    def test_lasso_whitens_artwork_outside_polygon(self):
        image = Image.new('RGB', (100, 100), 'black')
        crop, offset = masked_region(image, [[10, 10], [90, 10], [10, 90]])
        self.assertEqual(offset, (10, 10))
        self.assertEqual(crop.getpixel((5, 5)), (0, 0, 0))
        self.assertEqual(crop.getpixel((75, 75)), (255, 255, 255))

    def test_polygon_rejects_invalid_coordinates_and_degenerate_shapes(self):
        for points in ([[0, 0], [1, 1]], [[0, 0], [10, 10], [20, 20]], [[-1, 0], [30, 0], [0, 30]], [[0, 0], [float('nan'), 10], [20, 20]]):
            with self.subTest(points=points), self.assertRaises(ValueError):
                validate_polygon(points, (100, 100))

    def test_scores_follow_greedy_tokens_and_stop_at_eos(self):
        text, chars = decode_logits(np.array([[0, 6, 0], [0, 0, .5], [9, 0, 0], [0, 9, 0]]), ['あ', '𛀁'])
        self.assertEqual(text, 'あ𛀁')
        self.assertEqual(len(chars), 2)
        self.assertGreater(chars[0]['confidence'], .99)
        self.assertLess(chars[1]['confidence'], .8)

    def make_store(self, directory):
        root = Path(directory)
        Image.new('RGB', (100, 100), 'white').save(root / 'scan.png')
        (root / 'baseline.json').write_text(json.dumps({'lines': [{'text': 'あ', 'bbox': [1, 2, 3, 4], 'confidence': .9}]}), encoding='utf-8')
        fields = 'book_id,page_id,image,reference,ndl_text,ndl_json,kuronet_text,kuronet_json,annotations\n'
        (root / 'corpus.csv').write_text(fields + 'test,page_001,scan.png,,,baseline.json,,,\n', encoding='utf-8')
        return Store(root / 'corpus.csv', root / 'drafts')

    def test_save_conflict_history_and_corrected_export(self):
        with tempfile.TemporaryDirectory() as directory:
            store = self.make_store(directory)
            doc = store.get('test', 'page_001')
            # Detection confidence must never be passed off as character confidence.
            self.assertEqual(doc['lines'][0]['characters'], [])
            doc['lines'][0].update(machine_text='あ', characters=[{'char': 'あ', 'confidence': .4}], text='い')
            saved = store.save('test', 'page_001', doc, 0)
            with self.assertRaises(RuntimeError):
                store.save('test', 'page_001', doc, 0)
            saved['lines'][0]['text'] = 'う'
            store.save('test', 'page_001', saved, 1)
            prior = Path(directory) / 'drafts/test/history/page_001/000001.json'
            self.assertEqual(json.loads(prior.read_text(encoding='utf-8'))['lines'][0]['text'], 'い')
            with zipfile.ZipFile(io.BytesIO(store.export())) as archive:
                self.assertEqual(archive.read('test/page_001.txt').decode('utf-8'), 'う')
                self.assertIn('⟦あ⟧', archive.read('test/page_001.machine-flagged.txt').decode('utf-8'))
                self.assertIn('low_confidence_positions_1based', archive.read('lines.csv').decode('utf-8-sig'))
            with self.assertRaises(ValueError):
                store.get('..', 'page_001')

    def test_batch_never_overwrites_corrections(self):
        with tempfile.TemporaryDirectory() as directory:
            store = self.make_store(directory)
            lines = [dict(text='あ', machine_text='あ', characters=[], bbox=[1, 2, 3, 4])]
            self.assertTrue(store.install_draft('test', 'page_001', lines, {'engine': 'test engine'}))
            doc = store.get('test', 'page_001')
            doc['lines'][0]['text'] = '校正'
            store.save('test', 'page_001', doc, doc['revision'])
            self.assertFalse(store.install_draft('test', 'page_001', copy.deepcopy(lines), {}))
            self.assertEqual(store.get('test', 'page_001')['lines'][0]['text'], '校正')


if __name__ == '__main__':
    unittest.main()

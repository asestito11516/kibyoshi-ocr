import csv
import tempfile
import unittest
from pathlib import Path

from kibyoshi_eval.corpus import FIELDS, load_manifest, read_prediction, write_json
from kibyoshi_eval.evaluate import evaluate, write_csv
from tests.test_scoring import POLICY


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        write_json(self.root/'policy.json', dict(POLICY, whitespace='remove'))

    def tearDown(self):
        self.temporary.cleanup()

    def manifest(self, rows):
        rows = [dict(dict.fromkeys(FIELDS, ''), **r) for r in rows]
        write_csv(self.root/'corpus.csv', rows, FIELDS)
        return self.root/'corpus.csv'

    def test_weighted_totals_missing_outputs_regions_and_pairing(self):
        (self.root/'a.txt').write_text('あ\nいう', encoding='utf-8')
        (self.root/'b.txt').write_text('え', encoding='utf-8')
        write_json(self.root/'a.json', {'lines':[{'text':'あ'}, {'text':'いえ'}]})
        write_json(self.root/'b.json', {'lines':[{'text':''}]})
        write_json(self.root/'k.json', {'lines':[{'text':'あいう'}]})
        write_json(self.root/'regions.json', {'regions':[{'id':'one', 'ref_lines':[1], 'tags':['clear_of_picture']}, {'id':'two', 'ref_lines':[2], 'tags':['touching_picture']}]})
        manifest = self.manifest([dict(book_id='book',page_id='a',reference='a.txt',ndl_json='a.json',kuronet_json='k.json',annotations='regions.json'), dict(book_id='book',page_id='b',reference='b.txt',ndl_json='b.json'), dict(book_id='book',page_id='missing')])
        summary = evaluate(manifest, self.root/'policy.json', self.root/'report')
        ndl = next(r for r in summary if r['engine']=='ndl' and r['book_id']=='ALL')
        self.assertEqual((ndl['reference_length'], ndl['edits'], ndl['cer']), (4,2,.5))
        with (self.root/'report'/'paired.csv').open(encoding='utf-8-sig') as f:
            paired = list(csv.DictReader(f))
        self.assertEqual([r['pages'] for r in paired], ['1','1'])
        with (self.root/'report'/'categories.csv').open(encoding='utf-8-sig') as f:
            categories = list(csv.DictReader(f))
        touch = next(r for r in categories if r['engine']=='ndl' and r['tag']=='touching_picture')
        self.assertEqual((touch['reference_length'],touch['edits']), ('2','1'))

    def test_duplicate_ids_and_unsafe_paths_rejected(self):
        manifest = self.manifest([dict(book_id='x',page_id='a'), dict(book_id='x',page_id='a')])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            load_manifest(manifest)
        manifest = self.manifest([dict(book_id='..',page_id='a')])
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            load_manifest(manifest)

    def test_native_ndl_avoids_generated_page_footer(self):
        write_json(self.root/'ndl.json', {'contents':[[{'text':'あ'},{'text':'い'}]]})
        (self.root/'ndl.txt').write_text('あ\nい\n\nPage: 1\n', encoding='utf-8')
        manifest = self.manifest([dict(book_id='x',page_id='a',ndl_json='ndl.json',ndl_text='ndl.txt')])
        self.assertEqual(read_prediction(load_manifest(manifest)[0],'ndl')[0], 'あ\nい')

    def test_scored_region_overlay_and_stale_report_guard(self):
        from PIL import Image
        Image.new('RGB',(120,160),'white').save(self.root/'image.png')
        (self.root/'ref.txt').write_text('あ',encoding='utf-8')
        write_json(self.root/'pred.json', {'lines':[{'text':'い'}]})
        write_json(self.root/'regions.json', {'regions':[{'id':'label','ref_lines':[1],'tags':['text_on_object'],'bbox':[10,20,30,50]}]})
        manifest = self.manifest([dict(book_id='b',page_id='p',reference='ref.txt',ndl_json='pred.json',image='image.png',annotations='regions.json')])
        evaluate(manifest,self.root/'policy.json',self.root/'report')
        self.assertTrue((self.root/'report/examples/ndl_b_p.txt').is_file())
        with Image.open(self.root/'report/examples/ndl_b_p.jpg') as image:
            image.verify()
        with self.assertRaisesRegex(ValueError,'not empty'):
            evaluate(manifest,self.root/'policy.json',self.root/'report')


if __name__ == '__main__':
    unittest.main()

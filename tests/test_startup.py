import csv
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from scripts import start_editor as startup
from kibyoshi_editor.native_save import choose_and_save
from kibyoshi_editor.store import Store
from kibyoshi_eval.corpus import FIELDS, load_manifest


class StartupTests(unittest.TestCase):
    def test_fresh_books_and_subsequent_launch_preserve_manifest_and_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / 'saved work'

            def fetch(book_id, output_root, **kwargs):
                target = output_root / book_id / 'page_001.jpg'
                target.parent.mkdir(parents=True, exist_ok=True)
                Image.new('RGB', (40, 60), 'white').save(target)
                return dict(pages=[target], title='Book')

            with patch.object(startup, 'PROJECT', root / 'fresh checkout'), patch('scripts.fetch_book.fetch_book', side_effect=fetch) as downloader:
                manifest = startup.initialize_books(home)
                self.assertEqual(downloader.call_count, 4)
                self.assertEqual(len(load_manifest(manifest)), 4)
                store = Store(manifest, home / 'data/editor')
                doc = store.get('2555035', 'page_001')
                doc['lines'] = [dict(id='human', text='保存𛀁')]
                store.save('2555035', 'page_001', doc, 0)
                before = manifest.read_bytes()
                startup.initialize_books(home)
                self.assertEqual(downloader.call_count, 4)
                self.assertEqual(manifest.read_bytes(), before)
                self.assertEqual(store.get('2555035', 'page_001')['lines'][0]['text'], '保存𛀁')

    def test_local_migration_keeps_original_files_history_and_reading_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project, home = root / 'checkout', root / 'user data'
            (project / 'config').mkdir(parents=True)
            image = project / 'scan.jpg'
            Image.new('RGB', (40, 60), 'white').save(image)
            source_manifest = project / 'config/corpus.csv'
            with source_manifest.open('w', newline='', encoding='utf-8') as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDS)
                writer.writeheader()
                writer.writerow(dict(book_id='custom', page_id='page_001', image='../scan.jpg'))
            source = project / 'data/editor/custom/page_001.json'
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({'lines': [{'id':'two', 'text':'校正'}, {'id':'one', 'text':'済み'}]}), encoding='utf-8')
            history = source.parent / 'history/page_001/rev_001.json'
            history.parent.mkdir(parents=True)
            history.write_text('history', encoding='utf-8')
            original = source.read_bytes()
            with patch.object(startup, 'PROJECT', project), patch('scripts.fetch_book.fetch_book') as download:
                manifest = startup.initialize_books(home)
                download.assert_not_called()
                self.assertEqual(len(load_manifest(manifest)), 1)
                copied = home / source.relative_to(project)
                self.assertEqual(copied.read_bytes(), original)
                self.assertEqual((home / history.relative_to(project)).read_text(), 'history')
                copied.write_text('new correction', encoding='utf-8')
                startup.initialize_books(home)
                self.assertEqual(copied.read_text(), 'new correction')
                self.assertEqual(source.read_bytes(), original)

    def test_dependency_cache_is_written_only_after_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'requirements-editor.txt').write_text('pillow==12.3.0', encoding='ascii')
            stamp = root / 'kibyoshi-requirements.sha256'
            with patch.object(startup, 'PROJECT', root), patch('sys.prefix', str(root)):
                with patch('scripts.start_editor.subprocess.run', side_effect=subprocess.CalledProcessError(1, 'uv')):
                    with self.assertRaises(subprocess.CalledProcessError):
                        startup.install_dependencies('uv')
                self.assertFalse(stamp.exists())
                with patch('scripts.start_editor.subprocess.run') as install:
                    startup.install_dependencies('uv')
                    startup.install_dependencies('uv')
                    self.assertEqual(install.call_count, 1)

    def test_existing_drafts_are_not_recognized_again(self):
        store = SimpleNamespace(pages=[dict(book_id='book', page_id='page_001')], path=lambda *_: Path(__file__))
        with patch('kibyoshi_editor.engine.Engine') as engine:
            startup.prepare_drafts(store)
            engine.assert_not_called()

    def test_failed_page_does_not_block_other_books(self):
        pages = [dict(book_id='book', page_id='page_001', image='first.jpg'), dict(book_id='book', page_id='page_002', image='second.jpg')]
        with tempfile.TemporaryDirectory() as directory:
            from unittest.mock import Mock
            store = SimpleNamespace(pages=pages, path=lambda *parts: Path(directory).joinpath(*parts), install_draft=Mock())
            with patch('kibyoshi_editor.engine.Engine') as engine, patch('kibyoshi_editor.engine.open_image'), patch('kibyoshi_editor.engine.provenance', return_value={}):
                engine.return_value.run.side_effect = [ValueError('unreadable layout'), [{'text':'次'}]]
                startup.prepare_drafts(store)
                self.assertEqual(engine.return_value.run.call_count, 2)
                store.install_draft.assert_called_once_with('book', 'page_002', [{'text':'次'}], {})

    def test_verified_model_needs_no_download(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            model = root / 'ndlkotenocr-lite/src/model/test.onnx'
            model.parent.mkdir(parents=True)
            model.write_bytes(b'model')
            with patch.object(startup, 'PROJECT', root), patch.object(startup, 'MODELS', {'test.onnx':hashlib.sha256(b'model').hexdigest()}), patch('requests.get') as download:
                startup.ensure_models()
                download.assert_not_called()

    def test_mac_picker_writes_unicode_and_passes_filename_as_argument(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / '日本語 file.txt'
            with patch('sys.platform', 'darwin'), patch('kibyoshi_editor.native_save.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout=str(target)+'\n', stderr='')) as picker:
                result = choose_and_save(dict(filename='book_page_001.txt', text='校正𛀁'))
                self.assertEqual(picker.call_args.args[0][-1], 'book_page_001.txt')
                self.assertFalse(result['cancelled'])
                self.assertEqual(target.read_bytes(), '校正𛀁'.encode())

    def test_mac_picker_cancel_does_not_create_file(self):
        with patch('sys.platform', 'darwin'), patch('kibyoshi_editor.native_save.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout='\n', stderr='')):
            self.assertEqual(choose_and_save(dict(filename='book.txt', text='校正')), {'cancelled':True})


if __name__ == '__main__':
    unittest.main()

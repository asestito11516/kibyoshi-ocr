import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kibyoshi_editor.native_save import choose_and_save, save_with_dialog


class TranscriptionSaveTests(unittest.TestCase):
    def test_plain_utf8_text_in_the_chosen_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'chosen-name.txt'
            text = '校正した第二行\n第一行\n𛀁'
            result = choose_and_save({'filename': '123_page_002.txt', 'text': text}, picker=lambda name: target)
            self.assertFalse(result['cancelled'])
            self.assertEqual(target.read_bytes(), text.encode('utf-8'))
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_cancel_does_not_create_or_change_files(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'existing.txt'
            target.write_text('original', encoding='utf-8')
            result = choose_and_save({'filename': '123_page_001.txt', 'text': 'new text'}, picker=lambda name: '')
            self.assertTrue(result['cancelled'])
            self.assertEqual(target.read_text(encoding='utf-8'), 'original')
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_failed_write_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'existing.txt'
            target.write_text('original', encoding='utf-8')
            with patch('kibyoshi_editor.native_save.tempfile.NamedTemporaryFile', side_effect=PermissionError('read only')):
                with self.assertRaises(PermissionError):
                    choose_and_save({'filename': '123_page_001.txt', 'text': 'new text'}, picker=lambda name: target)
            self.assertEqual(target.read_text(encoding='utf-8'), 'original')

    def test_invalid_requests_do_not_open_a_dialog(self):
        for payload in ({}, {'filename': '../page.txt', 'text': 'text'}, {'filename': 'file.zip', 'text': 'text'}, {'filename': 'page.txt', 'text': None}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                choose_and_save(payload, picker=lambda name: self.fail('Invalid request opened a dialog'))

    def test_worker_receives_current_text_and_cancel_is_harmless(self):
        payload = {'filename': '123_page_001.txt', 'text': '校正\nordered lines'}
        with patch('kibyoshi_editor.native_save.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout='{"cancelled": true}')) as run:
            self.assertTrue(save_with_dialog(payload)['cancelled'])
            self.assertEqual(json.loads(run.call_args.kwargs['input']), payload)
        # A failed worker releases the dialog lock, allowing a subsequent retry.
        with patch('kibyoshi_editor.native_save.subprocess.run', return_value=SimpleNamespace(returncode=1, stdout='{"error":"write failed"}')):
            with self.assertRaisesRegex(RuntimeError, 'write failed'):
                save_with_dialog(payload)
        with patch('kibyoshi_editor.native_save.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout='{"cancelled": true}')):
            self.assertTrue(save_with_dialog(payload)['cancelled'])


if __name__ == '__main__':
    unittest.main()

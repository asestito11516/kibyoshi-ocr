"""Save a transcription through the local operating system's Save As dialog."""
import json
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from .engine import ROOT

SAVE_DIALOG_LOCK = threading.Lock()


def validate_transcription(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('text'), str):
        raise ValueError('Transcription text is required.')
    if not isinstance(payload.get('filename'), str) or not re.fullmatch(r'[A-Za-z0-9_-]+\.txt', payload['filename']):
        raise ValueError('A .txt filename is required.')


def choose_and_save(payload, picker=None):
    validate_transcription(payload)
    if picker is None and sys.platform == 'darwin':
        # macOS provides this picker without requiring a separate Tcl/Tk install.
        script = '''on run argv
try
return POSIX path of (choose file name with prompt "Save transcription" default name (item 1 of argv))
on error number -128
return ""
end try
end run'''
        response = subprocess.run(['/usr/bin/osascript', '-e', script, payload['filename']], capture_output=True, text=True, encoding='utf-8')
        if response.returncode:
            raise RuntimeError(response.stderr.strip() or 'Could not open the Save As dialog.')
        selected = response.stdout.rstrip('\r\n')
    elif picker is None:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)
        try:
            selected = filedialog.asksaveasfilename(
                parent=root, title='Save transcription', initialfile=payload['filename'],
                defaultextension='.txt', filetypes=[('Text files', '*.txt')],
                confirmoverwrite=True)
        finally:
            root.destroy()
    else:
        selected = picker(payload['filename'])
    if not selected:
        return {'cancelled': True}
    target = Path(selected)
    # Do not truncate an existing file until the full transcription is written.
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=target.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload['text'])
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {'cancelled': False, 'filename': target.name}


def save_with_dialog(payload):
    validate_transcription(payload)
    if not SAVE_DIALOG_LOCK.acquire(blocking=False):
        raise RuntimeError('A Save As dialog is already open. Finish or cancel it first.')
    try:
        # A separate GUI process keeps Tk on its own main thread and the server responsive.
        result = subprocess.run(
            [sys.executable, '-m', 'kibyoshi_editor.native_save'],
            input=json.dumps(payload), capture_output=True, text=True, encoding='utf-8',
            cwd=ROOT, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            response = json.loads(result.stdout)
        except ValueError as error:
            raise RuntimeError('Could not open the Save As dialog. Start the editor from your local desktop session.') from error
        if result.returncode or response.get('error'):
            raise RuntimeError(response.get('error') or 'Could not save the transcription.')
        return response
    finally:
        SAVE_DIALOG_LOCK.release()


if __name__ == '__main__':
    try:
        print(json.dumps(choose_and_save(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({'error': str(error)}))
        raise SystemExit(1)

# Kibyoshi OCR

Download this repository with **Code → Download ZIP**, then extract it.

- **Windows:** double-click `Start-Windows.cmd`.
- **Mac:** double-click `Start-Mac.command` (macOS 13 or newer, Intel or Apple Silicon).

The first run downloads a private Python runtime, installs the OCR dependencies,
and prepares the starter books and transcriptions. Leave the window open until
the viewer opens in your browser. No Python installation or typed commands are
needed. On later runs, open the same Start file. `Start-Editor.cmd` also works
as a Windows shortcut to the same setup.

First-time setup needs internet and can take several minutes. Later runs work
offline with downloaded books. See [START-HERE.md](START-HERE.md) for startup,
Mac permissions and saved-work locations, and [EDITOR.md](EDITOR.md) for editing.

This project uses NDL Kotenseki OCR-Lite, developed by the National Diet Library
of Japan and licensed under CC BY 4.0. The original software is available at
https://github.com/ndl-lab/ndlkotenocr-lite. Modifications were made to
`src/ocr.py` for this research project.

The research evaluation workflow is documented in [EVALUATION.md](EVALUATION.md).
Run `.venv/Scripts/python.exe -m kibyoshi_eval --help` from a development environment.

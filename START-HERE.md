# Start Kibyoshi OCR

1. On GitHub, choose **Code → Download ZIP**.
2. Extract the ZIP. Keep the whole extracted folder together.
3. Double-click **Start-Windows.cmd** on Windows or **Start-Mac.command** on Mac.
4. On the first run, wait while setup downloads Python and the OCR dependencies,
   downloads the four starter volumes, and generates their transcriptions.
   The viewer then opens automatically in your browser.

Use the same Start file every time. Keep its command/Terminal window open while
using the viewer; closing that window stops the app. No separate install step,
administrator access, or existing Python installation is needed.

First setup requires internet and may take several minutes. Later launches
reuse the installed files and work offline. Adding a new NDL book needs internet.
If setup is interrupted, run the same Start file again; completed book downloads
and transcriptions are reused. Save error messages if a retry also fails.

On Mac, the `.command` file opens in Terminal. If macOS blocks it, use Finder's
Control-click → **Open** if that option is offered. If you get “permission denied,”
the file may have lost its executable permission; ask the project maintainer
for help. Supported systems: Windows 10/11 x64 and macOS 13+ on Intel or Apple Silicon.

## Saved work and updates

Books, corrections and line ordering are stored separately from the downloaded code:

- Windows: `%LOCALAPPDATA%\KibyoshiOCR`
- Mac: `~/Library/Application Support/KibyoshiOCR`

Back up that entire folder to keep your saved work. To update, stop the old app,
download and extract the new GitHub ZIP, then open its Start file. The new copy
uses the same saved work. Any changed dependencies are installed automatically.
Existing local drafts in this project's `data/editor` are copied into saved work
on first setup if no saved-work library exists yet. The original files remain.

## Maintainer notes

Commit the launchers, `scripts/start_windows.ps1`, `scripts/start_editor.py`,
`requirements-editor.txt`, the editor/engine code and configuration, and these
instructions. Keep `Start-Mac.command` executable in Git (mode `100755`) and
retain `.gitattributes` for its Unix line endings. No separate release ZIP or
GitHub Actions build is needed. Users download the normal repository ZIP.

The launchers download Python 3.13.7 from Astral's standalone Python builds into
the app's private runtime folder and use a pinned [uv](https://docs.astral.sh/uv/)
binary to install dependencies. They do not change system Python or PATH.
Windows extracts the runtime directly; Mac uses uv's Python downloader.
Dependencies install from `requirements-editor.txt` as binary
wheels. Models already in the repository are reused; missing models are fetched
from the pinned upstream NDL source and checked against their SHA-256 hashes.

For isolated tests, set `KIBYOSHI_HOME` to a separate folder. The Windows setup
script accepts `-SetupOnly`, `-NoBrowser` and `-Port`; the Mac launcher accepts
`--setup-only`, `--no-browser` and `--port`. The normal double-click flow needs
none of those options. Keep the existing `.venv` workflow for development if desired.

Windows first-run downloads, offline startup, OCR and saved-work reuse were tested
from a clean extraction with no Python on PATH. Both Mac dependency sets and
download archives were checked, and the Mac script passed a shell syntax check.
Running the full app on an actual Mac still needs verification.

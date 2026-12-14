# Kibyoshi OCR viewer

Download and extract the GitHub ZIP, then double-click `Start-Windows.cmd` on
Windows or `Start-Mac.command` on Mac. First run installs everything automatically;
later runs open the viewer using the same file. See [START-HERE.md](START-HERE.md).

To import another volume, choose **Add new book…** at the bottom of the Book
dropdown and enter its numeric **NDL** ID. The viewer downloads the scans, adds
the volume to the book list, and creates OCR drafts, showing page progress.
Existing books and corrections are preserved. Adding an existing ID opens that
volume instead of duplicating it. If a download fails, enter the same ID again
to resume. New book titles come from NDL. This uses NDL Digital Collections, not
NIJL IDs. Only publicly downloadable IIIF images can be imported.

Imports continue on the server if the browser is closed. Entering the same ID
again reconnects to a running import. Restarting the server interrupts the job;
downloaded pages and saved drafts remain available. Keep the server running
until importing finishes. Failed OCR pages can still be read with the lasso.

1. Choose a book and page.
2. Drag around text on the image to draw a lasso. Click **OCR selection**.
3. Check the result and click **Add text**, or **Cancel**.
4. Correct the numbered lines beside the image. **Add blank line** creates an
   empty field at the bottom for manual typing; it does not run OCR. Use × to
   remove an unwanted line.

Drag a line's number to set its reading order. The full row follows the pointer;
other lines slide aside to show its landing gap. Hold near the top or bottom of
the text pane to scroll. Double-click
the number to type a destination (1 is the first line), then press Enter or click
away. Escape cancels. This works for blank lines and OCR additions. The order
autosaves and is used in downloads.

**Undo** and **Redo** reverse text edits, added/deleted lines, OCR additions and
ordering changes during the current page visit. Ctrl+Z undoes; Ctrl+Y or
Ctrl+Shift+Z redoes (Cmd on macOS). Consecutive typing is grouped. Changing pages
or refreshing clears the undo/redo stacks; saved drafts remain on disk.

Edits autosave. **Save** also saves immediately. **Download text**
opens a local **Save As** dialog so you can choose the folder and filename for
the current page's transcription. Supported browsers use their own picker;
otherwise the local Python app opens the system dialog. It saves one UTF-8 `.txt` file containing your
current edits in reading order, one source line per line. It includes no ZIP,
CSV, JSON, confidence markers or page images. Cancel closes the dialog without
writing a file. The suggested filename includes the book ID and page number.

Yellow highlights refer to uncertain characters in the original machine text,
shown below the relevant editable line. The cutoff is a model score of 0.80;
scores are uncalibrated. Corrections do not inherit machine confidence scores.

Zoom enlarges the image. Clear selection or Escape cancels a lasso. Focusing a
text line outlines its source box when available. Clicking inside a blue OCR box
scrolls to and selects its matching editable text. Dragging on the image still
draws a lasso; a simple click does not start a new OCR selection.

With the Start files, drafts are stored in `data/editor/BOOK/PAGE.json` inside
`%LOCALAPPDATA%\KibyoshiOCR` on Windows or
`~/Library/Application Support/KibyoshiOCR` on Mac. Existing corrections and saved
region coordinates are preserved. Earlier saves remain in the page's `history`
folder. Keep the server console open while using the viewer.

From PowerShell in the project folder:

```powershell
.venv/Scripts/python.exe -m kibyoshi_editor --open
```

The source command above uses the project's `config/corpus.csv` and `data/editor`;
the automatic Start files use the separate saved-work folder. The local NDL
OCR engine runs on masked selections; pixels outside the lasso are whitened.
Historical spelling is preserved. NDL OCR-Lite attribution and licenses remain
in README.md and ndlkotenocr-lite/.

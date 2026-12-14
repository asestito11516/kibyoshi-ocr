# OCR scoring and baseline usage guide

Run commands from `C:\Users\jazzm\kibyoshi-ocr` with the existing Python environment.

## 1. Set the corpus and reference files

Edit `config/corpus.csv`. Each row identifies one scan with a unique `book_id`
and `page_id`, its image, human reference, engine outputs, and optional region
annotations. Paths are relative to the manifest. Select the agreed three books
and roughly thirty pages per book. Confirm whether a page means a scan/spread
or one printed page.

The current manifest contains the 36 available scans, not an approved ninety-page
corpus. NDL predictions for those scans are in `data/runs/available/ndl`.
Four scans produced no detected text; a division-by-zero fix lets NDL save valid
empty predictions. Original failure logs are retained with those runs.

Put the human UTF-8 transcriptions at the reference paths in the manifest,
with one transcribed line per source line in agreed reading order.

## 2. Agree on normalization before scoring

`config/normalization.json` is unapproved. The researcher chooses the rules:

- `unicode`: `none`, `NFC`, `NFD`, `NFKC`, or `NFKD`.
- `whitespace`: `preserve`, `remove`, or `remove_linebreaks`.
- `replacements`: explicit mappings of equivalent forms; an empty value deletes a form.
- `approved_by` and `approved_on`: name and ISO approval date (`YYYY-MM-DD`).

Agree on historical kana, old/new kanji, hentaigana representation, voicing and
repetition marks, punctuation, spaces and line breaks. Also agree on transcription
scope, including ruby, warichu, captions, stamps and illegible/editorial notation.
No Japanese modernization is automatic. Scoring refuses an unapproved policy.

Unicode normalization runs first, then simultaneous longest-match replacements,
then whitespace handling. Replacements do not cascade or span lines. UTF-8 BOM
and CR/CRLF newline handling are applied equally to both texts. Terminal newlines
count when whitespace is preserved.

## 3. Run the engines

For a new NDL run:

```powershell
.venv/Scripts/python.exe -m kibyoshi_eval run ndl --output data/runs/study-01 --model-label 'actual NDL model/version'
```

Update the manifest prediction paths to the new run directory. Each page has
`result.json`, raw output, logs and a run record. Existing results are not silently
overwritten. `--limit N` runs a subset; `--timeout N` sets seconds per page.
`--resume` reuses completed results only when recorded inputs and code/model hashes
match. The existing run includes pages processed before and after the no-text
crash fix, so a full resume against the changed engine source is rejected; use
a fresh output directory for a uniform future study run.

KuroNet still needs the chosen model/service and access. The current service uses
RURI: https://codh.rois.ac.jp/kuronet/ . Confirm whether this service or historical
KuroNet is intended. No undocumented service API has been implemented.

For untouched service exports, save ordered text as `EXPORTS/BOOK/page_NNN.txt`
or ordered JSON in the format below, then import:

```powershell
.venv/Scripts/python.exe -m kibyoshi_eval import kuronet --source C:/path/to/exports --output data/runs/study-01 --model-label 'actual KuroNet or RURI model/version'
```

For a local build, configure `config/kuronet-adapter.example.json` with the actual
wrapper command and working directory, then run:

```powershell
.venv/Scripts/python.exe -m kibyoshi_eval run kuronet --adapter config/kuronet-local.json --output data/runs/study-01 --model-label 'actual model/checkpoint'
```

The wrapper receives `{image}`, `{output}`, `{book_id}` and `{page_id}` and must
write `result.txt` or `result.json` in its output directory. Canonical JSON is:

```json
{"lines": [{"text": "日本語", "bbox": [100, 200, 40, 300]}]}
```

Lines must already be in engine reading order; bbox is optional. A native service
export needs a verified conversion into this format or ordered text. A sample
export is needed to implement that conversion. Native NDL JSON is supported
and preferred over its text files, whose added `Page:` footer is not OCR text.
Plain text is otherwise scored verbatim.

## 4. Score and analyze errors

```powershell
.venv/Scripts/python.exe -m kibyoshi_eval score --output data/reports/study-01
```

Use a fresh/empty output directory. CER is exact Levenshtein edit distance divided
by the number of reference Unicode code points. Page alignment handles unequal
line counts and retains reading-order errors. Aggregate CER sums edits and
reference lengths. Empty-reference CER is undefined; CER can exceed 100%.
Missing references or predictions are reported rather than assigned scores.

The output contains:

- `pages.csv`, `summary.csv`: page scores and per-book/overall weighted totals.
- `paired.csv`: engine comparison on the same nonempty-reference pages.
- `errors.csv`, `lines.csv`, `alignments/`: edit operations and source-line attribution.
- `confusions.csv`, `characters.csv`: character confusions and occurrence-based error rates.
- `regions.csv`, `categories.csv`: layout-condition counts, denominators and CER.
- `examples/`: up to three annotated page images with numbered text legends.
- `provenance.json`: normalization policy and input/code hashes for reproduction.

For picture-boundary and small-text analysis, annotate reference regions using
`config/regions.example.json` and set each page's annotation path in the manifest.
Replace all example coordinates and tags with reviewed values. Each reference
line belongs to at most one region. Boxes use EXIF-oriented source-image pixels,
`[x,y,width,height]`. Define `touching_picture`, `clear_of_picture`, `small_text`
and comparison labels with the researcher. Include correctly recognized text
under the same conditions so category rates have denominators.

Region scores attribute the global page alignment. Insertions attach to the next
reference character, or the last at EOF. Source line numbers are one-based;
character positions refer to zero-based normalized-text offsets. Tags can overlap,
so their totals are not additive. Unannotated text is not automatically a control.
The existing red-marked originals can inform reviewed region labels; a circle
alone does not supply a transcription or establish an error rate.

## Still needed to complete the study

- Human transcriptions and normalization decisions/approval.
- The exact three-book page selection, missing scans and volume/page mapping.
- References for every page requiring CER: ten references permit ten page scores.
- KuroNet model/service access and an untouched sample output.
- Reviewed layout labels and source coordinates for failures and comparison text.

No accuracy scores or picture-boundary finding have been produced without these inputs.

## Checks

```powershell
.venv/Scripts/python.exe -m kibyoshi_eval audit
.venv/Scripts/python.exe -m unittest discover -v
```

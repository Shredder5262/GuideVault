# Recognition benchmark (v39 foundation)

The benchmark is intentionally separate from the scanner. It never writes publication metadata, relationships, or indexes. It does not yet train a model. A verified truth file is the first portable, human-labelled correction artifact. Keep captures and truth in a separate local folder; do not commit private library exports or feed holdout truth into recognition rules.

## Capture an existing scan

Run the Python script in the GuideVault container:

```
python recognition_benchmark.py list --title "Total Saturn"
python recognition_benchmark.py capture --key DOCUMENT_KEY --partition development
```

Use `/opt/guidevault-vision/bin/python /opt/guidevault-vision/recognition_benchmark.py` in the deployed container. Redirect JSON stdout to a local file, retaining engine revision and case partition in the filename. `capture` validates the document identity and requires a complete published scan. It includes evidence from the exact published run or the persistent index, not the latest arbitrary recovery attempt. It contains magazine OCR and catalog candidates; treat as local project data.

Use `--partition holdout` for issues that are excluded from tuning. Freeze baseline captures **before** rerunning an issue with a new engine. Keep independent publications in the holdout set; a known failure is not a blind test. Do not revise the expected labels based on model output. If a holdout is used for tuning, move it out of the evaluation set and replace it with a new one. The tool checks matching case and truth partitions but does not enforce your dataset partition across separate files.

## Annotate and score

On a machine with the Python scripts available:

```
python vision/recognition_benchmark.py truth-template --capture case.json > truth.json
python vision/recognition_benchmark.py score --capture case.json --truth truth.json
```

Set `verified: true` only after independently checking the original pages and include a verification note. `null` means not assessed; `[]` means verified absent. `toc_pages` contains digital page numbers of the contents pages. `categories` lists printed category names. `entries` contains exhaustive TOC rows, e.g. `{"section":"Reviews","title":"Game II","printed_page":42,"digital_page":43}`. Omit `digital_page` when digital mapping has not been verified. Use an empty section for ungrouped rows. `games` is optional and must be an exhaustive expected set of canonical catalog game titles/platforms for the entire issue before scoring game precision/recall. For example `{"title":"Game II","platform":"Sega Saturn"}`. If the catalog is not known to cover all games, measure TOC recognition separately rather than grading against an invented exhaustive catalog.

The scorer compares normalized typography and conjunctions, not shortened or guessed titles. Unreadable titles are missed labels. It scores TOC pages, categories, title identity, printed folio multisets (within sections), paired title/folio, and title/digital mapping independently. Full game precision and recall are optional. A missing structural snapshot in a legacy report remains unmeasured. `analysis_seconds` is Python analysis time, not original indexing or UI time.

`local-fixtures/benchmark_total_saturn_003_truth.json` is a manually transcribed development case, not holdout. It does not provide a fully verified LaunchBox catalog or digital mapping. New v39 reports contain `structural_contents` (before catalog-guided title repair; may include alternate page-level OCR), and `printed_contents` after all recovery and matching. They can be measured separately without treating catalog matches as OCR ground truth.

## v41 cover-and-contents-first analysis

`front-matter.json` captures the catalog-independent TOC stage, including the
opening page range, cover evidence availability, chosen recovery method, and
structural records. `reading-plan.json` describes the search order and any
review continuation pages deliberately deferred. The published report includes
`front_matter`, `reading_plan`, `searched_pages`, and `complete_planned_discovery`.
A targeted scan is explicitly non-exhaustive when pages were deferred; do not
infer absence of a game from that scan or compare its recall to a full scan
without recording the scope. Unmapped/ambiguous sections and the issue tail
are retained for discovery. Existing document index validation remains mandatory
in v41; this change reorders content analysis, not the reader's indexing job.

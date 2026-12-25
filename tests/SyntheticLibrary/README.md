# GuideVault synthetic library

Run from the repository root using Python 3.8+ with the standard library.

    python tests/SyntheticLibrary/synthetic_library_smoke.py
    python tests/SyntheticLibrary/synthetic_library_smoke.py --profile standard
    python tests/SyntheticLibrary/synthetic_library_smoke.py --profile stress

The unified runner registers synthetic-library as a Python suite. Only smoke runs
by default. The suite accepts the runner's --dotnet and --configuration options
for compatibility. It never starts GuideVault or contacts a service. The runner
still builds the application before Python suites.

## Reuse

    python tests/SyntheticLibrary/library.py --profile smoke --output PATH_TO_NEW_TEMP_FOLDER

Choose a new, disposable directory outside the repository and live library.
Existing paths are refused. The standalone generator leaves the output for
inspection. The smoke suite creates and removes its own temporary folders.

- library/ holds Game Manuals, Strategy Guides, Magazines and Hardware Manuals.
  Only use these folders as source inputs in a disposable application instance.
- LaunchBox.xml contains five artificial game records. It is a test input,
  not an export of a user's LaunchBox database.
- expected.json lists logical IDs, relative paths, page counts, hashes,
  classification inputs, candidate matches, the duplicate pair and fault cases.
  Only the primary PDF and CBZ files count toward the document totals.
- cases.json is the checked-in definition of the 25 base cases. Standard
  (250) and stress (10000) keep the same first 25 and append valid documents.
  The large profile measures document volume, not realistic book sizes.

## Expected cases

1 and 9 are byte-identical. 1, 2 and 3 share a title across platforms
and regions. 24 has two exact candidate matches. 8 has conflicting publishers.
10 and 11 are intentionally damaged. 14 has no readable pages. 12 and 23
contain malformed metadata. 20 is temporarily moved and restored by the suite.
21 stores pages in the order 10, 2, 1 to test numeric ordering later.

The item envelope follows guidevault.item-metadata.v1. Fixture conventions use
guidevault.json in CBZs and <filename.ext>.guidevault.json for companions.
Verify names, field mappings, precedence and LaunchBox matching against the
current application in the scanner integration tests. Expected candidates are
fixture inputs, not a prediction that the scanner will accept every match.
The generated hashes check file integrity within each run. Do not compare
compressed bytes across distinct zlib versions.

## Boundaries

Never copy production data, keys, database files, thumbnails or private paths
into these cases. No external artwork, downloads or licensed test books are
needed. Do not commit generated libraries. The regression suite validates the
fixture contract. Application scan, reader, conversion and upgrade assertions
belong to the integration suites.

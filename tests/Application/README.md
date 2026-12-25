# GuideVault application regression (28E)

Run from the repository root with the Phase 28B runner.

    ./scripts/Invoke-GuideVaultTests.ps1 -Suite application-regression

The suite accepts --dotnet and --configuration. To rerun directly after building
the same revision, use the following command.

    python tests/Application/application_regression_smoke.py --configuration Release

The application runs twice on loopback using the same disposable data root.
Only the child process receives the test settings. Its environment excludes
inherited GuideVault settings, credentials, license variables and Kestrel bindings.
The test has no option to point it at an existing server or library.
Temporary files include the source fixtures, copied library, server log,
application data, generated PDF and temporary profiles. They are removed on normal
completion or exceptions. Forced termination can leave a gv28e-* temporary folder.

The input adapter maps the 28D fixture labels to the current spaced kind names
and uses a separate directory for each loose guidevault.json. The initial fixture
generator remains unchanged. The test requires all 22 structurally readable
documents (including two with malformed metadata). The ordinary scanner can
defer validation of the other three, so their index presence is not asserted.

Checks include cookie enforcement, task-specific scan completion, four kinds,
embedded metadata priority, PDF companion loading, Unicode, query filtering,
natural numeric image order, nested archive paths, PDF bytes, invalid pages,
non-mutating bulk preview, manual publisher edits, provenance lookup, bookmarks,
rescan and restart persistence, synthetic LaunchBox catalog sync, literature
response counts and a CBZ-to-PDF copy with source preservation.

No deployed instance, external connector, browser automation, PDF rasterizer,
upgrade migration or Docker image is tested here. The license is a build-time
requirement. The CI workflow runs this suite through mandatory discovery.

# Field-level metadata provenance (issue #25D)

This increment adds an administrator-only, read-only view in each publication's
Metadata tab, **Field sources and previous values**. It records future tracked
override writes, not a reconstructed history of existing files.

## Storage and attribution

- A field's server-owned record is stored within its normal metadata override.
  Metadata values and provenance therefore persist through the same atomic file
  replacement. No separate database or library-wide migration is required.
- A record contains the current recorded value, origin label, origin category,
  operation, UTC timestamp, immediate previous value (if known), and previous
  source (if the old value matched a recorded value). There is no unbounded
  audit journal. Previous values add some storage overhead.
- Existing values without a record are displayed as **Legacy / unknown**,
  regardless of the old publication-level metadata source label.
- A value that no longer matches its last recorded write is not presented as
  having that old source. The detail view reports the mismatch.
- Ordinary no-op edits, blank imports, skipped locks and unrelated fields do
  not acquire new provenance. Exact canonicalization takes place first.
- If an item is not loaded, provenance describes a stored override write, not
  a verified change to the visible publication. An absent prior override means
  the previous value is unknown. This distinction appears in the source view.
- The client may report sources for a submission (IGDB, Open Library, manual
  editing, CSV or JSON). The grid reports sources for individual staged
  fields, including a manual correction of an imported field. These are
  explicitly reported labels, never authority to bypass protection. Actual
  native JSON imports, strategy platform lookups and magazine catalog commits
  identify their server-side operation. Export and rename record actual edits
  submitted through those forms, not a fictional import from an unused file.
- The server ignores imported provenance objects. Only the server assigns
  timestamps and previous values. The field-source hints accepted from bulk
  requests are limited to known tracked fields and recognized labels.
- File organization/conversion preservation snapshots do not claim new
  origins. Catalog undo restores the prior metadata override and its prior
  provenance together. Removing an override also removes its provenance.
- Metadata provenance is not included in the reader or LaunchBox DTO, native
  JSON export, or the bulk-save response. Read access uses administrator
  authorization and the existing visible-library check.

This increment covers 55 publication fields. Personal notes, connectivity and
link fields, technical resolver confidence, locks and workflow status are not
tracked as publication values. Automatic filesystem scans and direct embedded
metadata inference are not provenance writes in this increment; previously
scanned or newly inferred values without a recorded override remain unknown.
It does not change DreamPause or LaunchBox synchronization/matching behavior.

## Proposed ownership for Phase 25E (not enforced yet)

| Field family | Preferred evidence |
| --- | --- |
| Manual or guide title, publication publisher, ISBN, cover/publication date, language and region | Deliberate user edit, then publication-specific embedded metadata or reviewed publication lookup |
| Game title, developer, game publisher, release year | Deliberate user edit, then explicit linked game record or reviewed game lookup |
| Platforms and topic lists | Deliberate user edit, then publication-specific metadata and reviewed resolver or scanner results |
| Filename-derived values | Lowest-confidence fallback only |
| Locked fields | Existing lock protection takes precedence unless explicitly overridden |

These are proposed rules for conflict review, not an automatic overwrite
policy. A source label alone cannot establish an intentional user edit or
prove the factual accuracy of a value. Phase 25E must handle changes from
different sources and concurrent edits without silently discarding curated
data. Phase 25D does not retrofit historical provenance, record authenticated
editor identities, or maintain multi-version per-field history.

## Tests

Run from the source root:

```powershell
dotnet build .\GuideVault.sln -c Release
dotnet run --project .\tests\GuideVault.IdentitySmoke -c Release
node --check .\src\Guidevault.Web\wwwroot\app.js
node .\tests\GuideVault.IdentitySmoke\metadata_safeguards_smoke.cjs
node .\tests\GuideVault.IdentitySmoke\metadata_canonical_smoke.cjs
node .\tests\GuideVault.IdentitySmoke\metadata_provenance_smoke.cjs
```

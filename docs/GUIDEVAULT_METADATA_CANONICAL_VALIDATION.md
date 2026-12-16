# Metadata canonical validation (issue #25C)

Phase 25C extends the write safeguards in 25B. It does not perform a rescan,
migrate saved metadata, change embedded archives, or change LaunchBox matching
identity, authentication or connector responses.

## Exact write normalization

| Field | Rules and examples |
| --- | --- |
| Publication platform | Explicit, case-insensitive aliases only. `N64` becomes `Nintendo 64`; `PS2` becomes `Sony Playstation 2`; `BBC Micro` becomes `Acorn BBC Micro`. |
| Platform lists | Apply the same exact mapping and de-duplicate equivalent entries, preserving order. Custom labels remain intact. |
| Distinct platform editions | Genesis/Mega Drive, NES/Famicom, SNES/Super Famicom, PC Engine/TurboGrafx-16, and CD variants remain separate. Fuzzy game-matching aliases are intentionally not used for stored publication metadata. |
| Language | Common single-language codes/names map to the full language names used in GuideVault (`eng` / `en` / `English` → `English`). Locale-qualified and compound values are retained rather than reduced to a single language. This is not a complete language-tag registry validator. |
| Publication region | Known equivalent aliases map to the established publication labels (`USA` → `US`, `JP` → `Japan`). Country, continent, and market labels are not collapsed; `US` is distinct from `North America`, and `EU` is distinct from `Europe`. LaunchBox game-region data remains unchanged. |
| Publication date / magazine cover date | Valid year-first dates with a consistent hyphen, slash or space separator become `YYYY-MM-DD` or `YYYY-MM`. A year alone stays a year. No month or day is invented. |
| Year / game release year | A four-digit nonzero year is accepted. Other forms are preserved for review; the existing manual year-lock/mirror behavior remains unchanged. |

## What happens to uncertain values?

Ambiguous numeric dates, invalid calendar dates, unrecognized region/language
values and selected ambiguous platform labels (such as `PC`) are retained, not
guessed or silently deleted. The metadata detail panel and metadata manager
save/normalize status show review hints. Unknown custom platforms are allowed.
The server helper reports review findings to its caller; existing HTTP response
contracts are unchanged. The browser mirrors the helper to show nonblocking
review hints. This is not a strict invalid-input rejection policy: an unlocked
nonblank submission may still replace a prior value. Source-aware conflict
handling is reserved for the following issue #25 increments.

The write policy runs after Phase 25B blank-input and lock protection. Magazine
publication category and free-text focus are not mapped as console names.
Explicit user-triggered native export can still write an archive; installing
this change alone does not modify archives or existing saved metadata.

The explicit **Normalize Selected** action applies the rules to selected rows.
It is not an automatic library-wide operation.

## Regression checks

From the repository root:

```powershell
dotnet build .\GuideVault.sln -c Release
dotnet run --project .\tests\GuideVault.IdentitySmoke -c Release
node --check .\src\Guidevault.Web\wwwroot\app.js
node .\tests\GuideVault.IdentitySmoke\metadata_safeguards_smoke.cjs
node .\tests\GuideVault.IdentitySmoke\metadata_canonical_smoke.cjs
```

The canonical fixture file is shared by the server and browser smoke tests.
The browser also checks every exact alias for parity with the server.

# Issue #25E — Conflict handling and precedence

Existing nonempty metadata wins over automatic imports, including CSV, JSON,
embedded GuideVault metadata and provider lookups. A source label is attribution,
not proof of authority. Deliberate edits made in the administrative metadata editor
may replace unlocked fields. A locked field is preserved unless the existing
explicit manual lock-override option is used. Imported blank fields cannot clear
values. Existing explicit manual clear behavior is unchanged.

| Field class | Automatic source precedence |
| --- | --- |
| Publication title, writer, manual/guide publisher, publication date, ISBN/ISSN | Existing value; fill a known empty value from publication metadata. IGDB is not a publication authority. |
| Game title, developer, game publisher, release year | Existing value; fill a known empty value from game metadata. Open Library is not a game authority. |
| Platform, language, region, dates and lists | Retain equivalent canonical values; fill known empty fields only with validated incoming values. Explicit normalization can change equivalent representations without rewriting deliberate provenance. |
| Other metadata and existing LaunchBox link fields | Existing value; no automatic nonempty replacement, including an update from the same provider. Dedicated LaunchBox matching/sync endpoints are unchanged. |

Legacy values with unknown ownership are intentionally conservative: retain and
review them instead of assuming they are disposable. For a cold library cache,
automatic writes cannot infer that an absent override means an empty field.
Non-equivalent title cleanup may be held; apply a deliberate edit if desired.
Native metadata scan initialization and the independently reviewed magazine
catalog workflow continue to use their existing paths.

CSV/JSON staging requests a read-only server preview in batches of 250. Existing
Metadata Manager status and collapsed conflict details show values and reported
sources; the preview is limited to 25 representative conflicts. Review and save
the existing grid as usual. Re-enter an intended replacement as a deliberate
manual edit, respecting locks.

Every preview row includes a hash of its current metadata and stored override.
A stale revision returns HTTP 409 before writing any row in that chunk. Earlier
chunks may already be committed; reload and preview again. The server always
re-evaluates policy at save time, including for legacy requests without a revision.
Only accepted bulk fields are sent back in the compact `applied` response and
used for browser reconciliation. Single-item lookups wait for the authoritative
server response and show a conflict count. No new navigation, DreamPause changes,
connector authentication changes, or storage migration are introduced.

Regression tests: GuideVault.IdentitySmoke and metadata_conflicts_smoke.cjs.

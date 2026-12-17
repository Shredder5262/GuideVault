# Issue #25E — Conflict handling and precedence

By default, existing nonempty metadata wins over unattended imports, embedded
GuideVault metadata and provider lookups. Explicit administrative CSV/JSON
imports default to proposed replacement of valid, unlocked conflicts as described below. A source label is attribution,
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
Metadata Manager status and conflict details show values and reported sources.
Review and save the existing grid as usual; Phase 25F below adds selective
replacement while retaining manual edits and lock protections.

Every preview row includes a hash of its current metadata and stored override.
A stale revision returns HTTP 409 before writing any row in that chunk. Earlier
chunks may already be committed; reload and preview again. The server always
re-evaluates policy at save time, including for legacy requests without a revision.
Only accepted bulk fields are sent back in the compact `applied` response and
used for browser reconciliation. Single-item lookups wait for the authoritative
server response and show a conflict count. No new navigation, DreamPause changes,
connector authentication changes, or storage migration are introduced.

Regression tests: GuideVault.IdentitySmoke and metadata_conflicts_smoke.cjs.

## Phase 25F — Selective replacement

After CSV/JSON import preview, eligible imported conflicts default to using
incoming values. The collapsed review can instead keep existing values or
select conflicts individually. Conflicts from other staged workflows are not
automatically approved by this default, and refreshing an invalidated preview
resets the selection to keep existing values.
Choices are only applied when Save Edited Rows is clicked. Related fields share
one selection when the update must be treated as a unit. All conflicts are
returned in bounded 250-row preview requests and displayed 30 groups per page.
Each row carries a revision and exact proposal tokens; the server recalculates
each approval under its write lock and rejects stale or unknown approvals before
committing any row in the affected chunk. Editing staged values invalidates the
review; refresh to approve the new proposal. Existing clients without approvals
retain 25E's conservative behavior. Sources remain attributed to the actual
import, not incorrectly relabeled as manual edits.

Locks, invalid or ambiguous values, missing current records, source ownership
restrictions, and conflicts involving content rating, document kind, or connector
link metadata cannot be bypassed by this choice. Dedicated edit and connector
workflows remain unchanged. The existing batch lookup mode uses the same
preflight and confirms eligible replacements for overwrite/weak modes; its
default is now Fill empty fields only. Individual lookup and embedded import
routes retain the conservative behavior of 25E.

Run the existing regression tests and metadata_conflict_choices_smoke.cjs.

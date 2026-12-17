# Metadata write safeguards (issue #25B)

This is the first implementation increment for issue #25. It affects new metadata
writes; it is not a migration, a library scan, or a rewrite of source packages.

| Input | Rule |
| --- | --- |
| CSV/JSON import or metadata enrichment | Omitted, blank and null fields leave stored values unchanged. Empty lists do not clear stored lists. |
| Explicit user edit | Nonblank values may update unlocked fields. Existing supported list clears and magazine summary/cover subject clears require explicit clear intent. |
| Lock/unlock control | Dedicated lock-only requests may change locks. Import and enrichment payloads cannot implicitly replace locks. |
| Locked value | Protected regardless of the supplied metadata source label. The preexisting explicit authorized overwrite option can override a value, not the lock map. |
| Manual publisher / game publisher | Separate fields; a game publisher change does not change the publication publisher. |
| Manual year / game release year | Either year lock protects the mirrored values. |
| Bulk normalize | Missing region and language stay missing, and guide title does not replace game title. |
| LaunchBox game catalog resync | Preserve previous nonempty descriptive values if the incoming field is blank and the game ID and platform match. Nonblank incoming fields can still update them. No filename or game-title matching is used for this carry-forward. |

The server remains authoritative. The browser filters eligible payloads before
applying local edits. Native metadata import, export and rename no longer bypass
stored field locks by default. Explicit native export still writes the source
package when invoked; merely applying this patch writes no packages.

## Deferred

This increment does not assign field-level source provenance, perform arbitrary
scalar or tag clears, add a unified conflict-preview UI, make concurrent
metadata writes transactional, or retroactively repair data. Unlocked nonblank
values may still change. Automated scans and source metadata read precedence
are not redesigned here. Broader source ownership, canonical validation and
conflict handling remain part of issue #25.

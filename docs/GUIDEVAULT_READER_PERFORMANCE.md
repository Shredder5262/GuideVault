# Issue #27 — Reader performance, first pass

## Audit

- Fast scans already reuse unchanged indexes. No scan behavior is changed.
- Category cover loading already prioritizes visible primary images and disables aggressive background cover warming. Leave it unchanged until measurements justify a change.
- Reader manifests and page URLs carry archive size/modified-time version stamps. The reader already has an eight-entry decoded texture cache, bounded transition waits, and a stable swap mode.
- Normal page rendering did not previously prefetch subsequent pages. The page endpoint reopened an archive for repeat requests and performed a linear ID lookup even when its cached lookup table was available.
- Reader startup performs profile synchronization and initial dimension sampling. Leave those ordering guarantees intact in this pass. Profile/network latency and rendering performance can be investigated separately.

## Targeted changes

- After visible images have loaded, request the next two versioned page URLs sequentially at low priority. Do not retain additional decoded images. Stop when the document changes, the reader closes, or a new spread supersedes the work; skip when Save-Data or very slow connections are reported. Browser cache behavior varies; this is best-effort and never blocks rendering.
- Interactive full-page reads use the cached ID lookup and a small server LRU of original page bytes (32 entries, 64 MiB total, at most 8 MiB per cached page). Concurrent requests for the same archive/version/page share one extraction. Oversized pages remain readable but are not retained. Failed reads are never cached; path invalidation, version changes, or memory-cache clearing prevent reuse of stale entries. The cap applies to retained pages, not transient concurrent extraction or decoded browser memory.
- API performance diagnostics include page cache hit/miss/coalescing counts and retained bytes. Existing image formats, archives, reader transitions and integration endpoints are retained. PDF handling is unchanged.

## Measure before and after

From the repository root, run against the current production/candidate image, then run again on the optimized image using the same archive ID, query, sample count and server/storage conditions:

```powershell
python .\tools\benchmark_guidevault.py --base-url http://localhost:5478 --output "$env:TEMP\guidevault-before.json"
python .\tools\benchmark_guidevault.py --base-url http://localhost:5478 --item-id "<id from before report>" --output "$env:TEMP\guidevault-after.json"
```

Use your actual GuideVault URL. For authentication the script prompts for username/password; credentials are not written to the report. For a trusted LAN HTTP instance, explicitly add `--allow-http` if HTTPS is unavailable. The benchmark does not edit archives or metadata, clear caches, trigger scans, or run matching. It creates an authentication session if needed and the reader manifest endpoint records normal reader-open events.

The script times initial index delivery, two paged queries, search, reader manifest and first three image requests, repeating each sequentially. It records original image SHA-256 values to compare before/after bytes, plus server working-set and managed-memory snapshots. The first request is not necessarily a cold request; compare like-for-like server conditions. HTTP latency is not the same as browser decode/paint or page-turn animation latency. Validate those manually with the same manual, magazine, and transitions.

No latency improvements are claimed until measured. Issue #27's matching benchmarks, cold startup comparison, progressive loading/cache invalidation audit and larger synthetic workloads remain follow-up tasks.

# Guidevault Indexing Performance

Guidevault 0.9.27 splits library work into two paths so large libraries become usable sooner.

## Fast Rescan

Fast Rescan is the default scan path. It discovers supported files, compares each file against the persisted index using path, size, and modified time, and reuses unchanged items without reopening their archives.

For new or changed CBZ and CBR files, Fast Rescan imports embedded GuideVault JSON and uses the file and folder path for fallback values. Unchanged entries normally reuse cached metadata. Use **Metadata Check** to re-read embedded JSON for archives already indexed by an older version.

A loose GuideVault JSON export can be placed in the same directory as the document. The document filename, including its extension, must match the export's `item.suggestedFileName`. A PDF can also use GuideVault's `<title>.guidevault-metadata.zip` export alongside the matching PDF. JSON files and PDF metadata ZIPs supply details for the document and do not create separate library items.

Fast Rescan leaves deeper `ComicInfo.xml` parsing to the legacy import action.

## Enrich Metadata

**Metadata Check** re-reads GuideVault JSON. The separate legacy ComicInfo import opens CBZ archives at low concurrency and uses `ComicInfo.xml` as a fallback.

Use this after a first scan when you want deeper metadata such as publication fields, tags, issue details, guide details, or richer platform information from ComicInfo.xml.

## Cleanup

Cleanup remains a safe reconciliation action. It removes stale/untracked entries and refreshes changed files without doing deep validation of every archive.

## Diagnostics

Info -> System -> Performance now includes the last scan summary, including candidate count, reused items, parsed items, deferred metadata imports, enriched metadata count, skipped unreadable files, and elapsed time.

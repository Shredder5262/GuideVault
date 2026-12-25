# GuideVault upgrade rehearsal

Run from the repository root with PowerShell after the Phase 28D and 28E suites are installed.

    ./scripts/Invoke-GuideVaultTests.ps1 -Suite upgrade-compatibility -Configuration Release

The installer selects the highest eligible earlier stable release among the latest 100 GitHub releases. It checks source markers for the APIs used here. Review baseline.json before committing. The runner uses the locked commit from local Git or fetches the tag into a temporary repository and verifies the commit. A shallow checkout requires anonymous HTTPS access to the public repository. For a private checkout, fetch the pinned tag into local history with authorized credentials before running the suite. A missing release or failed build fails the suite. Never substitute the candidate as the baseline.

Requirements include Git, Python 3.10+, a .NET 8 compatible build environment, the .NET 8 runtime, NuGet dependencies and any required SixLabors build license. Only pin trusted release source. Review changes to the pin as code changes. The historical build executes MSBuild targets with the permissions of the runner.

The old application seeds a synthetic PDF and CBZ, administrator, manual publisher edit, annotated bookmark, reader profile and collection. After shutdown the test preserves the data directory, upgrades a copy at the original path, writes a new bookmark, restarts, then restores a separate copy under the old binary. Each boot authenticates and rescans. The application processes use the Phase 28E loopback sandbox. Library and backup file checksums must stay unchanged. The temporary tree is removed on normal exit and Python exceptions. Forced termination can leave a gv28f- directory under the system temporary directory. Regression reports remain under artifacts/test-results.

This covers one source-built release, the same absolute library path and server-side state after rescan. It does not test a live downgrade, production backup tooling, Docker image changes, browser storage, external integration state, every historical version or every schema migration. To advance the baseline, review a newer stable tag and update tag, commit and version together. Keep the baseline strictly older than the candidate.

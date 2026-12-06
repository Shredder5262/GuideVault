# GuideVault v1.4.2 — Manual Coverage Views

- Adds **Manuals without links** and **Games without manuals** to the LaunchBox manual matching workspace's Show menu.
- Lists actual catalog records on the selected platform, including items with no match proposal. Only existing active manual links (Confirmed/AutoMatched) to current catalog items count; rejected, ambiguous, needs-metadata and stale links do not count. Strategy guides and magazines do not satisfy manual coverage.
- Displays covers, release metadata, both coverage counts and paginated results. Find correct game / Find manual preselects the record and searches the other side in the existing correction panel. Existing verification and history safeguards remain in effect.
- Coverage is read-only. No automatic approval, deletion, rematch or metadata change. Existing decisions for the same pair must be undone through the existing history workflow before a correction can be saved.
- Adds coverage regression cases to the identity smoke test project.

# Optional usage reporting

GuideVault does not enable usage reporting by default. An authenticated server administrator can explicitly enable it under **Settings → Info → System → Optional Usage Statistics**. This setting is independent of existing release checks. Merely viewing settings, opening literature, updating, or running LaunchBox/DreamPause does not opt in. A single administrator-only invitation appears in the existing task notification panel for a new installation or one that has not previously made a reporting choice. Review settings opens the opt-in controls without enabling reporting; No thanks dismisses the invitation. Both choices persist locally per installation, generate no reporting token, and do not contact the collector. Administrators who have already opted in, disabled, or deleted reporting data do not see the invitation again.

## Payload and receiver

The dedicated server-side HTTP client sends exactly these fields to the fixed HTTPS GuideVault collector at `https://guidevault-telemetry.asutcliffe25.workers.dev/v1/heartbeat`:

- `schemaVersion`: 1
- `installationId`: a random UUID v4 generated only on opt-in
- `appVersion`: installed stable three-part numeric version
- `deployment`: docker when .NET reports running in a container, otherwise native (other is reserved)

The collector stores a keyed hash of the random installation ID, UTC first/last-seen dates, version and deployment type. No account details, usernames, filenames, paths, manual or library contents, hostnames or raw IP addresses are stored in its D1 telemetry database. Cloudflare processes ordinary connection metadata and uses transient hashed source keys for abuse rate limiting. The data is pseudonymous, not anonymous; the ID associates multiple reports from the same installation. Counts are estimates of participating installations, not users, verified downloads or individual reading activity. No public client secret, admin token or credentials travel with the requests. The collector also retains daily aggregate reporting counts and scheduled installation and version snapshots for 90 UTC calendar days. These aggregate tables contain no installation identifiers or hashes. Previously recorded aggregates are not individually reversible and remain until expiry after an installation opts out or deletes its record. No individual event history is kept.

Normal GuideVault library access does not depend on the collector. The background loop runs shortly after application startup and every 30 seconds, skips every iteration when not opted in, and attempts a heartbeat only when due. After a successful report, no additional report is made until the next UTC date (and at least one hour since the last attempt). Failed attempts retry no sooner than one hour, including after restart; the HTTP client times out after eight seconds and does not follow redirects. No offline event queue exists.

## Consent, disabling and deletion

The local file `/data/telemetry/consent.json` (relative to the configured persistent data root for native installations) stores consent, the installation token, reporting timestamps and pending deletion status. It is deliberately outside GuideVault's normal config/cache backup list: restoring a built-in library backup must not resurrect previous consent. Regular Docker container recreation with the same persistent data volume preserves consent and the identity. Do not copy this directory when cloning an installation to another server; a full volume clone would also clone the consent and identity. A new volume defaults to off. The browser/admin status API never returns the token.

Disable reporting to stop subsequent requests without deleting the existing remote record. To also remove the record, select **Disable and delete reported data**. This saves the disabled state first, waits for any local in-flight heartbeat to finish (or time out), and sends only schemaVersion and the original installation token to `/v1/forget`. If the collector does not confirm HTTP 204, the disabled state and token are retained and the UI offers retry; reporting cannot be re-enabled while deletion remains pending. After confirmed deletion, the local identity is cleared. Enabling again generates a new UUID. A previously timed-out heartbeat could theoretically finish remotely after deletion; the service does not send any further heartbeat after opt-out, and inactive records expire after 90 days. A full volume backup could contain a prior token; treat it as private and avoid restoring old telemetry consent. Cloudflare storage snapshots may retain deleted records until their own retention expires.

If reading the local consent file fails, the collector is not contacted and the UI reports that settings cannot be read. The local file is not silently overwritten. If saving a change fails, the UI reports failure instead of confirming opt-in or opt-out; resolve the local storage issue before assuming the change succeeded.

## Candidate verification

1. Deploy the candidate using the normal Compose files, with *no* simulated update-feed override.
2. Confirm all counts in the collector summary are zero immediately before this test or record the existing baseline.
3. Open System Info; verify **Usage reporting disabled** and no successful reporting timestamps. Wait at least one background iteration (30 seconds) and refresh the private collector summary; no new report should appear.
4. Select **Enable reporting** and confirm the explanation. Wait approximately 30–45 seconds (or a little longer while startup is completing). Click **Refresh status**; a successful report should show its time.
5. Verify collector aggregate counts increased by one, with the candidate's real version (1.5.1 for this release) and docker deployment. Recreate the candidate with the same volume; the count must not increase.
6. Disable reporting, then choose **Disable and delete reported data**. Verify the reported record is removed and the status is disabled. Check again after another background period; it must not reappear.
7. If a real collector outage occurs while deleting, the UI should show pending deletion while remaining disabled. Retry after connectivity returns. Do not change the collector HMAC key to test failures.

For collector queries use the existing private aggregate endpoint and Bearer token on your development machine. Do not embed the token in GuideVault, browser JavaScript, screenshots, or client configuration.

## Tests

The identity smoke test includes an in-memory HTTP handler and clock to verify disabled-by-default behavior, exact payload, persisted consent, daily deduplication, retry cooldown, administrator authorization, failed/successful deletion, re-opt-in and corrupt configuration. The browser fixture `usage_telemetry_smoke.cjs` covers the opt-in UI, cancellation, opt-out, pending deletion, retry and account generation guards. Neither fixture sends live telemetry.

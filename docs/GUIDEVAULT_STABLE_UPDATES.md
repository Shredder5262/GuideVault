# Stable release notifications

GuideVault checks the published stable GitHub releases server-side shortly after startup and every 15 minutes (configurable using the existing `Guidevault:Updates:CheckCacheMinutes` setting, 1–240 minutes). The administrator's browser refreshes the status every 30 minutes and on opening System Info. Manual checks reuse a result less than five seconds old to avoid concurrent request bursts.

The existing notification badge counts an available update once, and its first card includes the release link, Update details, and reminder controls. It appears only for administrators with a verified newer release, including a previously verified result when refresh fails. The card is independent of transient task history, so clearing completed tasks does not dismiss it. Optional desktop notifications are delivered once per version. No banner appears for current versions, and failed checks are never reported as current. The System Info panel shows when the last check and successful verification occurred.

- **Remind tomorrow:** hide the notification card for 24 hours, until the next browser poll after expiry.
- **Dismiss this version:** hide that particular release, but not a subsequent version.
- **Show reminder:** undo the snooze or dismissal.
- **Enable desktop alerts:** optional browser permission. Desktop alerts require an open authenticated administrator browser; the server does not send push messages or email.

Reminder choices are browser-local and scoped to the authenticated administrator, so a different browser may show a reminder independently. Last verified releases are cached in server memory, not stored across restarts. Release checking itself does not send an installation ID or telemetry payload. [Optional usage reporting](GUIDEVAULT_USAGE_TELEMETRY.md) is a separate, disabled-by-default setting. The server makes an ordinary outbound release-feed request; the browser does not query GitHub directly. A network failure does not interrupt normal library access.

## Publishing and installation

The default feed is the latest 100 GitHub release records; only non-draft, non-prerelease releases with a published date and a strict three-component version qualify. The highest qualifying numeric version is selected. The previous official tag-feed URL is automatically migrated; custom explicit stable JSON feeds remain supported. A custom GitHub-style release must include the published release metadata. Tag-only feeds are not a fallback.

**Release ordering matters:** push the matching version tag, wait for the Docker publish workflow to finish successfully and verify the versioned image is available, and only then publish the stable GitHub release. The checker uses GitHub release publication as the announcement gate; it does not inspect GHCR manifests and cannot independently verify that an image was published. A versioned official Docker image reference is displayed in System Info.

To upgrade a Compose installation, back up its persistent data, review the release notes, adjust any pinned image reference to the desired version, and run `docker compose pull guidevault` followed by `docker compose up -d guidevault` using the same Compose files you normally use. The checker never pulls or replaces containers automatically.

## Testing

Run the existing .NET identity smoke suite and the new `stable_update_smoke.cjs` browser fixture. They cover release selection, version ordering, caching and stale state using a fake HTTP handler, reminder preferences, version changes, admin-only rendering, unsafe URLs, and response invalidation on logout.

For a manual candidate test without publishing a fake GitHub release, an administrator may configure a temporary stable JSON feed on a test-only HTTP server accessible by the container, with e.g. `{"version":"99.0.0","channel":"stable","releaseUrl":"https://github.com/Shredder5262/GuideVault/releases"}`. Set `GUIDEVAULT_STABLE_UPDATE_FEED_URL` to that URL in the candidate service only, recreate the candidate and check the reminder. Do not install the fake version. Remove the override and recreate the service after testing, restoring the real feed.

using System.IO.Compression;
using System.Text.Json;
using Microsoft.AspNetCore.Http;

const string platform = "Super Nintendo Entertainment System";
GuidevaultLaunchBoxGame Game(string id, string name, string alias, string region = "North America") => new()
{ Id = id, Title = name, Platform = platform, Region = region, AlternateNames = new() { alias } };
LibraryItem Manual(string id, string name, string region = "North America") => JsonSerializer.Deserialize<LibraryItem>(JsonSerializer.Serialize(new
{ Id = id, Title = name, GameTitle = name, ManualTitle = name, Kind = "Manual", System = platform, Region = region,
    PrimarySystem = platform, PlatformFocus = "", GameReleaseYear = "", Year = "", AssociatedPlatforms = Array.Empty<string>(), CoveredPlatforms = Array.Empty<string>() }))!;
void Require(bool condition, string message) { if (!condition) throw new Exception(message); }
// Reader cache: byte identity, bounded LRU, concurrent requests, version/invalidation safety.
var pageCache = new GuidevaultReaderPageCache(maxEntries: 2, maxBytes: 8, maxPageBytes: 4);
var pagePath = Path.Combine(Path.GetTempPath(), "guidevault-reader-cache-test.cbz");
var originalPage = new byte[] { 1, 2, 3, 4 };
var pageReads = 0;
Task<(byte[] Bytes, string ContentType)?> ReadOriginalPage()
{
    pageReads++;
    return Task.FromResult<(byte[] Bytes, string ContentType)?>((originalPage, "image/webp"));
}
var firstRead = await pageCache.GetAsync(pagePath, "v1", 0, ReadOriginalPage);
var repeatRead = await pageCache.GetAsync(pagePath, "v1", 0, ReadOriginalPage);
Require(pageReads == 1 && firstRead.HasValue && repeatRead.HasValue && repeatRead.Value.Bytes.SequenceEqual(originalPage)
    && repeatRead.Value.ContentType == "image/webp", "Reader cache altered bytes or repeated extraction");
await pageCache.GetAsync(pagePath, "v1", 1, ReadOriginalPage);
await pageCache.GetAsync(pagePath, "v1", 2, ReadOriginalPage);
await pageCache.GetAsync(pagePath, "v1", 0, ReadOriginalPage);
Require(pageReads == 4, "Reader page cache LRU bound was not enforced");
await pageCache.GetAsync(pagePath, "v2", 0, ReadOriginalPage);
Require(pageReads == 5, "Changed archive incorrectly reused cached page");
pageCache.ClearPath(pagePath);
await pageCache.GetAsync(pagePath, "v2", 0, ReadOriginalPage);
Require(pageReads == 6, "Path invalidation did not evict page");
var pendingPage = new TaskCompletionSource<(byte[] Bytes, string ContentType)?>(TaskCreationOptions.RunContinuationsAsynchronously);
var pendingRead = pageCache.GetAsync(pagePath, "v3", 0, () => pendingPage.Task);
var joinedRead = pageCache.GetAsync(pagePath, "v3", 0, () => throw new Exception("duplicate extraction"));
Require(ReferenceEquals(pendingRead, joinedRead), "Concurrent page reads not coalesced");
pageCache.Clear();
pendingPage.SetResult((originalPage, "image/webp"));
await pendingRead;
await pageCache.GetAsync(pagePath, "v3", 0, ReadOriginalPage);
Require(pageReads == 7, "In-flight invalidated read repopulated cache");
int oversizedReads = 0;
Task<(byte[] Bytes, string ContentType)?> OversizedPage()
{
    oversizedReads++;
    return Task.FromResult<(byte[] Bytes, string ContentType)?>((new byte[5], "image/png"));
}
await pageCache.GetAsync(pagePath, "v3", 1, OversizedPage);
await pageCache.GetAsync(pagePath, "v3", 1, OversizedPage);
Require(oversizedReads == 2, "Oversized pages must bypass cache");
int unavailableReads = 0;
Task<(byte[] Bytes, string ContentType)?> UnavailablePage()
{
    unavailableReads++;
    return Task.FromResult<(byte[] Bytes, string ContentType)?>(null);
}
await pageCache.GetAsync(pagePath, "v3", 2, UnavailablePage);
await pageCache.GetAsync(pagePath, "v3", 2, UnavailablePage);
Require(unavailableReads == 2, "Missing pages must not be negatively cached");
// Scan diagnostics: bounded samples, exact counts and restart-safe history.
var scanDiagnosticsTemp = Path.Combine(Path.GetTempPath(), "gv-scan-diagnostics-" + Guid.NewGuid().ToString("N"));
try
{
    var collector = new GuidevaultScanDiagnosticsCollector();
    Parallel.For(0, 500, i => collector.Add("Ignored file", $"ignored-{i}", "Unsupported"));
    collector.Add("Read failure", "bad.cbz", "Unreadable");
    var report = collector.CreateReport(LibraryScanStats.Empty, 12, 3, 4);
    Require(report.Counts["Ignored file"] == 500, "Scan diagnostic count truncated");
    Require(report.Details.Count(d => d.Category == "Ignored file") == 150, "Diagnostic samples must be bounded");
    Require(report.Details.Any(d => d.Category == "Read failure"), "Ignored files crowded out read failures");
    var historyPath = Path.Combine(scanDiagnosticsTemp, "history.json");
    var historyStore = new GuidevaultScanDiagnosticsStore(historyPath);
    for (var i = 0; i < 12; i++) historyStore.Save(report with { IndexedItems = i });
    var reloaded = new GuidevaultScanDiagnosticsStore(historyPath);
    Require(reloaded.Reports.Count == 10 && reloaded.Reports[0].IndexedItems == 11 && reloaded.Reports[9].IndexedItems == 2, "Scan history ordering, retention or persistence failed");
}
finally
{
    if (Directory.Exists(scanDiagnosticsTemp)) Directory.Delete(scanDiagnosticsTemp, true);
}
// Stable update selection: tags, drafts and prereleases cannot trigger a reminder.
using (var releases = JsonDocument.Parse("""
[
  {"tag_name":"v99.0.0","draft":true,"prerelease":false,"published_at":"2026-12-17T00:00:00Z"},
  {"tag_name":"v98.0.0","draft":false,"prerelease":true,"published_at":"2026-12-17T00:00:00Z"},
  {"tag_name":"v97.0.0-beta","draft":false,"prerelease":false,"published_at":"2026-12-17T00:00:00Z"},
  {"tag_name":"v96.0.0","draft":false,"prerelease":false,"published_at":null},
  {"name":"v95.0.0"},
  {"tag_name":"v1.6.0","draft":false,"prerelease":false,"published_at":"2026-12-17T00:00:00Z"},
  {"tag_name":"v1.10.0","draft":false,"prerelease":false,"published_at":"2026-12-17T00:00:00Z"},
  {"tag_name":"v1.9.0","draft":false,"prerelease":false,"published_at":"2026-12-17T00:00:00Z"}
]
"""))
{
    Require(StableUpdateChecker.SelectStableRelease(releases.RootElement, true).GetProperty("tag_name").GetString() == "v1.10.0",
        "Published stable release selection must compare numeric versions");
}
foreach (var invalidFeed in new[] { "[]", "[{\"name\":\"v9.0.0\"}]", "{\"tag_name\":\"v9.0.0\"}", "{\"version\":\"9.0.0-rc.1\"}" })
{
    using var invalid = JsonDocument.Parse(invalidFeed);
    var rejected = false;
    try { StableUpdateChecker.SelectStableRelease(invalid.RootElement, true); }
    catch (InvalidOperationException) { rejected = true; }
    Require(rejected, "Unpublished or invalid official feed accepted");
}
using (var custom = JsonDocument.Parse("""{"version":"2.1.0","channel":"stable","releaseUrl":"https://example.com/releases"}"""))
    Require(StableUpdateChecker.SelectStableRelease(custom.RootElement, false).GetProperty("version").GetString() == "2.1.0",
        "Explicit custom stable feed compatibility lost");
Require(StableUpdateChecker.ParseStableVersion("v1.10.0") > StableUpdateChecker.ParseStableVersion("1.9.0"), "Numeric update ordering failed");
Require(StableUpdateChecker.ParseStableVersion("v2.0.0-rc.1") is null, "Prerelease parsed as stable");
Require(StableUpdateChecker.SafeWebUrl("javascript:alert(1)") is null && StableUpdateChecker.SafeWebUrl("https://user@example.com") is null,
    "Unsafe feed release links accepted");
// HTTP/cache state tests use an in-memory handler and clock; no GitHub dependency.
var updateClock = new DiagnosticTestClock();
using (var updateHandler = new StableUpdateTestHandler())
using (var updateHttp = new HttpClient(updateHandler))
{
    var updateChecker = new StableUpdateChecker(new UpdateOptions(), "1.5.0", updateHttp, updateClock);
    var available = await updateChecker.CheckAsync();
    Require(available.Status == "available" && available.LatestVersion == "1.6.0" && available.UpdateAvailable &&
        available.LastSuccessfulCheckAt.HasValue, "Published release was not announced");
    Require(available.Notes.SequenceEqual(new[] { "Release summary continued on the next line.", "First item continues here.", "Second item." }),
        "Wrapped release notes were split into separate bullets or retained Markdown bullet prefixes");
    updateHandler.Fail = true;
    var cachedUpdate = await updateChecker.CheckAsync();
    Require(cachedUpdate.Status == "available" && updateHandler.RequestCount == 1, "Stable release cache was bypassed");
    updateClock.Advance(TimeSpan.FromMinutes(16));
    var staleUpdate = await updateChecker.CheckAsync();
    Require(staleUpdate.Status == "stale" && staleUpdate.UpdateAvailable &&
        staleUpdate.LastSuccessfulCheckAt == available.LastSuccessfulCheckAt && updateHandler.RequestCount == 2,
        "Failed release refresh lost verified state or made a fallback request");
    var initialFailure = await new StableUpdateChecker(new UpdateOptions(), "1.5.0", updateHttp, updateClock).CheckAsync();
    Require(initialFailure.Status == "unverified" && !initialFailure.UpdateAvailable && initialFailure.LatestVersion == "",
        "Initial failed release check falsely reported current or available");
    updateHandler.Fail = false;
    updateHandler.Tag = "v1.5.0";
    updateClock.Advance(TimeSpan.FromMinutes(16));
    var currentUpdate = await updateChecker.CheckAsync();
    Require(currentUpdate.Status == "current" && !currentUpdate.UpdateAvailable, "Current version did not clear reminder");
}
// DreamPause supplies absolute reader URLs; preserve the exact same-origin deep link.
const string loginOrigin = "https://guidevault.example";
Require(GuidevaultBrowserLoginTarget.TryNormalize(loginOrigin + "/?read=manual1&launchbox=1", loginOrigin, out var absoluteReaderTarget)
    && absoluteReaderTarget == "/?read=manual1&launchbox=1", "Absolute DreamPause reader target was lost");
Require(GuidevaultBrowserLoginTarget.TryNormalize("/?read=guide1", loginOrigin, out var relativeReaderTarget)
    && relativeReaderTarget == "/?read=guide1", "Relative connector reader target was lost");
foreach (var unsafeTarget in new[] { "//evil.example/", "https://evil.example/", "http://guidevault.example/", "/\\evil.example/", "/%2fevil.example/", "https://user@guidevault.example/", "javascript:alert(1)" })
    Require(!GuidevaultBrowserLoginTarget.TryNormalize(unsafeTarget, loginOrigin, out _), "Unsafe browser login target accepted: " + unsafeTarget);
// Resolve the checked-out web root from the test assembly, independent of the working directory.
DirectoryInfo? sourceDir = new DirectoryInfo(AppContext.BaseDirectory);
while (sourceDir != null && !Directory.Exists(Path.Combine(sourceDir.FullName, "src", "Guidevault.Web", "wwwroot")))
    sourceDir = sourceDir.Parent;
Require(sourceDir != null, "GuideVault source web root not found for icon validation");
var webRoot = Path.Combine(sourceDir!.FullName, "src", "Guidevault.Web", "wwwroot");
using (var iconManifest = JsonDocument.Parse(File.ReadAllText(Path.Combine(webRoot, "assets", "icons", "platforms", "manifest.json"))))
{
    foreach (var icon in iconManifest.RootElement.EnumerateObject())
    {
        var relativeIcon = Uri.UnescapeDataString(icon.Value.GetString() ?? "").TrimStart('/');
        Require(File.Exists(Path.Combine(webRoot, relativeIcon)), "Missing platform icon: " + icon.Name);
    }
}
var games = new[] { Game("a", "Boxing Legends of the Ring", "Chavez II"), Game("b", "Chavez II", "Boxing Legends of the Ring"),
    Game("c", "Cannondale Cup", "Exertainment Mountain Bike Rally"), Game("d", "Exertainment Mountain Bike Rally", "Cannondale Cup"),
    Game("e", "Chavez", "Riddick Bowe Boxing"), Game("f", "Riddick Bowe Boxing", "Chavez") };
var manuals = games.Select(g => Manual("m" + g.Id, g.Title)).ToArray();
var scanner = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxControlledManualScanner.Preview(platform, "Manual", games, manuals, null));
Require(scanner.GetProperty("candidatePairs").GetInt32() == 6, "Expected exactly six primary-title pairs");
Require(scanner.GetProperty("suppressedAliases").GetInt32() == 6, "Expected six reciprocal aliases suppressed");
Require(scanner.GetProperty("rows").EnumerateArray().All(r => r.GetProperty("publicationId").GetString() == "m" + r.GetProperty("gameId").GetString()), "Cross-title proposal survived");
var saved = new GuidevaultLaunchBoxMatch { Id = "saved", LaunchBoxGameId = "a", GuideVaultItemId = "mb", MatchType = "Manual", MatchStatus = "Confirmed" };
var history = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxControlledManualScanner.Preview(platform, "Manual", games, manuals, null, savedMatches: new[] { saved }, statusFilter: "approved"));
Require(history.GetProperty("candidatePairs").GetInt32() == 1 && saved.MatchStatus == "Confirmed", "Saved history was lost or altered");
var duplicate = new[] { Game("na", "Same Title", "", "North America"), Game("eu", "Same Title", "", "Europe") };
var duplicateScan = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxControlledManualScanner.Preview(platform, "Manual", duplicate, new[] { Manual("d", "Same Title", "Europe") }, null));
Require(duplicateScan.GetProperty("strongCandidates").GetInt32() == 1, "Only one known regional release should be strong");
var unknownScan = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxControlledManualScanner.Preview(platform, "Manual", duplicate, new[] { Manual("d", "Same Title", "") }, null));
Require(unknownScan.GetProperty("strongCandidates").GetInt32() == 0, "Unknown-region duplicate should not be strong");
// Coverage is a set difference over active manual links, not the proposal queue.
var coverageGames = games.Concat(new[] { Game("never", "No candidate", ""), Game("other", "Other platform", "") }).ToList();
coverageGames[^1].Platform = "Sega Dreamcast";
var coverageManuals = manuals.Concat(new[] { Manual("orphan", "No title match"), Manual("otherManual", "Other platform") with { System = "Sega Dreamcast", PrimarySystem = "Sega Dreamcast" }, Manual("guide", "A guide") with { Kind = "Strategy Guide" } }).ToArray();
GuidevaultLaunchBoxMatch Link(string game, string doc, string status, string kind = "Manual") => new() { LaunchBoxGameId = game, GuideVaultItemId = doc, MatchStatus = status, MatchType = kind };
// Issue #21 Phase 2B: compatibility is explicit and only for the two old POST routes.
const string openPath = "/api/integrations/launchbox/open";
const string syncPath = "/api/integrations/launchbox/sync";
const string pendingPath = openPath + "/pending";
const string literaturePath = "/api/client/launchbox/game/goldeneye/literature";
const string loginLinkPath = "/api/integrations/launchbox/browser-login-link";
HttpRequest Request(string method, string path, string? cookie = null)
{
    var request = new DefaultHttpContext().Request;
    request.Method = method;
    request.Path = path;
    if (cookie is not null) request.Headers.Cookie = GuidevaultLaunchBoxIngressPolicy.SessionCookieName + "=" + cookie;
    return request;
}
Require(!GuidevaultLaunchBoxIngressPolicy.RequireAuthentication(null)
    && !GuidevaultLaunchBoxIngressPolicy.RequireAuthentication("0")
    && GuidevaultLaunchBoxIngressPolicy.RequireAuthentication("1"), "Unexpected legacy authentication mode");
bool invalidModeRejected = false;
try { GuidevaultLaunchBoxIngressPolicy.RequireAuthentication("typo"); }
catch (InvalidOperationException) { invalidModeRejected = true; }
Require(invalidModeRejected, "Invalid mode silently enabled anonymous compatibility");
foreach (var route in new[] { openPath, syncPath, openPath.ToUpperInvariant() + "/", syncPath + "/" })
{
    Require(GuidevaultLaunchBoxIngressPolicy.AllowsAnonymous(Request("POST", route), false), "Legacy cookie-less POST contract changed: " + route);
    Require(!GuidevaultLaunchBoxIngressPolicy.AllowsAnonymous(Request("POST", route), true), "Strict anonymous POST bypass: " + route);
    Require(!GuidevaultLaunchBoxIngressPolicy.AllowsAnonymous(Request("POST", route, "expired"), false), "Invalid session can bypass authentication: " + route);
    Require(!GuidevaultLaunchBoxIngressPolicy.AllowsAnonymous(Request("GET", route), false), "Incorrect HTTP method exempted: " + route);
}
foreach (var route in new[] { pendingPath, literaturePath, loginLinkPath, syncPath + "/cancel", openPath + "/unknown" })
    Require(!GuidevaultLaunchBoxIngressPolicy.AllowsAnonymous(Request("POST", route), false), "Unexpected legacy exemption: " + route);

var reader = new GuidevaultAuthenticatedUser("reader-a", "reader-a", "Reader A", "reader@example.test", "User",
    new[] { "Login", "Read Only" }, new[] { "Game Manuals", "Strategy Guides" }, "Teen", false,
    DateTimeOffset.UtcNow, DateTimeOffset.UtcNow);
var noRead = reader with { Permissions = new[] { "Login" } };
var noLogin = reader with { Permissions = new[] { "Read Only" } };
var administrator = reader with { Role = "Admin" };
Require(GuidevaultAuthorization.IsAllowed(reader, Request("POST", openPath), out _)
    && GuidevaultAuthorization.IsAllowed(reader, Request("GET", pendingPath), out _)
    && GuidevaultAuthorization.IsAllowed(reader, Request("GET", literaturePath), out _), "Reader's authenticated client routes were denied");
Require(!GuidevaultAuthorization.IsAllowed(reader, Request("POST", syncPath), out _)
    && GuidevaultAuthorization.IsAllowed(administrator, Request("POST", syncPath), out _), "Catalog writes must require an administrator");
foreach (var account in new[] { noRead, noLogin })
{
    Require(!GuidevaultAuthorization.IsAllowed(account, Request("POST", openPath), out _)
        && !GuidevaultAuthorization.IsAllowed(account, Request("GET", pendingPath), out _)
        && !GuidevaultAuthorization.IsAllowed(account, Request("GET", literaturePath), out _), "Reader permissions were bypassed");
}
Require(!GuidevaultAuthorization.IsAllowed(reader, Request("GET", "/api/items/goldeneye-manual/metadata/provenance"), out _)
    && GuidevaultAuthorization.IsAllowed(administrator, Request("GET", "/api/items/goldeneye-manual/metadata/provenance"), out _),
    "Metadata provenance history is not administrator-only");
foreach (var (method, route) in new[] { ("GET", "/api/system/usage-telemetry"), ("PUT", "/api/system/usage-telemetry"), ("POST", "/api/system/usage-telemetry/forget"), ("POST", "/api/system/usage-telemetry/dismiss-invitation") })
    Require(!GuidevaultAuthorization.IsAllowed(reader, Request(method, route), out _)
        && GuidevaultAuthorization.IsAllowed(administrator, Request(method, route), out _)
        && !GuidevaultLaunchBoxIngressPolicy.AllowsAnonymous(Request(method, route), false), "Telemetry route must require administrator access");
var telemetryRoot = Path.Combine(Path.GetTempPath(), "guidevault-telemetry-" + Guid.NewGuid().ToString("N"));
var telemetryPath = Path.Combine(telemetryRoot, "telemetry", "consent.json");
try
{
    var clock = new DiagnosticTestClock();
    using var handler = new UsageTelemetryTestHandler();
    using var http = new HttpClient(handler);
    var service = new GuidevaultUsageTelemetry(telemetryPath, "1.5.0", "docker", http, clock);
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == 0 && !File.Exists(telemetryPath) && !(await service.GetAsync()).Enabled,
        "Telemetry must not create an identifier or contact collector before consent");
    Require((await service.GetAsync()).InvitationPending, "A fresh installation should show the optional invitation");
    var declined = await service.DismissInvitationAsync();
    Require(!declined.InvitationPending && !declined.Enabled && !declined.HasInstallation && handler.Calls.Count == 0,
        "Dismissing invitation must not opt in, generate an ID, or contact collector");
    service = new GuidevaultUsageTelemetry(telemetryPath, "1.5.0", "docker", http, clock);
    Require(!(await service.GetAsync()).InvitationPending && !(await service.GetAsync()).Enabled,
        "Invitation dismissal must persist across restart");
    await service.DismissInvitationAsync();
    Require(handler.Calls.Count == 0, "Repeated invitation dismissal generated a report");
    await service.SetEnabledAsync(true);
    Require(handler.Calls.Count == 0, "Consent save should not block on collector");
    await service.ReportIfDueAsync();
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == 1, "Daily reporting was not deduplicated");
    using var report = JsonDocument.Parse(handler.Calls[0].Body);
    var id = report.RootElement.GetProperty("installationId").GetString();
    Require(report.RootElement.EnumerateObject().Count() == 4 && report.RootElement.GetProperty("schemaVersion").GetInt32() == 1
        && report.RootElement.GetProperty("appVersion").GetString() == "1.5.0"
        && report.RootElement.GetProperty("deployment").GetString() == "docker"
        && Guid.TryParse(id, out _) && handler.Calls[0].Route == "/v1/heartbeat",
        "Telemetry payload must contain only the four agreed fields");
    Require(!JsonSerializer.Serialize(await service.GetAsync()).Contains(id!), "Admin snapshot leaked the installation token");
    service = new GuidevaultUsageTelemetry(telemetryPath, "1.5.0", "docker", http, clock);
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == 1 && (await service.GetAsync()).Enabled, "Consent or daily limit did not survive restart");
    clock.Advance(TimeSpan.FromDays(1));
    handler.Fail = true;
    await service.ReportIfDueAsync();
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == 2, "Failed report created a retry storm");
    service = new GuidevaultUsageTelemetry(telemetryPath, "1.5.0", "docker", http, clock);
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == 2, "Failed report cooldown did not survive restart");
    await service.SetEnabledAsync(false);
    clock.Advance(TimeSpan.FromDays(1));
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == 2, "Disabled reporting contacted collector");
    Require(!await service.ForgetAsync(), "Collector failure was mistaken for deletion");
    var pending = await service.GetAsync();
    Require(!pending.Enabled && pending.DeletePending && pending.HasInstallation, "Failed deletion must retain token and opt-out");
    service = new GuidevaultUsageTelemetry(telemetryPath, "1.5.0", "docker", http, clock);
    var refused = false;
    try { await service.SetEnabledAsync(true); } catch (InvalidOperationException) { refused = true; }
    Require(refused, "Pending deletion was allowed to resume reporting");
    handler.Fail = false;
    Require(await service.ForgetAsync(), "Confirmed deletion failed");
    using var deletion = JsonDocument.Parse(handler.Calls.Last().Body);
    Require(deletion.RootElement.EnumerateObject().Count() == 2 && deletion.RootElement.GetProperty("installationId").GetString() == id
        && handler.Calls.Last().Route == "/v1/forget", "Deletion lost original identifier or sent additional data");
    Require(!(await service.GetAsync()).HasInstallation && !(await service.GetAsync()).Enabled && !(await service.GetAsync()).InvitationPending, "Successful deletion retained consent or token or resurrected invitation");
    var countAfterDeletion = handler.Calls.Count;
    await service.ReportIfDueAsync();
    Require(handler.Calls.Count == countAfterDeletion, "Deleted installation reported again");
    await service.SetEnabledAsync(true);
    await service.ReportIfDueAsync();
    using var newReport = JsonDocument.Parse(handler.Calls.Last().Body);
    Require(newReport.RootElement.GetProperty("installationId").GetString() != id, "New consent after deletion reused old identifier");
    var previousPath = Path.Combine(telemetryRoot, "telemetry", "previous-consent.json");
    File.WriteAllText(previousPath, "{\"enabled\":false,\"installationId\":null}");
    var previous = new GuidevaultUsageTelemetry(previousPath, "1.5.0", "docker", http, clock);
    Require(!(await previous.GetAsync()).InvitationPending && !(await previous.GetAsync()).Enabled,
        "Upgrading an existing consent file must not trigger another invitation");
    // An unreadable config fails closed and must not be overwritten.
    File.WriteAllText(telemetryPath, "not json");
    var broken = new GuidevaultUsageTelemetry(telemetryPath, "1.5.0", "docker", http, clock);
    var beforeBroken = handler.Calls.Count;
    await broken.ReportIfDueAsync();
    Require((await broken.GetAsync()).ConfigurationError && handler.Calls.Count == beforeBroken, "Corrupt consent did not fail closed");
}
finally { if (Directory.Exists(telemetryRoot)) Directory.Delete(telemetryRoot, true); }
var goldeneyeManual = Manual("goldeneye-manual", "GoldenEye 007") with { LibraryName = "Game Manuals", Rating = "T" };
var goldeneyeGuide = Manual("goldeneye-guide", "GoldenEye Strategy Guide") with { LibraryName = "Strategy Guides", Rating = "T", Kind = "Strategy Guide" };
var hiddenManual = Manual("hidden", "Restricted manual") with { LibraryName = "Restricted", Rating = "T" };
var matureManual = Manual("mature", "Age restricted manual") with { LibraryName = "Game Manuals", Rating = "M" };
var goldeneyeItems = new[] { goldeneyeManual, goldeneyeGuide, hiddenManual, matureManual };
var goldeneyeSnapshot = new GuidevaultLaunchBoxIntegrationData
{
    Games = new() { Game("goldeneye", "007:GoldenEye", "") },
    Matches = new() { Link("goldeneye", goldeneyeManual.Id, "Confirmed"), Link("goldeneye", goldeneyeGuide.Id, "Confirmed", "Strategy Guide"),
        Link("goldeneye", hiddenManual.Id, "Confirmed"), Link("goldeneye", matureManual.Id, "Confirmed") }
};
var visibleItems = GuidevaultUserAccess.Filter(reader, goldeneyeItems);
Require(visibleItems.Select(item => item.Id).SequenceEqual(new[] { goldeneyeManual.Id, goldeneyeGuide.Id }), "Library or age restrictions not applied");
GuidevaultLaunchBoxOpenResult Resolve(GuidevaultLaunchBoxOpenRequest request) =>
    GuidevaultLaunchBoxMatcher.ResolveOpenRequest(goldeneyeSnapshot, visibleItems, request, loginOrigin, requireExactItemId: true);
var resolvedManual = Resolve(new() { LaunchBoxGameId = "goldeneye", MatchType = "Manual" });
Require(resolvedManual.Found && resolvedManual.ItemId == goldeneyeManual.Id
    && resolvedManual.AbsoluteReaderUrl == loginOrigin + "/?read=goldeneye-manual", "Confirmed manual link failed when titles differ");
Require(Resolve(new() { LaunchBoxGameId = "goldeneye", Kind = "Strategy Guide" }).ItemId == goldeneyeGuide.Id, "Legacy Kind alias failed");
Require(Resolve(new() { ItemId = goldeneyeGuide.Id }).ItemId == goldeneyeGuide.Id, "Legacy ItemId alias failed");
foreach (var id in new[] { hiddenManual.Id, matureManual.Id, "missing" })
{
    var denied = Resolve(new() { GuideVaultItemId = id, LaunchBoxGameId = "goldeneye" });
    Require(!denied.Found && denied.ItemId == "" && denied.ItemTitle == "", "Restricted or missing explicit ID fell back to another item");
}
var legacyResolved = GuidevaultLaunchBoxMatcher.ResolveOpenRequest(goldeneyeSnapshot, goldeneyeItems,
    new() { LaunchBoxGameId = "goldeneye", MatchType = "Manual" }, loginOrigin);
Require(legacyResolved.Found && legacyResolved.ReaderUrl == "/?read=goldeneye-manual", "Legacy open DTO changed");
var signals = new GuidevaultLaunchBoxOpenSignalStore();
var firstSignal = signals.Enqueue(resolvedManual, reader.UserId);
Require(signals.GetLatestAfter(0, "other-reader", true) is null, "Authenticated open signal leaked to another account");
var secondSignal = signals.Enqueue(Resolve(new() { ItemId = goldeneyeGuide.Id }), "other-reader");
Require(signals.GetLatestAfter(0, reader.UserId, true)?.SignalId == firstSignal.SignalId
    && signals.GetLatestAfter(firstSignal.SignalId, reader.UserId, true) is null
    && signals.GetLatestAfter(0, "other-reader", true)?.SignalId == secondSignal.SignalId, "Open signal cursor or account ownership failed");
var legacySignal = signals.Enqueue(legacyResolved, null);
Require(signals.GetLatestAfter(0, "other-reader", true)?.SignalId == legacySignal.SignalId
    && signals.GetLatestAfter(0, "other-reader", false)?.SignalId == secondSignal.SignalId
    && signals.GetLatestAfter(0, "third-reader", false) is null, "Legacy broadcast compatibility leaked into strict mode");

var coverageSnapshot = new GuidevaultLaunchBoxIntegrationData { Games = coverageGames, Matches = new() {
    Link("a", "ma", "Confirmed"), Link("b", "mb", "AutoMatched"), Link("c", "mc", "Rejected"),
    Link("d", "md", "Ambiguous"), Link("e", "me", "NeedsMetadata"), Link("f", "missing", "Confirmed"),
    Link("missing", "mf", "Confirmed"), Link("never", "guide", "Confirmed", "Strategy Guide") } };
var beforeCoverage = JsonSerializer.Serialize(coverageSnapshot);
var manualCoverage = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxManualRecovery.Unlinked(platform, coverageSnapshot, coverageManuals, "unlinked-manuals"));
var gameCoverage = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxManualRecovery.Unlinked(platform, coverageSnapshot, coverageManuals, "games-without-manuals"));
string[] RowIds(JsonElement data) => data.GetProperty("rows").EnumerateArray().Select(r => r.GetProperty("id").GetString()!).OrderBy(x => x, StringComparer.Ordinal).ToArray();
Require(RowIds(manualCoverage).SequenceEqual(new[] { "mc", "md", "me", "mf", "orphan" }), "Unlinked manuals must include inactive/stale matches and no candidates, excluding other platforms and non-manuals");
Require(RowIds(gameCoverage).SequenceEqual(new[] { "c", "d", "e", "f", "never" }), "Games without manuals must ignore guides and inactive/stale matches");
Require(JsonSerializer.Serialize(coverageSnapshot) == beforeCoverage, "Coverage modified saved links");
var many = Enumerable.Range(0, 26).Select(i => Manual("page" + i, "Page " + i.ToString("D2"))).ToArray();
var last = JsonSerializer.SerializeToElement(GuidevaultLaunchBoxManualRecovery.Unlinked(platform, new GuidevaultLaunchBoxIntegrationData(), many, "unlinked-manuals", 9, 25));
Require(last.GetProperty("page").GetInt32() == 2 && last.GetProperty("total").GetInt32() == 26 && RowIds(last).SequenceEqual(new[] { "page25" }), "Coverage pagination did not clamp the requested page");
var root = Path.Combine(Path.GetTempPath(), "gv-identity-" + Guid.NewGuid().ToString("N"));
try
{
    Directory.CreateDirectory(root);
    // Issue #25B: blank inputs and source labels cannot destroy curated metadata.
    var safeguardsPath = Path.Combine(root, "metadata-safeguards.json");
    var safeguards = new MetadataStore(safeguardsPath);
    var protectedLocks = new Dictionary<string, MetadataFieldLock>(StringComparer.OrdinalIgnoreCase)
    {
        ["publisher"] = new(), ["year"] = new()
    };
    safeguards.MergeOverride("protected", new ItemMetadataUpdate(Kind: "Manual", Publisher: "Manual publisher",
        GamePublisher: "Game publisher", Year: "1997", GameReleaseYear: "1997", LanguageTag: "ja",
        Region: "Japan", PageCount: 12, AssociatedPlatforms: new[] { platform }, MetadataLocks: protectedLocks));
    var blankImport = JsonSerializer.Deserialize<JsonElement>("""{"publisher":" ","gamePublisher":null,"region":"","languageTag":" ","associatedPlatforms":[],"pageCount":0,"metadataSource":"CSV import"}""");
    safeguards.MergeOverride("protected", safeguards.PrepareIncomingOverride("protected", ItemMetadataJsonReader.Read(blankImport)));
    var protectedRecord = new MetadataStore(safeguardsPath).GetDocumentCatalogOverride("protected")!;
    Require(protectedRecord.Publisher == "Manual publisher" && protectedRecord.GamePublisher == "Game publisher"
        && protectedRecord.LanguageTag == "ja" && protectedRecord.Region == "Japan"
        && protectedRecord.PageCount == 12 && protectedRecord.AssociatedPlatforms!.SequenceEqual(new[] { platform }),
        "Blank metadata import overwrote stored values");
    var spoofedManualEdit = new ItemMetadataUpdate(Publisher: "Wrong", GamePublisher: "New game publisher",
        GameReleaseYear: "2001", MetadataSource: "Manual edit", MetadataLocks: new() { ["publisher"] = new(false) });
    var guardedEdit = safeguards.PrepareIncomingOverride("protected", spoofedManualEdit);
    Require(guardedEdit.Publisher is null && guardedEdit.GameReleaseYear is null && guardedEdit.Year is null
        && guardedEdit.MetadataLocks is null && guardedEdit.GamePublisher == "New game publisher",
        "Source label or manual year alias bypassed metadata locks");
    safeguards.MergeOverride("protected", guardedEdit);
    protectedRecord = new MetadataStore(safeguardsPath).GetDocumentCatalogOverride("protected")!;
    Require(protectedRecord.Publisher == "Manual publisher" && protectedRecord.GamePublisher == "New game publisher"
        && protectedRecord.Year == "1997" && protectedRecord.GameReleaseYear == "1997"
        && protectedRecord.MetadataLocks!["publisher"].Locked, "Separate publisher or saved locks were lost");
    var forcedEdit = safeguards.PrepareIncomingOverride("protected", spoofedManualEdit, overwriteLockedFields: true);
    Require(forcedEdit.Publisher == "Wrong" && forcedEdit.Year == "2001" && forcedEdit.MetadataLocks is null,
        "Explicit overwrite did not work or silently changed locks");
    var unlock = JsonSerializer.Deserialize<JsonElement>("""{"metadataLocks":{"publisher":{"locked":false}}}""");
    Require(MetadataPayloadOptions.IsLockOnlyUpdate(unlock) && !MetadataPayloadOptions.IsLockOnlyUpdate(blankImport),
        "Lock-only payload classification failed");
    safeguards.MergeOverride("protected", safeguards.PrepareIncomingOverride("protected", ItemMetadataJsonReader.Read(unlock),
        allowLockChanges: MetadataPayloadOptions.IsLockOnlyUpdate(unlock)));
    var afterUnlock = new MetadataStore(safeguardsPath);
    Require(afterUnlock.PrepareIncomingOverride("protected", new ItemMetadataUpdate(Publisher: "Edited")).Publisher == "Edited"
        && afterUnlock.PrepareIncomingOverride("protected", new ItemMetadataUpdate(Year: "2001")).Year is null,
        "Explicit unlock did not survive reload or unlocked another field");
    var nativeLocked = Manual("native-locked", "Native") with { MetadataLocks = new() { ["gameReleaseYear"] = new() } };
    Require(safeguards.PrepareIncomingOverride(nativeLocked.Id, new ItemMetadataUpdate(Year: "2000"), currentItem: nativeLocked).Year is null,
        "Native metadata lock was ignored");
    safeguards.MergeOverride("magazine", new ItemMetadataUpdate(Kind: "Magazine", MentionedGames: new[] { "Game" }, CoverSubject: "Cover"));
    var blankList = new ItemMetadataUpdate(MentionedGames: Array.Empty<string>(), CoverSubject: "");
    safeguards.MergeOverride("magazine", safeguards.PrepareIncomingOverride("magazine", blankList));
    Require(safeguards.GetDocumentCatalogOverride("magazine")!.MentionedGames!.Length == 1, "Import cleared nonempty list");
    safeguards.MergeOverride("magazine", safeguards.PrepareIncomingOverride("magazine", blankList, allowExplicitClears: true));
    var clearedRecord = new MetadataStore(safeguardsPath).GetDocumentCatalogOverride("magazine")!;
    Require(clearedRecord.MentionedGames!.Length == 0 && clearedRecord.CoverSubject == "", "Explicit clear did not persist");
    var malformed = ItemMetadataJsonReader.Read(JsonSerializer.Deserialize<JsonElement>("""{"mentionedGames":null,"featuredGames":42,"coveredGames":[null],"publisher":null}"""));
    Require(malformed.MentionedGames is null && malformed.FeaturedGames is null && malformed.CoveredGames is null
        && malformed.Publisher is null, "Malformed/null values were converted to clears");
    var bulkClear = BulkMetadataJsonReader.Read(JsonSerializer.Deserialize<JsonElement>("""{"updates":[{"id":"magazine","metadata":{"mentionedGames":[],"allowExplicitClears":true}}]}""")).Single();
    Require(bulkClear.AllowExplicitClears && bulkClear.Update.MentionedGames!.Length == 0 && !bulkClear.OverwriteLockedFields,
        "Bulk explicit-clear flag not parsed correctly");

    var catalogPath = Path.Combine(root, "metadata-safeguards-launchbox.json");
    var catalog = new GuidevaultLaunchBoxIntegrationStore(catalogPath);
    catalog.SyncImportOnly(new() { Games = new() { new() { Id = "persist", Title = "Title", Platform = platform,
        Region = "Japan", Publisher = "Game publisher", Developer = "Developer", ReleaseYear = "1997", DatabaseId = "123" } } });
    catalog.SyncImportOnly(new() { Games = new() { new() { Id = "persist", Title = "Updated title", Platform = platform, Publisher = " " } } });
    var synced = new GuidevaultLaunchBoxIntegrationStore(catalogPath).GetSnapshot().Games.Single();
    Require(synced.Title == "Updated title" && synced.Publisher == "Game publisher" && synced.Developer == "Developer"
        && synced.Region == "Japan" && synced.ReleaseYear == "1997" && synced.DatabaseId == "123", "LaunchBox blank resync lost metadata");
    catalog.SyncImportOnly(new() { Games = new() { new() { Id = "persist", Title = "Updated title", Platform = platform, Publisher = "Updated publisher" } } });
    Require(catalog.GetSnapshot().Games.Single().Publisher == "Updated publisher", "Nonempty LaunchBox change was blocked");
    catalog.SyncImportOnly(new() { Games = new() { new() { Id = "persist", Title = "Other title", Platform = "Sega Dreamcast" } } });
    Require(catalog.GetSnapshot().Games.Single().Publisher == "", "Metadata crossed platforms during catalog sync");
    // Issue #25C: server and browser use the same fixtures for canonical writes.
    var canonicalJsonOptions = new JsonSerializerOptions(JsonSerializerDefaults.Web);
    using (var canonicalFixtures = JsonDocument.Parse(File.ReadAllText(Path.Combine(sourceDir!.FullName,
        "tests", "GuideVault.IdentitySmoke", "metadata_canonical_fixtures.json"))))
    {
        foreach (var fixture in canonicalFixtures.RootElement.EnumerateArray())
        {
            var name = fixture.GetProperty("name").GetString()!;
            var kind = fixture.GetProperty("kind").GetString()!;
            var input = fixture.GetProperty("input").Deserialize<ItemMetadataUpdate>(canonicalJsonOptions)!;
            var result = GuidevaultMetadataCanonicalization.Normalize(input, kind);
            var actual = JsonSerializer.SerializeToElement(result.Update, canonicalJsonOptions);
            foreach (var property in fixture.GetProperty("expected").EnumerateObject())
                Require(actual.GetProperty(property.Name).GetRawText() == property.Value.GetRawText(),
                    "Canonical fixture " + name + " differed at " + property.Name);
            var expectedReviews = fixture.GetProperty("reviewFields").EnumerateArray()
                .Select(value => value.GetString()!).OrderBy(value => value, StringComparer.Ordinal);
            Require(result.Reviews.Select(review => review.Field).OrderBy(value => value, StringComparer.Ordinal)
                .SequenceEqual(expectedReviews), "Canonical review mismatch: " + name);
            var twice = GuidevaultMetadataCanonicalization.Normalize(result.Update, kind);
            Require(JsonSerializer.Serialize(twice.Update, canonicalJsonOptions) == actual.GetRawText(),
                "Canonical write was not idempotent: " + name);
        }
    }
    var canonicalStorePath = Path.Combine(root, "metadata-canonical.json");
    var canonicalStore = new MetadataStore(canonicalStorePath);
    canonicalStore.MergeOverride("canonical", new ItemMetadataUpdate(Kind: "Manual", LanguageTag: "ja",
        Region: "Japan", Publisher: "Publication publisher", GamePublisher: "Game publisher",
        MetadataLocks: new() { ["languageTag"] = new() }));
    var canonicalIncoming = ItemMetadataJsonReader.Read(JsonSerializer.Deserialize<JsonElement>(
        """{"system":"N64","category":"N64","languageTag":"eng","region":" ","publicationDate":"1997/8/25","gameReleaseYear":"1997","metadataSource":"CSV import"}"""));
    var canonicalEffective = canonicalStore.PrepareIncomingOverride("canonical", canonicalIncoming);
    Require(canonicalEffective.LanguageTag is null && canonicalEffective.Region is null && canonicalEffective.System == "Nintendo 64"
        && canonicalEffective.PublicationDate == "1997-08-25" && canonicalEffective.Year == "1997",
        "Canonical write bypassed blank/lock safeguards or failed manual year mirroring");
    canonicalStore.MergeOverride("canonical", canonicalEffective);
    var canonicalReload = new MetadataStore(canonicalStorePath).GetDocumentCatalogOverride("canonical")!;
    Require(canonicalReload.LanguageTag == "ja" && canonicalReload.Region == "Japan" && canonicalReload.PublicationDate == "1997-08-25"
        && canonicalReload.System == "Nintendo 64" && canonicalReload.Publisher == "Publication publisher"
        && canonicalReload.GamePublisher == "Game publisher", "Canonical save/reload lost protected metadata");
    var canonicalEmpty = canonicalStore.PrepareIncomingOverride("canonical", new ItemMetadataUpdate(AssociatedPlatforms: Array.Empty<string>()), allowExplicitClears: true);
    Require(canonicalEmpty.AssociatedPlatforms is { Length: 0 }, "Canonical write removed explicit list clear");

    // Issue #25D: only effective changed values gain provenance; old rows remain legacy.
    var provenancePath = Path.Combine(root, "field-provenance.json");
    var provenanceStore = new MetadataStore(provenancePath);
    var provenanceItem = Manual("provenance", "Existing title") with
    {
        Publisher = "Original manual publisher", GamePublisher = "Original game publisher",
        LanguageTag = "English", Region = "Japan", Tags = new[] { "old" }, Year = "1997", GameReleaseYear = "1997"
    };
    Require(provenanceStore.DescribeProvenance(provenanceItem).All(row => row.Provenance is null),
        "Legacy values acquired invented provenance");
    var firstWrite = provenanceStore.PrepareIncomingOverride(provenanceItem.Id,
        new ItemMetadataUpdate(Title: "Existing title", Publisher: "Updated manual publisher", LanguageTag: "EN",
            Region: "", MetadataSource: "Manual edit"), currentItem: provenanceItem);
    provenanceStore.MergeOverride(provenanceItem.Id, firstWrite, provenanceItem, new MetadataWriteContext("Metadata save", "Manual edit"));
    var firstRecord = provenanceStore.GetDocumentCatalogOverride(provenanceItem.Id)!.FieldProvenance!;
    Require(firstRecord.Count == 1 && firstRecord["publisher"].PreviousValue!.Value.GetString() == "Original manual publisher"
        && firstRecord["publisher"].CurrentValue.GetString() == "Updated manual publisher"
        && firstRecord["publisher"].SourceKind == "Reported" && firstRecord["publisher"].DeliberateEditReported == true,
        "Unchanged or blank fields acquired provenance, or changed value was not tracked");
    var firstTimestamp = firstRecord["publisher"].ChangedAt;
    var provenanceBulk = BulkMetadataJsonReader.Read(JsonSerializer.Deserialize<JsonElement>(
        """{"updates":[{"id":"provenance","payload":{"publisher":"Updated manual publisher","gamePublisher":"New game publisher","region":"USA","gameReleaseYear":"1998","tags":["new","two"],"metadataSource":"Bulk metadata manager"},"fieldSources":{"publisher":"CSV import","gamePublisher":"Manual edit","region":"CSV import","gameReleaseYear":"JSON import","tags":"CSV import","notAField":"Manual edit","languageTag":"not allowed"}}]}""")).Single();
    Require(provenanceBulk.WriteContext!.FieldSources!.Count == 5, "Bulk field-source allowlist failed");
    var bulkEffective = provenanceStore.PrepareIncomingOverride(provenanceItem.Id, provenanceBulk.Update, currentItem: provenanceItem);
    provenanceStore.MergeOverrides(new[] { provenanceBulk with { Update = bulkEffective, CurrentItem = provenanceItem } });
    var reloadedProvenanceStore = new MetadataStore(provenancePath);
    var fieldRecords = reloadedProvenanceStore.GetDocumentCatalogOverride(provenanceItem.Id)!.FieldProvenance!;
    Require(fieldRecords["publisher"].ChangedAt == firstTimestamp && fieldRecords["publisher"].Source == "Manual edit"
        && fieldRecords["gamePublisher"].Source == "Manual edit" && fieldRecords["region"].Source == "CSV import"
        && fieldRecords["region"].CurrentValue.GetString() == "US"
        && fieldRecords["year"].Source == "JSON import" && fieldRecords["gameReleaseYear"].Source == "JSON import",
        "No-op changed attribution or mixed field sources/manual year mirror were lost");
    Require(reloadedProvenanceStore.DescribeProvenance(provenanceItem).Single(row => row.Field == "tags").Status == "Tracked",
        "Array provenance failed after JSON reload");
    var lockedProvenanceItem = reloadedProvenanceStore.ApplyOverride(provenanceItem) with
    { MetadataLocks = new() { ["publisher"] = new() } };
    var blockedProvenanceWrite = reloadedProvenanceStore.PrepareIncomingOverride(provenanceItem.Id,
        new ItemMetadataUpdate(Publisher: "Blocked", MetadataSource: "IGDB"), currentItem: lockedProvenanceItem);
    reloadedProvenanceStore.MergeOverride(provenanceItem.Id, blockedProvenanceWrite, lockedProvenanceItem,
        new MetadataWriteContext("Metadata save", "IGDB"));
    Require(reloadedProvenanceStore.GetDocumentCatalogOverride(provenanceItem.Id)!.FieldProvenance!["publisher"].ChangedAt == firstTimestamp,
        "Locked change replaced provenance");
    var secondWrite = reloadedProvenanceStore.PrepareIncomingOverride(provenanceItem.Id,
        new ItemMetadataUpdate(GamePublisher: "Embedded game publisher"), currentItem: provenanceItem);
    reloadedProvenanceStore.MergeOverride(provenanceItem.Id, secondWrite, provenanceItem,
        new MetadataWriteContext("Native metadata import", "Unverified original label", "Embedded GuideVault JSON"));
    var secondRecord = reloadedProvenanceStore.GetDocumentCatalogOverride(provenanceItem.Id)!.FieldProvenance!["gamePublisher"];
    Require(secondRecord.Source == "Embedded GuideVault JSON" && secondRecord.SourceKind == "Server operation"
        && secondRecord.PreviousSource == "Manual edit" && secondRecord.PreviousValue!.Value.GetString() == "New game publisher",
        "Trusted operation did not preserve immediate previous value/source");
    var provenanceMagazine = Manual("provenance-magazine", "Magazine") with { Kind = "Magazine", MentionedGames = new[] { "Existing game" } };
    var clearWrite = reloadedProvenanceStore.PrepareIncomingOverride(provenanceMagazine.Id,
        new ItemMetadataUpdate(MentionedGames: Array.Empty<string>()), currentItem: provenanceMagazine, allowExplicitClears: true);
    reloadedProvenanceStore.MergeOverride(provenanceMagazine.Id, clearWrite, provenanceMagazine, new MetadataWriteContext("Metadata save", "Manual edit"));
    var clearRecord = reloadedProvenanceStore.GetDocumentCatalogOverride(provenanceMagazine.Id)!.FieldProvenance!["mentionedGames"];
    Require(clearRecord.CurrentValue.GetArrayLength() == 0 && clearRecord.PreviousValue!.Value.GetArrayLength() == 1,
        "Explicit list clear without previous override was not tracked");
    reloadedProvenanceStore.MergeOverride("cold-provenance", new ItemMetadataUpdate(Publisher: "Cold value"),
        context: new MetadataWriteContext("Metadata save", "CSV import"));
    var coldRecord = reloadedProvenanceStore.GetDocumentCatalogOverride("cold-provenance")!.FieldProvenance!["publisher"];
    Require(coldRecord.Basis == "Stored override" && !coldRecord.PreviousValueKnown && coldRecord.PreviousValue is null,
        "Cold save invented a previous value");
    // Internal preservation and direct import data cannot forge provenance.
    reloadedProvenanceStore.MergeOverride(provenanceItem.Id, new ItemMetadataUpdate(GamePublisher: "Internal changed value",
        FieldProvenance: new() { ["publisher"] = coldRecord }));
    var staleRow = reloadedProvenanceStore.DescribeProvenance(provenanceItem).Single(row => row.Field == "gamePublisher");
    Require(staleRow.Provenance is null && staleRow.Status.Contains("differs"), "Stale provenance was presented as current");
    Require(reloadedProvenanceStore.GetDocumentCatalogOverride(provenanceItem.Id)!.FieldProvenance!["publisher"].ChangedAt == firstTimestamp,
        "Incoming provenance replaced server-owned records");
    var injected = ItemMetadataJsonReader.Read(JsonSerializer.Deserialize<JsonElement>("""{"publisher":"New","fieldProvenance":{"publisher":{"source":"fake"}}}"""));
    Require(injected.FieldProvenance is null, "Untrusted payload could inject stored provenance");
    // Persistence failure must roll back both values and provenance in memory.
    // Issue #25E: preview and write use identical conflict decisions; a stale
    // revision rejects the entire chunk, not only the row that changed.
    var conflictPath = Path.Combine(root, "metadata-conflicts.json");
    var conflictStore = new MetadataStore(conflictPath);
    var conflictItem = Manual("conflict", "Existing title") with
    {
        Publisher = "Original publication publisher", GamePublisher = "Original game publisher",
        Year = "1997", GameReleaseYear = "1997", Region = "Japan", LanguageTag = "en",
        Writer = "", Summary = "", Developer = ""
    };
    var deliberate = new MetadataWriteContext("Metadata save", "Manual edit");
    var csvContext = new MetadataWriteContext("Bulk metadata save", "CSV import");
    conflictStore.ResolveIncomingBatch(new[] { new BulkMetadataUpdateRequest(conflictItem.Id,
        new ItemMetadataUpdate(Publisher: "Curated publisher"), WriteContext: deliberate, CurrentItem: conflictItem) });
    var curated = conflictStore.GetDocumentCatalogOverride(conflictItem.Id)!;
    var candidate = new BulkMetadataUpdateRequest(conflictItem.Id, new ItemMetadataUpdate(
        Publisher: "Imported publisher", GamePublisher: "Imported game publisher", Writer: "New writer",
        LanguageTag: "EN", Region: "", GameReleaseYear: "1998", MetadataSource: "CSV import"),
        WriteContext: csvContext, CurrentItem: conflictItem);
    var preview = conflictStore.ResolveIncomingBatch(new[] { candidate }, previewOnly: true).Single();
    Require(preview.Conflicts.Any(c => c.Field == "publisher" && c.CurrentSource == "Manual edit" && c.IncomingSource == "CSV import")
        && preview.Conflicts.Any(c => c.Field == "gamePublisher" && c.CurrentSource == "Legacy / unknown")
        && preview.Update.Writer == "New writer" && preview.Update.Publisher is null && preview.Update.LanguageTag is null &&
        preview.Update.Region is null && preview.Update.GameReleaseYear is null && preview.Update.Year is null,
        "Preview did not preserve curated/legacy values, blanks and equivalent aliases");
    Require(ReferenceEquals(curated, conflictStore.GetDocumentCatalogOverride(conflictItem.Id)), "Preview changed stored metadata");
    var appliedConflict = conflictStore.ResolveIncomingBatch(new[] { candidate with { ExpectedRevision = preview.Revision } }).Single();
    Require(appliedConflict.Conflicts.Count == preview.Conflicts.Count, "Preview and save conflicted differently");
    var conflictReload = new MetadataStore(conflictPath);
    var retained = conflictReload.ApplyOverride(conflictItem);
    Require(retained.Publisher == "Curated publisher" && retained.GamePublisher == "Original game publisher" &&
        retained.Writer == "New writer" && retained.GameReleaseYear == "1997", "Precedence failed after reload");
    Require(conflictReload.GetDocumentCatalogOverride(conflictItem.Id)!.FieldProvenance!["publisher"].ChangedAt ==
        curated.FieldProvenance!["publisher"].ChangedAt, "Held import rewrote curated provenance");
    var other = Manual("other-conflict", "Other title") with { Writer = "" };
    var otherRequest = new BulkMetadataUpdateRequest(other.Id, new ItemMetadataUpdate(Writer: "Should not save"), WriteContext: csvContext, CurrentItem: other);
    var stale = false;
    try { conflictReload.ResolveIncomingBatch(new[] { otherRequest, candidate with { ExpectedRevision = preview.Revision } }); }
    catch (MetadataPreviewExpiredException) { stale = true; }
    Require(stale && conflictReload.GetDocumentCatalogOverride(other.Id) is null, "Stale preview wrote part of a chunk");
    var manualReplacement = conflictReload.ResolveIncomingBatch(new[] { candidate with
    { Update = new ItemMetadataUpdate(Publisher: "Explicit replacement"), WriteContext = deliberate } }).Single();
    Require(manualReplacement.Conflicts.Count == 0 && conflictReload.ApplyOverride(conflictItem).Publisher == "Explicit replacement",
        "Deliberate unlocked edit blocked");
    var invalidSource = conflictReload.ResolveIncomingBatch(new[] { candidate with {
        Update = new ItemMetadataUpdate(Writer: "IGDB author", PublicationDate: "2024-99-99", Isbn13: "1234567890123"),
        WriteContext = new MetadataWriteContext("Lookup", "IGDB") } }, previewOnly: true).Single();
    Require(invalidSource.Update.Writer is null && invalidSource.Update.PublicationDate is null && invalidSource.Update.Isbn13 is null,
        "Game provider wrote publication-owned fields");
    var invalidDate = conflictReload.ResolveIncomingBatch(new[] { candidate with {
        Update = new ItemMetadataUpdate(PublicationDate: "2024-99-99") } }, previewOnly: true).Single();
    Require(invalidDate.Update.PublicationDate is null && invalidDate.Conflicts.Count == 1, "Invalid date was accepted");
    var cold = conflictReload.ResolveIncomingBatch(new[] { new BulkMetadataUpdateRequest("cold-conflict",
        new ItemMetadataUpdate(Publisher: "Unknown"), WriteContext: csvContext) }).Single();
    Require(cold.Conflicts.Count == 1 && conflictReload.GetDocumentCatalogOverride("cold-conflict") is null,
        "Cold cache import guessed that unknown fields were empty");
    var lockedItem = Manual("locked-conflict", "Locked") with { Publisher = "Locked publisher",
        MetadataLocks = new Dictionary<string, MetadataFieldLock> { ["publisher"] = new() } };
    var lockedOutcome = conflictReload.ResolveIncomingBatch(new[] { new BulkMetadataUpdateRequest(lockedItem.Id,
        new ItemMetadataUpdate(Publisher: "Import"), OverwriteLockedFields: true, WriteContext: csvContext, CurrentItem: lockedItem) }).Single();
    Require(lockedOutcome.Update.Publisher is null && lockedOutcome.Conflicts.Any(c => c.Field == "publisher"),
        "Import bypassed a locked field");
    var spoofed = conflictReload.ResolveIncomingBatch(new[] { candidate with {
        Update = new ItemMetadataUpdate(Publisher: "Spoofed embedded manual edit"),
        WriteContext = new MetadataWriteContext("Native metadata import", "Manual edit", "Embedded GuideVault JSON") } }, previewOnly: true).Single();
    Require(spoofed.Update.Publisher is null && spoofed.Conflicts.Single().IncomingSource == "Embedded GuideVault JSON",
        "Embedded source label bypassed precedence");

    // Issue #25F: explicit selection changes only the previewed, valid conflicts.
    var approvalPath = Path.Combine(root, "metadata-approvals.json");
    var approvalStore = new MetadataStore(approvalPath);
    var approvalItem = conflictItem with { Id = "approval", Publisher = "Old publication", GamePublisher = "Old game" };
    var approvalRequest = new BulkMetadataUpdateRequest(approvalItem.Id,
        new ItemMetadataUpdate(Publisher: "Correct publication", GamePublisher: "Correct game", GameReleaseYear: "1999",
            LanguageTag: "EN", PublicationDate: "2024-99-99", Writer: "New writer"),
        WriteContext: csvContext, CurrentItem: approvalItem);
    var approvalPreview = approvalStore.ResolveIncomingBatch(new[] { approvalRequest }, previewOnly: true).Single();
    var publisherToken = approvalPreview.Conflicts.Single(c => c.Field == "publisher").ApprovalToken!;
    var gamePublisherToken = approvalPreview.Conflicts.Single(c => c.Field == "gamePublisher").ApprovalToken!;
    var yearToken = approvalPreview.Conflicts.Single(c => c.Field == "year").ApprovalToken!;
    Require(publisherToken.Length == 64 && publisherToken != gamePublisherToken &&
        yearToken == approvalPreview.Conflicts.Single(c => c.Field == "gameReleaseYear").ApprovalToken &&
        approvalPreview.Conflicts.Single(c => c.Field == "publicationDate").ApprovalToken is null,
        "Approval tokens are missing, incorrectly grouped, or offered for invalid data");
    var selectedApproval = new HashSet<string> { publisherToken };
    void ExpectRejected(BulkMetadataUpdateRequest request, string error)
    {
        var rejected = false;
        try { approvalStore.ResolveIncomingBatch(new[] { request }); }
        catch (MetadataPreviewExpiredException) { rejected = true; }
        Require(rejected && approvalStore.GetDocumentCatalogOverride(approvalItem.Id) is null, error);
    }
    ExpectRejected(approvalRequest with { ConflictApprovals = selectedApproval }, "Approval without revision accepted");
    ExpectRejected(approvalRequest with { ConflictApprovals = selectedApproval, ExpectedRevision = approvalPreview.Revision,
        Update = approvalRequest.Update with { Publisher = "Different unreviewed publisher" } }, "Changed proposal inherited approval");
    ExpectRejected(approvalRequest with { ConflictApprovals = new HashSet<string> { new string('A', 64) },
        ExpectedRevision = approvalPreview.Revision }, "Unknown approval token accepted");
    ExpectRejected(approvalRequest with { ConflictApprovals = selectedApproval, ExpectedRevision = approvalPreview.Revision,
        CurrentItem = approvalItem with { Publisher = "Changed since preview" } }, "Stale approval accepted");
    var lockedApprovalItem = approvalItem with { MetadataLocks = new Dictionary<string, MetadataFieldLock> { ["publisher"] = new() } };
    var lockedApprovalRequest = approvalRequest with { CurrentItem = lockedApprovalItem };
    var lockedApprovalPreview = approvalStore.ResolveIncomingBatch(new[] { lockedApprovalRequest }, previewOnly: true).Single();
    Require(lockedApprovalPreview.Conflicts.Single(c => c.Field == "publisher").ApprovalToken is null,
        "Locked publisher offered replacement approval");
    ExpectRejected(lockedApprovalRequest with { ConflictApprovals = selectedApproval, ExpectedRevision = lockedApprovalPreview.Revision },
        "Prior approval bypassed newly locked field");
    var providerApproval = approvalStore.ResolveIncomingBatch(new[] { approvalRequest with {
        WriteContext = new MetadataWriteContext("Lookup", "IGDB") } }, previewOnly: true).Single();
    Require(providerApproval.Conflicts.Single(c => c.Field == "publisher").ApprovalToken is null,
        "Provider ownership restriction offered approval");
    var coldApproval = approvalStore.ResolveIncomingBatch(new[] { approvalRequest with { CurrentItem = null } }, previewOnly: true).Single();
    Require(coldApproval.Conflicts.All(c => c.ApprovalToken is null), "Cold cache offered replacements");
    var approvedWrite = approvalStore.ResolveIncomingBatch(new[] { approvalRequest with {
        ExpectedRevision = approvalPreview.Revision, ConflictApprovals = selectedApproval } }).Single();
    var approvedReload = new MetadataStore(approvalPath);
    var approvedItem = approvedReload.ApplyOverride(approvalItem);
    Require(approvedWrite.ApprovedConflictCount == 1 && approvedItem.Publisher == "Correct publication" &&
        approvedItem.GamePublisher == "Old game" && approvedItem.Writer == "New writer" && approvedItem.Year == "1997",
        "Selective replacement did not preserve unapproved fields and accept empty values");
    Require(approvedReload.GetDocumentCatalogOverride(approvalItem.Id)!.FieldProvenance!["publisher"].Source == "CSV import",
        "Approved import was not attributed to its real source");
    var allPreview = approvedReload.ResolveIncomingBatch(new[] { approvalRequest }, previewOnly: true).Single();
    var allTokens = allPreview.Conflicts.Where(c => c.ApprovalToken is not null).Select(c => c.ApprovalToken!).ToHashSet();
    var allWrite = approvedReload.ResolveIncomingBatch(new[] { approvalRequest with {
        ExpectedRevision = allPreview.Revision, ConflictApprovals = allTokens } }).Single();
    var allItem = approvedReload.ApplyOverride(approvalItem);
    Require(allWrite.ApprovedConflictCount == 3 && allItem.GamePublisher == "Correct game" &&
        allItem.GameReleaseYear == "1999" && allItem.Year == "1999" && allWrite.Update.PublicationDate is null,
        "Approve all failed to update eligible coupled fields or accepted invalid metadata");
    var approvalsParsed = BulkMetadataJsonReader.Read(JsonSerializer.Deserialize<JsonElement>(
        JsonSerializer.Serialize(new { updates = new[] { new { id = approvalItem.Id, payload = new { publisher = "Test" },
            revision = approvalPreview.Revision, conflictApprovals = new[] { publisherToken } } } }))).Single();
    Require(approvalsParsed.ConflictApprovals?.Contains(publisherToken) == true && approvalsParsed.ExpectedRevision == approvalPreview.Revision,
        "Bulk JSON did not preserve approval tokens and revision");

    var failedProvenancePath = Path.Combine(root, "unwritable-provenance.json");
    Directory.CreateDirectory(failedProvenancePath);
    var failedProvenanceStore = new MetadataStore(failedProvenancePath);
    var provenanceFailed = false;
    try { failedProvenanceStore.MergeOverride("fail", new ItemMetadataUpdate(Publisher: "Should not persist"),
        context: new MetadataWriteContext("Metadata save", "Manual edit")); }
    catch (IOException) { provenanceFailed = true; }
    catch (UnauthorizedAccessException) { provenanceFailed = true; }
    Require(provenanceFailed && failedProvenanceStore.GetDocumentCatalogOverride("fail") is null,
        "Failed provenance write left in-memory state changed");

    // Issue #21: source tests must never mutate LaunchBox or infer health from connector traffic.
    var diagnosticRoot = Path.Combine(root, "lb-source");
    var diagnosticPath = Path.Combine(root, "launchbox.diagnostics.json");
    var diagnosticClock = new DiagnosticTestClock();
    var diagnostics = new GuidevaultLaunchBoxDiagnosticsStore(diagnosticPath, diagnosticClock);
    Require(diagnostics.Get(diagnosticRoot).State == "untested", "Untested source appeared connected");
    Require(diagnostics.Test(diagnosticRoot).Diagnostics.Code == "PLATFORM_FOLDER_MISSING", "Missing XML folder misclassified");
    var platformFolder = Path.Combine(diagnosticRoot, "Data", "Platforms");
    Directory.CreateDirectory(platformFolder);
    Require(diagnostics.Test(diagnosticRoot).Diagnostics.Code == "NO_PLATFORM_XML", "Empty XML folder passed connection test");
    var testXml = Path.Combine(platformFolder, "Test.xml");
    File.WriteAllText(testXml, "<LaunchBox><Game>");
    Require(diagnostics.Test(diagnosticRoot).Diagnostics.Code == "PLATFORM_XML_INVALID", "Malformed XML passed connection test");
    File.WriteAllText(testXml, "<LaunchBox><Game><ID>test-id</ID><Title>Test Game</Title><Platform>Test</Platform></Game></LaunchBox>");
    var originalXml = File.ReadAllText(testXml);
    var success = diagnostics.Test(diagnosticRoot);
    Require(success.Ok && success.PlatformCount == 1 && success.Diagnostics.LastSuccessfulAt.HasValue, "Valid XML failed diagnostics");
    Require(File.ReadAllText(testXml) == originalXml, "Diagnostics modified LaunchBox XML");
    var restarted = new GuidevaultLaunchBoxDiagnosticsStore(diagnosticPath, diagnosticClock);
    Require(restarted.Get(diagnosticRoot).State == "stale" && restarted.Get(diagnosticRoot).LastSuccessfulAt == success.Diagnostics.LastSuccessfulAt, "Restart lost history or claimed live connection");
    diagnosticClock.Advance(TimeSpan.FromMinutes(6));
    Require(diagnostics.Get(diagnosticRoot).State == "stale", "Old test still claimed live connection");
    File.Delete(testXml);
    var failed = diagnostics.Test(diagnosticRoot);
    Require(!failed.Ok && diagnostics.Get(diagnosticRoot).State == "failed" && failed.Diagnostics.LastSuccessfulAt == success.Diagnostics.LastSuccessfulAt, "Failure did not preserve last success and invalidate health");
    Require(new GuidevaultLaunchBoxDiagnosticsStore(diagnosticPath, diagnosticClock).Get(diagnosticRoot).State == "failed", "Failure not persisted");
    var changedRoot = Path.Combine(root, "different-lb-source");
    diagnostics.Invalidate(changedRoot);
    Require(diagnostics.Get(changedRoot).State == "untested" && diagnostics.Get(changedRoot).LastSuccessfulAt is null, "New path inherited old source health");
    var legacyStatus = new GuidevaultLaunchBoxIntegrationStore(Path.Combine(root, "diagnostic-legacy.json"));
    legacyStatus.MarkConnectedSinceBoot(connectorActivity: false);
    Require(legacyStatus.GetConnectionSnapshot().LastConnectedAt is null, "XML test counted as legacy connector activity");
    legacyStatus.MarkConnectedSinceBoot();
    Require(legacyStatus.GetConnectionSnapshot().LastConnectedAt.HasValue, "Legacy activity timestamp missing");

    var customizePath = Path.Combine(root, "customize.settings.json");
    var firstLoad = new GuidevaultCustomizeSettingsStore(customizePath);
    Require(!firstLoad.GetSettings().HasSavedSettings && !File.Exists(customizePath), "Reading default settings created a saved layout");
    File.WriteAllText(customizePath, """
        {
          "collections": [
            { "collectionId": "elite", "title": "Elite", "keyword": " Elite ", "excludedItemIds": ["M1"], "showOnHome": false },
            { "id": "laserdisc", "name": "LaserDisc", "mode": "keyword", "keyword": "Dragon", "homeDisplay": "card", "contentTypes": ["Magazine", " manual ", "Manual", "unsupported"] },
            { "id": "manual", "name": "Manual", "items": ["B2", "A1"] }
          ]
        }
        """);
    var customizeStore = new GuidevaultCustomizeSettingsStore(customizePath);
    var legacy = customizeStore.GetSettings();
    Require(legacy.Collections[0].Id == "elite" && legacy.Collections[0].Name == "Elite"
        && legacy.Collections[0].Mode == "keyword" && legacy.Collections[0].HomeDisplay == "hidden",
        "Legacy collection identity, keyword mode, or placement was lost");
    customizeStore.SaveSettings(legacy);
    var reloaded = new GuidevaultCustomizeSettingsStore(customizePath).GetSettings();
    Require(reloaded.HasSavedSettings && reloaded.Collections.Select(c => c.Keyword).SequenceEqual(new[] { "Elite", "Dragon", "" }),
        "Collection keywords were lost after a server restart");
    Require(reloaded.Collections[0].ExcludedItemIds.SequenceEqual(new[] { "m1" })
        && reloaded.Collections[1].HomeDisplay == "card"
        && reloaded.Collections[2].ItemIds.SequenceEqual(new[] { "B2", "A1" }),
        "Exclusions, placement, or manual order were lost after a server restart");
    Require(reloaded.Collections[0].ContentTypes.Count == 0
        && reloaded.Collections[1].ContentTypes.SequenceEqual(new[] { "Manual", "Magazine" }),
        "Collection content types were lost or normalized incorrectly");

    var usersPath = Path.Combine(root, "avatar-test-users.json");
    var users = new GuidevaultUsersStore(usersPath);
    var owner = users.EnsurePrimaryAdministrator("Avatar owner", "avatar@example.test");
    const string jpegAvatar = "data:image/jpeg;base64,/9j/2Q==";
    Require(GuidevaultAvatarUpdate.TryReadJpeg(jpegAvatar, out _)
        && !GuidevaultAvatarUpdate.TryReadJpeg("data:image/svg+xml;base64,/9j/2Q==", out _), "Avatar content type validation failed");
    users.SaveAvatar(owner.Id, jpegAvatar, onlyIfUnset: true);
    var reopenedUsers = new GuidevaultUsersStore(usersPath);
    Require(reopenedUsers.GetAvatar(owner.Id) == jpegAvatar && reopenedUsers.GetUsers()[0].AvatarDataUrl is null,
        "Avatar was lost on restart or included in the user listing");
    reopenedUsers.SaveAvatar(owner.Id, string.Empty, onlyIfUnset: false);
    Require(reopenedUsers.SaveAvatar(owner.Id, jpegAvatar, onlyIfUnset: true) == string.Empty,
        "Browser migration restored a deliberately removed avatar");
    customizeStore.SaveSettings(new GuidevaultCustomizeSettings());
    Require(new GuidevaultCustomizeSettingsStore(customizePath).GetSettings().HasSavedSettings,
        "An explicitly cleared layout was indistinguishable from first-run defaults");
    var folder = Path.Combine(root, "Images", platform, "Box - Front");
    Directory.CreateDirectory(Path.Combine(folder, "Europe"));
    File.WriteAllText(Path.Combine(folder, "Chavez II-01.jpg"), "placeholder");
    File.WriteAllText(Path.Combine(folder, "Europe", "Same Title-01.jpg"), "placeholder");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, games[0]) is null, "Alias artwork was substituted");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, games[1])?.EndsWith("Chavez II-01.jpg") == true, "Exact primary artwork not found");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, duplicate[0], true) is null, "Wrong-region artwork was substituted");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, duplicate[1], true)?.EndsWith("Same Title-01.jpg") == true, "Correct-region artwork not found");
    var libraryPath = Path.Combine(root, "Scan Library");
    var loosePath = Path.Combine(libraryPath, "Nintendo Entertainment System");
    Directory.CreateDirectory(loosePath);
    string Export(string fileName, string publisher) => JsonSerializer.Serialize(new
    {
        schema = "guidevault.item-metadata.v1",
        item = new
        {
            suggestedFileName = fileName,
            metadata = new { title = "Cataloged Manual", kind = "Manual", system = "Nintendo Entertainment System", category = "Nintendo Entertainment System", publisher, region = "North America", gameReleaseYear = "1976" }
        }
    });
    void WriteEntry(string fileName, string entryName, string contents, ZipArchiveMode mode = ZipArchiveMode.Create)
    {
        using var zip = ZipFile.Open(fileName, mode);
        using var writer = new StreamWriter(zip.CreateEntry(entryName).Open());
        writer.Write(contents);
    }

    var looseJson = Path.Combine(loosePath, "guidevault-manual-metadata.json");
    var looseDocument = Path.Combine(loosePath, "Hockey & Tennis.cbz");
    File.WriteAllText(looseJson, Export(Path.GetFileName(looseDocument), "Loose export"));
    WriteEntry(Path.Combine(loosePath, "Unrelated.cbz"), "ComicInfo.xml", "<ComicInfo><Publisher>Legacy only</Publisher></ComicInfo>");
    var embeddedDocument = Path.Combine(libraryPath, "Embedded.cbz");
    WriteEntry(embeddedDocument, "guidevault-manual-metadata.json", Export("Embedded.cbz", "Embedded export"));
    var pdfDocument = Path.Combine(libraryPath, "PDF Manual.pdf");
    File.WriteAllText(pdfDocument, "%PDF-1.4");
    var pdfPackage = Path.Combine(libraryPath, "PDF Manual.guidevault-metadata.zip");
    WriteEntry(pdfPackage, "PDF Manual.pdf", "%PDF-1.4");
    WriteEntry(pdfPackage, "guidevault-manual-metadata.json", Export("PDF Manual.pdf", "PDF export"), ZipArchiveMode.Update);

    var cache = new LibraryCache(
        [new LibraryDefinition("Game Manuals", "Manuals", [libraryPath], DateTimeOffset.MinValue)],
        new MetadataStore(Path.Combine(root, "scan-metadata.json")),
        new FileIdentityStore(Path.Combine(root, "scan-identities.json")),
        Path.Combine(root, "scan-index.json"),
        new TaskMonitor());
    var scanned = await cache.GetItemsAsync();
    Require(scanned.Count == 3 && scanned.All(item => item.Path != looseDocument), "Loose JSON created a ghost item");
    Require(scanned.Single(item => item.Path == embeddedDocument).Publisher == "Embedded export", "Normal scan skipped embedded JSON");
    Require(scanned.Single(item => item.Path == pdfDocument).Publisher == "PDF export", "Normal scan skipped a matching PDF metadata package");
    Require(scanned.Single(item => item.FileName == "Unrelated.cbz").Publisher != "Legacy only", "Fast scan opened legacy ComicInfo metadata");

    WriteEntry(looseDocument, "page.png", "Fixture");
    var withManual = await cache.RescanAsync("test-scan");
    var imported = withManual.Single(item => item.Path == looseDocument);
    Require(imported.Publisher == "Loose export" && imported.Region == "North America" && imported.Year == "1976", "Matching loose JSON did not populate manual details");
    await cache.RescanAsync("test-scan");
    Require(cache.LastScanStats.Reused == 4, "Unchanged items were reopened");
    File.WriteAllText(looseJson, Export(Path.GetFileName(looseDocument), "Updated companion export"));
    var updated = (await cache.RescanAsync("test-scan")).Single(item => item.Id == imported.Id);
    Require(updated.Publisher == "Updated companion export" && cache.LastScanStats.Reused == 3, "Changing loose JSON did not refresh just its document");
}
finally { Directory.Delete(root, true); }
Console.WriteLine("GuideVault identity smoke tests passed.");

sealed class DiagnosticTestClock : TimeProvider
{
    private DateTimeOffset _now = new(2026, 12, 16, 12, 0, 0, TimeSpan.Zero);
    public override DateTimeOffset GetUtcNow() => _now;
    public void Advance(TimeSpan duration) => _now += duration;
}


sealed class StableUpdateTestHandler : HttpMessageHandler
{
    public bool Fail { get; set; }
    public int RequestCount { get; private set; }
    public string Tag { get; set; } = "v1.6.0";
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        RequestCount++;
        var response = new HttpResponseMessage(Fail ? System.Net.HttpStatusCode.ServiceUnavailable : System.Net.HttpStatusCode.OK);
        response.Content = new StringContent(JsonSerializer.Serialize(new[] { new {
            tag_name = Tag, draft = false, prerelease = false, published_at = "2026-12-16T00:00:00Z",
            html_url = "https://github.com/Shredder5262/GuideVault/releases/tag/" + Tag,
            body = "Release summary\ncontinued on the next line.\n\n## Changes\n- First item\n  continues here.\n- Second item."
        } }));
        return Task.FromResult(response);
    }
}


sealed class UsageTelemetryTestHandler : HttpMessageHandler
{
    public bool Fail { get; set; }
    public List<(string Route, string Body)> Calls { get; } = new();
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        if (request.RequestUri!.GetLeftPart(UriPartial.Authority) != GuidevaultUsageTelemetry.CollectorOrigin
            || request.Method != HttpMethod.Post || request.Headers.Authorization is not null || request.Headers.Contains("Cookie"))
            throw new Exception("Unexpected telemetry destination, authentication, or method");
        Calls.Add((request.RequestUri.AbsolutePath, await request.Content!.ReadAsStringAsync(cancellationToken)));
        return new HttpResponseMessage(Fail ? System.Net.HttpStatusCode.ServiceUnavailable : System.Net.HttpStatusCode.NoContent);
    }
}

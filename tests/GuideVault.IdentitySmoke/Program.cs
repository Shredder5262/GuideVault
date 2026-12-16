using System.IO.Compression;
using System.Text.Json;

const string platform = "Super Nintendo Entertainment System";
GuidevaultLaunchBoxGame Game(string id, string name, string alias, string region = "North America") => new()
{ Id = id, Title = name, Platform = platform, Region = region, AlternateNames = new() { alias } };
LibraryItem Manual(string id, string name, string region = "North America") => JsonSerializer.Deserialize<LibraryItem>(JsonSerializer.Serialize(new
{ Id = id, Title = name, GameTitle = name, ManualTitle = name, Kind = "Manual", System = platform, Region = region,
    PrimarySystem = platform, PlatformFocus = "", GameReleaseYear = "", Year = "", AssociatedPlatforms = Array.Empty<string>(), CoveredPlatforms = Array.Empty<string>() }))!;
void Require(bool condition, string message) { if (!condition) throw new Exception(message); }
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

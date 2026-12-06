using System.Text.Json;

const string platform = "Super Nintendo Entertainment System";
GuidevaultLaunchBoxGame Game(string id, string name, string alias, string region = "North America") => new()
{ Id = id, Title = name, Platform = platform, Region = region, AlternateNames = new() { alias } };
LibraryItem Manual(string id, string name, string region = "North America") => JsonSerializer.Deserialize<LibraryItem>(JsonSerializer.Serialize(new
{ Id = id, Title = name, GameTitle = name, ManualTitle = name, Kind = "Manual", System = platform, Region = region,
    PrimarySystem = platform, PlatformFocus = "", GameReleaseYear = "", Year = "", AssociatedPlatforms = Array.Empty<string>(), CoveredPlatforms = Array.Empty<string>() }))!;
void Require(bool condition, string message) { if (!condition) throw new Exception(message); }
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
var root = Path.Combine(Path.GetTempPath(), "gv-identity-" + Guid.NewGuid().ToString("N"));
try
{
    var folder = Path.Combine(root, "Images", platform, "Box - Front");
    Directory.CreateDirectory(Path.Combine(folder, "Europe"));
    File.WriteAllText(Path.Combine(folder, "Chavez II-01.jpg"), "placeholder");
    File.WriteAllText(Path.Combine(folder, "Europe", "Same Title-01.jpg"), "placeholder");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, games[0]) is null, "Alias artwork was substituted");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, games[1])?.EndsWith("Chavez II-01.jpg") == true, "Exact primary artwork not found");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, duplicate[0], true) is null, "Wrong-region artwork was substituted");
    Require(GuidevaultLaunchBoxBoxFronts.Resolve(root, duplicate[1], true)?.EndsWith("Same Title-01.jpg") == true, "Correct-region artwork not found");
}
finally { Directory.Delete(root, true); }
Console.WriteLine("GuideVault identity smoke tests passed.");

// GUIDEVAULT_MANUAL_RECOVERY_V18 — read-only counts and correction-search helpers.
// Never edits LaunchBox XML, document metadata, or match decisions.
using System;
using System.Collections.Generic;
using System.Linq;

public sealed class GuidevaultManualCorrectionRequest
{
    public string Platform { get; set; } = string.Empty;
    public string PublicationId { get; set; } = string.Empty;
    public string GameId { get; set; } = string.Empty;
    public string ReviewNote { get; set; } = string.Empty;
}

public static class GuidevaultLaunchBoxManualRecovery
{
    public static object UnmatchedByPlatform(GuidevaultLaunchBoxIntegrationData snapshot, IReadOnlyList<LibraryItem> items)
    {
        var platforms = snapshot.Games.Select(g => g.Platform)
            .Where(p => !string.IsNullOrWhiteSpace(p))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .OrderBy(p => p, StringComparer.OrdinalIgnoreCase).ToArray();
        var gamePlatforms = snapshot.Games
            .Where(g => !string.IsNullOrWhiteSpace(g.Id))
            .GroupBy(g => g.Id, StringComparer.OrdinalIgnoreCase)
            .ToDictionary(g => g.Key, g => g.First().Platform, StringComparer.OrdinalIgnoreCase);
        var approved = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var match in snapshot.Matches)
        {
            if (!string.Equals(match.MatchType, "Manual", StringComparison.OrdinalIgnoreCase) ||
                !GuidevaultLaunchBoxMatcher.IsActiveMatchStatus(match.MatchStatus) ||
                !gamePlatforms.TryGetValue(match.LaunchBoxGameId, out var platform)) continue;
            approved.Add(GuidevaultLaunchBoxControlledManualScanner.NormalizedPlatform(platform) + "\u001f" + match.GuideVaultItemId);
        }
        var manuals = items.Where(i => string.Equals(i.Kind, "Manual", StringComparison.OrdinalIgnoreCase))
            .Where(i => !string.IsNullOrWhiteSpace(i.Id))
            .GroupBy(i => i.Id, StringComparer.OrdinalIgnoreCase)
            .Select(g => g.First()).ToArray();
        var unknownCount = manuals.Count(i => GuidevaultLaunchBoxControlledManualScanner.PrimaryManualPlatforms(i).Length == 0);
        var tagged = manuals.Select(i => (Item: i, Platforms: GuidevaultLaunchBoxControlledManualScanner.PrimaryManualPlatforms(i))).ToArray();
        var rows = platforms.Select(platform =>
        {
            var key = GuidevaultLaunchBoxControlledManualScanner.NormalizedPlatform(platform);
            var eligible = tagged.Where(row => row.Platforms.Contains(key, StringComparer.OrdinalIgnoreCase)).ToArray();
            var linked = eligible.Count(row => approved.Contains(key + "\u001f" + row.Item.Id));
            // Pending means actionable candidates visible in the scanner, not every orphan document.
            // The previous unmatched count could be nonzero with an empty review queue.
            var preview = GuidevaultLaunchBoxControlledManualScanner.Preview(platform, "Manual",
                snapshot.Games, items, null, 1, 25, snapshot.Matches, "pending");
            var json = System.Text.Json.JsonSerializer.SerializeToElement(preview);
            var pending = json.GetProperty("pendingPairs").GetInt32();
            return new { platform, manualDocuments = eligible.Length, linkedManuals = linked,
                unmatchedManuals = eligible.Length - linked, pendingPairs = pending };
        }).ToArray();
        return new { kind = "Manual", unknownPlatformManuals = unknownCount, platforms = rows,
            definition = "Pending means undecided game/manual candidate pairs shown by a platform's manual scan. Unlinked manuals without eligible candidates are not counted as pending. Unlinked document totals remain available separately." };
    }

    // Coverage views are based on live saved relationships, not generated candidates.
    // A stale relationship to a missing game/document is not a valid link.
    public static object Unlinked(string platform, GuidevaultLaunchBoxIntegrationData snapshot,
        IReadOnlyList<LibraryItem> items, string statusFilter, int page = 1, int pageSize = 100)
    {
        var comparer = StringComparer.OrdinalIgnoreCase;
        var normalized = GuidevaultLaunchBoxControlledManualScanner.NormalizedPlatform(platform);
        if (string.IsNullOrWhiteSpace(normalized)) throw new ArgumentException("Select a specific platform.");
        if (statusFilter is not ("unlinked-manuals" or "games-without-manuals")) throw new ArgumentException("Invalid coverage view.");
        if (page < 1 || pageSize < 25 || pageSize > 500) throw new ArgumentException("Invalid page or page size.");
        var games = snapshot.Games.Where(g => !string.IsNullOrWhiteSpace(g.Id))
            .GroupBy(g => g.Id, comparer).Select(g => g.First()).ToDictionary(g => g.Id, comparer);
        var manuals = items.Where(i => string.Equals(i.Kind, "Manual", StringComparison.OrdinalIgnoreCase) && !string.IsNullOrWhiteSpace(i.Id))
            .GroupBy(i => i.Id, comparer).Select(g => g.First()).ToDictionary(i => i.Id, comparer);
        var linkedGames = new HashSet<string>(comparer);
        var linkedManuals = new HashSet<string>(comparer);
        foreach (var match in snapshot.Matches)
        {
            if (!string.Equals(match.MatchType, "Manual", StringComparison.OrdinalIgnoreCase) ||
                !GuidevaultLaunchBoxMatcher.IsActiveMatchStatus(match.MatchStatus) ||
                !games.ContainsKey(match.LaunchBoxGameId) || !manuals.ContainsKey(match.GuideVaultItemId)) continue;
            linkedGames.Add(match.LaunchBoxGameId);
            linkedManuals.Add(match.GuideVaultItemId);
        }
        var orphanManuals = manuals.Values.Where(i => !linkedManuals.Contains(i.Id) &&
            GuidevaultLaunchBoxControlledManualScanner.PrimaryManualPlatforms(i).Contains(normalized, comparer))
            .OrderBy(i => i.Title, comparer).ThenBy(i => i.Id, comparer).ToArray();
        var orphanGames = games.Values.Where(g => comparer.Equals(g.Platform, platform) && !linkedGames.Contains(g.Id))
            .OrderBy(g => g.Title, comparer).ThenBy(g => g.Region, comparer).ThenBy(g => g.Id, comparer).ToArray();
        var manualView = statusFilter == "unlinked-manuals";
        var total = manualView ? orphanManuals.Length : orphanGames.Length;
        var pageCount = Math.Max(1, (int)Math.Ceiling(total / (double)pageSize));
        var actualPage = Math.Min(page, pageCount);
        var offset = (actualPage - 1) * pageSize;
        object rows = manualView
            ? orphanManuals.Skip(offset).Take(pageSize).Select(i => new { id = i.Id, title = i.Title, gameTitle = i.GameTitle,
                system = string.Join(" · ", new[] { i.System, i.PrimarySystem, i.PlatformFocus }.Where(v => !string.IsNullOrWhiteSpace(v)).Distinct(comparer)),
                region = i.Region, language = i.LanguageTag, year = i.Year,
                coverUrl = "/api/items/" + Uri.EscapeDataString(i.Id) + "/cover-thumb?w=180" }).ToArray()
            : (object)orphanGames.Skip(offset).Take(pageSize).Select(g => new { id = g.Id, title = g.Title, platform = g.Platform,
                region = g.Region, releaseYear = g.ReleaseYear,
                boxFrontUrl = "/api/integrations/launchbox/games/" + Uri.EscapeDataString(g.Id) + "/box-front?v=2&w=180" }).ToArray();
        return new { platform, statusFilter, total, unlinkedManuals = orphanManuals.Length, gamesWithoutManuals = orphanGames.Length,
            page = actualPage, pageSize, pageCount, firstRow = total == 0 ? 0 : offset + 1,
            lastRow = Math.Min(total, offset + pageSize), rows, changedRecords = 0 };
    }

    public static object SearchManuals(string platform, string? query, IReadOnlyList<LibraryItem> items)
    {
        var normalized = GuidevaultLaunchBoxControlledManualScanner.NormalizedPlatform(platform);
        if (string.IsNullOrWhiteSpace(normalized)) throw new ArgumentException("Select a specific platform.");
        var q = (query ?? string.Empty).Trim();
        if (q.Length < 2 || q.Length > 100) throw new ArgumentException("Enter at least two characters of the manual title (maximum 100).");
        var result = items.Where(i => string.Equals(i.Kind, "Manual", StringComparison.OrdinalIgnoreCase) &&
                GuidevaultLaunchBoxControlledManualScanner.PrimaryManualPlatforms(i).Contains(normalized, StringComparer.OrdinalIgnoreCase) &&
                (i.Title.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                 i.GameTitle.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                 i.ManualTitle.Contains(q, StringComparison.OrdinalIgnoreCase)))
            .GroupBy(i => i.Id, StringComparer.OrdinalIgnoreCase)
            .Select(g => g.First())
            .OrderByDescending(i => string.Equals(i.Title, q, StringComparison.OrdinalIgnoreCase))
            .ThenBy(i => i.Title, StringComparer.OrdinalIgnoreCase).Take(50)
            .Select(i => new { id = i.Id, title = i.Title, gameTitle = i.GameTitle,
                system = string.Join(" · ", new[] { i.System, i.PrimarySystem, i.PlatformFocus }.Where(v => !string.IsNullOrWhiteSpace(v)).Distinct(StringComparer.OrdinalIgnoreCase)),
                region = i.Region, language = i.LanguageTag, year = i.Year,
                coverUrl = "/api/items/" + Uri.EscapeDataString(i.Id) + "/cover-thumb?w=180" })
            .ToArray();
        return new { platform, query = q, items = result };
    }
    public static object Audit(GuidevaultLaunchBoxIntegrationData snapshot, IReadOnlyList<LibraryItem> items, string? platform)
    {
        var games = snapshot.Games.GroupBy(g => g.Id, StringComparer.OrdinalIgnoreCase)
            .ToDictionary(g => g.Key, g => g.First(), StringComparer.OrdinalIgnoreCase);
        var docs = items.Where(i => string.Equals(i.Kind, "Manual", StringComparison.OrdinalIgnoreCase))
            .GroupBy(i => i.Id, StringComparer.OrdinalIgnoreCase).ToDictionary(g => g.Key, g => g.First(), StringComparer.OrdinalIgnoreCase);
        var owners = snapshot.Games.GroupBy(g => GuidevaultLaunchBoxControlledManualScanner.IdentityKey(g.Platform,
            GuidevaultLaunchBoxControlledManualScanner.PrimaryGameName(g)), StringComparer.OrdinalIgnoreCase)
            .ToDictionary(g => g.Key, g => g.ToArray(), StringComparer.OrdinalIgnoreCase);
        var rows = new List<object>(); int inspected = 0;
        foreach (var m in snapshot.Matches.Where(m => string.Equals(m.MatchType, "Manual", StringComparison.OrdinalIgnoreCase)
            && (GuidevaultLaunchBoxMatcher.IsActiveMatchStatus(m.MatchStatus) || string.Equals(m.MatchStatus, "Ambiguous", StringComparison.OrdinalIgnoreCase))))
        {
            games.TryGetValue(m.LaunchBoxGameId, out var game); docs.TryGetValue(m.GuideVaultItemId, out var item);
            if (!string.IsNullOrWhiteSpace(platform) && !string.Equals(game?.Platform ?? m.LaunchBoxPlatform, platform, StringComparison.OrdinalIgnoreCase)) continue;
            inspected++;
            var issues = new List<string>(); GuidevaultLaunchBoxGame[] exact = Array.Empty<GuidevaultLaunchBoxGame>();
            if (game is null) issues.Add("LaunchBox game missing");
            if (item is null) issues.Add("Manual missing");
            if (game is not null && item is not null)
            {
                var name = GuidevaultLaunchBoxControlledManualScanner.PrimaryManualName(item);
                if (name != GuidevaultLaunchBoxControlledManualScanner.PrimaryGameName(game))
                {
                    issues.Add("Primary titles differ");
                    if (owners.TryGetValue(GuidevaultLaunchBoxControlledManualScanner.IdentityKey(game.Platform, name), out var candidates))
                    { exact = candidates; issues.Add("Separate primary-title game exists"); }
                }
                var safety = GuidevaultLaunchBoxControlledManualScanner.CorrectionSafetyIssue(game, item);
                if (safety is not null) issues.Add(safety);
                if (GuidevaultLaunchBoxControlledManualScanner.RegionsConflict(game.Region, item.Region)) issues.Add("Explicit region conflict");
                if (int.TryParse(game.ReleaseYear, out var gy) && int.TryParse(item.GameReleaseYear, out var iy) && Math.Abs(gy - iy) > 1) issues.Add("Explicit game-release year conflict");
            }
            if (issues.Count > 0) rows.Add(new { m.Id, m.LaunchBoxGameId, gameTitle = game?.Title ?? m.LaunchBoxGameTitle,
                platform = game?.Platform ?? m.LaunchBoxPlatform, gameRegion = game?.Region, m.GuideVaultItemId,
                manualTitle = item?.Title ?? m.GuideVaultItemTitle, manualRegion = item?.Region, m.MatchStatus, m.Source,
                issues, exactTitleGames = exact.Select(g => new { g.Id, g.Title, g.Region, g.ReleaseYear }).ToArray() });
        }
        return new { platform, inspected, flagged = rows.Count, changedRecords = 0, rows,
            note = "Read-only diagnostic; flags are not proof of incorrect links. Confirmed matches are never changed." };
    }

}

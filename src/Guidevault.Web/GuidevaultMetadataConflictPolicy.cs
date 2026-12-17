using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;

public sealed record MetadataConflict(string Id, string Field, JsonElement CurrentValue, JsonElement IncomingValue,
    string CurrentSource, string IncomingSource, string Reason, string? ApprovalToken = null);
public sealed record MetadataWriteOutcome(string Id, ItemMetadataUpdate Update, string Revision, IReadOnlyList<MetadataConflict> Conflicts, int ApprovedConflictCount = 0);
public sealed class MetadataPreviewExpiredException : InvalidOperationException
{
    public MetadataPreviewExpiredException(string id) : base($"Metadata changed since preview for {id}. Reload and preview the import again.") { }
}

// Conservative field-level precedence. Reported labels are attribution, not authentication.
public static class GuidevaultMetadataConflictPolicy
{
    private static readonly string[] Names = { "Title", "Kind", "System", "Category", "Publisher", "Year", "Tags", "Summary", "Series", "Writer", "IssueNumber", "Rating", "WebLink", "Asin", "Isbn10", "Isbn13", "LanguageTag", "AssociatedPlatforms", "PlatformMatchTitle", "MagazineTitle", "Volume", "CoverDate", "PublicationDate", "Region", "PlatformFocus", "PrimarySystem", "MagazineCategory", "CoverSubject", "BarcodeUpcIssn", "Issn", "FeaturedGames", "MentionedGames", "FeaturedPlatforms", "SpecialFeatures", "IncludedExtras", "GameTitle", "GuideType", "Edition", "Franchise", "Developer", "GamePublisher", "GameReleaseYear", "Genre", "CoveredGames", "CoveredPlatforms", "GuideTopics", "CharactersCovered", "LocationsCovered", "ManualTitle", "ManualType", "IncludedSections", "ControlScheme", "ItemsCovered", "WarrantySupport", "PageCount", "Notes", "MetadataStatus", "LaunchBoxGameId", "LaunchBoxGameTitle", "LaunchBoxPlatform", "LaunchBoxDatabaseId", "LaunchBoxMatchType", "LaunchBoxMatchStatus", "LaunchBoxMatchSource", "LaunchBoxMatchedAt" };
    private sealed record Field(string Key, PropertyInfo Override);
    private static readonly Field[] Fields = Names.Select(n => new Field(JsonNamingPolicy.CamelCase.ConvertName(n),
        typeof(ItemMetadataUpdate).GetProperty(n)!)).ToArray();

    private static ItemMetadataUpdate Snapshot(LibraryItem item) => new(
            Title: item.Title,
            Kind: item.Kind,
            System: item.System,
            Category: item.Category,
            Publisher: item.Publisher,
            Year: item.Year,
            Tags: item.Tags,
            Summary: item.Summary,
            Series: item.Series,
            Writer: item.Writer,
            IssueNumber: item.IssueNumber,
            Rating: item.Rating,
            WebLink: item.WebLink,
            Asin: item.Asin,
            Isbn10: item.Isbn10,
            Isbn13: item.Isbn13,
            LanguageTag: item.LanguageTag,
            AssociatedPlatforms: item.AssociatedPlatforms,
            PlatformMatchTitle: item.PlatformMatchTitle,
            MagazineTitle: item.MagazineTitle,
            Volume: item.Volume,
            CoverDate: item.CoverDate,
            PublicationDate: item.PublicationDate,
            Region: item.Region,
            PlatformFocus: item.PlatformFocus,
            PrimarySystem: item.PrimarySystem,
            MagazineCategory: item.MagazineCategory,
            CoverSubject: item.CoverSubject,
            BarcodeUpcIssn: item.BarcodeUpcIssn,
            Issn: item.Issn,
            FeaturedGames: item.FeaturedGames,
            MentionedGames: item.MentionedGames,
            FeaturedPlatforms: item.FeaturedPlatforms,
            SpecialFeatures: item.SpecialFeatures,
            IncludedExtras: item.IncludedExtras,
            GameTitle: item.GameTitle,
            GuideType: item.GuideType,
            Edition: item.Edition,
            Franchise: item.Franchise,
            Developer: item.Developer,
            GamePublisher: item.GamePublisher,
            GameReleaseYear: item.GameReleaseYear,
            Genre: item.Genre,
            CoveredGames: item.CoveredGames,
            CoveredPlatforms: item.CoveredPlatforms,
            GuideTopics: item.GuideTopics,
            CharactersCovered: item.CharactersCovered,
            LocationsCovered: item.LocationsCovered,
            ManualTitle: item.ManualTitle,
            ManualType: item.ManualType,
            IncludedSections: item.IncludedSections,
            ControlScheme: item.ControlScheme,
            ItemsCovered: item.ItemsCovered,
            WarrantySupport: item.WarrantySupport,
            PageCount: item.PageCount,
            Notes: item.Notes,
            MetadataStatus: item.MetadataStatus,
            LaunchBoxGameId: item.LaunchBoxGameId,
            LaunchBoxGameTitle: item.LaunchBoxGameTitle,
            LaunchBoxPlatform: item.LaunchBoxPlatform,
            LaunchBoxDatabaseId: item.LaunchBoxDatabaseId,
            LaunchBoxMatchType: item.LaunchBoxMatchType,
            LaunchBoxMatchStatus: item.LaunchBoxMatchStatus,
            LaunchBoxMatchSource: item.LaunchBoxMatchSource,
            LaunchBoxMatchedAt: item.LaunchBoxMatchedAt,
            MetadataLocks: item.MetadataLocks?.Where(pair => pair.Value.Locked)
                .OrderBy(pair => pair.Key, StringComparer.OrdinalIgnoreCase)
                .ToDictionary(pair => pair.Key, _ => new MetadataFieldLock(), StringComparer.OrdinalIgnoreCase));

    public static string Revision(ItemMetadataUpdate? stored, LibraryItem? visible)
        => Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(new
        { stored, visible = visible is null ? null : Snapshot(visible) })));

    private static bool HasValue(object? value) => value switch
    {
        null => false, string s => !string.IsNullOrWhiteSpace(s),
        string[] list => list.Any(s => !string.IsNullOrWhiteSpace(s)), int n => n > 0, _ => true
    };
    private static bool Equivalent(object? a, object? b)
    {
        if (a is string sa && b is string sb) return string.Equals(sa.Trim(), sb.Trim(), StringComparison.OrdinalIgnoreCase);
        if (a is string[] aa && b is string[] bb) return aa.Select(s => s.Trim()).ToHashSet(StringComparer.OrdinalIgnoreCase)
            .SetEquals(bb.Select(s => s.Trim()));
        return Equals(a, b);
    }

    public static MetadataWriteOutcome Evaluate(string id, ItemMetadataUpdate update, ItemMetadataUpdate? stored,
        LibraryItem? visible, MetadataWriteContext context, ItemMetadataUpdate? requested = null, IReadOnlySet<string>? approvals = null)
    {
        var current = visible is null ? stored : Snapshot(visible);
        var kind = visible?.Kind ?? stored?.Kind ?? update.Kind;
        var normalized = current is null ? null : GuidevaultMetadataCanonicalization.Normalize(current, kind).Update;
        var reviews = GuidevaultMetadataCanonicalization.Normalize(update, kind).Reviews.Select(r => r.Field).ToHashSet(StringComparer.OrdinalIgnoreCase);
        var provenance = visible is null ? null : GuidevaultMetadataProvenance.Describe(visible, stored).ToDictionary(r => r.Field, StringComparer.OrdinalIgnoreCase);
        var blocked = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var replaceable = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var relatedGroups = new List<string[]>();
        var revision = Revision(stored, visible);
        // Replacement approvals belong only to regular metadata, never technical
        // identity, access rating or connector-link state.
        bool CanReplace(string key) => visible is not null && key is not ("kind" or "rating") &&
            !key.StartsWith("launchBox", StringComparison.OrdinalIgnoreCase);
        var conflicts = new List<MetadataConflict>();
        bool Deliberate(string key) => context.Resolve(key).Deliberate == true ||
            context.KnownSource is "User-supplied export metadata" or "User-supplied rename metadata";
        string Source(string key) => context.Resolve(key).Source;


        void Hold(Field field, string reason, bool canReplace = false)
        {
            if (!canReplace) replaceable.Remove(field.Key);
            if (!blocked.Add(field.Key)) return;
            if (canReplace && CanReplace(field.Key)) replaceable.Add(field.Key);
            var old = current is null ? null : field.Override.GetValue(current);
            var incoming = field.Override.GetValue(update) ?? (requested is null ? null : field.Override.GetValue(requested));
            var prior = provenance?.GetValueOrDefault(field.Key)?.Provenance;
            conflicts.Add(new(id, field.Key, JsonSerializer.SerializeToElement(old), JsonSerializer.SerializeToElement(incoming),
                prior?.Source ?? "Legacy / unknown", Source(field.Key == "year" && kind == "Manual" && update.GameReleaseYear is not null ? "gameReleaseYear" : field.Key), reason));
        }
        var equivalent = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var field in Fields)
        {
            var incoming = field.Override.GetValue(update);
            if (incoming is null)
            {
                if (requested is not null && HasValue(field.Override.GetValue(requested)))
                    Hold(field, "Field is locked or suppressed by metadata safeguards.");
                continue;
            }
            var key = field.Key;
            var old = current is null ? null : field.Override.GetValue(current);
            var canonical = normalized is null ? null : field.Override.GetValue(normalized);
            // The manual release-year mirror receives the same intent as its source.
            var intent = key == "year" && kind == "Manual" && update.GameReleaseYear is not null ? "gameReleaseYear" : key;
            if (Deliberate(intent)) continue;
            if (!HasValue(incoming)) { blocked.Add(key); continue; }
            // Source-specific publication/game ownership; even empty fields must respect it.
            var provider = Source(intent);
            if ((provider == "IGDB" && (key is "publisher" or "publicationDate" or "writer" or "isbn10" or "isbn13" or "issn")) ||
                (provider == "Open Library" && ((key is "gamePublisher" or "developer" or "gameReleaseYear" or "gameTitle") || (kind == "Manual" && key == "year"))))
            { Hold(field, "Source does not own this field."); continue; }
            if (reviews.Contains(key)) { Hold(field, "Value requires validation."); continue; }
            if (Equivalent(old, incoming) || Equivalent(canonical, incoming))
            {
                // Explicit normalization may change representation, never meaning.
                if (provider != "Bulk normalize" || JsonSerializer.Serialize(old) == JsonSerializer.Serialize(incoming) ||
                    provenance?.GetValueOrDefault(key)?.Provenance?.DeliberateEditReported == true) equivalent.Add(key);
                continue;
            }
            if (HasValue(old)) { Hold(field, "Existing value differs from incoming metadata.", canReplace: true); continue; }
            if (visible is null) { Hold(field, "Current library value unavailable; reload before importing."); continue; }
        }
        // Coupled fields must not bypass a held value via alias/mirror writes.
        void Couple(params string[] keys)
        {
            relatedGroups.Add(keys);
            var held = conflicts.Where(c => keys.Contains(c.Field)).ToArray();
            if (held.Length == 0) return;
            var canReplace = held.All(c => replaceable.Contains(c.Field));
            foreach (var field in Fields.Where(f => keys.Contains(f.Key) && f.Override.GetValue(update) is not null))
            {
                if (equivalent.Contains(field.Key)) continue;
                if (!blocked.Contains(field.Key)) Hold(field, "Related field conflict; retained together.", canReplace);
                else if (!canReplace) replaceable.Remove(field.Key);
            }
            if (!canReplace)
                foreach (var key in keys) replaceable.Remove(key);
        }
        if (kind == "Magazine" && update.PublicationDate is not null && !Deliberate("publicationDate"))
        {
            var year = System.Text.RegularExpressions.Regex.Match(update.PublicationDate, @"\b(?:19|20)\d{2}\b");
            if (year.Success && HasValue(current?.Year) && !Equivalent(current!.Year, year.Value))
                if (!blocked.Contains("publicationDate"))
                    Hold(Fields.Single(f => f.Key == "publicationDate"), "Publication date would replace the existing year.", canReplace: true);
        }
        Couple("system", "category", "associatedPlatforms");
        Couple("launchBoxGameId", "launchBoxGameTitle", "launchBoxPlatform", "launchBoxDatabaseId",
            "launchBoxMatchType", "launchBoxMatchStatus", "launchBoxMatchSource", "launchBoxMatchedAt");
        if (kind == "Manual") { Couple("year", "gameReleaseYear"); Couple("title", "manualTitle"); }
        if (kind == "Magazine") { Couple("series", "magazineTitle"); Couple("year", "publicationDate"); }
        // A token identifies an exact proposed change (or inseparable alias group)
        // against the current revision. It is not an authentication credential.
        // Recompute under the write lock; a modified or stale proposal cannot
        // accidentally inherit an earlier approval.
        var validTokens = new HashSet<string>(StringComparer.Ordinal);
        var approvedFields = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var conflict in conflicts.ToArray())
        {
            if (!replaceable.Contains(conflict.Field)) continue;
            var group = relatedGroups.FirstOrDefault(g => g.Contains(conflict.Field)) ?? new[] { conflict.Field };
            var groupConflicts = conflicts.Where(c => group.Contains(c.Field)).ToArray();
            if (groupConflicts.Any(c => !replaceable.Contains(c.Field))) continue;
            var members = Fields.Where(f => group.Contains(f.Key)).Select(f => new
            {
                field = f.Key,
                incoming = f.Override.GetValue(update),
                source = Source(f.Key == "year" && kind == "Manual" && update.GameReleaseYear is not null ? "gameReleaseYear" : f.Key)
            }).ToArray();
            var token = Convert.ToHexString(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(new { id, revision, members })));
            validTokens.Add(token);
            var index = conflicts.FindIndex(c => c.Field == conflict.Field);
            conflicts[index] = conflict with { ApprovalToken = token };
            if (approvals?.Contains(token) == true) approvedFields.Add(conflict.Field);
        }
        if (approvals is not null && approvals.Any(token => !validTokens.Contains(token)))
            throw new MetadataPreviewExpiredException(id);
        foreach (var field in approvedFields) blocked.Remove(field);
        conflicts.RemoveAll(c => approvedFields.Contains(c.Field));
        blocked.UnionWith(equivalent);
        var accepted = Fields.Any(f => f.Key != "metadataStatus" && !blocked.Contains(f.Key) && f.Override.GetValue(update) is not null);
        var filtered = update with
        {
            Title = blocked.Contains("title") ? null : update.Title,
            Kind = blocked.Contains("kind") ? null : update.Kind,
            System = blocked.Contains("system") ? null : update.System,
            Category = blocked.Contains("category") ? null : update.Category,
            Publisher = blocked.Contains("publisher") ? null : update.Publisher,
            Year = blocked.Contains("year") ? null : update.Year,
            Tags = blocked.Contains("tags") ? null : update.Tags,
            Summary = blocked.Contains("summary") ? null : update.Summary,
            Series = blocked.Contains("series") ? null : update.Series,
            Writer = blocked.Contains("writer") ? null : update.Writer,
            IssueNumber = blocked.Contains("issueNumber") ? null : update.IssueNumber,
            Rating = blocked.Contains("rating") ? null : update.Rating,
            WebLink = blocked.Contains("webLink") ? null : update.WebLink,
            Asin = blocked.Contains("asin") ? null : update.Asin,
            Isbn10 = blocked.Contains("isbn10") ? null : update.Isbn10,
            Isbn13 = blocked.Contains("isbn13") ? null : update.Isbn13,
            LanguageTag = blocked.Contains("languageTag") ? null : update.LanguageTag,
            AssociatedPlatforms = blocked.Contains("associatedPlatforms") ? null : update.AssociatedPlatforms,
            PlatformMatchTitle = blocked.Contains("platformMatchTitle") ? null : update.PlatformMatchTitle,
            MagazineTitle = blocked.Contains("magazineTitle") ? null : update.MagazineTitle,
            Volume = blocked.Contains("volume") ? null : update.Volume,
            CoverDate = blocked.Contains("coverDate") ? null : update.CoverDate,
            PublicationDate = blocked.Contains("publicationDate") ? null : update.PublicationDate,
            Region = blocked.Contains("region") ? null : update.Region,
            PlatformFocus = blocked.Contains("platformFocus") ? null : update.PlatformFocus,
            PrimarySystem = blocked.Contains("primarySystem") ? null : update.PrimarySystem,
            MagazineCategory = blocked.Contains("magazineCategory") ? null : update.MagazineCategory,
            CoverSubject = blocked.Contains("coverSubject") ? null : update.CoverSubject,
            BarcodeUpcIssn = blocked.Contains("barcodeUpcIssn") ? null : update.BarcodeUpcIssn,
            Issn = blocked.Contains("issn") ? null : update.Issn,
            FeaturedGames = blocked.Contains("featuredGames") ? null : update.FeaturedGames,
            MentionedGames = blocked.Contains("mentionedGames") ? null : update.MentionedGames,
            FeaturedPlatforms = blocked.Contains("featuredPlatforms") ? null : update.FeaturedPlatforms,
            SpecialFeatures = blocked.Contains("specialFeatures") ? null : update.SpecialFeatures,
            IncludedExtras = blocked.Contains("includedExtras") ? null : update.IncludedExtras,
            GameTitle = blocked.Contains("gameTitle") ? null : update.GameTitle,
            GuideType = blocked.Contains("guideType") ? null : update.GuideType,
            Edition = blocked.Contains("edition") ? null : update.Edition,
            Franchise = blocked.Contains("franchise") ? null : update.Franchise,
            Developer = blocked.Contains("developer") ? null : update.Developer,
            GamePublisher = blocked.Contains("gamePublisher") ? null : update.GamePublisher,
            GameReleaseYear = blocked.Contains("gameReleaseYear") ? null : update.GameReleaseYear,
            Genre = blocked.Contains("genre") ? null : update.Genre,
            CoveredGames = blocked.Contains("coveredGames") ? null : update.CoveredGames,
            CoveredPlatforms = blocked.Contains("coveredPlatforms") ? null : update.CoveredPlatforms,
            GuideTopics = blocked.Contains("guideTopics") ? null : update.GuideTopics,
            CharactersCovered = blocked.Contains("charactersCovered") ? null : update.CharactersCovered,
            LocationsCovered = blocked.Contains("locationsCovered") ? null : update.LocationsCovered,
            ManualTitle = blocked.Contains("manualTitle") ? null : update.ManualTitle,
            ManualType = blocked.Contains("manualType") ? null : update.ManualType,
            IncludedSections = blocked.Contains("includedSections") ? null : update.IncludedSections,
            ControlScheme = blocked.Contains("controlScheme") ? null : update.ControlScheme,
            ItemsCovered = blocked.Contains("itemsCovered") ? null : update.ItemsCovered,
            WarrantySupport = blocked.Contains("warrantySupport") ? null : update.WarrantySupport,
            PageCount = blocked.Contains("pageCount") ? null : update.PageCount,
            Notes = blocked.Contains("notes") ? null : update.Notes,
            MetadataStatus = blocked.Contains("metadataStatus") ? null : update.MetadataStatus,
            LaunchBoxGameId = blocked.Contains("launchBoxGameId") ? null : update.LaunchBoxGameId,
            LaunchBoxGameTitle = blocked.Contains("launchBoxGameTitle") ? null : update.LaunchBoxGameTitle,
            LaunchBoxPlatform = blocked.Contains("launchBoxPlatform") ? null : update.LaunchBoxPlatform,
            LaunchBoxDatabaseId = blocked.Contains("launchBoxDatabaseId") ? null : update.LaunchBoxDatabaseId,
            LaunchBoxMatchType = blocked.Contains("launchBoxMatchType") ? null : update.LaunchBoxMatchType,
            LaunchBoxMatchStatus = blocked.Contains("launchBoxMatchStatus") ? null : update.LaunchBoxMatchStatus,
            LaunchBoxMatchSource = blocked.Contains("launchBoxMatchSource") ? null : update.LaunchBoxMatchSource,
            LaunchBoxMatchedAt = blocked.Contains("launchBoxMatchedAt") ? null : update.LaunchBoxMatchedAt,
            Removed = null,
            MetadataSource = accepted ? update.MetadataSource : null,
            PlatformResolverSource = accepted && !blocked.Overlaps(new[] { "category", "system", "associatedPlatforms", "platformMatchTitle" }) ? update.PlatformResolverSource : null,
            PlatformResolverConfidence = accepted && !blocked.Overlaps(new[] { "category", "system", "associatedPlatforms", "platformMatchTitle" }) ? update.PlatformResolverConfidence : null,
            FieldProvenance = null
        };
        return new(id, filtered, revision, conflicts, approvedFields.Count);
    }
}

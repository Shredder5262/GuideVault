using System.Reflection;
using System.Text.Json;

// Provenance belongs to the server override, not to imported metadata or the library DTO.
public sealed record MetadataFieldProvenance(
    string Source,
    string Operation,
    string SourceKind,
    string? ReportedSource,
    bool? DeliberateEditReported,
    DateTimeOffset ChangedAt,
    string Basis,
    JsonElement CurrentValue,
    bool PreviousValueKnown,
    JsonElement? PreviousValue,
    string? PreviousSource);

public sealed record MetadataWriteContext(string Operation, string? ReportedSource = null,
    string? KnownSource = null, IReadOnlyDictionary<string, string>? FieldSources = null)
{
    // These are *reported* labels. They are not credentials or proof of field ownership.
    public static IReadOnlyDictionary<string, string>? ReadFieldSources(JsonElement entry)
    {
        if (!entry.TryGetProperty("fieldSources", out var hints) || hints.ValueKind != JsonValueKind.Object) return null;
        var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var property in hints.EnumerateObject())
        {
            if (!(GuidevaultMetadataProvenance.IsTrackedField(property.Name) || property.Name is "metadataStatus" or "notes") || property.Value.ValueKind != JsonValueKind.String) continue;
            var value = property.Value.GetString();
            if (value is "CSV import" or "JSON import" or "Manual edit" or "Magazine content scanner" or "Bulk normalize" or "IGDB" or "Open Library")
                result[property.Name] = value;
        }
        return result;
    }

    public (string Source, string? Reported, bool? Deliberate) Resolve(string field)
    {
        var reported = (FieldSources is not null && FieldSources.TryGetValue(field, out var hint) ? hint : ReportedSource)?.Trim();
        if (string.IsNullOrWhiteSpace(reported)) reported = null;
        if (reported is { Length: > 120 }) reported = reported[..120];
        if (KnownSource is not null) return (KnownSource, reported, null);
        return (reported ?? "Unspecified metadata submission", reported,
            reported is "Manual edit" ? true : null);
    }
}

public static class GuidevaultMetadataProvenance
{
    // Deliberately exclude metadataSource/status, lock state, notes, connector
    // link identifiers, and implementation-only resolver fields.
    private static readonly string[] Names =
    {
        "Title", "Kind", "System", "Category", "Publisher", "Year", "Tags", "Summary",
        "Series", "Writer", "IssueNumber", "Rating", "WebLink", "Asin", "Isbn10", "Isbn13",
        "LanguageTag", "AssociatedPlatforms", "PlatformMatchTitle", "MagazineTitle", "Volume",
        "CoverDate", "PublicationDate", "Region", "PlatformFocus", "PrimarySystem", "MagazineCategory",
        "CoverSubject", "BarcodeUpcIssn", "Issn", "FeaturedGames", "MentionedGames", "FeaturedPlatforms",
        "SpecialFeatures", "IncludedExtras", "GameTitle", "GuideType", "Edition", "Franchise", "Developer",
        "GamePublisher", "GameReleaseYear", "Genre", "CoveredGames", "CoveredPlatforms", "GuideTopics",
        "CharactersCovered", "LocationsCovered", "ManualTitle", "ManualType", "IncludedSections",
        "ControlScheme", "ItemsCovered", "WarrantySupport", "PageCount"
    };
    private sealed record Field(string Key, PropertyInfo Override, PropertyInfo Item);
    private static readonly Field[] Fields = Names.Select(name => new Field(
        JsonNamingPolicy.CamelCase.ConvertName(name), typeof(ItemMetadataUpdate).GetProperty(name)!,
        typeof(LibraryItem).GetProperty(name)!)).ToArray();
    private static readonly HashSet<string> FieldKeys = Fields.Select(field => field.Key).ToHashSet(StringComparer.OrdinalIgnoreCase);
    public static bool IsTrackedField(string key) => FieldKeys.Contains(key);

    private static bool Equal(object? a, object? b)
    {
        if (a is string[] aa && b is string[] bb) return aa.SequenceEqual(bb, StringComparer.Ordinal);
        if (a is string sa && b is null) return sa.Length == 0;
        if (b is string sb && a is null) return sb.Length == 0;
        if (a is string[] al && b is null) return al.Length == 0;
        if (b is string[] bl && a is null) return bl.Length == 0;
        return object.Equals(a, b);
    }
    private static JsonElement Json(object? value) => JsonSerializer.SerializeToElement(value);
    private static bool Matches(JsonElement recorded, object? value)
    {
        if (recorded.ValueKind == JsonValueKind.Undefined) return false;
        return JsonSerializer.Serialize(recorded) == JsonSerializer.Serialize(value);
    }
    private static bool HasValue(object? value) => value switch
    {
        null => false,
        string text => !string.IsNullOrWhiteSpace(text),
        string[] list => list.Length > 0,
        _ => true
    };

    // Compare only changed stored fields. If the visible item is available, compare
    // actual effective values as well: absent override != newly sourced value.
    public static ItemMetadataUpdate Track(ItemMetadataUpdate? before, ItemMetadataUpdate after,
        LibraryItem? beforeItem, LibraryItem? afterItem, MetadataWriteContext context, DateTimeOffset now)
    {
        var existingRecords = before?.FieldProvenance;
        var records = existingRecords is null
            ? new Dictionary<string, MetadataFieldProvenance>(StringComparer.OrdinalIgnoreCase)
            : new Dictionary<string, MetadataFieldProvenance>(existingRecords, StringComparer.OrdinalIgnoreCase);
        var visible = beforeItem is not null && afterItem is not null;
        foreach (var field in Fields)
        {
            var oldStored = before is null ? null : field.Override.GetValue(before);
            var newStored = field.Override.GetValue(after);
            if ((oldStored is null) == (newStored is null) && Equal(oldStored, newStored)) continue;
            var oldValue = visible ? field.Item.GetValue(beforeItem) : oldStored;
            var newValue = visible ? field.Item.GetValue(afterItem) : newStored;
            if (Equal(oldValue, newValue) && (visible || oldStored is not null || newStored is null)) continue;
            var previousKnown = visible || oldStored is not null;
            records.TryGetValue(field.Key, out var prior);
            // A mirrored manual year gets the same source hint as the release year.
            var sourceKey = field.Key == "year" && after.GameReleaseYear is not null &&
                !Equal(before?.GameReleaseYear, after.GameReleaseYear) && context.FieldSources?.ContainsKey("gameReleaseYear") == true
                && (afterItem?.Kind ?? after.Kind)?.Equals("Manual", StringComparison.OrdinalIgnoreCase) == true
                ? "gameReleaseYear" : field.Key;
            var source = context.Resolve(sourceKey);
            records[field.Key] = new MetadataFieldProvenance(source.Source, context.Operation, context.KnownSource is not null ? "Server operation" : source.Reported is not null ? "Reported" : "Unspecified", source.Reported,
                source.Deliberate, now, visible ? "Effective value" : "Stored override",
                Json(newValue), previousKnown, previousKnown ? Json(oldValue) : null,
                previousKnown && prior is not null && Matches(prior.CurrentValue, oldValue) ? prior.Source : null);
        }
        return after with { FieldProvenance = records.Count > 0 ? records : null };
    }

    public sealed record Row(string Field, JsonElement Value, string Status, MetadataFieldProvenance? Provenance);

    public static IReadOnlyList<Row> Describe(LibraryItem item, ItemMetadataUpdate? stored)
    {
        var records = stored?.FieldProvenance;
        var rows = new List<Row>();
        foreach (var field in Fields)
        {
            var value = field.Item.GetValue(item);
            MetadataFieldProvenance? record = null;
            if (records is not null) records.TryGetValue(field.Key, out record);
            if (!HasValue(value) && record is null) continue;
            var matches = record is not null && Matches(record.CurrentValue, value);
            rows.Add(new(field.Key, Json(value), matches ? "Tracked" : record is null ? "Legacy / unknown" : "Value differs from last recorded write",
                matches ? record : null));
        }
        return rows;
    }
}

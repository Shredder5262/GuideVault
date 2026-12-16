using System.Globalization;
using System.Text.RegularExpressions;

// Exact metadata-write aliases, deliberately separate from fuzzy matching aliases.
// The browser mirrors this policy; shared fixture tests guard corresponding results.
public static class GuidevaultMetadataCanonicalization
{
    public sealed record Review(string Field, string Value, string Reason);
    public sealed record Result(ItemMetadataUpdate Update, IReadOnlyList<Review> Reviews);
    private static readonly Dictionary<string, string> PlatformAliases = new(StringComparer.OrdinalIgnoreCase)
    {
        ["nintendo entertainment system"] = "Nintendo Entertainment System",
        ["nes"] = "Nintendo Entertainment System",
        ["nintendo famicom"] = "Nintendo Famicom",
        ["famicom"] = "Nintendo Famicom",
        ["super nintendo entertainment system"] = "Super Nintendo Entertainment System",
        ["snes"] = "Super Nintendo Entertainment System",
        ["super nes"] = "Super Nintendo Entertainment System",
        ["super nintendo"] = "Super Nintendo Entertainment System",
        ["super famicom"] = "Super Famicom",
        ["nintendo super famicom"] = "Super Famicom",
        ["nintendo 64"] = "Nintendo 64",
        ["n64"] = "Nintendo 64",
        ["nintendo game boy"] = "Nintendo Game Boy",
        ["game boy"] = "Nintendo Game Boy",
        ["gameboy"] = "Nintendo Game Boy",
        ["gb"] = "Nintendo Game Boy",
        ["nintendo game boy color"] = "Nintendo Game Boy Color",
        ["game boy color"] = "Nintendo Game Boy Color",
        ["gameboy color"] = "Nintendo Game Boy Color",
        ["gbc"] = "Nintendo Game Boy Color",
        ["nintendo game boy advance"] = "Nintendo Game Boy Advance",
        ["game boy advance"] = "Nintendo Game Boy Advance",
        ["gameboy advance"] = "Nintendo Game Boy Advance",
        ["gba"] = "Nintendo Game Boy Advance",
        ["nintendo ds"] = "Nintendo DS",
        ["nds"] = "Nintendo DS",
        ["nintendo 3ds"] = "Nintendo 3DS",
        ["3ds"] = "Nintendo 3DS",
        ["nintendo gamecube"] = "Nintendo GameCube",
        ["gamecube"] = "Nintendo GameCube",
        ["game cube"] = "Nintendo GameCube",
        ["gcn"] = "Nintendo GameCube",
        ["nintendo wii"] = "Nintendo Wii",
        ["wii"] = "Nintendo Wii",
        ["nintendo wii u"] = "Nintendo Wii U",
        ["wii u"] = "Nintendo Wii U",
        ["wiiu"] = "Nintendo Wii U",
        ["nintendo switch"] = "Nintendo Switch",
        ["sega genesis"] = "Sega Genesis",
        ["genesis"] = "Sega Genesis",
        ["sega mega drive"] = "Sega Mega Drive",
        ["mega drive"] = "Sega Mega Drive",
        ["megadrive"] = "Sega Mega Drive",
        ["sega megadrive"] = "Sega Mega Drive",
        ["sega master system"] = "Sega Master System",
        ["master system"] = "Sega Master System",
        ["sega game gear"] = "Sega Game Gear",
        ["game gear"] = "Sega Game Gear",
        ["sega saturn"] = "Sega Saturn",
        ["saturn"] = "Sega Saturn",
        ["sega dreamcast"] = "Sega Dreamcast",
        ["dreamcast"] = "Sega Dreamcast",
        ["nec pc engine"] = "NEC PC Engine",
        ["pc engine"] = "NEC PC Engine",
        ["nec pc engine cd"] = "NEC PC Engine CD",
        ["pc engine cd"] = "NEC PC Engine CD",
        ["nec turbografx 16"] = "NEC TurboGrafx 16",
        ["turbografx-16"] = "NEC TurboGrafx 16",
        ["turbografx 16"] = "NEC TurboGrafx 16",
        ["turbografx16"] = "NEC TurboGrafx 16",
        ["nec turbografx-16"] = "NEC TurboGrafx 16",
        ["nec turbografx cd"] = "NEC TurboGrafx CD",
        ["turbografx cd"] = "NEC TurboGrafx CD",
        ["sony playstation"] = "Sony Playstation",
        ["playstation"] = "Sony Playstation",
        ["playstation 1"] = "Sony Playstation",
        ["ps1"] = "Sony Playstation",
        ["psx"] = "Sony Playstation",
        ["sony playstation 1"] = "Sony Playstation",
        ["sony playstation 2"] = "Sony Playstation 2",
        ["playstation 2"] = "Sony Playstation 2",
        ["ps2"] = "Sony Playstation 2",
        ["sony playstation 3"] = "Sony Playstation 3",
        ["playstation 3"] = "Sony Playstation 3",
        ["ps3"] = "Sony Playstation 3",
        ["sony playstation 4"] = "Sony Playstation 4",
        ["playstation 4"] = "Sony Playstation 4",
        ["ps4"] = "Sony Playstation 4",
        ["sony playstation 5"] = "Sony Playstation 5",
        ["playstation 5"] = "Sony Playstation 5",
        ["ps5"] = "Sony Playstation 5",
        ["sony psp"] = "Sony PSP",
        ["psp"] = "Sony PSP",
        ["playstation portable"] = "Sony PSP",
        ["sony playstation portable"] = "Sony PSP",
        ["sony playstation vita"] = "Sony Playstation Vita",
        ["ps vita"] = "Sony Playstation Vita",
        ["playstation vita"] = "Sony Playstation Vita",
        ["microsoft xbox"] = "Microsoft Xbox",
        ["xbox"] = "Microsoft Xbox",
        ["microsoft xbox 360"] = "Microsoft Xbox 360",
        ["xbox 360"] = "Microsoft Xbox 360",
        ["microsoft xbox one"] = "Microsoft Xbox One",
        ["xbox one"] = "Microsoft Xbox One",
        ["microsoft xbox series x s"] = "Microsoft Xbox Series X S",
        ["xbox series x/s"] = "Microsoft Xbox Series X S",
        ["xbox series x s"] = "Microsoft Xbox Series X S",
        ["microsoft ms-dos"] = "Microsoft MS-DOS",
        ["dos"] = "Microsoft MS-DOS",
        ["ms-dos"] = "Microsoft MS-DOS",
        ["ms dos"] = "Microsoft MS-DOS",
        ["msdos"] = "Microsoft MS-DOS",
        ["microsoft dos"] = "Microsoft MS-DOS",
        ["microsoft ms dos"] = "Microsoft MS-DOS",
        ["microsoft msdos"] = "Microsoft MS-DOS",
        ["windows"] = "Windows",
        ["microsoft windows"] = "Windows",
        ["windows pc"] = "Windows",
        ["pc (microsoft windows)"] = "Windows",
        ["acorn bbc micro"] = "Acorn BBC Micro",
        ["bbc micro"] = "Acorn BBC Micro",
        ["3do interactive multiplayer"] = "3DO Interactive Multiplayer",
        ["3do"] = "3DO Interactive Multiplayer",
        ["multi-platform"] = "Multi-Platform",
        ["multi platform"] = "Multi-Platform",
        ["multiplatform"] = "Multi-Platform",
    };

    private static readonly Dictionary<string, string> LanguageAliases = new(StringComparer.OrdinalIgnoreCase)
    {
        ["english"] = "English",
        ["en"] = "English",
        ["eng"] = "English",
        ["japanese"] = "Japanese",
        ["ja"] = "Japanese",
        ["jpn"] = "Japanese",
        ["french"] = "French",
        ["fr"] = "French",
        ["fre"] = "French",
        ["fra"] = "French",
        ["german"] = "German",
        ["de"] = "German",
        ["ger"] = "German",
        ["deu"] = "German",
        ["spanish"] = "Spanish",
        ["es"] = "Spanish",
        ["spa"] = "Spanish",
        ["italian"] = "Italian",
        ["it"] = "Italian",
        ["ita"] = "Italian",
        ["portuguese"] = "Portuguese",
        ["pt"] = "Portuguese",
        ["por"] = "Portuguese",
        ["dutch"] = "Dutch",
        ["nl"] = "Dutch",
        ["nld"] = "Dutch",
        ["dut"] = "Dutch",
        ["chinese"] = "Chinese",
        ["zh"] = "Chinese",
        ["zho"] = "Chinese",
        ["chi"] = "Chinese",
        ["korean"] = "Korean",
        ["ko"] = "Korean",
        ["kor"] = "Korean",
        ["russian"] = "Russian",
        ["ru"] = "Russian",
        ["rus"] = "Russian",
        ["swedish"] = "Swedish",
        ["sv"] = "Swedish",
        ["swe"] = "Swedish",
        ["norwegian"] = "Norwegian",
        ["no"] = "Norwegian",
        ["nor"] = "Norwegian",
        ["danish"] = "Danish",
        ["da"] = "Danish",
        ["dan"] = "Danish",
        ["finnish"] = "Finnish",
        ["fi"] = "Finnish",
        ["fin"] = "Finnish",
        ["polish"] = "Polish",
        ["pl"] = "Polish",
        ["pol"] = "Polish",
        ["czech"] = "Czech",
        ["cs"] = "Czech",
        ["ces"] = "Czech",
        ["cze"] = "Czech",
        ["hungarian"] = "Hungarian",
        ["hu"] = "Hungarian",
        ["hun"] = "Hungarian",
        ["greek"] = "Greek",
        ["el"] = "Greek",
        ["ell"] = "Greek",
        ["gre"] = "Greek",
        ["turkish"] = "Turkish",
        ["tr"] = "Turkish",
        ["tur"] = "Turkish",
        ["arabic"] = "Arabic",
        ["ar"] = "Arabic",
        ["ara"] = "Arabic",
        ["hebrew"] = "Hebrew",
        ["he"] = "Hebrew",
        ["heb"] = "Hebrew",
        ["thai"] = "Thai",
        ["th"] = "Thai",
        ["tha"] = "Thai",
        ["indonesian"] = "Indonesian",
        ["id"] = "Indonesian",
        ["ind"] = "Indonesian",
        ["ukrainian"] = "Ukrainian",
        ["uk"] = "Ukrainian",
        ["ukr"] = "Ukrainian",
        ["vietnamese"] = "Vietnamese",
        ["vi"] = "Vietnamese",
        ["vie"] = "Vietnamese",
        ["romanian"] = "Romanian",
        ["ro"] = "Romanian",
        ["ron"] = "Romanian",
        ["rum"] = "Romanian",
        ["hindi"] = "Hindi",
        ["hi"] = "Hindi",
        ["hin"] = "Hindi",
    };

    private static readonly Dictionary<string, string> RegionAliases = new(StringComparer.OrdinalIgnoreCase)
    {
        ["us"] = "US",
        ["usa"] = "US",
        ["u.s."] = "US",
        ["u.s.a."] = "US",
        ["united states"] = "US",
        ["united states of america"] = "US",
        ["uk"] = "UK",
        ["u.k."] = "UK",
        ["united kingdom"] = "UK",
        ["japan"] = "Japan",
        ["jp"] = "Japan",
        ["jpn"] = "Japan",
        ["canada"] = "Canada",
        ["ca"] = "Canada",
        ["can"] = "Canada",
        ["australia"] = "Australia",
        ["au"] = "Australia",
        ["aus"] = "Australia",
        ["new zealand"] = "New Zealand",
        ["nz"] = "New Zealand",
        ["nzl"] = "New Zealand",
        ["france"] = "France",
        ["fr"] = "France",
        ["fra"] = "France",
        ["germany"] = "Germany",
        ["de"] = "Germany",
        ["deu"] = "Germany",
        ["italy"] = "Italy",
        ["it"] = "Italy",
        ["ita"] = "Italy",
        ["spain"] = "Spain",
        ["es"] = "Spain",
        ["esp"] = "Spain",
        ["brazil"] = "Brazil",
        ["br"] = "Brazil",
        ["bra"] = "Brazil",
        ["south korea"] = "South Korea",
        ["kr"] = "South Korea",
        ["kor"] = "South Korea",
        ["china"] = "China",
        ["cn"] = "China",
        ["chn"] = "China",
        ["north america"] = "North America",
        ["europe"] = "Europe",
        ["eu"] = "EU",
        ["asia"] = "Asia",
        ["oceania"] = "Oceania",
        ["south america"] = "South America",
        ["latin america"] = "Latin America",
        ["world"] = "World",
        ["worldwide"] = "World",
        ["world wide"] = "World",
        ["pal"] = "PAL",
        ["ntsc"] = "NTSC",
        ["region free"] = "Region Free",
    };


    public static Result Normalize(ItemMetadataUpdate update, string? kind)
    {
        var reviews = new List<Review>();
        string? Alias(string field, string? value, Dictionary<string, string> aliases, bool reviewUnknown)
        {
            if (string.IsNullOrWhiteSpace(value)) return value;
            var raw = value.Trim();
            if (aliases.TryGetValue(raw, out var canonical)) return canonical;
            // Locale-qualified and compound languages are not reduced to one language.
            if (object.ReferenceEquals(aliases, LanguageAliases) && Regex.IsMatch(raw, @"^[a-z]{2,3}-[A-Z]{2}$", RegexOptions.CultureInvariant))
                return raw;
            if (reviewUnknown || (object.ReferenceEquals(aliases, PlatformAliases) &&
                Regex.IsMatch(raw, @"^(pc|nintendo|sega|sony|xbox series)$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)))
                reviews.Add(new(field, raw, "Unrecognized or ambiguous value; retained without guessing."));
            return raw;
        }

        string? Date(string field, string? value, bool yearOnly = false)
        {
            if (string.IsNullOrWhiteSpace(value)) return value;
            var raw = value.Trim();
            var match = Regex.Match(raw, yearOnly ? @"^([0-9]{4})$" : @"^([0-9]{4})(?:([- /])([0-9]{1,2})(?:\2([0-9]{1,2}))?)?$");
            if (match.Success && int.TryParse(match.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture, out var year) && year >= 1)
            {
                if (yearOnly || !match.Groups[3].Success) return year.ToString("D4", CultureInfo.InvariantCulture);
                var month = int.Parse(match.Groups[3].Value, CultureInfo.InvariantCulture);
                if (month is >= 1 and <= 12)
                {
                    var prefix = FormattableString.Invariant($"{year:D4}-{month:D2}");
                    if (!match.Groups[4].Success) return prefix;
                    var day = int.Parse(match.Groups[4].Value, CultureInfo.InvariantCulture);
                    if (day >= 1 && day <= DateTime.DaysInMonth(year, month))
                        return FormattableString.Invariant($"{prefix}-{day:D2}");
                }
            }
            reviews.Add(new(field, raw, "Unrecognized or invalid date/year; retained without guessing."));
            return raw;
        }

        string? Platform(string field, string? value) => Alias(field, value, PlatformAliases, false);
        string[]? Platforms(string field, string[]? values) => values is null ? null
            : values.Select(value => Platform(field, value) ?? value).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        var platformKind = kind is not null && new[] { "Manual", "Hardware Manual", "Strategy Guide" }.Contains(kind, StringComparer.OrdinalIgnoreCase);
        var result = update with
        {
            System = platformKind ? Platform("system", update.System) : update.System,
            Category = platformKind ? Platform("category", update.Category) : update.Category,
            PrimarySystem = Platform("primarySystem", update.PrimarySystem),
            AssociatedPlatforms = Platforms("associatedPlatforms", update.AssociatedPlatforms),
            CoveredPlatforms = Platforms("coveredPlatforms", update.CoveredPlatforms),
            FeaturedPlatforms = Platforms("featuredPlatforms", update.FeaturedPlatforms),
            Region = Alias("region", update.Region, RegionAliases, true),
            LanguageTag = Alias("languageTag", update.LanguageTag, LanguageAliases, true),
            PublicationDate = Date("publicationDate", update.PublicationDate),
            CoverDate = Date("coverDate", update.CoverDate),
            Year = Date("year", update.Year, yearOnly: true),
            GameReleaseYear = Date("gameReleaseYear", update.GameReleaseYear, yearOnly: true)
        };
        return new(result, reviews);
    }
}

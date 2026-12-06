// GUIDEVAULT_LAUNCHBOX_BOXFRONTS_V1_1
// Strict, read-only LaunchBox game-cover resolver. Never uses machine-specific game paths as match keys.
using System.Collections.Concurrent;
using System.Text.RegularExpressions;
using Microsoft.Extensions.Caching.Memory;
using SixLabors.ImageSharp;
using SixLabors.ImageSharp.Formats.Jpeg;
using SixLabors.ImageSharp.Processing;

public static class GuidevaultLaunchBoxBoxFronts
{
    private sealed record FolderIndex(DateTimeOffset ExpiresUtc,
        Dictionary<string, List<string>> FilesByTitle);
    private static readonly ConcurrentDictionary<string, FolderIndex> Indexes =
        new(StringComparer.OrdinalIgnoreCase);
    private static readonly object RebuildGate = new();
    private static readonly MemoryCache Thumbnails = new(new MemoryCacheOptions { SizeLimit = 32 * 1024 * 1024 });
    private static readonly SemaphoreSlim ThumbnailGate = new(3);
    private static readonly TimeSpan IndexLifetime = TimeSpan.FromMinutes(10);
    private static readonly HashSet<string> ImageExtensions =
        new(StringComparer.OrdinalIgnoreCase) { ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp" };

    // The only source accepted is the configured, server-visible LaunchBox root.
    // Never interpret ApplicationPath, ROM paths, or absolute paths from synced XML as artwork paths.
    private static string? FrontFolder(string? root, string? platform)
    {
        if (string.IsNullOrWhiteSpace(root) || string.IsNullOrWhiteSpace(platform)) return null;
        if (platform is "." or ".." || platform.IndexOfAny(new[] { '/', '\\', ':', '\0' }) >= 0) return null;
        if (!Path.IsPathFullyQualified(root)) return null;
        var basePath = Path.GetFullPath(root);
        var folder = Path.Combine(basePath, "Images", platform, "Box - Front");
        return Directory.Exists(folder) ? folder : null;
    }

    public static string AvailabilityNote(string? root, string? platform)
    {
        if (string.IsNullOrWhiteSpace(root))
            return "LaunchBox box fronts are unavailable: set a read-only LaunchBox root under Settings → Integrations and expose its Images folder to the GuideVault container.";
        if (FrontFolder(root, platform) is null)
            return $"LaunchBox box fronts are unavailable: expected Images/{platform}/Box - Front inside the configured container-visible LaunchBox root. Confirm the network mount includes Images.";
        return "LaunchBox box fronts are resolved by primary game title and region (no alternate-title fallback) from the configured Images/<Platform>/Box - Front folder. Individual missing images are labeled; no artwork files are changed.";
    }

    private static string NormalizeTitle(string? value)
    {
        var text = (value ?? string.Empty).Normalize(System.Text.NormalizationForm.FormKC).ToLowerInvariant();
        return Regex.Replace(text, @"[^a-z0-9]+", string.Empty);
    }

    private static FolderIndex BuildIndex(string folder)
    {
        var entries = new Dictionary<string, List<string>>(StringComparer.OrdinalIgnoreCase);
        try
        {
            // Regional subfolders (e.g. North America) are included, but symlinks are not followed.
            foreach (var file in Directory.EnumerateFiles(folder, "*", new EnumerationOptions
            {
                RecurseSubdirectories = true,
                IgnoreInaccessible = true,
                AttributesToSkip = FileAttributes.ReparsePoint
            }))
            {
                if (!ImageExtensions.Contains(Path.GetExtension(file))) continue;
                var stem = Path.GetFileNameWithoutExtension(file);
                // Standard LaunchBox image suffixes: e.g. "1942-01.jpg" or "1942-02.png".
                stem = Regex.Replace(stem, @"-\d{2,3}$", "", RegexOptions.CultureInvariant);
                var key = NormalizeTitle(stem);
                if (key.Length == 0) continue;
                if (!entries.TryGetValue(key, out var paths)) entries[key] = paths = new List<string>();
                paths.Add(file);
            }
        }
        catch (IOException) { /* Missing or disconnected network share; return no covers. */ }
        catch (UnauthorizedAccessException) { /* Read-only mount not accessible. */ }
        foreach (var list in entries.Values) list.Sort(StringComparer.OrdinalIgnoreCase);
        return new FolderIndex(DateTimeOffset.UtcNow.Add(IndexLifetime), entries);
    }

    private static FolderIndex GetIndex(string folder)
    {
        if (Indexes.TryGetValue(folder, out var current) && current.ExpiresUtc > DateTimeOffset.UtcNow)
            return current;
        lock (RebuildGate)
        {
            if (Indexes.TryGetValue(folder, out current) && current.ExpiresUtc > DateTimeOffset.UtcNow)
                return current;
            var fresh = BuildIndex(folder);
            Indexes[folder] = fresh;
            return fresh;
        }
    }

    public static string? Resolve(string? launchBoxRoot, GuidevaultLaunchBoxGame game, bool requireRegion = false)
    {
        var folder = FrontFolder(launchBoxRoot, game.Platform);
        if (folder is null) return null;
        var index = GetIndex(folder);
        var key = NormalizeTitle(game.Title);
        if (key.Length == 0 || !index.FilesByTitle.TryGetValue(key, out var paths)) return null;
        // File names are LaunchBox's available artwork identity; no alias or sort-title fallback.
        // Prefer exact sanitized stems over punctuation-normalized collisions.
        var exactStem = Regex.Replace(game.Title.Trim(), @"[<>:\x22/\\|?*]", "_");
        var exact = paths.Where(path => string.Equals(
            Regex.Replace(Path.GetFileNameWithoutExtension(path), @"-\d{2,3}$", ""),
            exactStem, StringComparison.OrdinalIgnoreCase) || string.Equals(
            Regex.Replace(Path.GetFileNameWithoutExtension(path), @"-\d{2,3}$", ""), game.Title.Trim(), StringComparison.OrdinalIgnoreCase)).ToList();
        if (exact.Count > 0) paths = exact;
        else return null; // A punctuation-normalized collision alone is not reliable artwork identity.
        var regionPaths = paths.Where(path =>
        {
            var relative = Path.GetRelativePath(folder, path);
            var parts = relative.Split(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            return parts.Length > 1 && GuidevaultLaunchBoxControlledManualScanner.RegionsOverlap(game.Region, parts[0]);
        }).ToList();
        var neutral = paths.Where(path => string.Equals(Path.GetDirectoryName(path), folder, StringComparison.OrdinalIgnoreCase));
        // Never substitute another region's artwork, even when it is the only image present.
        // Duplicate primary-title releases require an explicit regional image.
        return regionPaths.Concat(requireRegion ? Enumerable.Empty<string>() : neutral).FirstOrDefault(File.Exists);

    }

    public static async Task<byte[]?> ThumbnailAsync(string gameId, string path, int width)
    {
        width = Math.Clamp(width, 120, 480);
        var file = new FileInfo(path);
        var key = $"{gameId}|{path}|{file.Length}|{file.LastWriteTimeUtc.Ticks}|{width}";
        if (Thumbnails.TryGetValue<byte[]>(key, out var cached)) return cached;
        await ThumbnailGate.WaitAsync();
        try
        {
            if (Thumbnails.TryGetValue<byte[]>(key, out cached)) return cached;
            if (file.Length > 32 * 1024 * 1024) return null;
            var info = await Image.IdentifyAsync(path);
            if (info is null || (long)info.Width * info.Height > 32_000_000) return null;
            using var image = await Image.LoadAsync(path);
            var scale = Math.Min(1d, width / (double)Math.Max(image.Width, image.Height));
            if (scale < 1) image.Mutate(x => x.Resize(Math.Max(1, (int)Math.Round(image.Width * scale)), Math.Max(1, (int)Math.Round(image.Height * scale))));
            using var output = new MemoryStream();
            await image.SaveAsJpegAsync(output, new JpegEncoder { Quality = 80 });
            var bytes = output.ToArray();
            Thumbnails.Set(key, bytes, new MemoryCacheEntryOptions { Size = bytes.Length, AbsoluteExpirationRelativeToNow = TimeSpan.FromMinutes(10) });
            return bytes;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or UnknownImageFormatException or InvalidImageContentException or ArgumentException) { return null; }
        finally { ThumbnailGate.Release(); }
    }

    public static string ContentType(string path) => Path.GetExtension(path).ToLowerInvariant() switch
    {
        ".png" => "image/png", ".webp" => "image/webp", ".gif" => "image/gif",
        ".bmp" => "image/bmp", _ => "image/jpeg"
    };
}

using System.Text.Json;
using System.Xml;

// Direct XML health is intentionally separate from legacy connector traffic.
// A saved result is historical evidence, not a live network heartbeat.
public sealed record GuidevaultLaunchBoxSourceDiagnostic(
    string State, string Code, string Message, string Guidance,
    DateTimeOffset? LastAttemptAt, DateTimeOffset? LastSuccessfulAt,
    int PlatformCount, string? SamplePlatform, bool HistorySaved = true);

public sealed record GuidevaultLaunchBoxSourceTest(
    bool Ok, string RootPath, int PlatformCount, string[] Platforms,
    GuidevaultLaunchBoxSourceDiagnostic Diagnostics);

public sealed class GuidevaultLaunchBoxDiagnosticsStore
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private readonly object _gate = new();
    private readonly string _path;
    private readonly TimeProvider _clock;
    private Saved? _saved;
    private bool _testedThisBoot;
    private bool _historySaved = true;
    private sealed record Saved(string Root, GuidevaultLaunchBoxSourceDiagnostic Result);

    public GuidevaultLaunchBoxDiagnosticsStore(string path, TimeProvider? clock = null)
    {
        _path = path;
        _clock = clock ?? TimeProvider.System;
        try { if (File.Exists(path)) _saved = JsonSerializer.Deserialize<Saved>(File.ReadAllText(path), JsonOptions); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        { _historySaved = false; }
    }

    private static GuidevaultLaunchBoxSourceDiagnostic Untested() => new(
        "untested", "NOT_TESTED", "Direct XML source has not been tested.",
        "Use Test Connection to verify the saved server-visible path.", null, null, 0, null);

    private void Persist()
    {
        try
        {
            GuidevaultAtomicFile.WriteAllText(_path, JsonSerializer.Serialize(_saved, JsonOptions));
            _historySaved = true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        { _historySaved = false; }
    }

    public void Invalidate(string root)
    {
        lock (_gate)
        {
            if (_saved is not null && string.Equals(_saved.Root, root, StringComparison.Ordinal)) return;
            _saved = new Saved(root, Untested());
            _testedThisBoot = false;
            Persist();
        }
    }

    public GuidevaultLaunchBoxSourceDiagnostic Get(string root)
    {
        lock (_gate)
        {
            if (string.IsNullOrWhiteSpace(root)) return Untested() with
            { State = "notConfigured", Code = "SOURCE_NOT_CONFIGURED", Message = "No direct XML source configured.", Guidance = "Save a server-visible LaunchBox root or use the legacy connector." };
            if (_saved is null || !string.Equals(_saved.Root, root, StringComparison.Ordinal))
                return Untested() with { HistorySaved = _historySaved };
            var result = _saved.Result with { HistorySaved = _historySaved };
            if (result.State == "connected" && (!_testedThisBoot ||
                _clock.GetUtcNow() - result.LastAttemptAt.GetValueOrDefault() >= TimeSpan.FromMinutes(5)))
                return result with { State = "stale", Code = "RETEST_REQUIRED", Message = "Previous XML connection test succeeded; current availability is unverified.", Guidance = "Run Test Connection again." };
            return result;
        }
    }

    public GuidevaultLaunchBoxSourceTest Test(string root)
    {
        lock (_gate)
        {
            var lastSuccess = _saved is not null && string.Equals(_saved.Root, root, StringComparison.Ordinal)
                ? _saved.Result.LastSuccessfulAt : null;
            string[] platforms = Array.Empty<string>();
            string? sample = null;
            string stage = "path";
            var started = _clock.GetUtcNow();
            GuidevaultLaunchBoxSourceDiagnostic result;
            GuidevaultLaunchBoxSourceDiagnostic Failure(string code, string message, string guidance) =>
                new("failed", code, message, guidance, started, lastSuccess, platforms.Length, sample);
            try
            {
                if (string.IsNullOrWhiteSpace(root))
                    result = Failure("SOURCE_NOT_CONFIGURED", "No LaunchBox root is saved.", "Save the server-visible root path before testing.");
                else if (!Path.IsPathFullyQualified(root))
                    result = Failure("SOURCE_PATH_INVALID", "The saved root is not an absolute path.", "Use a path visible to the server/container, such as /launchbox.");
                else
                {
                    var folder = Path.Combine(root, "Data", "Platforms");
                    // Enumerate instead of Directory.Exists, which hides access-denied errors.
                    stage = "list";
                    platforms = Directory.EnumerateFiles(folder, "*.xml", SearchOption.TopDirectoryOnly)
                        .Select(file => Path.GetFileNameWithoutExtension(file)!)
                        .Where(name => !string.IsNullOrWhiteSpace(name))
                        .OrderBy(name => name, StringComparer.OrdinalIgnoreCase).ToArray();
                    if (platforms.Length == 0)
                        result = Failure("NO_PLATFORM_XML", "No platform XML files were found.", "Check that Data/Platforms contains LaunchBox platform XML files and that the correct share is mounted.");
                    else
                    {
                        stage = "sample";
                        sample = platforms[0];
                        // Use the same validation as import, but do not import or alter matches.
                        GuidevaultLaunchBoxCatalogReader.ReadPlatform(root, sample);
                        result = new("connected", "OK", $"Read-only XML connection verified; {platforms.Length} platform file(s) found and one platform validated.",
                            "Preview each platform before importing; this test does not validate every XML or the Windows reader.", started, _clock.GetUtcNow(), platforms.Length, sample);
                    }
                }
            }
            catch (UnauthorizedAccessException) { result = Failure("SOURCE_ACCESS_DENIED", "The server cannot read the LaunchBox source.", "Check SMB/share credentials, container mount permissions and file readability."); }
            catch (DirectoryNotFoundException) { result = Failure("PLATFORM_FOLDER_MISSING", "LaunchBox Data/Platforms is unavailable.", "Verify the read-only mount and saved LaunchBox root."); }
            catch (FileNotFoundException) { result = Failure("PLATFORM_FILE_MISSING", "The sampled XML file disappeared or could not be found.", "Check the mount and retry the test."); }
            catch (XmlException) { result = Failure("PLATFORM_XML_INVALID", "The sampled platform XML is malformed or disallowed.", "Verify the sampled platform XML in LaunchBox before importing."); }
            catch (InvalidDataException) { result = Failure("PLATFORM_DATA_INVALID", "The sampled platform did not pass catalog validation.", "Check valid game IDs, titles, duplicate IDs and platform identity in the sampled XML."); }
            catch (IOException) { result = Failure("SOURCE_IO_ERROR", "An I/O error occurred reading the LaunchBox source.", "Check the network share and retry when available."); }
            catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or NotSupportedException)
            { result = Failure(stage == "sample" ? "PLATFORM_VALIDATION_FAILED" : "SOURCE_PATH_INVALID", "The source could not be validated.", "Check the saved path and sampled XML, then retry."); }
            _saved = new Saved(root, result);
            _testedThisBoot = true;
            Persist();
            return new(result.State == "connected", root, platforms.Length, platforms, result with { HistorySaved = _historySaved });
        }
    }
}

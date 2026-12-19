using System.Collections.Concurrent;
using System.Text.Json;

public sealed record GuidevaultScanDiagnostic(string Category, string Path, string Message);
public sealed record GuidevaultScanDiagnosticReport(
    LibraryScanStats Stats, int IndexedItems, int IndexedNew, int IndexedChanged,
    IReadOnlyDictionary<string, int> Counts, GuidevaultScanDiagnostic[] Details);

public sealed class GuidevaultScanDiagnosticsCollector
{
    public const int MaxDetailsPerCategory = 150;
    private readonly ConcurrentDictionary<string, int> _counts = new(StringComparer.Ordinal);
    private readonly ConcurrentQueue<GuidevaultScanDiagnostic> _details = new();

    public void Add(string category, string path, string message)
    {
        var count = _counts.AddOrUpdate(category, 1, (_, old) => old + 1);
        if (count <= MaxDetailsPerCategory)
            _details.Enqueue(new(category, Limit(path, 4096), Limit(message, 1000)));
    }

    private static string Limit(string value, int max) => value.Length <= max ? value : value[..max];

    public GuidevaultScanDiagnosticReport CreateReport(LibraryScanStats stats, int items, int indexedNew, int indexedChanged)
        => new(stats, items, indexedNew, indexedChanged,
            new Dictionary<string, int>(_counts, StringComparer.Ordinal),
            _details.OrderBy(d => d.Category, StringComparer.Ordinal).ThenBy(d => d.Path, StringComparer.OrdinalIgnoreCase).ToArray());
}

// Local, bounded history. A diagnostics write failure must not fail the actual scan.
public sealed class GuidevaultScanDiagnosticsStore
{
    private const int MaxReports = 10;
    private readonly string _path;
    private readonly object _gate = new();
    private GuidevaultScanDiagnosticReport[] _reports = [];
    public IReadOnlyList<GuidevaultScanDiagnosticReport> Reports => Volatile.Read(ref _reports);

    public GuidevaultScanDiagnosticsStore(string path)
    {
        _path = path;
        try
        {
            if (File.Exists(path))
                _reports = (JsonSerializer.Deserialize<GuidevaultScanDiagnosticReport[]>(File.ReadAllText(path)) ?? [])
                    .Take(MaxReports).ToArray();
        }
        catch (Exception ex) { Console.Error.WriteLine($"Unable to load scan diagnostics: {ex.Message}"); }
    }

    public void Save(GuidevaultScanDiagnosticReport report)
    {
        lock (_gate)
        {
            var next = new[] { report }.Concat(_reports).Take(MaxReports).ToArray();
            Volatile.Write(ref _reports, next);
            var temporary = _path + ".tmp";
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
                File.WriteAllText(temporary, JsonSerializer.Serialize(next));
                File.Move(temporary, _path, true);
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine($"Unable to persist scan diagnostics: {ex.Message}");
                try { File.Delete(temporary); } catch { }
            }
        }
    }
}

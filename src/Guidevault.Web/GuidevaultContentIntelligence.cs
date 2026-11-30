using System.Diagnostics;
using System.Globalization;
using System.Text.Json;

// Read-only scan bridge to the image-owned adaptive TOC/game-matching engine. Decisions use the existing relationship store.
internal static class GuidevaultContentIntelligence
{
    private const string Python = "/opt/guidevault-vision/bin/python";
    private const string Script = "/opt/guidevault-vision/content_intelligence.py";
    private const string ReportName = "magazine-review.json";
    private static string ReportDirectory(string root, string key) =>
        Path.Combine(root, "content-intelligence-results", "managed", key);

    private static async Task<JsonElement> ReadReportAsync(string path, string key, CancellationToken token)
    {
        await using var input = File.OpenRead(path);
        using var json = await JsonDocument.ParseAsync(input, cancellationToken: token);
        var report = json.RootElement;
        if (report.GetProperty("revision").GetString() != "unified-magazine-review-v1" ||
            report.GetProperty("document_key").GetString() != key ||
            report.GetProperty("source_fingerprint").GetString() != key.Split('/')[1] ||
            !CompleteDiscovery(report))
            throw new InvalidOperationException("Report does not match the current index or completed reading plan.");
        return report.Clone();
    }

    // Legacy reports require a completed full search. A targeted report must
    // explicitly account for every digital page and finish every scheduled page.
    private static bool CompleteDiscovery(JsonElement report)
    {
        if(report.GetProperty("complete_index_discovery").GetBoolean())return true;
        if(!report.TryGetProperty("complete_planned_discovery",out var complete)||complete.ValueKind!=JsonValueKind.True ||
           !report.TryGetProperty("validated_index_pages",out var verified)||!verified.TryGetInt32(out var indexed)||
           !report.TryGetProperty("total_pages",out var count)||!count.TryGetInt32(out var total)||total<1||total>10000||indexed!=total||
           !report.TryGetProperty("reading_plan",out var plan)||plan.ValueKind!=JsonValueKind.Object||
           !plan.TryGetProperty("selected_pages",out var selected)||selected.ValueKind!=JsonValueKind.Array||
           !plan.TryGetProperty("deferred_pages",out var deferred)||deferred.ValueKind!=JsonValueKind.Array||
           !report.TryGetProperty("searched_pages",out var searched)||searched.ValueKind!=JsonValueKind.Array)return false;
        var scheduled=selected.EnumerateArray().Select(p=>p.GetInt32()).ToArray();
        var skipped=deferred.EnumerateArray().Select(p=>p.GetInt32()).ToArray();
        var actual=searched.EnumerateArray().Select(p=>p.GetInt32()).ToArray();
        return scheduled.Length>0&&skipped.Length>0&&scheduled.Length+skipped.Length==total&&
            scheduled.Concat(skipped).OrderBy(n=>n).SequenceEqual(Enumerable.Range(1,total))&&
            actual.SequenceEqual(scheduled);
    }

    public static string ReviewToken(JsonElement report) => Convert.ToHexString(
        System.Security.Cryptography.SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(report.GetRawText())));

    public static (string Fingerprint, string Coverage) ValidateDecision(JsonElement report, GuidevaultContentDecision payload)
    {
        if (payload.Action is not ("confirm" or "reject" or "correct") || string.IsNullOrWhiteSpace(payload.GameId))
            throw new InvalidOperationException("Invalid review decision.");
        var matches = report.GetProperty("games").EnumerateArray().Where(g =>
            string.Equals(g.GetProperty("game_id").GetString(), payload.GameId, StringComparison.OrdinalIgnoreCase)).ToArray();
        var fingerprint = report.GetProperty("source_fingerprint").GetString()!;
        if (payload.Action == "reject")
        {
            // Rejection is an issue/game decision, not a claim of substantive page coverage.
            // Unresolved and reference-only leads can be rejected without inventing a reader page.
            if (payload.UnresolvedIndex is int rejectedIndex)
            {
                var unresolved = report.GetProperty("unresolved_evidence");
                if (rejectedIndex < 0 || rejectedIndex >= unresolved.GetArrayLength())
                    throw new InvalidOperationException("Unresolved evidence changed. Reload review.");
                var entry = unresolved[rejectedIndex];
                bool ContainsGame(string key) => entry.TryGetProperty(key, out var candidates) &&
                    candidates.ValueKind == JsonValueKind.Array && candidates.EnumerateArray().Any(c =>
                        c.TryGetProperty("id", out var id) && string.Equals(id.GetString(), payload.GameId, StringComparison.OrdinalIgnoreCase));
                if (!ContainsGame("catalog_candidates") && !ContainsGame("viable_catalog_candidates"))
                    throw new InvalidOperationException("Select a game candidate from the current evidence.");
                return (fingerprint, "");
            }
            if (matches.Length == 1) return (fingerprint, "");
            throw new InvalidOperationException("Select a current game review lead.");
        }
        if (payload.Page is null || payload.Page < 1 || payload.Page > report.GetProperty("total_pages").GetInt32())
            throw new InvalidOperationException("Choose a valid reviewed digital page.");
        JsonElement[] evidence;
        if (payload.UnresolvedIndex.HasValue)
        {
            if(payload.Action != "confirm") throw new InvalidOperationException("Unresolved evidence supports confirmation only.");
            var unresolved=report.GetProperty("unresolved_evidence");
            int i=payload.UnresolvedIndex.Value;
            if(i<0 || i>=unresolved.GetArrayLength())throw new InvalidOperationException("Unresolved evidence changed. Reload review.");
            var e=unresolved[i];
            if(e.GetProperty("digital_page").GetInt32()!=payload.Page || IsReference(e.GetProperty("content_kind").GetString()??"") ||
                !e.GetProperty("viable_catalog_candidates").EnumerateArray().Any(c=>string.Equals(c.GetProperty("id").GetString(),payload.GameId,StringComparison.OrdinalIgnoreCase)))
                throw new InvalidOperationException("Choose a compatible game and non-reference page from the current evidence.");
            evidence=new[]{e};
        }
        else
        {
            if(matches.Length!=1)throw new InvalidOperationException("Select a current game review lead.");
            evidence=matches[0].GetProperty("evidence").EnumerateArray().ToArray();
        }
        var types = evidence.Where(e => e.GetProperty("digital_page").ValueKind == JsonValueKind.Number && e.GetProperty("digital_page").TryGetInt32(out var page) && page == payload.Page)
            .Select(e => e.GetProperty("content_kind").GetString() ?? "")
            .Where(IsSubstantive).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        var headingReview = evidence.Any(e => e.GetProperty("digital_page").GetInt32() == payload.Page &&
            string.Equals(e.GetProperty("content_kind").GetString(), "Game heading reference", StringComparison.OrdinalIgnoreCase));
        if (types.Length == 0 && ((!payload.UnresolvedIndex.HasValue && !headingReview) || payload.CoverageTypes is not { Length: > 0 }))
            throw new InvalidOperationException("Choose a substantive coverage page, or explicitly classify reviewed unresolved coverage.");
        if(payload.CoverageTypes is { Length: > 0 })
        {
            var allowed=new[]{"Game Review","Game Feature","Game Preview","Walkthrough","Strategy Guide","Tips & Tricks","Cheats & Secrets","Level Guide","Boss Guide","Maps & Diagrams","Game Spotlight","Game Overview","Game News","Game Comparison","Interview","Reader Q&A","Reader Tips","Retrospective","Passwords","Cheat Codes"};
            if(payload.CoverageTypes.Length>allowed.Length||payload.CoverageTypes.Any(k=>!allowed.Contains(k,StringComparer.Ordinal)))throw new InvalidOperationException("Invalid reviewed coverage classification.");
            return (fingerprint,string.Join(" / ",payload.CoverageTypes.Distinct(StringComparer.Ordinal)));
        }
        return (fingerprint, string.Join(" / ", types));
    }

    internal static bool IsCurrentSource(LibraryItem item, string fingerprint)
    {
        try { return GuidevaultDocumentIndex.CatalogFingerprint(item) == fingerprint; }
        catch (Exception) { return false; }
    }

    internal static bool IsReference(string kind) => new[]{"Cover mention","Catalog / checklist reference","Game directory reference","Contents reference","High-score / competition reference","Possible advertisement","Brief Mention","Illustrated Reference"}.Contains(kind,StringComparer.OrdinalIgnoreCase);
    internal static bool IsSubstantive(string kind) =>
        new[]{"Game Spotlight","Game Overview","Game News","Game Comparison","Interview","Reader Q&A","Reader Tips","Retrospective","Boss Guide","Level Guide","Map / level guide","Maps & Diagrams"}.Any(k=>kind.StartsWith(k,StringComparison.OrdinalIgnoreCase)) ||
        kind.StartsWith("Game review", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Game feature", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Game profile", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Preview", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Game preview", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Tips", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Gameplay", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Cheats", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Passwords", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Cheat Codes", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Walkthrough", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Strategy", StringComparison.OrdinalIgnoreCase) ||
        kind.StartsWith("Game title heading", StringComparison.OrdinalIgnoreCase);

    public static async Task<JsonElement?> LatestAsync(string root, LibraryItem item, CancellationToken token)
    {
        var key = GuidevaultDocumentIndex.ContentIntelligenceKey(item);
        var path = Path.Combine(ReportDirectory(root, key), ReportName);
        if (!File.Exists(path)) return null;
        return await ReadReportAsync(path, key, token);
    }

    public static async Task<(JsonElement Report, double Seconds)> ScanAsync(string root, LibraryItem item, string catalogPath, bool visual, CancellationToken token, Action<string,string,int,int>? progress=null)
    {
        if (!File.Exists(Python) || !File.Exists(Script))
            throw new InvalidOperationException("Packaged Content Intelligence runtime is missing. Rebuild the GuideVault image.");
        if (!File.Exists(catalogPath)) throw new InvalidOperationException("Sync the LaunchBox catalog first.");
        var key = GuidevaultDocumentIndex.ContentIntelligenceKey(item);
        var fingerprint = key.Split('/')[1];
        var index = GuidevaultDocumentIndex.ContentIntelligenceDirectory(root, item, fingerprint);
        var manifestPath=Path.Combine(index,"manifest.json");
        if (!File.Exists(manifestPath))
            throw new InvalidOperationException("Index this magazine using Scan Magazine before running Content Intelligence.");
        // Keep the two-minute target for smaller issues, but allow a bounded amount
        // of analysis time for larger magazines. The unified indexing job's own
        // cancellation token remains the overall end-to-end ceiling.
        using var manifest=JsonDocument.Parse(await File.ReadAllTextAsync(manifestPath,token));
        var totalPages=manifest.RootElement.TryGetProperty("totalPages",out var pageCount)&&pageCount.TryGetInt32(out var parsedPages)?Math.Clamp(parsedPages,1,10000):1;
        var analysisBudgetSeconds=Math.Clamp(90+2*totalPages,120,360);
        // The engine validates every indexed page itself; no expensive index rebuild in this request.
        var extension = Path.GetExtension(item.Path).ToLowerInvariant();
        if (visual && extension is not (".cbz" or ".zip" or ".pdf"))
            throw new InvalidOperationException("Targeted visual OCR supports PDF and CBZ/ZIP only. Disable visual OCR for this format.");
        var target = ReportDirectory(root, key);
        var run = Path.Combine(target, "runs", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(run);
        var label = string.Join(" | ", string.IsNullOrWhiteSpace(item.MagazineTitle) ? item.Title : item.MagazineTitle,
            item.IssueNumber, item.CoverDate);
        using var process = new Process { StartInfo = new ProcessStartInfo(Python)
        {
            UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true, CreateNoWindow = true
        }};
        foreach (var arg in new[] { Script, "--index-directory", index, "--document-key", key, "--label", label,
            "--catalog", catalogPath, "--output", run, "--budget-seconds", analysisBudgetSeconds.ToString(CultureInfo.InvariantCulture) }) process.StartInfo.ArgumentList.Add(arg);
        if (extension is ".cbz" or ".zip" or ".pdf")
            foreach (var arg in new[] { "--source", item.Path }) process.StartInfo.ArgumentList.Add(arg);
        if (visual) process.StartInfo.ArgumentList.Add("--visual");
        process.StartInfo.Environment["GUIDEVAULT_DATA"] = root;
        if (!string.IsNullOrWhiteSpace(item.PrimarySystem) &&
            !System.Text.RegularExpressions.Regex.IsMatch(item.PlatformFocus ?? "", @"multi[ -]?platform", System.Text.RegularExpressions.RegexOptions.IgnoreCase))
            process.StartInfo.Environment["GUIDEVAULT_PUBLICATION_PLATFORM"] = item.PrimarySystem;
        process.StartInfo.Environment["HF_HUB_OFFLINE"] = "1";
        process.StartInfo.Environment["OMP_THREAD_LIMIT"] = "2";
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromSeconds(analysisBudgetSeconds));
        var watch = Stopwatch.StartNew();
        process.Start();
        async Task ReadProgress()
        {
            while(await process.StandardOutput.ReadLineAsync() is string line)
            {
                var match=System.Text.RegularExpressions.Regex.Match(line,@"^(\d+)/(\d+) (pages scanned|page \d+:|article crops:)");
                if(match.Success&&int.TryParse(match.Groups[1].Value,out var done)&&int.TryParse(match.Groups[2].Value,out var total))
                {
                    var article=match.Groups[3].Value=="article crops:";
                    var crops=match.Groups[3].Value.StartsWith("page ",StringComparison.Ordinal);
                    progress?.Invoke(article?"article-vision":crops?"targeted-ocr":"content",article?"Examining unresolved article regions":crops?"Recovering missing headings":"Searching scheduled editorial pages",done,total);
                }
                else if(line.StartsWith("Front matter:",StringComparison.Ordinal))progress?.Invoke("targeted-ocr","Reading cover and opening contents pages",0,0);
                else if(line.StartsWith("Reading plan:",StringComparison.Ordinal))progress?.Invoke("content",line,0,0);
                else if(line.StartsWith("Rail retry:",StringComparison.Ordinal)||line.StartsWith("Visual stage:",StringComparison.Ordinal))progress?.Invoke("classification","Resolving recovered headings and coverage",0,0);
                else if(line.StartsWith("Magazine review:",StringComparison.Ordinal))progress?.Invoke("classification","Preparing game review results",0,0);
            }
        }
        var stdout = ReadProgress();
        var stderr = process.StandardError.ReadToEndAsync();
        try
        {
            await process.WaitForExitAsync(deadline.Token);
            await Task.WhenAll(stdout, stderr).WaitAsync(deadline.Token);
            // Never publish an incomplete or failed run over the previous review.
            if (process.ExitCode != 0)
                throw new InvalidOperationException(process.ExitCode == 2 ? "Content Intelligence reached its time budget or stopped. Previous review retained." : "Content Intelligence failed. Check that the current document index is complete and the catalog is readable.");
            var outputs = Directory.GetDirectories(run, "gv-ci-catalog-*");
            if (outputs.Length != 1) throw new InvalidOperationException("No unique scan output was produced.");
            var path = Path.Combine(outputs[0], ReportName);
            if (!File.Exists(path)) throw new InvalidOperationException("Scan did not finish a unified review. Previous review retained.");
            var report = await ReadReportAsync(path, key, deadline.Token);
            if (GuidevaultDocumentIndex.ContentIntelligenceKey(item) != key)
                throw new InvalidOperationException("Magazine changed during the scan; report was not published.");
            var published = Path.Combine(target, ReportName);
            var temp = published + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                await File.WriteAllTextAsync(temp, report.GetRawText(), deadline.Token);
                deadline.Token.ThrowIfCancellationRequested();
                File.Move(temp, published, true);
            }
            finally { if (File.Exists(temp)) File.Delete(temp); }
            return (report, Math.Round(watch.Elapsed.TotalSeconds, 2));
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        { throw new InvalidOperationException("Content Intelligence reached its adaptive analysis allowance (up to six minutes). Previous review retained."); }
        finally
        {
            try { if (!process.HasExited) { process.Kill(entireProcessTree: true); await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(3)); } } catch { }
            // Observe pipe errors even if the request was cancelled.
            try { await Task.WhenAll(stdout, stderr).WaitAsync(TimeSpan.FromSeconds(1)); } catch { }
        }
    }
}

public sealed class GuidevaultContentDecision
{
    public string Action { get; set; } = "";
    public string GameId { get; set; } = "";
    public string TargetGameId { get; set; } = "";
    public string ReviewToken { get; set; } = "";
    public string ExpectedVersion { get; set; } = "";
    public int? Page { get; set; }
    public int? UnresolvedIndex { get; set; }
    public string[]? CoverageTypes { get; set; }
}

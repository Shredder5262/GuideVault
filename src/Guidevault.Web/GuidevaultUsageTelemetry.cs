using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.RegularExpressions;

// Separate, explicit opt-in. No account or library data is accepted by this service.
public sealed class GuidevaultUsageTelemetry
{
    public const string CollectorOrigin = "https://guidevault-telemetry.asutcliffe25.workers.dev";
    private const int SchemaVersion = 1;
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private static readonly HttpClient DefaultHttp = new(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })
        { Timeout = TimeSpan.FromSeconds(8) };
    private readonly string _path;
    private readonly string _version;
    private readonly string _deployment;
    private readonly HttpClient _http;
    private readonly TimeProvider _clock;
    private readonly SemaphoreSlim _gate = new(1, 1);
    private TelemetryState _state = new();
    private bool _configurationError;

    private sealed record TelemetryState
    {
        public TelemetryState() { }
        public bool Enabled { get; init; }
        public string? InstallationId { get; init; }
        public DateTimeOffset? LastAttemptUtc { get; init; }
        public DateTimeOffset? LastSuccessUtc { get; init; }
        public bool DeletePending { get; init; }
        public bool InvitationHandled { get; init; }
    }

    // API shape deliberately excludes the installation token, even for administrators.
    public sealed record Snapshot(bool Enabled, bool HasInstallation, bool DeletePending, bool ConfigurationError, bool InvitationPending,
        DateTimeOffset? LastAttemptUtc, DateTimeOffset? LastSuccessUtc, string Collector, string Version, string Deployment);

    public GuidevaultUsageTelemetry(string path, string version, string deployment, HttpClient? http = null, TimeProvider? clock = null)
    {
        _path = path;
        _version = version;
        _deployment = deployment is "docker" or "native" ? deployment : "other";
        _http = http ?? DefaultHttp;
        _clock = clock ?? TimeProvider.System;
        try
        {
            if (File.Exists(path))
            {
                var loaded = JsonSerializer.Deserialize<TelemetryState>(File.ReadAllText(path), JsonOptions)
                    ?? throw new InvalidDataException("Invalid telemetry settings.");
                if (loaded.InstallationId is not null && !ValidId(loaded.InstallationId)
                    || loaded.InstallationId is null && (loaded.Enabled || loaded.DeletePending)
                    || loaded.Enabled && loaded.DeletePending)
                    throw new InvalidDataException("Invalid telemetry settings.");
                // Older consent files only existed after an administrator explicitly chose reporting.
                // Respect those prior decisions and do not invite them again.
                _state = loaded with { InvitationHandled = true };
            }
        }
        catch (Exception)
        {
            // Never silently enable reporting or discard a potentially useful deletion token.
            _configurationError = true;
        }
    }

    private static bool ValidId(string id) =>
        Regex.IsMatch(id, @"\A[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\z");

    private Snapshot Current() => new(
        !_configurationError && _state.Enabled, _state.InstallationId is not null, _state.DeletePending,
        _configurationError, !_configurationError && !_state.InvitationHandled && !_state.Enabled && _state.InstallationId is null,
        _state.LastAttemptUtc, _state.LastSuccessUtc, CollectorOrigin, _version, _deployment);

    public async Task<Snapshot> GetAsync()
    {
        await _gate.WaitAsync();
        try { return Current(); }
        finally { _gate.Release(); }
    }

    private void Save(TelemetryState next)
    {
        if (_configurationError) throw new InvalidOperationException("Telemetry configuration could not be read.");
        var temp = _path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(_path))!);
            using (File.Create(temp)) { }
            if (!OperatingSystem.IsWindows()) File.SetUnixFileMode(temp, UnixFileMode.UserRead | UnixFileMode.UserWrite);
            File.WriteAllText(temp, JsonSerializer.Serialize(next, JsonOptions));
            File.Move(temp, _path, overwrite: true);
            _state = next;
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }

    public async Task<Snapshot> SetEnabledAsync(bool enabled)
    {
        await _gate.WaitAsync();
        try
        {
            if (_configurationError) throw new InvalidOperationException("Telemetry configuration could not be read.");
            if (enabled && _state.DeletePending) throw new InvalidOperationException("Finish the pending deletion before enabling reporting.");
            if (_state.Enabled == enabled && _state.InvitationHandled) return Current();
            Save(_state with
            {
                Enabled = enabled,
                InvitationHandled = true,
                InstallationId = enabled ? _state.InstallationId ?? Guid.NewGuid().ToString("D") : _state.InstallationId
            });
            return Current();
        }
        finally { _gate.Release(); }
    }

    // Dismissal is local only. It must not generate an identifier, change consent, or contact the collector.
    public async Task<Snapshot> DismissInvitationAsync()
    {
        await _gate.WaitAsync();
        try
        {
            if (_configurationError) throw new InvalidOperationException("Telemetry configuration could not be read.");
            if (!_state.InvitationHandled) Save(_state with { InvitationHandled = true });
            return Current();
        }
        finally { _gate.Release(); }
    }

    public async Task<bool> ForgetAsync(CancellationToken cancellationToken = default)
    {
        await _gate.WaitAsync(cancellationToken);
        try
        {
            if (_configurationError) throw new InvalidOperationException("Telemetry configuration could not be read.");
            if (_state.InstallationId is null) return true;
            // Persist opt-out BEFORE any network call, retain the ID until confirmed deleted.
            Save(_state with { Enabled = false, DeletePending = true });
            var deleted = await SendAsync("/v1/forget", new
            {
                schemaVersion = SchemaVersion,
                installationId = _state.InstallationId
            }, cancellationToken);
            if (!deleted) return false;
            Save(new TelemetryState { InvitationHandled = true });
            return true;
        }
        finally { _gate.Release(); }
    }

    public async Task ReportIfDueAsync(CancellationToken cancellationToken = default)
    {
        await _gate.WaitAsync(cancellationToken);
        try
        {
            if (_configurationError || !_state.Enabled || _state.InstallationId is null || _state.DeletePending) return;
            if (!Regex.IsMatch(_version, @"\A(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\z")) return;
            var now = _clock.GetUtcNow();
            if (_state.LastSuccessUtc is { } success && success.UtcDateTime.Date >= now.UtcDateTime.Date) return;
            if (_state.LastAttemptUtc is { } attempt && now - attempt < TimeSpan.FromHours(1)) return;
            // Persist the attempted time before sending so container restarts cannot create a retry storm.
            Save(_state with { LastAttemptUtc = now });
            if (await SendAsync("/v1/heartbeat", new
            {
                schemaVersion = SchemaVersion,
                installationId = _state.InstallationId,
                appVersion = _version,
                deployment = _deployment
            }, cancellationToken))
                Save(_state with { LastSuccessUtc = now });
        }
        finally { _gate.Release(); }
    }

    private async Task<bool> SendAsync(string route, object payload, CancellationToken cancellationToken)
    {
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, CollectorOrigin + route)
            {
                Content = JsonContent.Create(payload)
            };
            using var response = await _http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken);
            return response.StatusCode == HttpStatusCode.NoContent;
        }
        catch (HttpRequestException) { return false; }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested) { return false; }
    }

    public async Task RunAsync(CancellationToken cancellationToken)
    {
        try
        {
            await Task.Delay(TimeSpan.FromSeconds(15), cancellationToken);
            while (!cancellationToken.IsCancellationRequested)
            {
                try { await ReportIfDueAsync(cancellationToken); }
                catch (Exception) when (!cancellationToken.IsCancellationRequested) { /* Reporting must not interrupt normal library access. */ }
                await Task.Delay(TimeSpan.FromSeconds(30), cancellationToken);
            }
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { }
    }
}

public sealed record GuidevaultTelemetryConsent(bool? Enabled);

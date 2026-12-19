/// <summary>Small, versioned cache of original archive page bytes. No image conversion.</summary>
public sealed class GuidevaultReaderPageCache
{
    private readonly record struct Key(string Path, string Version, int Page);
    private sealed record Entry(Key Key, (byte[] Bytes, string ContentType) Image);
    private readonly object _gate = new();
    private readonly Dictionary<Key, LinkedListNode<Entry>> _cached = new();
    private readonly LinkedList<Entry> _lru = new();
    private readonly Dictionary<Key, TaskCompletionSource<(byte[] Bytes, string ContentType)?>> _pending = new();
    private readonly int _maxEntries;
    private readonly long _maxBytes;
    private readonly long _maxPageBytes;
    private long _bytes, _hits, _misses, _coalesced, _evictions;

    public GuidevaultReaderPageCache(int maxEntries = 32, long maxBytes = 64L * 1024 * 1024, long maxPageBytes = 8L * 1024 * 1024)
    {
        _maxEntries = Math.Max(1, maxEntries);
        _maxBytes = Math.Max(1, maxBytes);
        _maxPageBytes = Math.Min(_maxBytes, Math.Max(1, maxPageBytes));
    }

    private static string FullPath(string path) => System.IO.Path.GetFullPath(path);

    public Task<(byte[] Bytes, string ContentType)?> GetAsync(string path, string version, int page,
        Func<Task<(byte[] Bytes, string ContentType)?>> read, Func<bool>? stillCurrent = null)
    {
        if (version is "" or "0" or "missing") return read();
        var key = new Key(FullPath(path), version, page);
        TaskCompletionSource<(byte[] Bytes, string ContentType)?> source;
        lock (_gate)
        {
            if (_cached.TryGetValue(key, out var node))
            {
                _hits++;
                _lru.Remove(node);
                _lru.AddFirst(node);
                return Task.FromResult<(byte[] Bytes, string ContentType)?>(node.Value.Image);
            }
            if (_pending.TryGetValue(key, out var pending))
            {
                _coalesced++;
                return pending.Task;
            }
            _misses++;
            source = new(TaskCreationOptions.RunContinuationsAsynchronously);
            _pending.Add(key, source);
        }
        _ = CompleteReadAsync(key, source, read, stillCurrent);
        return source.Task;
    }

    private async Task CompleteReadAsync(Key key, TaskCompletionSource<(byte[] Bytes, string ContentType)?> source,
        Func<Task<(byte[] Bytes, string ContentType)?>> read, Func<bool>? stillCurrent)
    {
        try
        {
            var result = await read();
            var canCache = result is { } img && img.Bytes.LongLength > 0 && img.Bytes.LongLength <= _maxPageBytes
                && (stillCurrent?.Invoke() ?? true);
            lock (_gate)
            {
                // A clear/invalidation can remove or replace this pending entry while reading.
                // Complete existing callers, but never repopulate an invalidated entry.
                if (_pending.TryGetValue(key, out var current) && ReferenceEquals(current, source))
                {
                    _pending.Remove(key);
                    if (canCache && result is { } image)
                    {
                        var node = _lru.AddFirst(new Entry(key, image));
                        _cached.Add(key, node);
                        _bytes += image.Bytes.LongLength;
                        while (_cached.Count > _maxEntries || _bytes > _maxBytes)
                        {
                            Remove(_lru.Last!);
                            _evictions++;
                        }
                    }
                }
            }
            source.TrySetResult(result);
        }
        catch (Exception ex)
        {
            lock (_gate)
            {
                if (_pending.TryGetValue(key, out var current) && ReferenceEquals(current, source)) _pending.Remove(key);
            }
            source.TrySetException(ex);
        }
    }

    private void Remove(LinkedListNode<Entry> node)
    {
        _bytes -= node.Value.Image.Bytes.LongLength;
        _cached.Remove(node.Value.Key);
        _lru.Remove(node);
    }

    public void ClearPath(string path)
    {
        var fullPath = FullPath(path);
        var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
        lock (_gate)
        {
            foreach (var key in _cached.Keys.Where(k => k.Path.Equals(fullPath, comparison)).ToArray())
                Remove(_cached[key]);
            foreach (var key in _pending.Keys.Where(k => k.Path.Equals(fullPath, comparison)).ToArray())
                _pending.Remove(key);
        }
    }

    public void Clear()
    {
        lock (_gate) { _cached.Clear(); _lru.Clear(); _pending.Clear(); _bytes = 0; }
    }

    public object Diagnostics()
    {
        lock (_gate)
            return new { entries = _cached.Count, bytes = _bytes, maxEntries = _maxEntries, maxBytes = _maxBytes,
                hits = _hits, misses = _misses, coalesced = _coalesced, evictions = _evictions, pending = _pending.Count };
    }
}

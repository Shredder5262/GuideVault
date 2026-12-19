"""Read-only GuideVault HTTP benchmark. Python 3.10+, standard library only."""
import argparse
import getpass
import hashlib
import http.cookiejar
import json
import statistics
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:5478")
    parser.add_argument("--username", help="Login identity; password is prompted and never stored")
    parser.add_argument("--allow-http", action="store_true", help="Permit credentials over non-loopback HTTP explicitly")
    parser.add_argument("--item-id", help="Reuse the same archive ID for comparable before/after runs")
    parser.add_argument("--query", default="Mario")
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.samples <= 30:
        parser.error("--samples must be between 1 and 30")
    url = urllib.parse.urlsplit(args.base_url)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error("Provide a plain HTTP(S) service URL, without credentials or query parameters")
    base = args.base_url.rstrip("/")
    origin = (url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80))
    cookies = http.cookiejar.CookieJar()

    class SameOriginRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            target = urllib.parse.urlsplit(newurl)
            other = (target.scheme, target.hostname, target.port or (443 if target.scheme == "https" else 80))
            if other != origin:
                raise RuntimeError("Cross-origin redirect refused")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies), SameOriginRedirect())

    def request(path, read_json=False, payload=None):
        target = urllib.parse.urlsplit(base + path)
        if (target.scheme, target.hostname, target.port or (443 if target.scheme == "https" else 80)) != origin:
            raise ValueError("Unexpected request origin")
        headers = {"Cache-Control": "no-cache", "Accept": "application/json" if read_json else "image/*"}
        data = json.dumps(payload).encode() if payload is not None else None
        if data is not None:
            headers["Content-Type"] = "application/json"
        started = time.perf_counter()
        with opener.open(urllib.request.Request(base + path, headers=headers, data=data), timeout=60) as response:
            content_type = response.headers.get("Content-Type", "")
            if read_json:
                if "json" not in content_type:
                    raise ValueError("Expected JSON; check GuideVault URL and authentication")
                raw = response.read()
                size = len(raw)
                result = json.loads(raw)
                digest = None
            else:
                if not content_type.startswith("image/"):
                    raise ValueError("Expected a reader image response")
                digest_hash = hashlib.sha256()
                size = 0
                while True:
                    chunk = response.read(128 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    digest_hash.update(chunk)
                result = None
                digest = digest_hash.hexdigest()
        ms = (time.perf_counter() - started) * 1000
        return {"ms": round(ms, 2), "bytes": size, "sha256": digest}, result

    _, auth = request("/api/auth/status", True)
    if auth.get("configured") and not auth.get("authenticated"):
        if url.scheme == "http" and url.hostname not in ("localhost", "127.0.0.1", "::1") and not args.allow_http:
            parser.error("Use HTTPS or explicitly pass --allow-http for a trusted LAN service")
        username = args.username or input("GuideVault username: ")
        _, logged_in = request("/api/auth/login", True, {"identity": username, "password": getpass.getpass()})
        if not logged_in.get("authenticated"):
            raise RuntimeError("Authentication failed")
    _, health = request("/api/health", True)
    _, before = request("/api/system/performance", True)
    results = {}

    def measure(name, path, json_response=True, count=None):
        rows = []
        result = None
        for _ in range(args.samples if count is None else count):
            row, result = request(path, json_response)
            rows.append(row)
        values = [row["ms"] for row in rows]
        summary = {"first_ms": values[0], "median_ms": round(statistics.median(values), 2),
                   "max_ms": max(values), "samples": rows}
        results[name] = summary
        print(f"{name:24} first={values[0]:8.2f} ms  median={summary['median_ms']:8.2f} ms")
        return result

    measure("library_initial", "/api/library/initial?limit=100")
    data = measure("library_page_1", "/api/library/page?page=1&pageSize=100")
    measure("library_page_2", "/api/library/page?page=2&pageSize=100")
    measure("library_search", "/api/library/page?page=1&pageSize=100&q=" + urllib.parse.quote(args.query, safe=""))
    item_id = args.item_id
    if not item_id:
        item = next((i for i in data.get("items", []) if str(i.get("format", "")).upper() in ("CBZ", "CBR")), None)
        if item:
            item_id = item.get("id")
    if item_id:
        manifest = measure("reader_manifest", "/api/items/" + urllib.parse.quote(item_id, safe="") + "/pages")
        pages = manifest.get("pages", [])
        for i, page in enumerate(pages[:3]):
            path = page.get("imageUrl", "")
            if not path.startswith("/api/items/") or path.startswith("//"):
                raise ValueError("Unexpected page URL")
            measure(f"reader_page_{i+1}", path, False)
    else:
        print("No CBZ/CBR on first library page; rerun with --item-id to benchmark reader images.")
    _, after = request("/api/system/performance", True)

    def memory(perf):
        archive = perf.get("archive", {})
        return {"working_set_bytes": perf.get("process", {}).get("workingSetBytes"),
                "managed_memory_bytes": perf.get("dotnet", {}).get("totalManagedMemoryBytes"),
                "reader_page_cache": archive.get("readerPageCache")}

    report = {"captured_at": datetime.now(timezone.utc).isoformat(), "version": health.get("version"),
              "indexed_items": before.get("library", {}).get("cachedItemCount"), "item_id": item_id,
              "query": args.query, "samples": args.samples, "memory_before": memory(before),
              "memory_after": memory(after), "measurements": results,
              "notes": "First observed request is not guaranteed cold. All samples use HTTP without browser caching; compare the same item and server conditions."}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved: {args.output}")


if __name__ == "__main__":
    main()

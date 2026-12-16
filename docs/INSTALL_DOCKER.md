# Docker install and update guide

Guidevault runs as a self-hosted Docker container on port **5478**.

## Simple install

Create a working folder and the default library folder:

```powershell
mkdir guidevault
cd guidevault
mkdir guidevault-data
mkdir guidevault-data\library
```

Create `compose.yaml`:

```yaml
services:
  guidevault:
    image: ghcr.io/shredder5262/guidevault:latest
    container_name: guidevault
    restart: unless-stopped
    ports:
      - "5478:5478"
    volumes:
      - "./guidevault-data:/data"
```

Start:

```powershell
docker compose up -d
```

Open:

```text
http://localhost:5478
```

Place library files in:

```text
./guidevault-data/library
```

Inside Guidevault, scan:

```text
/data/library
```

No environment variables are needed for the standard install. The Docker image defaults to:

```text
Port: 5478
App data: /data
Default library: /data/library
```

## Use an existing library folder

Use this layout when your collection already lives somewhere else:

```yaml
services:
  guidevault:
    image: ghcr.io/shredder5262/guidevault:latest
    container_name: guidevault
    restart: unless-stopped
    ports:
      - "5478:5478"
    volumes:
      - "./guidevault-data:/data"
      - "C:/Path/To/Library:/data/library:ro"
```

Inside Guidevault, scan:

```text
/data/library
```

Replace `C:/Path/To/Library` with your own host path (for example, `/srv/guidevault/library` on Linux). The `:ro` means the library is mounted read-only. Guidevault still stores its own settings, cache, profiles, OPDS keys, and metadata in `./guidevault-data`. File organization, write-back and format conversion require a writable library mount and appropriate permissions.

## Update

```powershell
docker compose pull
docker compose up -d
```

## Logs

```powershell
docker logs -f guidevault
```

## Backup

Back up the persistent data folder:

```text
./guidevault-data
```

This folder contains app settings, generated cache, metadata, profiles, OPDS keys, and other persistent Guidevault data.

## Verify PDF conversion tools

The published image includes Poppler. To verify that the rasterizer is available in the running container:

```powershell
docker exec guidevault sh -lc "command -v pdftoppm; pdftoppm -v; command -v pdftocairo; pdftocairo -v"
```

### LaunchBox connector authentication (Issue #21, Phase 2B)

DreamPause's authenticated literature API and credential-based browser-login link
are unchanged. The Windows LaunchBox connector is a separate client: its binary
must be tested before turning on strict ingress. The server intentionally defaults
to temporary compatibility mode.

| Environment variable | Behavior |
| --- | --- |
| `GUIDEVAULT_REQUIRE_AUTHENTICATED_LAUNCHBOX_INGRESS=0` or omitted | Existing cookie-less POST sync/open requests remain compatible. Authenticated callers are subject to account permissions and item visibility; invalid supplied sessions are rejected. |
| `GUIDEVAULT_REQUIRE_AUTHENTICATED_LAUNCHBOX_INGRESS=1` | Both POST sync and POST open require a valid GuideVault session. Sync requires admin; open requires Login and Read Only (or admin). Anonymous broadcasts are unavailable. |

Compatibility mode is **not a security boundary**: anonymous legacy open can
resolve item metadata and request the old global browser broadcast; anonymous
legacy sync can import a catalog if no direct XML source is configured. Direct
XML configuration still blocks legacy sync regardless of authentication. Keep
legacy ingress on a trusted network or block these two paths externally when
not needed. A supplied invalid/expired cookie never falls back to anonymous.
Authenticated open signals are visible only to the requesting account, subject
to current item access; an old anonymous broadcast is still global in compatibility mode.

Verification before enabling strict mode (use a disposable candidate and backup):

1. With the setting omitted, use the actual installed Windows LaunchBox connector
   to open a linked manual and strategy guide; test its active-browser broadcast
   if used. Verify catalog sync in a separate instance without a direct XML source
   if that legacy functionality is required. Verify DreamPause opens both types
   without a new sign-in prompt, including a confirmed match with differing titles.
2. Repeat on the candidate with strict mode enabled via the Compose service:
   `GUIDEVAULT_REQUIRE_AUTHENTICATED_LAUNCHBOX_INGRESS: "1"`.
   Recreate the container. Verify cookie-less sync/open receive HTTP 401, a
   read-only account cannot sync (403), authenticated open respects library/age
   restrictions, and DreamPause still opens directly.
3. Enable strict mode for normal use only if every required legacy connector
   operation passes, or after migrating those calls to authenticated endpoints.
   If a required connector operation fails, revert the setting to `"0"` and
   recreate the candidate container while the connector is migrated.

The authentication setting does not change the DreamPause client, data schema,
matching policy, reader session handoff, or application version.

After a normal local Release build, run the existing identity regression suite and
the isolated HTTP regression (Python 3, no third-party Python dependencies):

```powershell
dotnet run --project .\tests\GuideVault.IdentitySmoke -c Release
python .\tests\GuideVault.IdentitySmoke\launchbox_ingress_http_smoke.py
```

The HTTP test launches two temporary localhost instances, exercises compatibility
and strict mode, verifies session rejection and the one-time browser-login
exchange, and removes their test data. It is not a substitute for the actual
Windows connector verification above.

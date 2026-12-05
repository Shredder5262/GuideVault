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

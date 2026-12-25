# Release image checks

From the repository root, use Python 3.12+ and a Linux Docker daemon with Buildx, local loopback port forwarding and linux/amd64 support. The first build downloads the .NET and CPU vision dependencies. Set SixLaborsLicenseFile to an existing license path or use the existing SIXLABORS_LICENSE_B64 environment secret. Never commit a license. Run the following command.

    python -B .github/scripts/validate-docker-release.py

The script builds a local single-platform image with a random tag. It uses the default Buildx builder. It does not publish. The JSON report under artifacts/test-results/docker identifies the local image configuration ID and source revision. A local build includes working tree edits, so only the Actions checkout establishes an exact commit build.

Two sequential containers share one fresh Docker volume at /data and expose port 5478 on a random IPv4 loopback port. The image receives no data path overrides. Check the account, installation ID, PDF contents, item ID and bookmark after container replacement. No external data, OCR model weights or production mounts are needed. Check the packaged runtime, labels, frontend fingerprints and version. The file checks cover selected paths in the running filesystem, not all image layers.

Normal and exception exits remove disposable containers, volume and temporary image tag. Docker's layer cache and reports remain. Forced shutdown or a daemon failure can leave resources. Inspect docker ps -a and docker volume ls with --filter label=guidevault.validation before any manual cleanup. Do not prune shared Docker resources.

## Storage compatibility

If the persistence test fails, inspect the data root before rolling out a change. Older images may keep configuration in /app/data while /data holds only documents. Back up the active configuration and library before replacing an existing container. Never assume that mounting /data recovers a previous writable container layer. The optional installer switch --align-data-root changes the runtime image fallback to /data through Guidevault__DataRoot. Explicit GUIDEVAULT_DATA_PATH and GUIDEVAULT_DATA_ROOT settings retain precedence. This does not migrate existing data.

## Automation

Internal pull requests run the Docker check after the two existing CI jobs with contents read access. Forks do not receive the license. The publishing workflow calls CI for its own commit, then validates the local release image before registry login. A main push can also trigger the standalone CI workflow. Tag and candidate naming follow the existing version resolver. The temporary image is tagged and pushed by ID with Docker CLI. Pushes are sequential and cannot be rolled back atomically. The single-platform load and push path does not preserve Buildx registry attestations. No tag or deployment is needed to exercise the pull request check.

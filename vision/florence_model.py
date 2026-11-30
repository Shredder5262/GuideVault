"""Resolve the pinned Florence model to a real local snapshot directory."""
import os
from pathlib import Path

MODEL = "florence-community/Florence-2-base"
REVISION = "00921df"


def resolve_florence_snapshot(offline=None, cache=None):
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    if offline is None:
        offline = any(os.environ.get(k, "").lower() in ("1", "true", "yes", "on")
                      for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"))
    cache = Path(cache) if cache is not None else Path(os.environ.get("GUIDEVAULT_DATA", "/data")) / "vision-models" / "florence2"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        path = Path(snapshot_download(repo_id=MODEL, revision=REVISION,
                                      cache_dir=str(cache), local_files_only=offline,
                                      allow_patterns=["*.json", "*.txt", "*.safetensors", "*.model", "*.jinja"]))
    except LocalEntryNotFoundError as exc:
        # Older installs may have the commit snapshot but no ref for the short SHA.
        root = cache / ("models--" + MODEL.replace("/", "--")) / "snapshots"
        matches = [p for p in root.glob(REVISION + "*") if p.is_dir()
                   and len(p.name) == 40 and all(c in "0123456789abcdef" for c in p.name)] if offline else []
        if len(matches) != 1:
            raise RuntimeError("Florence-2 pinned snapshot unavailable. Run cover_ocr.py --prepare-florence once with network access; offline scans will not download weights.") from exc
        path = matches[0]
    if not path.is_dir() or not (path / "config.json").is_file() or not any(p.is_file() for p in path.glob("*.safetensors")):
        raise RuntimeError("Florence-2 snapshot is incomplete. Run cover_ocr.py --prepare-florence with network access.")
    return path.resolve()

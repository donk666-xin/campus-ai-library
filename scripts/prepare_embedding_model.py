"""Explicit administrator action; never called by HTTP requests or the worker."""

import argparse
import hashlib
import json
from pathlib import Path

from huggingface_hub import snapshot_download

REPOSITORY = "Qdrant/bge-small-zh-v1.5"
REVISION = "46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Prepare the pinned local Chinese embedding model"
    )
    parser.add_argument("--destination", default="models/bge-small-zh-v1.5")
    args = parser.parse_args()
    destination = Path(args.destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    snapshot_download(
        repo_id=REPOSITORY,
        revision=REVISION,
        local_dir=destination,
        allow_patterns=[
            "*.json",
            "*.txt",
            "model_optimized.onnx",
            "LICENSE*",
            "README.md",
        ],
        max_workers=2,
    )
    checksums = {}
    for path in sorted(destination.glob("*")):
        if path.is_file() and path.name != "manifest.json":
            with path.open("rb") as handle:
                checksums[path.name] = hashlib.file_digest(handle, "sha256").hexdigest()
    (destination / "manifest.json").write_text(
        json.dumps(
            {"repository": REPOSITORY, "revision": REVISION, "sha256": checksums},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Prepared pinned embedding assets: {destination}")


if __name__ == "__main__":
    main()

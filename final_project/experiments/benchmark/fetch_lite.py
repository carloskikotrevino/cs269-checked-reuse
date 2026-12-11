"""Inspect the public release pin, or explicitly acquire one verified shard for a custodian."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import urllib.request


def copy_verified(source, output, size, digest):
    checksum = hashlib.sha256()
    total = 0
    while block := source.read(1024 * 128):
        total += len(block)
        if total > size:
            raise ValueError("Response exceeds the pinned byte count")
        checksum.update(block)
        output.write(block)
    if total != size or checksum.hexdigest() != digest:
        raise ValueError("Release size or digest differs from the pin")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch-to", type=Path, metavar="NEW_FILE",
                        help="download the pinned full-row lite shard into an evaluator-only location")
    args = parser.parse_args()
    data = json.loads(Path(__file__).with_name("source_lock.json").read_text())["dataset"]
    url = f"https://huggingface.co/datasets/{data['id']}/resolve/{data['revision']}/{data['file']}"
    print(f"{data['id']} @ {data['revision']}\n{url}\n{data['bytes']} bytes; SHA-256 {data['sha256']}")
    if args.fetch_to is None:
        return
    target = args.fetch_to
    if target.exists():
        parser.error("Choose a new file or verify the existing file independently")
    if not target.parent.is_dir():
        parser.error("Create a separate evaluator-only destination directory first")
    # Keep partial data and grading fields out of the task-facing workspace.
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        scratch = Path(temp.name)
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                copy_verified(response, temp, data["bytes"], data["sha256"])
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            # Atomic create without clobber when two authorized invocations race.
            os.link(scratch, target)
        finally:
            temp.close()
            scratch.unlink(missing_ok=True)
    print("Verified the pinned evaluator shard.")


if __name__ == "__main__":
    main()

"""List the frozen raw-source catalogue, or fetch one explicitly selected file."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", metavar="SOURCE_ID", help="download this public archive file")
    parser.add_argument("--out", type=Path, help="new output file in an existing directory")
    args = parser.parse_args()
    catalogue = json.loads((ROOT / "datasets/archive_sources.json").read_text())
    if not args.fetch:
        for item in catalogue:
            print(item["id"],item["bytes"],item["sha256"])
        return
    sources = {r["id"]:r for r in catalogue}
    if args.fetch not in sources or not args.out or args.out.exists():
        parser.error("choose a listed ID and a new --out filename")
    src = sources[args.fetch]
    checksum = hashlib.sha256()
    size = 0
    with tempfile.TemporaryFile() as staged, urlopen(src["url"],timeout=40) as response:
        while chunk := response.read(1 << 18):
            size += len(chunk)
            if size > src["bytes"]:
                raise ValueError("Download exceeds the frozen file size")
            staged.write(chunk)
            checksum.update(chunk)
        if size != src["bytes"] or checksum.hexdigest() != src["sha256"]:
            raise ValueError("Source differs from the pinned artifact")
        staged.seek(0)
        with args.out.open("xb") as output:
            while chunk := staged.read(1 << 18):
                output.write(chunk)
    print("Verified",src["id"],size,"bytes")
if __name__ == "__main__":main()

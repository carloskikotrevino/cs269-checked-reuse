"""Verify the portable handoff offline. Extra locally generated run files are allowed."""
import argparse
import csv
import hashlib
import json
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]

def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def verified_path(name):
    path = PurePosixPath(name)
    if not path.parts or path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError("Unsafe manifest path")
    target = ROOT.joinpath(*path.parts)
    if target.resolve() != target or not target.is_file():
        raise ValueError("Missing or redirected file: "+name)
    return target

def main():
    with (ROOT/"manifest/SHA256.tsv").open(newline="",encoding="utf-8") as stream:
        inventory=list(csv.DictReader(stream,delimiter="\t"))
    if len({r["file"] for r in inventory}) != len(inventory):
        raise ValueError("Duplicate path in manifest")
    for r in inventory:
        p=verified_path(r["file"])
        if p.stat().st_size!=int(r["bytes"]) or file_hash(p)!=r["sha256"]:
            raise ValueError("Packaged content differs: "+r["file"])
    source=json.loads((ROOT/"manifest/historical.json").read_text())
    history=source["files"]
    for row in history:
        if file_hash(verified_path(row["file"]))!=row["sha256"]:
            raise ValueError("Original historical content differs: "+row["file"])
    for row in source.get("portable_projections", []):
        if file_hash(verified_path(row["file"]))!=row["portable_sha256"]:
            raise ValueError("Portable projection differs: "+row["file"])
    print(f"Verified {len(inventory)} handoff payloads and {len(history)} frozen historical artifacts.")
if __name__=="__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    main()

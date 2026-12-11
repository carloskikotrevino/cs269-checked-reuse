"""Content-addressed artifacts, using the exact hashing convention of the paired data contract."""
from hashlib import sha256
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[3]
PILOT = Path(__file__).resolve().parents[2]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))
from paired.model import bytes_of, digest, jsonl_read, jsonl_write, read_blob, save_blob  # noqa: E402,F401


def text_sha256(text):
    return sha256(text.encode("utf-8")).hexdigest()


def file_sha256(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def tree_digest(files):
    """Digest of a path -> text mapping. Equal trees have equal digests on every host."""
    return digest({path: text_sha256(text) for path, text in sorted(files.items())})


def candidate_blob(base_tree, patch):
    return {"format": "unified-diff/1", "base_tree_sha256": base_tree, "patch": patch}

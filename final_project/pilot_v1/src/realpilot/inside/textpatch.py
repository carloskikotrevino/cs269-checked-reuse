"""Strict unified diffs between two small text trees. Standard library only.

A candidate is always a complete patch against the frozen base tree, the same shape as a
SWE-bench ``model_patch``. ``apply_patch`` is deliberately strict: every context and removed
line must match at the stated position. A patch that does not apply is an invalid output.
"""
import difflib
import re

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


class PatchError(ValueError):
    pass


def safe_path(path):
    parts = path.split("/")
    if not path or path.startswith("/") or "\\" in path or any(p in ("", ".", "..") for p in parts):
        raise PatchError("Unsafe path in patch: " + repr(path))
    return path


def make_patch(old_files, new_files):
    """Unified diff of every changed file. Files must end with a newline."""
    chunks = []
    for path in sorted(set(old_files) | set(new_files)):
        old, new = old_files.get(path), new_files.get(path)
        if old == new:
            continue
        if old is None or new is None:
            raise PatchError("Creating or deleting files is outside this pilot: " + path)
        for text in (old, new):
            if text and not text.endswith("\n"):
                raise PatchError("Tree files must end with a newline: " + path)
        diff = difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                    "a/" + path, "b/" + path, n=3)
        chunks.append("".join(diff))
    return "".join(chunks)


def apply_patch(files, patch, editable=None):
    """Return a new tree with ``patch`` applied. Raise PatchError on any mismatch."""
    if not isinstance(patch, str):
        raise PatchError("Patch must be text")
    result = dict(files)
    lines = patch.splitlines(keepends=True)
    i = 0
    seen = set()
    while i < len(lines):
        if not lines[i].startswith("--- "):
            raise PatchError("Expected a file header at patch line %d" % (i + 1))
        if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
            raise PatchError("Missing +++ header")
        old_name = lines[i][4:].strip()
        new_name = lines[i + 1][4:].strip()
        if not old_name.startswith("a/") or not new_name.startswith("b/") or old_name[2:] != new_name[2:]:
            raise PatchError("Only in-place edits of existing files are accepted")
        path = safe_path(old_name[2:])
        if path in seen:
            raise PatchError("File appears twice in patch: " + path)
        seen.add(path)
        if path not in files:
            raise PatchError("Patch targets a file outside the public tree: " + path)
        if editable is not None and path not in editable:
            raise PatchError("Patch edits a file outside the allowed scope: " + path)
        source = files[path].splitlines(keepends=True)
        output = []
        cursor = 0
        i += 2
        hunks = 0
        while i < len(lines) and lines[i].startswith("@@"):
            match = HUNK.match(lines[i])
            if not match:
                raise PatchError("Malformed hunk header")
            start = int(match.group(1))
            old_count = int(match.group(2) or "1")
            new_count = int(match.group(4) or "1")
            position = start - 1 if old_count else start
            if position < cursor or position > len(source):
                raise PatchError("Hunk out of order or out of range")
            output.extend(source[cursor:position])
            cursor = position
            i += 1
            used_old = used_new = 0
            while i < len(lines) and (used_old < old_count or used_new < new_count):
                tag, body = lines[i][:1], lines[i][1:]
                if tag == " ":
                    if cursor >= len(source) or source[cursor] != body:
                        raise PatchError("Context mismatch in " + path)
                    output.append(body); cursor += 1; used_old += 1; used_new += 1
                elif tag == "-":
                    if cursor >= len(source) or source[cursor] != body:
                        raise PatchError("Removed line mismatch in " + path)
                    cursor += 1; used_old += 1
                elif tag == "+":
                    output.append(body); used_new += 1
                else:
                    raise PatchError("Unexpected line inside hunk")
                i += 1
            if used_old != old_count or used_new != new_count:
                raise PatchError("Truncated hunk in " + path)
            hunks += 1
        if not hunks:
            raise PatchError("File header without hunks")
        output.extend(source[cursor:])
        result[path] = "".join(output)
    return result


def changed_paths(patch):
    return [safe_path(line[6:].strip()) for line in patch.splitlines() if line.startswith("+++ b/")]

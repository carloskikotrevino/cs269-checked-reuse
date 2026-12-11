"""Shared, public-only types and the executable arithmetic rule language for the fixture."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path


def bytes_of(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(value):
    return sha256(bytes_of(value)).hexdigest()


def save_blob(root, kind, value):
    key = digest(value)
    target = root / "artifacts" / kind / (key + ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.read_bytes() != bytes_of(value):
        raise ValueError("Artifact digest collision")
    if not target.exists():
        target.write_bytes(bytes_of(value))
    return key


def read_blob(root, kind, key):
    if len(key) != 64 or any(ch not in "0123456789abcdef" for ch in key):
        raise ValueError("Malformed artifact ID")
    data = (root / "artifacts" / kind / (key + ".json")).read_bytes()
    if sha256(data).hexdigest() != key:
        raise ValueError("Changed artifact")
    return json.loads(data)


def jsonl_write(root, name, rows):
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        for row in rows:
            stream.write(bytes_of(row))


def jsonl_read(root, name):
    return [json.loads(line) for line in (Path(root) / name).read_bytes().splitlines()]


@dataclass
class CostRecord:
    units: int = 0
    calls: int = 0
    mock_solver_runs: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    computed_usd: float = 0.0
    test_seconds: float = 0.0
    cpu_seconds: float = 0.0
    wall_seconds: float = 0.0
    restoration_seconds: float = 0.0
    solver_units: int = 0
    verification_units: int = 0
    restoration_units: int = 0
    repeated_units: int = 0
    provider_usage: dict | None = None

    def record(self):
        return asdict(self)


@dataclass(frozen=True)
class Task:
    task_id: str
    repository_id: str
    problem_family: str
    issue: str
    base_revision: str
    public_input: int
    public_expected: int
    diagnostic_input: int
    diagnostic_expected: int

    def state(self):
        return {"task": asdict(self), "files": {"rules.json": None}, "public_history": []}


@dataclass(frozen=True)
class Budget:
    ceiling: int

    def admits(self, paid, reservation):
        if min(paid, reservation) < 0:
            raise ValueError("Negative work")
        return paid + reservation <= self.ceiling


OPS = {
    "identity": lambda n: n, "negate": lambda n: -n,
    "double": lambda n: 2 * n, "negative_double": lambda n: -2 * n,
    "zero": lambda n: 0, "one": lambda n: 1,
}
SIGNS = ("negative", "zero", "positive")


def sign(value):
    return "negative" if value < 0 else "positive" if value > 0 else "zero"


def evaluate_rules(rules, value):
    if not isinstance(rules, dict) or set(rules) != set(SIGNS) or any(
        name not in OPS for name in rules.values()
    ):
        raise ValueError("Invalid toy rule candidate")
    return OPS[rules[sign(value)]](value)

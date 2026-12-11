"""Shared execute_stage callback. Kiko owns checks and recovery, not this module."""
from dataclasses import asdict, dataclass, field
import hashlib
import json
from typing import Any, Protocol


def artifact_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()


@dataclass
class ExecutionResult:
    artifact: Any
    status: str
    method: str
    artifact_hash: str | None
    elapsed_seconds: float
    cpu_seconds: float
    row_operations: int
    invocation_records: list[dict] = field(default_factory=list)
    usage_provenance: str = "ordinary_python_no_model_usage"
    error: str | None = None

    def to_dict(self):
        return asdict(self)


class ExecuteStage(Protocol):
    def __call__(self, stage: int, artifact: Any, *, method: str,
                 root: dict) -> ExecutionResult: ...

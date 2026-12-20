"""Shared data types for project imports and test runner reports."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import uuid4


class Category(str, Enum):
    UNIT = "unit"
    INTEGRATION = "integration"
    ACCESSIBILITY = "accessibility"
    E2E = "e2e"


class Status(str, Enum):
    NOT_CONFIGURED = "not_configured"
    UNAVAILABLE = "unavailable"
    FAILED = "failed"
    MEASURED = "measured"


class RunKind(str, Enum):
    BASELINE = "baseline"
    DEMO = "demo"


@dataclass(frozen=True)
class Coverage:
    lines: float | None = None
    branches: float | None = None
    functions: float | None = None
    statements: float | None = None

    def __post_init__(self) -> None:
        for key, value in asdict(self).items():
            if value is not None and (not 0 <= value <= 100):
                raise ValueError(f"{key} coverage must be between 0 and 100")


@dataclass(frozen=True)
class TestCounts:
    total: int | None = None
    passed: int | None = None
    failed: int | None = None
    skipped: int | None = None


@dataclass(frozen=True)
class AccessibilityResult:
    checks: int | None = None
    passed: int | None = None
    failed: int | None = None
    violations_by_severity: dict[str, int] | None = None


@dataclass(frozen=True)
class CategoryResult:
    category: Category
    adapter: str
    status: Status
    message: str = ""
    duration_seconds: float | None = None
    coverage: Coverage | None = None
    tests: TestCounts | None = None
    accessibility: AccessibilityResult | None = None
    failures: tuple[str, ...] = ()
    artifacts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    source: str
    ref: str
    checkout: str
    commit: str | None
    created_at: str


@dataclass(frozen=True)
class Run:
    id: str
    project_id: str
    kind: RunKind
    status: Status
    baseline_commit: str | None
    candidate_commit: str | None
    created_at: str
    finished_at: str | None
    results: tuple[CategoryResult, ...] = field(default_factory=tuple)
    artifact: str | None = None


def new_id() -> str:
    return uuid4().hex


def now() -> str:
    return datetime.now(timezone.utc).isoformat()

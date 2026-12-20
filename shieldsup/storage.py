"""SQLite metadata and on-disk run reports."""

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from enum import Enum
from pathlib import Path
from typing import Iterator

from shieldsup.models import AccessibilityResult, Category, CategoryResult, Coverage, Project, Run, RunKind, Status, TestCounts


def _json(value: object) -> str:
    def encode(item: object) -> str:
        if isinstance(item, Enum):
            return item.value
        raise TypeError(f"Cannot serialize {type(item).__name__}")

    return json.dumps(value, default=encode, indent=2)


def _result(value: dict) -> CategoryResult:
    coverage = value["coverage"]
    tests = value["tests"]
    accessibility = value["accessibility"]
    return CategoryResult(
        Category(value["category"]), value["adapter"], Status(value["status"]), value["message"],
        value["duration_seconds"], Coverage(**coverage) if coverage is not None else None,
        TestCounts(**tests) if tests is not None else None,
        AccessibilityResult(**accessibility) if accessibility is not None else None,
        tuple(value["failures"]), tuple(value["artifacts"]),
    )


class Storage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.workspaces = self.root / "workspaces"
        self.artifacts = self.root / "artifacts"
        self.workspaces.mkdir(exist_ok=True)
        self.artifacts.mkdir(exist_ok=True)
        self.database = self.root / "shieldsup.sqlite3"
        with self._connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, source TEXT NOT NULL, ref TEXT NOT NULL,
                    checkout TEXT NOT NULL, commit_hash TEXT, created_at TEXT NOT NULL,
                    UNIQUE(source, ref)
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                    kind TEXT NOT NULL, status TEXT NOT NULL, baseline_commit TEXT, candidate_commit TEXT,
                    created_at TEXT NOT NULL, finished_at TEXT, artifact TEXT
                );
                CREATE INDEX IF NOT EXISTS runs_project ON runs(project_id, created_at);
            """)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def add_project(self, project: Project) -> None:
        with self._connect() as connection:
            connection.execute("INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?, ?)", (
                project.id, project.name, project.source, project.ref, project.checkout,
                project.commit, project.created_at,
            ))

    def find_project(self, source: str, ref: str) -> Project | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM projects WHERE source = ? AND ref = ?", (source, ref)).fetchone()
        return self._project(row) if row is not None else None

    def update_project_commit(self, project_id: str, commit: str) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE projects SET commit_hash = ? WHERE id = ?", (commit, project_id))

    @staticmethod
    def _project(row: sqlite3.Row) -> Project:
        return Project(row["id"], row["name"], row["source"], row["ref"], row["checkout"],
                       row["commit_hash"], row["created_at"])

    def projects(self) -> list[Project]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM projects ORDER BY created_at DESC, name").fetchall()
        return [self._project(row) for row in rows]

    def project(self, project_id: str) -> Project | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return self._project(row) if row is not None else None

    def add_run(self, run: Run) -> None:
        with self._connect() as connection:
            connection.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                run.id, run.project_id, run.kind.value, run.status.value, run.baseline_commit,
                run.candidate_commit, run.created_at, run.finished_at, run.artifact,
            ))

    def save_report(self, run: Run) -> str:
        filename = f"{run.id}.json"
        path = self.artifacts / filename
        payload = asdict(run)
        payload["artifact"] = filename
        path.write_text(_json(payload), encoding="utf-8")
        return filename

    def report(self, filename: str) -> str:
        if Path(filename).name != filename:
            raise ValueError("Invalid report filename.")
        return (self.artifacts / filename).read_text(encoding="utf-8")

    def artifact(self, filename: str) -> bytes:
        path = Path(filename)
        if path.is_absolute() or len(path.parts) != 2 or ".." in path.parts:
            raise ValueError("Invalid artifact filename.")
        return (self.artifacts / path).read_bytes()

    def runs(self, project_id: str) -> list[Run]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM runs WHERE project_id = ? ORDER BY created_at DESC",
                                      (project_id,)).fetchall()
        runs = []
        for row in rows:
            payload = json.loads(self.report(row["artifact"])) if row["artifact"] else {}
            runs.append(Run(row["id"], row["project_id"], RunKind(row["kind"]), Status(row["status"]),
                            row["baseline_commit"], row["candidate_commit"], row["created_at"],
                            row["finished_at"], tuple(_result(item) for item in payload.get("results", [])),
                            row["artifact"]))
        return runs

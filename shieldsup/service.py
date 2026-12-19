"""Project import, configuration inspection, and run history orchestration."""

import os
import sqlite3
from dataclasses import replace
from pathlib import Path

from shieldsup.adapters import adapters
from shieldsup.git import ProjectError, checkout_source, commit, normalize_source, remove_checkout, validate_ref
from shieldsup.models import CategoryResult, Project, Run, RunKind, Status, new_id, now
from shieldsup.storage import Storage


def default_data_dir() -> Path:
    return Path(os.environ.get("SHIELDSUP_DATA_DIR", str(Path.home() / ".shieldsup")))


class Service:
    def __init__(self, root: Path):
        self.storage = Storage(root)

    def import_project(self, value: str, ref: str = "") -> Project:
        source = normalize_source(value)
        ref = validate_ref(ref)
        existing = self.storage.find_project(source.value, ref)
        if existing:
            return existing
        if source.kind == "local" and (Path(source.value) == self.storage.root
                                       or Path(source.value) in self.storage.root.parents):
            raise ProjectError("The shieldsup data directory cannot be inside the imported checkout.")
        project_id = new_id()
        target = self.storage.workspaces / project_id
        checkout, baseline = checkout_source(source, ref, target)
        project = Project(project_id, source.name, source.value, ref, str(checkout), baseline, now())
        try:
            self.storage.add_project(project)
        except (sqlite3.Error, OSError):
            remove_checkout(target)
            raise
        return project

    def projects(self) -> list[Project]:
        return self.storage.projects()

    def runs(self, project_id: str) -> list[Run]:
        return self.storage.runs(project_id)

    def report(self, filename: str) -> str:
        return self.storage.report(filename)

    def run(self, project_id: str, kind: RunKind = RunKind.BASELINE) -> Run:
        project = self.storage.project(project_id)
        if project is None:
            raise ProjectError("Project not found.")
        run = Run(new_id(), project.id, kind, Status.UNAVAILABLE, project.commit, None, now(), None)
        checkout = Path(project.checkout)
        if not checkout.is_dir():
            raise ProjectError(f"Project checkout is no longer available: {checkout}")
        if kind == RunKind.BASELINE and checkout == Path(project.source):
            try:
                current_commit = commit(checkout)
            except ProjectError as error:
                raise ProjectError(f"Cannot inspect the project baseline: {error}") from error
            if current_commit != project.commit:
                raise ProjectError("The original checkout has changed since import. Re-import it to capture a new baseline.")
        results = []
        for adapter in adapters(kind == RunKind.DEMO):
            try:
                configuration = adapter.detect(checkout)
            except (OSError, ValueError) as error:
                results.append(CategoryResult(adapter.category, adapter.name, Status.FAILED,
                                               f"Cannot inspect runner configuration: {error}"))
                continue
            results.append(adapter.run(checkout, configuration))
        failures = any(result.status == Status.FAILED or result.failures or
                       (result.tests is not None and result.tests.failed) or
                       (result.accessibility is not None and result.accessibility.failed) for result in results)
        status = Status.FAILED if failures else (
            Status.MEASURED if any(result.status == Status.MEASURED for result in results) else
            Status.UNAVAILABLE if any(result.status == Status.UNAVAILABLE for result in results) else
            Status.NOT_CONFIGURED)
        run = replace(run, status=status, finished_at=now(), results=tuple(results))
        artifact = self.storage.save_report(run)
        run = replace(run, artifact=artifact)
        self.storage.add_run(run)
        return run

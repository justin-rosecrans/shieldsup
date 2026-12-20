"""Project import, configuration inspection, and run history orchestration."""

import os
import sqlite3
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from shieldsup.adapters import adapters
from shieldsup.git import (ProjectError, checkout_source, commit, is_git_url, normalize_source,
                            refresh_checkout, remove_checkout, validate_ref)
from shieldsup.models import CategoryResult, Project, Run, RunKind, Status, new_id, now
from shieldsup.runners import install_command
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
            return self.refresh_project(existing.id) if source.kind == "url" else existing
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

    def refresh_project(self, project_id: str) -> Project:
        project = self.storage.project(project_id)
        if project is None:
            raise ProjectError("Project not found.")
        if (not Path(project.checkout).is_relative_to(self.storage.workspaces)
                or not is_git_url(project.source)):
            raise ProjectError("Only managed Git URL checkouts can be refreshed.")
        baseline = refresh_checkout(Path(project.checkout), project.ref)
        if baseline != project.commit:
            self.storage.update_project_commit(project.id, baseline)
        return replace(project, commit=baseline)

    def projects(self) -> list[Project]:
        return self.storage.projects()

    def runs(self, project_id: str) -> list[Run]:
        return self.storage.runs(project_id)

    def report(self, filename: str) -> str:
        return self.storage.report(filename)

    def install_dependencies(self, project_id: str) -> str:
        project = self.storage.project(project_id)
        if project is None:
            raise ProjectError("Project not found.")
        checkout = Path(project.checkout)
        if not checkout.is_dir():
            raise ProjectError(f"Project checkout is no longer available: {checkout}")
        if not checkout.is_relative_to(self.storage.workspaces):
            raise ProjectError("Run the install command in the original local checkout; shieldsup will not modify it.")
        if not (checkout / "package.json").is_file():
            raise ProjectError("No package.json was found in the managed checkout.")
        command = install_command(checkout)
        executable = shutil.which(command[0])
        if not executable:
            raise ProjectError(f"Cannot start {command[0]}. Install Node.js and the project's package manager, then retry.")
        try:
            process = subprocess.run([executable, *command[1:]], cwd=checkout, capture_output=True,
                                     text=True, timeout=300, check=False)
        except subprocess.TimeoutExpired as error:
            raise ProjectError(f"Dependency installation timed out after 300 seconds ({' '.join(command)}).") from error
        except OSError as error:
            raise ProjectError(f"Cannot install project dependencies: {error}") from error
        if process.returncode:
            detail = (process.stderr or process.stdout).strip()
            raise ProjectError(f"{' '.join(command)} exited with status {process.returncode}."
                               + (f"\n{detail[-4000:]}" if detail else ""))
        return f"Installed project dependencies with `{' '.join(command)}`. Run baseline inspection again."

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
            results.append(adapter.run(checkout, configuration, self.storage.artifacts / run.id))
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

import json
import subprocess
from pathlib import Path

import pytest

from shieldsup.adapters import _configuration
from shieldsup.git import ProjectError, normalize_source
from shieldsup.models import Category, Coverage, RunKind, Status
from shieldsup.service import Service


def git(path: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    path = tmp_path / "fixture"
    path.mkdir()
    git(path, "init", "-b", "main")
    git(path, "config", "user.email", "fixture@example.test")
    git(path, "config", "user.name", "Fixture")
    (path / "package.json").write_text(json.dumps({
        "scripts": {"test:unit": "vitest run --project unit",
                    "test:integration": "vitest run --project integration",
                    "test:e2e": "playwright test"},
        "devDependencies": {"vitest": "1", "@playwright/test": "1"},
    }), encoding="utf-8")
    git(path, "add", ".")
    git(path, "commit", "-m", "Initial fixture")
    return path


def test_import_local_and_persist_runs(tmp_path: Path, repository: Path) -> None:
    service = Service(tmp_path / "data")
    project = service.import_project(str(repository))
    assert project.commit == git(repository, "rev-parse", "HEAD")
    assert project.checkout == str(repository)
    assert service.import_project(str(repository)).id == project.id
    assert Service(tmp_path / "data").projects() == [project]
    run = service.run(project.id)
    assert run.status == Status.UNAVAILABLE
    assert [item.status for item in run.results] == [Status.UNAVAILABLE] * 4
    assert all(item.coverage is None for item in run.results)
    assert service.runs(project.id) == [run]
    report = json.loads(service.report(run.artifact))
    assert report["baseline_commit"] == project.commit
    assert report["results"][0]["coverage"] is None
    assert report["results"][0]["category"] == "unit"
    assert git(repository, "status", "--porcelain") == ""


def test_import_git_url_and_branch_in_managed_checkout(tmp_path: Path, repository: Path) -> None:
    service = Service(tmp_path / "data")
    initial = git(repository, "rev-parse", "HEAD")
    git(repository, "checkout", "-b", "feature")
    (repository / "feature.txt").write_text("feature", encoding="utf-8")
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Feature")
    feature = git(repository, "rev-parse", "HEAD")
    git(repository, "checkout", "main")
    project = service.import_project(repository.as_uri(), "feature")
    assert project.commit == feature != initial
    checkout = Path(project.checkout)
    assert checkout != repository
    assert checkout.is_relative_to(service.storage.workspaces)
    assert git(checkout, "rev-parse", "HEAD") == feature
    assert (checkout / "feature.txt").is_file()
    assert not (repository / "feature.txt").exists()
    assert service.run(project.id).baseline_commit == feature


def test_install_dependencies_only_in_managed_checkout(tmp_path: Path, repository: Path, monkeypatch) -> None:
    service = Service(tmp_path / "data")
    project = service.import_project(repository.as_uri())
    local = service.import_project(str(repository))
    calls = []
    monkeypatch.setattr("shieldsup.service.shutil.which", lambda command: command)
    monkeypatch.setattr("shieldsup.service.subprocess.run", lambda command, **kwargs:
                        calls.append((command, kwargs)) or subprocess.CompletedProcess(command, 0, "", ""))
    assert "npm install" in service.install_dependencies(project.id)
    assert calls[0][0] == ["npm", "install"]
    assert calls[0][1]["cwd"] == Path(project.checkout)
    with pytest.raises(ProjectError, match="will not modify"):
        service.install_dependencies(local.id)
    assert len(calls) == 1


def test_local_ref_checkout_does_not_modify_original(tmp_path: Path, repository: Path) -> None:
    service = Service(tmp_path / "data")
    initial = git(repository, "rev-parse", "HEAD")
    git(repository, "checkout", "-b", "feature")
    (repository / "feature.txt").write_text("feature", encoding="utf-8")
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Feature")
    feature = git(repository, "rev-parse", "HEAD")
    git(repository, "checkout", "main")
    project = service.import_project(str(repository), "feature")
    assert project.commit == feature != initial
    assert git(repository, "rev-parse", "HEAD") == initial
    assert git(Path(project.checkout), "rev-parse", "HEAD") == feature


def test_invalid_sources_and_refs_are_clear(tmp_path: Path, repository: Path) -> None:
    service = Service(tmp_path / "data")
    for source in ("", "https://", "ftp://example.com/repo", "https://token:password@example.com/repo",
                   "https://example.com/repo?token=bad", "--bad", str(tmp_path / "missing")):
        with pytest.raises(ProjectError):
            service.import_project(source)
    with pytest.raises(ProjectError):
        service.import_project(str(repository), "--help")
    with pytest.raises(ProjectError):
        service.import_project(repository.as_uri(), "does-not-exist")
    assert list(service.storage.workspaces.iterdir()) == []
    assert service.projects() == []
    assert normalize_source("git@example.com:org/repo.git").name == "repo"


def test_non_git_and_missing_configuration_stay_distinct(tmp_path: Path) -> None:
    path = tmp_path / "plain"
    path.mkdir()
    service = Service(tmp_path / "data")
    project = service.import_project(str(path))
    assert project.commit is None
    run = service.run(project.id)
    assert run.status == Status.UNAVAILABLE
    assert [item.status for item in run.results] == [
        Status.NOT_CONFIGURED, Status.NOT_CONFIGURED, Status.UNAVAILABLE, Status.NOT_CONFIGURED]
    assert all(item.coverage is None for item in run.results)


def test_configuration_detects_separate_runners(tmp_path: Path, repository: Path) -> None:
    assert _configuration(repository, Category.UNIT).command == "vitest run --project unit"
    assert _configuration(repository, Category.INTEGRATION).command == "vitest run --project integration"
    assert _configuration(repository, Category.E2E).command == "playwright test"
    (repository / "vitest.config.ts").write_text("export default {}", encoding="utf-8")
    (repository / "vitest.integration.config.ts").write_text("export default {}", encoding="utf-8")
    (repository / "package.json").unlink()
    assert _configuration(repository, Category.UNIT).source == "vitest.config.ts"
    assert _configuration(repository, Category.INTEGRATION).source == "vitest.integration.config.ts"
    assert not _configuration(repository, Category.ACCESSIBILITY).configured


def test_invalid_configuration_does_not_imply_missing_coverage(tmp_path: Path) -> None:
    path = tmp_path / "fixture"
    path.mkdir()
    (path / "package.json").write_text("{invalid", encoding="utf-8")
    with pytest.raises(ValueError, match="package.json"):
        _configuration(path, Category.UNIT)
    service = Service(tmp_path / "data")
    project = service.import_project(str(path))
    run = service.run(project.id)
    assert run.status == Status.FAILED
    assert run.results[0].status == Status.FAILED
    assert run.results[0].coverage is None
    assert "package.json" in run.results[0].message


def test_demo_preserves_missing_metrics_and_failures(tmp_path: Path) -> None:
    path = tmp_path / "plain"
    path.mkdir()
    service = Service(tmp_path / "data")
    project = service.import_project(str(path))
    run = service.run(project.id, RunKind.DEMO)
    assert run.kind == RunKind.DEMO
    assert run.status == Status.FAILED
    assert run.results[0].coverage.lines == 75
    assert run.results[1].coverage.branches is None
    assert run.results[1].status == Status.FAILED
    assert run.results[1].failures
    assert run.results[2].accessibility.failed == 1
    assert run.results[2].coverage is None
    assert run.results[3].coverage is None
    assert service.runs(project.id)[0] == run


def test_original_checkout_changed_is_not_reported_as_baseline(tmp_path: Path, repository: Path) -> None:
    service = Service(tmp_path / "data")
    project = service.import_project(str(repository))
    (repository / "change.txt").write_text("change", encoding="utf-8")
    git(repository, "add", ".")
    git(repository, "commit", "-m", "Change")
    with pytest.raises(ProjectError, match="changed since import"):
        service.run(project.id)
    assert service.runs(project.id) == []


def test_missing_checkout_has_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "plain"
    path.mkdir()
    service = Service(tmp_path / "data")
    project = service.import_project(str(path))
    path.rmdir()
    with pytest.raises(ProjectError, match="no longer available"):
        service.run(project.id)


def test_coverage_keeps_zero_and_missing_distinct() -> None:
    assert Coverage(0, None).lines == 0
    assert Coverage(0, None).branches is None
    with pytest.raises(ValueError, match="between 0 and 100"):
        Coverage(101)

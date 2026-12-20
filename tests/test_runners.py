import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from shieldsup.adapters import PlannedAdapter
from shieldsup.models import Category, Status
from shieldsup.runners import _command, _coverage, _playwright, _vitest, install_command
from shieldsup.service import Service


def _manifest(path: Path, scripts: dict, dependencies: dict | None = None) -> None:
    (path / "package.json").write_text(json.dumps({
        "scripts": scripts, "devDependencies": dependencies or {},
    }), encoding="utf-8")


def _runner(path: Path, name: str, report: dict, coverage: dict | None = None) -> None:
    (path / f"{name}.cjs").write_text("""
const fs = require('node:fs');
const args = process.argv.slice(2);
const value = (prefix) => args.find(arg => arg.startsWith(prefix))?.slice(prefix.length);
if (process.env.PLAYWRIGHT_JSON_OUTPUT_FILE) {
  fs.writeFileSync(process.env.PLAYWRIGHT_JSON_OUTPUT_FILE, JSON.stringify(REPORT));
} else {
  if (REPORT !== null) {
    fs.writeFileSync(value('--outputFile='), JSON.stringify(REPORT));
  }
  const coverageIndex = args.indexOf('--coverage');
  const reporterIndex = args.findIndex(arg => arg.startsWith('--coverage.reporter='));
  if (coverageIndex >= 0 && coverageIndex < reporterIndex && COVERAGE !== null &&
      (!EXIT || args.includes('--coverage.reportOnFailure'))) {
    fs.writeFileSync(value('--coverage.reportsDirectory=') + '/coverage-summary.json', JSON.stringify(COVERAGE));
  }
}
fs.writeFileSync('runner-output.txt', 'only in isolated checkout');
console.log('runner log');
process.exitCode = EXIT;
""".replace("REPORT", json.dumps(report)).replace("COVERAGE", json.dumps(coverage))
       .replace("EXIT", "1" if name == "vitest-fail" else "0"), encoding="utf-8")


def test_vitest_counts_coverage_and_failures_are_independent() -> None:
    tests, failures = _vitest({"numTotalTests": 4, "numPassedTests": 2, "numFailedTests": 1,
                               "numPendingTests": 1, "numTodoTests": 0,
                               "testResults": [{"assertionResults": [{
                                   "status": "failed", "ancestorTitles": ["suite"], "title": "case",
                                   "failureMessages": ["assertion failed"],
                               }]}]})
    assert (tests.total, tests.passed, tests.failed, tests.skipped) == (4, 2, 1, 1)
    assert failures == ("suite > case: assertion failed",)


def test_vitest_coverage_uses_total_percentages_not_file_averages() -> None:
    coverage = _coverage({
        "total": {"lines": {"pct": 80.12, "covered": 100, "total": 123},
                  "branches": {"pct": 0}, "functions": {"pct": 100},
                  "statements": {"pct": 75.5}},
        "src/first.ts": {"lines": {"pct": 0}, "branches": {"pct": 100}},
        "src/second.ts": {"lines": {"pct": 100}, "branches": {"pct": 100}},
    })
    assert (coverage.lines, coverage.branches, coverage.functions, coverage.statements) == (80.12, 0, 100, 75.5)
    assert _coverage({"src/first.ts": {"lines": {"pct": 100}}}) is None
    assert _coverage({"total": {"lines": {"pct": 0}, "branches": {"covered": 2, "total": 3}}}).branches is None
    with pytest.raises(ValueError, match="Invalid lines coverage percentage"):
        _coverage({"total": {"lines": {"pct": 101}}})


def test_playwright_counts_nested_failures_and_flaky_retries() -> None:
    tests, failures = _playwright({
        "stats": {"expected": 2, "unexpected": 1, "flaky": 1, "skipped": 1},
        "suites": [{"title": "outer", "suites": [{"title": "inner", "specs": [{
            "title": "case", "tests": [{"results": [
                {"status": "failed", "errors": [{"message": "first attempt"}]},
                {"status": "failed", "errors": [{"message": "last attempt"}]},
            ]}],
        }, {"title": "flaky", "tests": [{"status": "flaky", "results": [
            {"status": "failed", "errors": [{"message": "ignored retry"}]}, {"status": "passed"},
        ]}]}]}]}],
    })
    assert (tests.total, tests.passed, tests.failed, tests.skipped) == (5, 3, 1, 1)
    assert failures == ("outer > inner > case: last attempt",)


@pytest.mark.skipif(not shutil.which("node") or not shutil.which("npm"), reason="Node and npm required")
def test_real_scripts_report_results_without_modifying_local_checkout(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "project"
    project.mkdir()
    temporary = tmp_path / "temporary with spaces"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    _manifest(project, {"test": "node vitest.cjs", "test:integration": "node vitest-fail.cjs",
                        "test:e2e": "node playwright.cjs"},
              {"@vitest/coverage-v8": "1"})
    _runner(project, "vitest", {"numTotalTests": 1, "numPassedTests": 1, "numFailedTests": 0,
                                "numPendingTests": 0, "numTodoTests": 0},
            {"total": {"lines": {"pct": 0}, "branches": {"pct": 75},
                        "functions": {"pct": 100}}, "src/example.ts": {"statements": {"pct": 90}}})
    _runner(project, "vitest-fail", {"numTotalTests": 1, "numPassedTests": 0, "numFailedTests": 1,
                              "numPendingTests": 0, "testResults": [{"assertionResults": [{
                                  "status": "failed", "title": "broken", "failureMessages": ["error"],
                              }]}]})
    _runner(project, "playwright", {"stats": {"expected": 1, "unexpected": 0, "flaky": 0, "skipped": 0}})
    service = Service(tmp_path / "data")
    imported = service.import_project(str(project))
    run = service.run(imported.id)
    assert run.status == Status.FAILED
    unit, integration, accessibility, e2e = run.results
    assert unit.status == Status.MEASURED
    assert unit.tests.passed == 1
    assert (unit.coverage.lines, unit.coverage.branches, unit.coverage.functions, unit.coverage.statements) == (0, 75, 100, None)
    assert integration.status == Status.FAILED
    assert integration.failures == ("broken: error",)
    assert integration.coverage is None
    assert accessibility.status == Status.UNAVAILABLE
    assert e2e.status == Status.MEASURED
    assert e2e.tests.passed == 1
    assert e2e.coverage is None
    assert not (project / "runner-output.txt").exists()
    assert service.storage.artifact(unit.artifacts[0])
    assert b"runner log" in service.storage.artifact(unit.artifacts[-1])
    assert service.runs(imported.id)[0] == run


@pytest.mark.skipif(not shutil.which("node") or not shutil.which("npm"), reason="Node and npm required")
def test_vitest_coverage_is_preserved_when_test_report_is_missing(tmp_path: Path) -> None:
    _manifest(tmp_path, {"test": "node vitest.cjs"}, {"@vitest/coverage-v8": "4.1.12"})
    _runner(tmp_path, "vitest", None, {"total": {"lines": {"pct": 82.75}, "branches": {"pct": 0},
                                                "functions": {"pct": 100}, "statements": {"pct": 75}}})
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    result = adapter.run(tmp_path, adapter.detect(tmp_path), tmp_path / "artifacts")
    assert result.status == Status.UNAVAILABLE
    assert result.tests is None
    assert (result.coverage.lines, result.coverage.branches, result.coverage.functions,
            result.coverage.statements) == (82.75, 0, 100, 75)
    assert "unit-coverage.json" in result.artifacts[0]


@pytest.mark.skipif(not shutil.which("node") or not shutil.which("npm"), reason="Node and npm required")
def test_vitest_requests_coverage_even_when_tests_fail(tmp_path: Path) -> None:
    _manifest(tmp_path, {"test": "node vitest-fail.cjs"}, {"@vitest/coverage-v8": "4.1.12"})
    _runner(tmp_path, "vitest-fail", {"numTotalTests": 1, "numFailedTests": 1, "testResults": [{
        "assertionResults": [{"status": "failed", "title": "broken", "failureMessages": ["error"]}],
    }]}, {"total": {"lines": {"pct": 60}, "branches": {"pct": 75},
                     "functions": {"pct": 80}, "statements": {"pct": 90}}})
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    result = adapter.run(tmp_path, adapter.detect(tmp_path))
    assert result.status == Status.FAILED
    assert result.tests.failed == 1
    assert result.failures == ("broken: error",)
    assert (result.coverage.lines, result.coverage.branches, result.coverage.functions,
            result.coverage.statements) == (60, 75, 80, 90)


@pytest.mark.skipif(not shutil.which("npm"), reason="npm required")
def test_missing_runner_is_unavailable_not_a_passing_baseline(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _manifest(project, {"test": "vitest run"})
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    result = adapter.run(project, adapter.detect(project))
    assert result.status == Status.UNAVAILABLE
    assert "dependencies" in result.message
    assert result.tests is None
    assert result.coverage is None


def test_declared_missing_dependency_is_identified_before_running(tmp_path: Path, monkeypatch) -> None:
    _manifest(tmp_path, {"test": "vitest run"}, {"vitest": "1"})
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail("runner must not start"))
    result = adapter.run(tmp_path, adapter.detect(tmp_path), tmp_path / "artifacts")
    assert result.status == Status.UNAVAILABLE
    assert "vitest" in result.message
    assert "npm ci" in result.message
    assert str(tmp_path) in result.message
    assert not result.failures
    assert (tmp_path / "artifacts" / "unit.log").is_file()
    assert install_command(tmp_path) == ["npm", "ci"]


def test_declared_runner_can_be_used_from_installed_dependencies(tmp_path: Path, monkeypatch) -> None:
    _manifest(tmp_path, {"test": "vitest run"}, {"vitest": "1"})
    package = tmp_path / "node_modules" / "vitest"
    package.mkdir(parents=True)
    (package / "package.json").write_text("{}", encoding="utf-8")
    (package / "marker.txt").write_text("dependency file", encoding="utf-8")
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    def run(command, **kwargs):
        copied = kwargs["cwd"] / "node_modules" / "vitest" / "marker.txt"
        assert copied.read_text(encoding="utf-8") == "dependency file"
        assert not copied.is_symlink()
        assert copied.resolve() != (package / "marker.txt").resolve()
        return subprocess.CompletedProcess(command, 0, "", "")
    monkeypatch.setattr(subprocess, "run", run)
    result = adapter.run(tmp_path, adapter.detect(tmp_path))
    assert "did not produce" in result.message


def test_runner_timeout_is_failed_and_preserves_log(tmp_path: Path, monkeypatch) -> None:
    _manifest(tmp_path, {"test": "vitest run"})
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: (_ for _ in ()).throw(
        subprocess.TimeoutExpired("vitest", 1, output=b"partial", stderr=b"error")))
    result = adapter.run(tmp_path, adapter.detect(tmp_path), tmp_path / "output")
    assert result.status == Status.FAILED
    assert "timed out" in result.message
    assert b"partial" in (tmp_path / "output" / "unit.log").read_bytes()


def test_package_manager_commands_keep_script_arguments(tmp_path: Path) -> None:
    _manifest(tmp_path, {"test": "vitest run"})
    (tmp_path / "pnpm-lock.yaml").touch()
    adapter = PlannedAdapter(Category.UNIT, "vitest-unit")
    assert _command(tmp_path, adapter.detect(tmp_path)) == ["pnpm", "run", "test"]
    (tmp_path / "package.json").unlink()
    (tmp_path / "vitest.config.ts").touch()
    assert _command(tmp_path, adapter.detect(tmp_path)) == ["pnpm", "exec", "vitest", "run"]

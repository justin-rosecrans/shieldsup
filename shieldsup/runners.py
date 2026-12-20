"""Execute JavaScript test runners in disposable checkouts and normalize their reports."""

import json
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from shieldsup.models import Category, CategoryResult, Coverage, Status, TestCounts

if TYPE_CHECKING:
    from shieldsup.adapters import Configuration


TIMEOUT = 300


def _manager(project: Path) -> str:
    for filename, manager in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"),
                              ("bun.lock", "bun"), ("bun.lockb", "bun"),
                              ("npm-shrinkwrap.json", "npm"), ("package-lock.json", "npm")):
        if (project / filename).is_file():
            return manager
    return "npm"


def install_command(project: Path) -> list[str]:
    manager = _manager(project)
    if manager == "npm" and any((project / name).is_file() for name in ("package-lock.json", "npm-shrinkwrap.json")):
        return [manager, "ci"]
    return [manager, "install"]


def _missing_dependency(project: Path, category: Category) -> str | None:
    manifest = _read(project / "package.json") or {}
    package = "vitest" if category in (Category.UNIT, Category.INTEGRATION) else "@playwright/test"
    declared = any(isinstance(manifest.get(key), dict) and package in manifest[key]
                   for key in ("dependencies", "devDependencies"))
    if declared and not (project / "node_modules" / package / "package.json").is_file():
        return package
    return None


def _command(project: Path, configuration: "Configuration") -> list[str]:
    manager = _manager(project)
    if configuration.source and configuration.source.startswith("package.json scripts."):
        script = configuration.source.removeprefix("package.json scripts.")
        return [manager, "run", script, *(["--"] if manager == "npm" else [])]
    if configuration.command and configuration.command.startswith("npx "):
        arguments = configuration.command.split()[1:]
        if manager == "pnpm":
            return [manager, "exec", *arguments]
        if manager == "yarn":
            return [manager, "exec", *arguments]
        if manager == "bun":
            return [manager, "x", "--no-install", *arguments]
        return [manager, "exec", "--no", "--", *arguments]
    raise ValueError("Unsupported runner command.")


def _link_dependencies(project: Path, checkout: Path) -> None:
    for parent, directories, _ in os.walk(project):
        if ".git" in directories:
            directories.remove(".git")
        if "node_modules" not in directories:
            continue
        directories.remove("node_modules")
        source = Path(parent) / "node_modules"
        target = checkout / source.relative_to(project)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Bundlers such as Next/Turbopack reject dependencies resolved outside the checkout.
        shutil.copytree(source, target, symlinks=True)


def _checkout(project: Path, checkout: Path) -> None:
    shutil.copytree(project, checkout, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".git", "node_modules", ".shieldsup-reports"))
    _link_dependencies(project, checkout)


def _read(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read {path.name}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object.")
    return data


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _text(value: object) -> str:
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    return value if isinstance(value, str) else ""


def _message(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return _message(value.get("message")) or _message(value.get("value"))
    return ""


def _failure(title: str, message: str) -> str:
    return f"{title}: {message[:2000]}" if title and message else (title or message)[:2000]


def _vitest(report: dict) -> tuple[TestCounts | None, tuple[str, ...]]:
    counts = [_count(report.get(key)) for key in
              ("numTotalTests", "numPassedTests", "numFailedTests", "numPendingTests", "numTodoTests")]
    failures = []
    for suite in report.get("testResults", []) if isinstance(report.get("testResults"), list) else []:
        if not isinstance(suite, dict):
            continue
        assertions = suite.get("assertionResults")
        if isinstance(assertions, list):
            for assertion in assertions:
                if not isinstance(assertion, dict) or assertion.get("status") != "failed":
                    continue
                parents = assertion.get("ancestorTitles")
                title = " > ".join(part for part in parents if isinstance(part, str)) if isinstance(parents, list) else ""
                title = " > ".join(part for part in (title, _message(assertion.get("title"))) if part)
                messages = assertion.get("failureMessages")
                message = "\n".join(_message(item) for item in messages if _message(item)) if isinstance(messages, list) else ""
                failures.append(_failure(title, message))
        if suite.get("status") == "failed" and _message(suite.get("message")):
            failures.append(_message(suite["message"])[:2000])
    if any(value is not None for value in counts):
        total, passed, failed, pending, todo = counts
        skipped = pending + todo if pending is not None and todo is not None else pending
        if skipped is None:
            skipped = todo
        return TestCounts(total, passed, failed, skipped), tuple(failures)
    if isinstance(report.get("testResults"), list):
        return None, tuple(failures)
    return None, tuple(failures)


def _coverage(report: dict) -> Coverage | None:
    total = report.get("total")
    if not isinstance(total, dict):
        return None
    values = {}
    for field in ("lines", "branches", "functions", "statements"):
        metric = total.get(field)
        value = metric.get("pct") if isinstance(metric, dict) else None
        if isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value):
            if not 0 <= value <= 100:
                raise ValueError(f"Invalid {field} coverage percentage: {value}.")
            values[field] = value
    return Coverage(**values) if values else None


def _playwright(report: dict) -> tuple[TestCounts | None, tuple[str, ...]]:
    failures = []
    stats = report.get("stats")
    if isinstance(stats, dict):
        expected = _count(stats.get("expected"))
        unexpected = _count(stats.get("unexpected"))
        flaky = _count(stats.get("flaky"))
        skipped = _count(stats.get("skipped"))
        if any(value is not None for value in (expected, unexpected, flaky, skipped)):
            passed = sum(value for value in (expected, flaky) if value is not None)
            failed = unexpected
            total = sum(value for value in (expected, unexpected, flaky, skipped) if value is not None)
            counts = TestCounts(total, passed if expected is not None or flaky is not None else None,
                                failed, skipped)
        else:
            counts = None
    else:
        counts = None

    def visit(suite: dict, parents: tuple[str, ...] = ()) -> None:
        title = suite.get("title")
        names = (*parents, title) if isinstance(title, str) and title else parents
        for spec in suite.get("specs", []) if isinstance(suite.get("specs"), list) else []:
            if not isinstance(spec, dict):
                continue
            for test in spec.get("tests", []) if isinstance(spec.get("tests"), list) else []:
                if not isinstance(test, dict):
                    continue
                results = test.get("results")
                if not isinstance(results, list) or not results or not isinstance(results[-1], dict):
                    continue
                result = results[-1]
                if result.get("status") not in ("failed", "timedOut", "interrupted"):
                    continue
                if test.get("status") == "flaky" or test.get("outcome") == "flaky":
                    continue
                messages = result.get("errors")
                message = "\n".join(_message(item) for item in messages if _message(item)) if isinstance(messages, list) else ""
                message = message or _message(result.get("error"))
                title = " > ".join((*names, _message(spec.get("title"))))
                failures.append(_failure(title, message))
        for child in suite.get("suites", []) if isinstance(suite.get("suites"), list) else []:
            if isinstance(child, dict):
                visit(child, names)

    for suite in report.get("suites", []) if isinstance(report.get("suites"), list) else []:
        if isinstance(suite, dict):
            visit(suite)
    for error in report.get("errors", []) if isinstance(report.get("errors"), list) else []:
        if _message(error):
            failures.append(_message(error)[:2000])
    return counts, tuple(failures)


def _coverage_requested(project: Path, configuration: "Configuration") -> bool:
    if configuration.command and "--coverage" in configuration.command:
        return True
    manifest = _read(project / "package.json") or {}
    return any(isinstance(manifest.get(key), dict) and
               any(name in manifest[key] for name in ("@vitest/coverage-v8", "@vitest/coverage-istanbul"))
               for key in ("dependencies", "devDependencies"))


def _missing(message: str) -> bool:
    lowered = message.lower()
    return any(value in lowered for value in ("command not found", "not recognized as an internal or external command",
                                               "not found: vitest", "not found: playwright",
                                               "vitest: not found", "playwright: not found",
                                               "cannot find module 'vitest", "cannot find module '@vitest",
                                               "cannot find module '@playwright/test", "missing script:",
                                               "no test files found", "no tests found", "npm error canceled",
                                               "no locally installed executable", "unknown command 'test'",
                                               'unknown command "test"'))


def _artifact(artifacts: Path | None, source: Path, name: str) -> str | None:
    if artifacts is None or not source.is_file():
        return None
    artifacts.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, artifacts / name)
    return f"{artifacts.name}/{name}"


def _path_argument(flag: str, path: Path, checkout: Path) -> str:
    return f"{flag}={path.relative_to(checkout).as_posix()}"


def _find(checkout: Path, path: Path) -> Path:
    if path.is_file():
        return path
    for parent, directories, files in os.walk(checkout):
        directories[:] = [name for name in directories if name not in (".git", "node_modules")]
        if Path(parent).name == ".shieldsup-reports" and path.name in files:
            return Path(parent) / path.name
    return path


def run_adapter(project: Path, configuration: "Configuration", category: Category, name: str,
                artifacts: Path | None = None) -> CategoryResult:
    start = time.monotonic()
    files = []
    coverage = None
    tests = None
    failures = ()
    status = Status.UNAVAILABLE
    message = ""
    with tempfile.TemporaryDirectory(prefix="shieldsup-run-") as temporary:
        root = Path(temporary)
        checkout = root / "checkout"
        reports = checkout / ".shieldsup-reports"
        log = reports / f"{category.value}.log"
        output = reports / f"{category.value}-runner.json"
        summary = reports / "coverage-summary.json"
        try:
            missing = _missing_dependency(project, category)
            if missing:
                message = (f"Project dependency '{missing}' is not installed. Run "
                           f"`{' '.join(install_command(project))}` in {project} and retry.")
                reports.mkdir(parents=True)
                log.write_text(message, encoding="utf-8")
                artifact = _artifact(artifacts, log, log.name)
                if artifact:
                    files.append(artifact)
                return CategoryResult(category, name, Status.UNAVAILABLE, message,
                                      round(time.monotonic() - start, 3), artifacts=tuple(files))
            _checkout(project, checkout)
            reports.mkdir()
            command = _command(checkout, configuration)
            coverage_requested = category != Category.E2E and _coverage_requested(checkout, configuration)
            if category == Category.E2E:
                arguments = ["--reporter=json", _path_argument("--output", reports / "playwright-results", checkout)]
            else:
                arguments = ["--reporter=json", _path_argument("--outputFile", output, checkout)]
                if coverage_requested:
                    # Vitest's bare flag resets earlier dotted coverage options.
                    arguments.append("--coverage")
                arguments.extend(["--coverage.reporter=json-summary",
                                  _path_argument("--coverage.reportsDirectory", reports, checkout)])
                if coverage_requested:
                    arguments.append("--coverage.reportOnFailure")
            environment = os.environ.copy()
            environment["CI"] = "true"
            environment["NO_COLOR"] = "1"
            environment.pop("FORCE_COLOR", None)
            if category == Category.E2E:
                environment["PLAYWRIGHT_JSON_OUTPUT_FILE"] = str(output)
            try:
                executable = shutil.which(command[0]) or command[0]
                process = subprocess.run([executable, *command[1:], *arguments], cwd=checkout, env=environment,
                                         capture_output=True, text=True, timeout=TIMEOUT, check=False)
            except FileNotFoundError:
                message = f"Cannot start {command[0]}. Install Node.js and the project's package manager, then retry."
            except subprocess.TimeoutExpired as error:
                log.write_text(f"{_text(error.stdout)}\n{_text(error.stderr)}", encoding="utf-8")
                status, message = Status.FAILED, f"Runner timed out after {TIMEOUT} seconds."
            else:
                log.write_text(f"{process.stdout}\n{process.stderr}", encoding="utf-8")
                output = _find(checkout, output)
                summary = _find(checkout, summary)
                if category != Category.E2E:
                    try:
                        coverage_report = _read(summary)
                        if coverage_report is not None:
                            coverage = _coverage(coverage_report)
                    except ValueError as error:
                        message = str(error)
                try:
                    report = _read(output)
                except ValueError as error:
                    status, message = Status.FAILED, str(error)
                else:
                    if report is not None:
                        if category == Category.E2E:
                            tests, failures = _playwright(report)
                        else:
                            tests, failures = _vitest(report)
                        if tests is not None or failures:
                            status = Status.MEASURED
                        else:
                            status = Status.UNAVAILABLE
                            message = message or "The runner produced a report without test results."
                    if process.returncode != 0 or (tests is not None and tests.failed) or failures:
                        status = Status.FAILED
                        if not failures and process.returncode != 0:
                            detail = (process.stderr or process.stdout).strip()
                            if detail:
                                failures = (detail[-2000:],)
                        if _missing(f"{process.stdout}\n{process.stderr}") and report is None:
                            status = Status.UNAVAILABLE
                            message = "The configured runner could not start or find tests. Install project dependencies and verify the test configuration."
                            failures = ()
                        elif not message:
                            message = f"Runner exited with status {process.returncode}." if process.returncode else "The runner reported failures."
                    elif report is None:
                        status = Status.UNAVAILABLE
                        message = "The runner did not produce a supported JSON report."
                    elif not message:
                        message = "Runner completed."
            if not log.exists() and message:
                log.write_text(message, encoding="utf-8")
            for source, filename in ((output, f"{category.value}-runner.json"),
                                     (summary, f"{category.value}-coverage.json"), (log, f"{category.value}.log")):
                if source == summary and category == Category.E2E:
                    continue
                artifact = _artifact(artifacts, source, filename)
                if artifact:
                    files.append(artifact)
            if (not message or message == "Runner completed.") and status == Status.MEASURED and category != Category.E2E and coverage is None:
                message = ("Runner completed; code coverage was not reported. Verify the Vitest coverage configuration "
                           "and provider installation." if coverage_requested else
                           "Runner completed; code coverage was not reported. Install @vitest/coverage-v8 "
                           "or @vitest/coverage-istanbul to enable coverage.")
        except (OSError, ValueError) as error:
            status, message = Status.FAILED, f"Cannot execute runner: {error}"
    return CategoryResult(category, name, status, message, round(time.monotonic() - start, 3),
                          coverage, tests, failures=tuple(failures), artifacts=tuple(files))

"""Runner contracts and the explicitly synthetic dashboard adapter."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from shieldsup.models import AccessibilityResult, Category, CategoryResult, Coverage, Status, TestCounts
from shieldsup.runners import run_adapter


@dataclass(frozen=True)
class Configuration:
    configured: bool
    command: str | None = None
    source: str | None = None


class Adapter(Protocol):
    name: str
    category: Category

    def detect(self, project: Path) -> Configuration: ...

    def run(self, project: Path, configuration: Configuration,
            artifacts: Path | None = None) -> CategoryResult: ...


def _manifest(path: Path) -> dict:
    if not (path / "package.json").is_file():
        return {}
    try:
        manifest = json.loads((path / "package.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read package.json: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError("package.json must contain a JSON object.")
    return manifest


def _script(manifest: dict, name: str) -> str | None:
    scripts = manifest.get("scripts")
    value = scripts.get(name) if isinstance(scripts, dict) else None
    return value if isinstance(value, str) and value.strip() else None


def _has_dependency(manifest: dict, name: str) -> bool:
    return any(isinstance(manifest.get(key), dict) and name in manifest[key]
               for key in ("dependencies", "devDependencies"))


def _configuration(path: Path, category: Category) -> Configuration:
    manifest = _manifest(path)
    if category in (Category.UNIT, Category.INTEGRATION):
        for name in (f"test:{category.value}", f"test-{category.value}", f"{category.value}:test"):
            command = _script(manifest, name)
            if command and "vitest" in command:
                return Configuration(True, command, f"package.json scripts.{name}")
        if category == Category.UNIT:
            for name in ("test", "test:unit"):
                command = _script(manifest, name)
                if command and "vitest" in command:
                    return Configuration(True, command, f"package.json scripts.{name}")
            for filename in ("vitest.config.ts", "vitest.config.mts", "vitest.config.js",
                             "vitest.config.mjs", "vitest.config.cjs", "vite.config.ts",
                             "vite.config.mts", "vite.config.js", "vite.config.mjs"):
                if (path / filename).is_file():
                    return Configuration(True, "npx vitest run", filename)
            if _has_dependency(manifest, "vitest"):
                return Configuration(True, "npx vitest run", "package.json vitest dependency")
        else:
            for filename in ("vitest.integration.config.ts", "vitest.integration.config.mts",
                             "vitest.integration.config.js", "vitest.integration.config.mjs"):
                if (path / filename).is_file():
                    return Configuration(True, f"npx vitest run --config {filename}", filename)
        return Configuration(False)
    if category == Category.E2E:
        for name in ("test:e2e", "test-e2e", "e2e", "e2e:test"):
            command = _script(manifest, name)
            if command and "playwright" in command:
                return Configuration(True, command, f"package.json scripts.{name}")
        for filename in ("playwright.config.ts", "playwright.config.js", "playwright.config.mjs",
                         "playwright.config.cjs"):
            if (path / filename).is_file():
                return Configuration(True, "npx playwright test", filename)
        if _has_dependency(manifest, "@playwright/test"):
            return Configuration(True, "npx playwright test", "package.json @playwright/test dependency")
    return Configuration(False)


@dataclass
class PlannedAdapter:
    category: Category
    name: str

    def detect(self, project: Path) -> Configuration:
        return _configuration(project, self.category)

    def run(self, project: Path, configuration: Configuration,
            artifacts: Path | None = None) -> CategoryResult:
        if not configuration.configured:
            if self.category == Category.ACCESSIBILITY:
                message = "Accessibility adapter is unavailable: the evinced package, command, and report format have not been confirmed."
                return CategoryResult(self.category, self.name, Status.UNAVAILABLE, message)
            return CategoryResult(self.category, self.name, Status.NOT_CONFIGURED,
                                  "No supported runner configuration was found.")
        return run_adapter(project, configuration, self.category, self.name, artifacts)


@dataclass
class FakeAdapter:
    category: Category
    name: str = "fake"

    def detect(self, project: Path) -> Configuration:
        return Configuration(True, "synthetic fixture", "built-in demo")

    def run(self, project: Path, configuration: Configuration,
            artifacts: Path | None = None) -> CategoryResult:
        if self.category in (Category.UNIT, Category.INTEGRATION):
            coverage = (Coverage(75, 50, 80, 70) if self.category == Category.UNIT
                        else Coverage(60, None, 65, None))
            if self.category == Category.UNIT:
                return CategoryResult(self.category, self.name, Status.MEASURED, "Synthetic demo data; not project coverage.",
                                      0.2, coverage, TestCounts(10, 10, 0, 0))
            return CategoryResult(self.category, self.name, Status.FAILED, "Synthetic demo data; not project coverage.",
                                  0.2, coverage, TestCounts(10, 9, 1, 0), failures=("demo: example failing test",))
        if self.category == Category.ACCESSIBILITY:
            return CategoryResult(self.category, self.name, Status.MEASURED, "Synthetic demo data; not project results.",
                                  0.1, accessibility=AccessibilityResult(8, 7, 1, {"serious": 1}))
        return CategoryResult(self.category, self.name, Status.MEASURED, "Synthetic demo data; not project results.",
                              0.3, tests=TestCounts(4, 4, 0, 0))


ADAPTERS = (
    PlannedAdapter(Category.UNIT, "vitest-unit"),
    PlannedAdapter(Category.INTEGRATION, "vitest-integration"),
    PlannedAdapter(Category.ACCESSIBILITY, "evinced"),
    PlannedAdapter(Category.E2E, "playwright"),
)


def adapters(demo: bool = False) -> tuple[Adapter, ...]:
    if demo:
        return tuple(FakeAdapter(category) for category in Category)
    return ADAPTERS

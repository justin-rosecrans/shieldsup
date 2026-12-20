import subprocess
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote

from streamlit.testing.v1 import AppTest

from shieldsup.dashboard import _shield
from shieldsup.service import Service


def test_dashboard_import_demo_and_history(tmp_path: Path, monkeypatch) -> None:
    project = tmp_path / "fixture"
    project.mkdir()
    monkeypatch.setenv("SHIELDSUP_DATA_DIR", str(tmp_path / "data"))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "shieldsup" / "dashboard.py"))
    app.run()
    assert not app.exception
    assert app.title[0].value == ":material/shield: shieldsup"
    assert app.caption[0].value == (
        "Red Alert! Shields up! Local test coverage and agent-generated test comparison dashboard."
    )
    app.text_input[0].input(str(project))
    app.button[0].click().run()
    assert not app.exception
    assert len(Service(tmp_path / "data").projects()) == 1
    app.button[2].click().run()
    assert not app.exception
    assert len(Service(tmp_path / "data").runs(Service(tmp_path / "data").projects()[0].id)) == 1
    assert any("Synthetic demo data" in warning.value for warning in app.warning)
    assert any("Tests: 10 passed / 0 failed / 10 total / 0 skipped" in item.value for item in app.markdown)
    assert any("Tests: 9 passed / 1 failed / 10 total / 0 skipped" in item.value for item in app.markdown)
    assert len(app.html) == 2
    coverage = "".join(item.value for item in app.html)
    assert 'aria-label="Lines: 75%, Almost good coverage"' in coverage
    assert 'aria-label="Branches: 50%, Bad coverage"' in coverage
    assert 'aria-label="Functions: 80%, Great coverage"' in coverage
    assert 'aria-label="Branches: Not reported"' in coverage
    app.run()
    assert not app.exception
    assert len(app.expander) == 1


def test_dashboard_refreshes_git_checkout_and_keeps_prior_results(tmp_path: Path, monkeypatch) -> None:
    repository = tmp_path / "fixture"
    repository.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repository)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repository), "-c", "user.name=Fixture", "-c",
                    "user.email=fixture@example.test", "commit", "--allow-empty", "-m", "Initial"],
                   check=True, capture_output=True)
    monkeypatch.setenv("SHIELDSUP_DATA_DIR", str(tmp_path / "data"))
    service = Service(tmp_path / "data")
    project = service.import_project(repository.as_uri(), "main")
    first = service.run(project.id)
    refreshed = replace(project, commit="latest")
    calls = []
    def refresh(self, project_id):
        calls.append(project_id)
        self.storage.update_project_commit(project_id, refreshed.commit)
        return refreshed
    monkeypatch.setattr(Service, "refresh_project", refresh)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "shieldsup" / "dashboard.py"))
    app.run()
    assert not app.exception
    assert app.button[1].label == "Refresh Git checkout"
    app.button[1].click().run()
    assert not app.exception
    assert calls == [project.id]
    assert any("Run baseline inspection to update results" in item.value for item in app.success)
    assert any("Baseline commit: latest" in item.value for item in app.caption)
    assert len(service.runs(project.id)) == 1
    assert service.runs(project.id)[0] == first
    app.run()
    assert not app.exception
    assert any("Baseline commit: latest" in item.value for item in app.caption)


def test_shield_thresholds_and_missing_values() -> None:
    for value in (0, 59.9):
        shield = _shield("Lines", value)
        assert "Bad coverage" in shield
        assert "#b91c1c" in unquote(shield)
        assert unquote(shield).count("<path") == 2
    for value in (60, 79.9):
        shield = _shield("Lines", value)
        assert "Almost good coverage" in shield
        assert "#92400e" in unquote(shield)
        assert unquote(shield).count("<path") == 2
    for value in (80, 100):
        shield = _shield("Lines", value)
        assert "Great coverage" in shield
        assert "#15803d" in unquote(shield)
        assert unquote(shield).count("<path") == 1
    assert 'aria-label="Lines: 0%, Bad coverage"' in _shield("Lines", 0)
    assert 'aria-label="Lines: 79.9%, Almost good coverage"' in _shield("Lines", 79.9)
    assert 'aria-label="Lines: 79.99999%, Almost good coverage"' in _shield("Lines", 79.99999)
    assert 'aria-label="Lines: 59.99999%, Bad coverage"' in _shield("Lines", 59.99999)
    assert 'aria-label="Lines: 80%, Great coverage"' in _shield("Lines", 80.0)
    missing = _shield("Lines", None)
    assert 'aria-label="Lines: Not reported"' in missing
    assert "Not reported" in missing
    assert ">0%</text>" not in unquote(missing)

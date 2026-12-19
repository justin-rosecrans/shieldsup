from pathlib import Path

from streamlit.testing.v1 import AppTest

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
    app.run()
    assert not app.exception
    assert len(app.expander) == 1

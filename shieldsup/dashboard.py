"""Streamlit UI for importing projects and inspecting run history."""

from pathlib import Path

import streamlit as st

from shieldsup.adapters import adapters
from shieldsup.git import ProjectError
from shieldsup.models import CategoryResult, Run, RunKind, Status
from shieldsup.service import Service, default_data_dir


LABELS = {
    Status.NOT_CONFIGURED: "Not configured",
    Status.UNAVAILABLE: "Unavailable",
    Status.FAILED: "Failed",
    Status.MEASURED: "Measured",
}


def _metric(value: float | int | None) -> str:
    return "Not reported" if value is None else f"{value:g}%"


def _result(result: CategoryResult) -> None:
    st.markdown(f"**{result.category.value.upper()}** — {LABELS[result.status]}")
    st.caption(f"Adapter: {result.adapter}")
    if result.message:
        st.write(result.message)
    if result.coverage is not None:
        for key, value in vars(result.coverage).items():
            st.write(f"{key.capitalize()}: {_metric(value)}")
    else:
        st.write("Code coverage: Not reported")
    if result.tests is not None:
        st.write(f"Tests: {result.tests.passed if result.tests.passed is not None else 'not reported'} passed / "
                 f"{result.tests.failed if result.tests.failed is not None else 'not reported'} failed")
    if result.accessibility is not None:
        accessibility = result.accessibility
        st.write(f"Accessibility checks: {accessibility.checks if accessibility.checks is not None else 'not reported'}; "
                 f"{accessibility.passed if accessibility.passed is not None else 'not reported'} passed / "
                 f"{accessibility.failed if accessibility.failed is not None else 'not reported'} failed")
        if accessibility.violations_by_severity is not None:
            st.write(f"Violations by severity: {accessibility.violations_by_severity}")
    if result.duration_seconds is not None:
        st.caption(f"Duration: {result.duration_seconds:g}s")
    for failure in result.failures:
        st.error(failure)
    for artifact in result.artifacts:
        st.write(f"Artifact: {artifact}")


def _run(service: Service, run: Run) -> None:
    st.markdown(f"**{run.kind.value.capitalize()}** — {LABELS[run.status]}")
    st.caption(f"Started: {run.created_at}")
    if run.baseline_commit:
        st.caption(f"Baseline commit: {run.baseline_commit}")
    if run.candidate_commit:
        st.caption(f"Candidate commit: {run.candidate_commit}")
    if run.kind == RunKind.DEMO:
        st.warning("Synthetic demo data only. This is not project coverage.")
    columns = st.columns(2)
    for index, result in enumerate(run.results):
        with columns[index % 2]:
            with st.container(border=True):
                _result(result)
    if run.artifact:
        st.download_button("Download report JSON", service.report(run.artifact), file_name=run.artifact,
                           mime="application/json", key=f"download-{run.id}")


def main() -> None:
    st.set_page_config(page_title="shieldsup", page_icon=":material/shield:", layout="wide")
    st.title(":material/shield: shieldsup")
    st.caption("Red Alert! Shields up! Local test coverage and agent-generated test comparison dashboard.")
    service = Service(default_data_dir())

    st.header("Import a project")
    with st.form("import-project"):
        source = st.text_input("Git URL or local project path")
        ref = st.text_input("Branch, tag, or commit (optional)")
        if st.form_submit_button("Import project"):
            try:
                project = service.import_project(source, ref)
            except ProjectError as error:
                st.error(str(error))
            except (OSError, ValueError) as error:
                st.error(f"Could not import project: {error}")
            else:
                st.session_state["project"] = project.id
                st.success(f"Imported {project.name}.")

    projects = service.projects()
    if not projects:
        st.info("Import a project to get started, or try the demo after importing a local fixture.")
        return

    st.header("Projects")
    selected = st.session_state.get("project")
    index = next((i for i, project in enumerate(projects) if project.id == selected), 0)
    project = st.selectbox("Project", projects, index=index, format_func=lambda item: f"{item.name} ({item.source})")
    st.session_state["project"] = project.id
    st.caption(f"Source: {project.source}")
    st.caption(f"Baseline commit: {project.commit or 'Not a Git repository'}")

    st.subheader("Runner configuration")
    checkout = Path(project.checkout)
    if checkout.is_dir():
        for adapter in adapters():
            try:
                configuration = adapter.detect(checkout)
            except (OSError, ValueError) as error:
                st.error(f"{adapter.category.value}: {error}")
                continue
            if configuration.configured:
                st.write(f"{adapter.category.value}: {configuration.source} — {configuration.command}")
            elif adapter.category.value == "accessibility":
                st.write("accessibility: unavailable; evinced package and report format are unconfirmed")
            else:
                st.write(f"{adapter.category.value}: not configured")
    else:
        st.error(f"Project checkout is no longer available: {checkout}")

    columns = st.columns(2)
    if columns[0].button("Run baseline inspection"):
        try:
            service.run(project.id)
        except (ProjectError, OSError) as error:
            st.error(str(error))
    if columns[1].button("Run demo (synthetic data)"):
        try:
            service.run(project.id, RunKind.DEMO)
        except (ProjectError, OSError) as error:
            st.error(str(error))
    st.caption("Real runners and agent-generated tests are not implemented yet. Demo data is never project coverage.")

    st.header("Run history")
    runs = service.runs(project.id)
    if not runs:
        st.info("No runs yet.")
    for run in runs:
        with st.expander(f"{run.kind.value.capitalize()} — {LABELS[run.status]} — {run.created_at}", expanded=run == runs[0]):
            _run(service, run)


if __name__ == "__main__":
    main()

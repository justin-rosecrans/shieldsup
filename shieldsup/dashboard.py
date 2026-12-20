"""Streamlit UI for importing projects and inspecting run history."""

from decimal import Decimal
from html import escape
from pathlib import Path
from urllib.parse import quote

import streamlit as st

from shieldsup.adapters import adapters
from shieldsup.git import ProjectError, is_git_url
from shieldsup.models import CategoryResult, Coverage, Run, RunKind, Status
from shieldsup.service import Service, default_data_dir


LABELS = {
    Status.NOT_CONFIGURED: "Not configured",
    Status.UNAVAILABLE: "Unavailable",
    Status.FAILED: "Failed",
    Status.MEASURED: "Measured",
}


def _metric(value: float | int | None) -> str:
    if value is None:
        return "Not reported"
    text = format(Decimal(str(value)), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text}%"


def _shield(metric: str, value: float | None) -> str:
    if value is None:
        color, fill, label = "#64748b", "#f1f5f9", "Not reported"
        shape = '<path d="M32 4 56 13v15c0 13-9 23-24 31C17 51 8 41 8 28V13Z" stroke-dasharray="4 3"/>'
    elif value < 60:
        color, fill, label = "#b91c1c", "#fee2e2", "Bad coverage"
        shape = ('<path d="M32 4 8 13v15c0 13 9 23 24 31l-5-13 6-10-8-8 7-9Z"/>'
                 '<path d="M32 4 56 13v15c0 13-9 23-24 31l5-13-6-10 8-8-7-9Z"/>')
    elif value < 80:
        color, fill, label = "#92400e", "#fef3c7", "Almost good coverage"
        shape = ('<path d="M32 4 56 13v15c0 13-9 23-24 31C17 51 8 41 8 28V13Z"/>'
                 '<path d="m32 5-3 10 6 6-3 5m1 31 3-7" fill="none" stroke-width="3" stroke-linecap="round" '
                 'stroke-linejoin="round"/>')
    else:
        color, fill, label = "#15803d", "#dcfce7", "Great coverage"
        shape = '<path d="M32 4 56 13v15c0 13-9 23-24 31C17 51 8 41 8 28V13Z"/>'
    percent = _metric(value) if value is not None else "—"
    description = f"{metric}: {_metric(value)}" if value is not None else f"{metric}: Not reported"
    if value is not None:
        description += f", {label}"
    font_size = 14 if len(percent) <= 6 else max(8, 84 // len(percent))
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
        f'<g fill="{fill}" stroke="{color}" stroke-width="2.5" stroke-linejoin="round">{shape}</g>'
        f'<text x="32" y="38" text-anchor="middle" fill="{color}" font-family="system-ui,sans-serif" '
        f'font-size="{font_size}" font-weight="700">{escape(percent)}</text></svg>'
    )
    return (
        '<div style="width:100%;min-width:70px;max-width:145px;text-align:center;'
        'font-family:inherit;line-height:1.25">'
        f'<div style="font-size:0.82rem;font-weight:600;margin-bottom:0.15rem">{escape(metric)}</div>'
        f'<img src="data:image/svg+xml,{quote(svg, safe="")}" width="64" height="64" '
        f'alt="{escape(description)}" aria-label="{escape(description)}" style="display:block;margin:auto">'
        f'<div style="font-size:0.72rem;font-weight:600">{escape(label)}</div></div>'
    )


def _coverage(coverage: Coverage) -> None:
    shields = "".join(_shield(key.capitalize(), value) for key, value in vars(coverage).items())
    st.html('<div class="shieldsup-coverage" style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));'
            f'gap:0.75rem;justify-items:center;margin:0.6rem 0">{shields}</div>')


def _result(service: Service, result: CategoryResult) -> None:
    st.markdown(f"**{result.category.value.upper()}** — {LABELS[result.status]}")
    st.caption(f"Adapter: {result.adapter}")
    if result.message:
        st.write(result.message)
    if result.coverage is not None:
        _coverage(result.coverage)
    else:
        st.write("Code coverage: Not reported")
    if result.tests is not None:
        tests = result.tests
        st.write(f"Tests: {tests.passed if tests.passed is not None else 'not reported'} passed / "
                 f"{tests.failed if tests.failed is not None else 'not reported'} failed"
                 f" / {tests.total if tests.total is not None else 'not reported'} total"
                 f" / {tests.skipped if tests.skipped is not None else 'not reported'} skipped")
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
        st.download_button(f"Download {Path(artifact).name}", service.storage.artifact(artifact),
                           file_name=Path(artifact).name, key=f"download-{artifact}")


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
                _result(service, result)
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
    project = next(item for item in projects if item.id == project.id)
    st.session_state["project"] = project.id
    st.caption(f"Source: {project.source}")
    if is_git_url(project.source):
        if st.button("Refresh Git checkout"):
            try:
                refreshed = service.refresh_project(project.id)
            except (ProjectError, OSError) as error:
                st.error(str(error))
            else:
                project = refreshed
                st.success(f"Git checkout refreshed to {refreshed.commit}. Run baseline inspection to update results.")
    st.caption(f"Baseline commit: {project.commit or 'Not a Git repository'}")

    st.subheader("Runner configuration")
    checkout = Path(project.checkout)
    if checkout.is_dir():
        if checkout.is_relative_to(service.storage.workspaces):
            st.caption("Managed checkout:")
            st.code(str(checkout), language=None)
            if (checkout / "package.json").is_file():
                if st.button("Install project dependencies"):
                    with st.spinner("Installing project dependencies..."):
                        try:
                            message = service.install_dependencies(project.id)
                        except (ProjectError, OSError) as error:
                            st.error(str(error))
                        else:
                            st.success(message)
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
    st.caption("Vitest and Playwright run in isolated copies. Install project dependencies first; local checkouts are never modified. Agent-generated tests are not implemented. Demo data is never project coverage.")

    st.header("Run history")
    runs = service.runs(project.id)
    if not runs:
        st.info("No runs yet.")
    for run in runs:
        with st.expander(f"{run.kind.value.capitalize()} — {LABELS[run.status]} — {run.created_at}", expanded=run == runs[0]):
            _run(service, run)


if __name__ == "__main__":
    main()

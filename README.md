# shieldsup

Red Alert! Shields up! Local test coverage and agent-generated test comparison dashboard.

A dashboard that imports a project from a Git URL and shows current test coverage
for unit, integration, accessibility, and end-to-end (e2e) tests. It also shows
what changes when AI agents generate new tests. The dashboard is intended to
support multiple languages; the first implementation targets JavaScript, NextJS and
TypeScript projects with Vitest, Playwright, and the accessibility tool
described below. The dashboard and service themselves are written in Python.

## Start the web app

From the repository root, use Python 3.11 or newer. On Windows (PowerShell):

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m shieldsup
```

On macOS or Linux:

```bash
python3 -m venv .venv
./.venv/bin/python -m pip install -e ".[dev]"
./.venv/bin/python -m shieldsup
```

Open **http://localhost:8081** in your browser. Keep the terminal running
while using the dashboard; press `Ctrl+C` to stop it. After the first setup,
run only the last command to start it again. To use a different port, add
`--port 8082` to that command and open `http://localhost:8082` instead.

## Architecture and implementation plan

The proposed stack is Python 3, with Streamlit for the dashboard
and Python modules for imports, orchestration, and reporting. Use a small SQLite
database for project and run metadata, and store report artifacts on disk. The
service runs locally by default; a remote deployment is out of scope for the
initial implementation. Use a project-local virtual environment (`.venv`) for
Python dependencies; do not install them globally. Node.js and the runners for
the imported JavaScript/TypeScript projects are separate prerequisites, not the
implementation stack for shieldsup.

### Python environment setup

From the repository root, create and activate a virtual environment:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install its dependencies and run its tests from the activated environment:

```text
python -m pip install -e ".[dev]"
python -m pytest
```

Keep `.venv` out of version control. If you activated the virtual environment,
you can also start the dashboard with:

```text
python -m shieldsup
```

Open `http://localhost:8081`. Use `python -m shieldsup --help` for options
such as `--port` and `--data-dir`. By default, project metadata is stored in
`~/.shieldsup/shieldsup.sqlite3`, URL checkouts in `~/.shieldsup/workspaces`,
and JSON run reports in `~/.shieldsup/artifacts`. Set `SHIELDSUP_DATA_DIR` to
override this location. Git must be installed to import Git projects. Node.js,
the project's package manager, and installed project dependencies are separate
prerequisites for running JavaScript tests. For URL imports, use **Install project
dependencies** in the dashboard to install them in the managed checkout shown
there (the default location is `~/.shieldsup/workspaces/<project-id>`). For
local imports, install dependencies yourself in the selected checkout; shieldsup
does not modify it. No dependencies are installed automatically.

### Current scaffold

The first milestone is available: project import from a Git URL or a local
directory (optionally with a branch, tag, or commit), project list, per-project
run history, SQLite persistence, and downloadable JSON reports. URL imports
and explicit local refs are checked out into the managed workspace; a local
import without a ref is inspected read-only. The dashboard executes configured
Vitest unit/integration and Playwright e2e tests in disposable copies, so their
output does not modify the selected checkout. Existing `node_modules` directories
are copied into each disposable checkout so bundlers can resolve them inside the
project; install dependencies before running. The accessibility adapter
boundary is present, but `evinced` has not been confirmed and no substitute tool
is used.

For a previously imported Git URL, importing it again or using **Refresh Git
checkout** fetches the latest commit for the selected branch or default branch.
An explicit commit stays fixed; a branch ref is refreshed without discarding
installed dependencies. Run **Run baseline inspection** afterward to update the
results. Previous runs retain their captured baseline commit and reports.

Use **Run baseline inspection** to run configured adapters and see their results,
or **Run demo (synthetic data)** to explore category cards and report
history using the built-in fake adapter. Demo values are explicitly labeled and
are never project coverage. Missing metrics appear as “Not reported”, distinct
from a reported zero. A failed test can still have separately reported coverage;
the status and failures are displayed independently. Test results show passed,
failed, total, and skipped counts when the runner reports them. Each reported coverage
metric has a percentage on a shield: red and broken below 60%, yellow and
partially broken from 60% to below 80%, and green and intact at 80% or above.
Missing metrics use a neutral shield and say “Not reported”; an actual zero is
shown as 0% on a red shield. Vitest uses its JSON test
reporter and Istanbul-compatible JSON summary for coverage; install
`@vitest/coverage-v8` (matching the project's Vitest version, for example
`npm install -D @vitest/coverage-v8@4.1.12` for Vitest 4.1.12) or
`@vitest/coverage-istanbul` to enable coverage when the project does not already
enable it. The shields display the `total` percentages for lines, branches,
functions, and statements from `coverage-summary.json`; file-level percentages
are never averaged to replace a missing total. Vitest is asked to report
coverage even when tests fail, so those results can be shown separately.
Playwright uses its JSON reporter; e2e coverage is not inferred from its test results. Runner reports and logs are
downloadable from the dashboard and included in the JSON report as artifact paths. Agent generation, candidate
comparison, and approval controls are future milestones.

### 1. Project import and coverage dashboard

- Start a local dashboard at a documented URL (for example, `http://localhost:8081`).
- Accept a Git URL and optionally a ref or local project path. Validate and
  normalize input, identify the project and runner configuration, and show clear
  errors for invalid or inaccessible projects.
- Clone URL imports into an application-managed workspace. Treat local paths as
  explicitly selected by the user; never modify the original checkout.
- Capture a baseline commit and test configuration. Show separate cards for unit,
  integration, accessibility, and e2e tests, with status, last run, and links to
  reports. Distinguish not configured, unavailable, failed, and measured results.
- Show current coverage and projected coverage from agent-generated tests, with
  a before/after comparison. Keep existing tests separate from generated tests;
  show the baseline and candidate commit used for each comparison.
- Display coverage only when a trustworthy report exists. Keep line/branch/
  function/statement percentages separate, and never imply that a missing metric
  is zero. Accessibility reports should show checks run, pass/fail counts, and
  violations by severity; show accessibility code coverage only if explicitly
  supported and labeled. For e2e, show test results and report code coverage
  only when instrumentation is available. Do not combine unlike metrics.

### 2. Test runner adapters

- Define a shared adapter contract: detect configuration, run tests, collect
  normalized results and artifacts, and report errors or unsupported metrics.
- Start with Vitest for unit tests and Vitest for integration tests in separate
  configurations or projects, so their coverage is not accidentally combined.
  The integration runner may be swapped for another adapter later.
- Use Playwright for e2e tests and preserve its native reports. E2e code
  coverage is optional and requires explicit instrumentation; test results must
  still work without it.
- For accessibility, the requested tool name was "evinced". Confirm its exact
  package, command, and report format before implementing that adapter. Keep the
  adapter boundary in place; do not silently substitute another tool.
- Normalize common fields (status, duration, counts, failures, and artifacts).
  Preserve category and metric source, and flag failures separately from missing
  coverage. Support additional languages through new adapters, not dashboard
  forks.

### 3. Git worktrees and agent orchestration

- Create an isolated Git worktree per category agent for each run, based on the
  same captured baseline commit. Keep all worktrees and generated changes out of
  the original checkout. Reuse a separate baseline checkout or worktree for
  read-only baseline measurement if needed.
- A coordinator starts four independent agents: unit, integration, e2e, and
  accessibility. Each receives its category, a bounded set of allowed paths,
  the runner command, and a budget for time and attempts. Agents may read the
  project but must not edit unrelated source code or shared runner configuration.
- Run categories in parallel when safe; serialize resource-heavy categories when
  configuration or ports require it. Use independent artifacts and logs per
  agent. Allow cancellation, timeouts, and retries without losing prior results.
- Each agent proposes tests, reruns its own category to check stability, and
  emits a diff and coverage delta. The coordinator runs a combined verification
  on a candidate branch containing the proposed changes; conflicts or failed
  checks are reported, not silently discarded or auto-merged.
- Show real-time progress and logs in the dashboard, and let the user review and
  explicitly approve applying the result to a branch. Do not push, open a pull
  request, or modify the original checkout automatically.
- Use an agent runtime with an explicit local configuration or adapter. Do not
  assume a particular provider; run setup and authentication as documented
  prerequisites, and report unavailable agents as a clear setup error.

### 4. Delivery milestones

1. Scaffold the dashboard and local service; add project import, a project list,
   and run history. Add Python dependency and test configuration, establish
   shared result types, and add a fake adapter for dashboard development.
2. Implement Git workspace management, baseline capture, and Vitest unit and
   integration adapters. Display baseline coverage and report errors.
3. Implement Playwright e2e results and optional coverage, plus the accessibility
   adapter once the tool is confirmed. Add per-category detail views.
4. Add the four-agent coordinator, Git worktree isolation, cancellation,
   generated diffs, and candidate verification. Display current versus candidate
   results and approval controls.
5. Add end-to-end validation, documentation for supported commands and metrics,
   and a sample project demonstrating all four categories. Keep language and
   runner extension points documented.

### 5. Validation and completion criteria

- Validate project import from a public fixture and a local fixture; cover invalid
  URLs, missing configuration, and failed runs without showing misleading zeros.
- Use fixture reports for unit and integration coverage, Playwright results with
  and without instrumentation, and accessibility results with and without
  supported coverage. Verify missing and failed categories stay distinct.
- Exercise agent isolation, concurrent runs, cancellation, conflicts, and reruns.
  Confirm a failed candidate never replaces a passing baseline and that the
  original checkout remains unchanged.
- Add a full flow test: import a fixture, run baseline coverage, generate tests,
  rerun the candidate, and show before/after metrics plus a reviewable diff.
- Document how to start the dashboard, configure runners and the agent runtime,
  and interpret each metric. The initial release is complete when all four
  category surfaces work with documented test fixtures and unsupported metrics
  are clearly labeled.

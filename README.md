# shieldsup

Shields up captain! A dashboard that imports a project from a Git URL and shows current test coverage
for unit, integration, accessibility, and end-to-end (e2e) tests. It also shows
what changes when AI agents generate new tests. The dashboard is intended to
support multiple languages; the first implementation targets JavaScript and
TypeScript projects with Vitest, Playwright, and the accessibility tool
described below. The dashboard and service themselves are written in Python.

## Architecture and implementation plan

This is a plan only. The repository currently contains no application, tests, or
dependencies. The proposed stack is Python 3, with Streamlit for the dashboard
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

Once the application has been scaffolded, install its dependencies and run its
tests from the activated environment:

```text
python -m pip install -e ".[dev]"
python -m pytest
```

The `.[dev]` extra and the pytest suite are planned, not available yet. Keep
`.venv` out of version control. The dashboard startup command will be documented
when the application is scaffolded.

### 1. Project import and coverage dashboard

- Start a local dashboard at a documented URL (for example, `http://localhost:8501`).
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

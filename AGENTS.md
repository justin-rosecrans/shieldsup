# Agent guide

## Project and commands

shieldsup is a Python 3.11+ service and Streamlit dashboard for inspecting test
coverage from imported Git projects. The dashboard uses `shieldsup/dashboard.py`,
the service is in `shieldsup/service.py`, and the shared result types are in
`shieldsup/models.py`. Runner detection is in `shieldsup/adapters.py`; runner
execution and reports are in `shieldsup/runners.py`.

Use the project virtual environment. From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m shieldsup
```

On macOS or Linux:

```bash
./.venv/bin/python -m pytest -q
./.venv/bin/python -m shieldsup
```

If it does not exist, create it with `python -m venv .venv` and install
development dependencies with `python -m pip install -e ".[dev]"` from that
environment. The dashboard defaults to `http://localhost:8081`.

## Working conventions

- Keep unit, integration, accessibility, and e2e results separate. Preserve
  missing metrics as `None`; never convert them to zero or invent coverage.
- Keep baseline runs read-only for original local checkouts. Managed Git
  checkouts are stored under the shieldsup data directory; runner execution
  uses disposable copies and must not write to the original checkout.
- Do not install dependencies automatically or substitute a different
  accessibility tool for the unconfirmed `evinced` adapter.
- Use the existing result types and update the dashboard, docs, and focused tests
  when changing visible results. Demo data is explicitly synthetic.
- Coverage shields show red/broken below 60%, yellow/partially broken from 60%
  to below 80%, and green/intact at 80% or above. Missing coverage stays neutral
  and says `Not reported`.
- Keep changes surgical and run the relevant tests, preferably the full pytest
  suite when changing shared service or model behavior.

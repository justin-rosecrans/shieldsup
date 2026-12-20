"""Read-only project inspection and managed Git URL checkouts."""

import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


class ProjectError(Exception):
    """A project could not be imported or inspected."""


@dataclass(frozen=True)
class Source:
    kind: str
    value: str
    name: str


def is_git_url(value: str) -> bool:
    return "://" in value or re.fullmatch(r"[^@\s/:]+@[^:\s/]+:[^\s]+", value) is not None


def normalize_source(value: str) -> Source:
    value = value.strip()
    if not value or "\x00" in value:
        raise ProjectError("Enter a Git URL or a local project path.")
    if value.startswith(("-", "http://-", "https://-", "ssh://-", "git://-")):
        raise ProjectError("A project source cannot start with '-'.")
    if "://" in value:
        try:
            parsed = urlsplit(value)
        except ValueError as error:
            raise ProjectError("Enter a valid Git URL.") from error
        if (parsed.scheme not in {"https", "http", "ssh", "git", "file"}
                or (parsed.scheme != "file" and not parsed.hostname)
                or (parsed.scheme == "file" and (parsed.netloc not in {"", "localhost"} or not parsed.path))
                or parsed.password is not None or parsed.query or parsed.fragment
                or any(character.isspace() for character in value)):
            raise ProjectError("Use an HTTP(S), SSH, Git, or file Git URL without credentials, query, or fragment.")
        if parsed.scheme == "file" and parsed.hostname not in {None, "localhost"}:
            raise ProjectError("File Git URLs must point to this machine.")
        path = parsed.path.rstrip("/")
        if not path:
            raise ProjectError("The Git URL must include a repository path.")
        name = path.rsplit("/", 1)[-1]
        return Source("url", value, name.removesuffix(".git") or "project")
    scp = re.fullmatch(r"[^@\s/:]+@[^:\s/]+:(?P<path>[^\s]+)", value)
    if scp:
        name = scp.group("path").rstrip("/").rsplit("/", 1)[-1]
        return Source("url", value, name.removesuffix(".git") or "project")
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value) and not Path(value).is_absolute():
        raise ProjectError("Unsupported Git URL scheme; enter a valid URL or local path.")
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise ProjectError(f"Local project directory does not exist: {path}")
    return Source("local", str(path), path.name or str(path))


def validate_ref(ref: str) -> str:
    ref = ref.strip()
    if ref.startswith("-") or any(character.isspace() for character in ref) or "\x00" in ref:
        raise ProjectError("Enter a single Git ref (branch, tag, or commit), not an option or whitespace.")
    return ref


def _git(path: Path, *arguments: str, timeout: int = 30) -> str:
    try:
        result = subprocess.run(
            ["git", *arguments], cwd=path, capture_output=True, text=True,
            timeout=timeout, check=False,
        )
    except FileNotFoundError as error:
        raise ProjectError("Git is required to import Git projects; install Git and retry.") from error
    except subprocess.TimeoutExpired as error:
        raise ProjectError(f"Git timed out after {timeout} seconds.") from error
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ProjectError(detail or f"Git exited with status {result.returncode}.")
    return result.stdout.strip()


def is_git(path: Path) -> bool:
    try:
        output = _git(path, "rev-parse", "--is-inside-work-tree")
    except ProjectError as error:
        if "not a git repository" in str(error).lower():
            return False
        raise
    return output == "true"


def commit(path: Path, ref: str = "") -> str | None:
    if not is_git(path):
        if ref:
            raise ProjectError("A Git ref requires a Git repository.")
        return None
    if ref:
        refs = [ref]
        if ref.startswith("refs/heads/"):
            refs.append(ref.replace("refs/heads/", "refs/remotes/origin/", 1))
        elif not ref.startswith("refs/"):
            refs.append(f"refs/remotes/origin/{ref}")
        for candidate in refs:
            try:
                return _git(path, "rev-parse", "--verify", "--end-of-options", f"{candidate}^{{commit}}")
            except ProjectError as error:
                if candidate == refs[-1]:
                    raise ProjectError(f"Git ref '{ref}' could not be resolved: {error}") from error
                if "needed a single revision" not in str(error).lower():
                    raise
        return None
    return _git(path, "rev-parse", "--verify", "HEAD")


def remove_checkout(path: Path) -> None:
    if not path.exists():
        return

    def retry(function, filename, error):
        if not isinstance(error, PermissionError):
            raise error
        Path(filename).chmod(Path(filename).stat().st_mode | stat.S_IWUSR)
        function(filename)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=retry)
    else:
        shutil.rmtree(path, onerror=lambda function, filename, details: retry(function, filename, details[1]))


def checkout_source(source: Source, ref: str, target: Path) -> tuple[Path, str | None]:
    if source.kind == "local":
        path = Path(source.value)
        if not path.is_dir():
            raise ProjectError(f"Local project directory does not exist: {path}")
        baseline = commit(path, ref)
        if not ref:
            return path, baseline
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        repository = source.value
        _git(target.parent, "clone", "--no-checkout", "--", repository, str(target), timeout=120)
        baseline = commit(target, ref)
        if not baseline:
            raise ProjectError("The Git repository has no commits.")
        _git(target, "checkout", "--detach", baseline)
        return target, baseline
    except (ProjectError, OSError):
        remove_checkout(target)
        raise


def refresh_checkout(path: Path, ref: str) -> str:
    if not path.is_dir():
        raise ProjectError(f"Project checkout is no longer available: {path}")
    _git(path, "fetch", "--tags", "origin", timeout=120)
    if ref.startswith("refs/heads/"):
        ref = ref.removeprefix("refs/heads/")
        target = f"refs/remotes/origin/{ref}"
    elif ref.startswith("refs/"):
        target = ref
    elif ref:
        remote = f"refs/remotes/origin/{ref}"
        branches = _git(path, "for-each-ref", "--format=%(refname)", remote).splitlines()
        target = remote if remote in branches else ref
    else:
        _git(path, "remote", "set-head", "origin", "--auto", timeout=120)
        target = "refs/remotes/origin/HEAD"
    baseline = commit(path, target)
    if not baseline:
        raise ProjectError("The Git repository has no commits.")
    if commit(path) == baseline:
        return baseline
    upstream = set(_git(path, "diff", "--name-only", "-z", "HEAD", baseline).split("\0"))
    local = set(_git(path, "diff", "--name-only", "-z", "HEAD").split("\0"))
    overlapping = sorted((upstream & local) - {""})
    for name in overlapping:
        if not (path / name).is_file():
            raise ProjectError(f"Cannot refresh Git checkout: local changes overlap with upstream in {name}.")
        target_files = _git(path, "ls-tree", "--name-only", "-z", baseline, "--", name).split("\0")
        if name not in target_files:
            raise ProjectError(f"Cannot refresh Git checkout: local changes overlap with upstream in {name}.")
        working = _git(path, "hash-object", f"--path={name}", "--", name)
        incoming = _git(path, "rev-parse", f"{baseline}:{name}")
        if working != incoming:
            raise ProjectError(f"Cannot refresh Git checkout: local changes overlap with upstream in {name}.")
    # Git's merge checkout accepts identical local and incoming edits without discarding either.
    _git(path, "checkout", "--detach", *(["--merge"] if overlapping else []), baseline)
    return baseline

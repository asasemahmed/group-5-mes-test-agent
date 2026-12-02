"""The experiment manifest (experiment.json) and the frozen copy of the inputs (design 6.8).

The manifest is written once, before any worker starts, and never rewritten. A resume
recomputes it and refuses if anything that defines the experiment differs.

Files changing during a benchmark (review point, design section 16): the runner copies the
execution inputs into `<folder>/snapshot/` and every worker runs from that copy, so editing
the working tree while a benchmark runs cannot change what later workers execute. The copy
is checked against the manifest's input hash before each start of the runner.
"""

import hashlib
import shutil
import subprocess
from pathlib import Path

MANIFEST_FILE = "experiment.json"
SNAPSHOT_DIR = "snapshot"
FAKE_DIR = "fake_llm"

HASHED_DIRS = ("src", "data", "tests/agent_tests")
HASHED_FILES = ("requirements.txt",)
HASHED_SUFFIXES = (".py", ".js", ".html", ".css", ".csv", ".json", ".yaml")
GENERATED = ("__pycache__",)

PROMPT_FILE = "src/agent/prompts.py"
OBSERVER_FILE = "src/agent/page_script.js"
FROZEN_FILES = (PROMPT_FILE, OBSERVER_FILE)
AGENT_TAG = "agent-v1"

# What defines an experiment: a resume must match all of these.
COMPARED = ("mode", "model", "temperature", "observation_mode", "step_retries", "prompt_hash", "observer_hash",
            "inputs_hash", "fake_hash", "limits", "seed", "planned_runs")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_sha256(data: bytes) -> str:
    """Hash of a text file's content, the same on every system: Git for Windows checks files
    out with CRLF line ends by default, the repository and the tag hold LF."""
    return sha256(data.replace(b"\r\n", b"\n"))


def _is_generated(path: Path) -> bool:
    return any(part in GENERATED for part in path.parts)


def input_files(root: Path) -> list[Path]:
    """The hashed execution inputs under `root`, as paths relative to it, sorted."""
    root = Path(root)
    files = [Path(f) for f in HASHED_FILES if (root / f).is_file()]
    for folder in HASHED_DIRS:
        for path in (root / folder).rglob("*"):
            relative = path.relative_to(root)
            if path.is_file() and path.suffix in HASHED_SUFFIXES and not _is_generated(relative):
                files.append(relative)
    return sorted(files, key=lambda p: p.as_posix())


def tree_hash(root: Path, files: list[Path] | None = None) -> str:
    digest = hashlib.sha256()
    for relative in input_files(root) if files is None else files:
        digest.update(relative.as_posix().encode() + b"\0")
        digest.update(text_sha256((Path(root) / relative).read_bytes()).encode() + b"\n")
    return digest.hexdigest()


def fake_hash(folder: Path | None) -> str | None:
    if folder is None:
        return None
    files = sorted(p for p in Path(folder).glob("*.json"))
    return sha256(b"".join(p.name.encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") for p in files))


def prompt_hash(root: Path) -> str:
    """SHA-256 of SYSTEM_PROMPT as the worker will load it (docs/evaluation_protocol.md)."""
    namespace: dict = {}
    exec(compile((Path(root) / PROMPT_FILE).read_text(encoding="utf-8"), PROMPT_FILE, "exec"), namespace)  # noqa: S102
    return sha256(namespace["SYSTEM_PROMPT"].encode())


def observer_hash(root: Path) -> str:
    return text_sha256((Path(root) / OBSERVER_FILE).read_bytes())


def make_snapshot(source_root: Path, folder: Path, fake_llm: Path | None) -> Path:
    """Copy the execution inputs (and the scripted replies) into the experiment folder."""
    snapshot = Path(folder) / SNAPSHOT_DIR
    if snapshot.exists():
        shutil.rmtree(snapshot)
    ignore = shutil.ignore_patterns(*GENERATED)
    for name in HASHED_DIRS:
        shutil.copytree(Path(source_root) / name, snapshot / name, ignore=ignore)
    for name in HASHED_FILES:
        shutil.copy2(Path(source_root) / name, snapshot / name)
    if fake_llm is not None:
        shutil.copytree(fake_llm, snapshot / FAKE_DIR, ignore=ignore)
    return snapshot


def git_info(root: Path) -> dict:
    """Commit, clean worktree and whether the frozen agent files equal the tag."""
    def git(*args) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=root, capture_output=True)

    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain")
    matches = True
    for path in FROZEN_FILES:
        tagged = git("show", f"{AGENT_TAG}:{path}")
        if tagged.returncode != 0 or text_sha256(tagged.stdout) != text_sha256((Path(root) / path).read_bytes()):
            matches = False
    return {"commit": commit.stdout.decode().strip() if commit.returncode == 0 else None,
            "clean": status.returncode == 0 and not status.stdout.strip(),
            "agent_matches_tag": matches, "tag": AGENT_TAG}


def differences(saved: dict, current: dict) -> list[str]:
    """Names of the defining fields that differ between two manifests."""
    return [key for key in COMPARED if saved.get(key) != current.get(key)]

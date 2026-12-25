"""Build the bundled Blood board on first use and cache the executable."""

import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile


def _source_dir():
    # Both the checkout and the wheel place board alongside the Python package.
    return Path(__file__).resolve().parent.parent / "board"


def binary():
    """Return the absolute path to the cached native board executable."""
    source = _source_dir()
    files = sorted(source.glob("*.blood"))
    if not (source / "package.blood").is_file() or not files:
        raise RuntimeError("Bundled board sources are missing; reinstall trochia.")

    digest = hashlib.sha256()
    digest.update((platform.system() + "\0" + platform.machine()).encode())
    for file in files:
        digest.update(file.name.encode() + b"\0" + file.read_bytes() + b"\0")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "trochia" / "board"
    cache = cache.expanduser().resolve()
    target = cache / digest.hexdigest()
    if target.is_file() and os.access(target, os.X_OK):
        return str(target)

    compiler = shutil.which("blood")
    if not compiler:
        fallback = Path.home() / ".blood" / "bin" / "blood"
        if fallback.is_file() and os.access(fallback, os.X_OK):
            compiler = str(fallback)
    if not compiler:
        raise RuntimeError("Blood is required for the board TUI. Install Blood and add it to PATH (or ~/.blood/bin/blood), then retry.")

    try:
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="build-", dir=str(cache)) as tmp:
            project = Path(tmp) / "source"
            project.mkdir()
            for file in files:
                shutil.copyfile(file, project / file.name)
            output = Path(tmp) / "board"
            result = subprocess.run([compiler, "build", "-o", str(output)], cwd=str(project),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if result.returncode or not output.is_file():
                detail = (result.stderr or result.stdout).strip()
                raise RuntimeError("Blood failed to build the board TUI. Check your Blood installation and retry." + ("\n" + detail if detail else ""))
            output.chmod(output.stat().st_mode | 0o111)
            os.replace(str(output), str(target))
    except OSError as exc:
        raise RuntimeError("Could not build or cache the board TUI: %s" % exc) from exc
    return str(target)

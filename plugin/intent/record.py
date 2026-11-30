"""Loader for the requirements record.

Stdlib only. YAML is read through `yq -o=json` (mikefarah v4) as a subprocess,
never hand-parsed. Every failure raises RecordError with a one-line message.
"""
import json
import shutil
import subprocess


class RecordError(Exception):
    pass


NEED_YQ = ("yq v4 (mikefarah) is needed to read the requirements record. "
           "Install it from https://github.com/mikefarah/yq.")


def _one_line(text: str) -> str:
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    return lines[0] if lines else "unknown error"


def _yq() -> str:
    path = shutil.which("yq")
    if not path:
        raise RecordError(NEED_YQ)
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        raise RecordError(NEED_YQ)
    if "mikefarah" not in out or "version v4" not in out:
        raise RecordError(NEED_YQ)
    return path


def load_bytes(data: bytes) -> dict:
    yq = _yq()
    try:
        p = subprocess.run([yq, "-o=json", "."], input=data, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise RecordError(f"yq failed: {_one_line(str(e))}")
    if p.returncode != 0:
        raise RecordError("can't read the record: " + _one_line(p.stderr.decode("utf-8", "replace")))
    try:
        return json.loads(p.stdout)
    except ValueError as e:
        raise RecordError(f"can't read the record: {_one_line(str(e))}")


def load_path(path: str) -> dict:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise RecordError(f"can't read {path}: {e.strerror}")
    return load_bytes(data)

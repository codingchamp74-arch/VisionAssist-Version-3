"""Download MediaPipe files and install the offline Vosk voice model."""

from __future__ import annotations

import hashlib
import http.client
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import PurePosixPath
from typing import Callable, Sequence

ProgressFn = Callable[[float, str], None]


def _report(progress: ProgressFn | None, fraction: float, text: str) -> None:
    if progress is not None:
        progress(max(0.0, min(1.0, fraction)), text)


def _download(url: str, dest: str, progress: ProgressFn | None, label: str) -> None:
    """Retry network failures, resuming a partial transfer if Range is supported."""
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    tmp = dest + ".part"
    last_error: Exception | None = None

    for attempt in range(3):
        offset = os.path.getsize(tmp) if os.path.exists(tmp) else 0
        headers = {"User-Agent": "VisionAssist/3 (offline voice model installer)"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = urllib.request.Request(url, headers=headers)

        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                partial = getattr(response, "status", 200) == 206
                if partial:
                    start = response.headers.get("Content-Range", "").split(" ")[-1].split("-")[0]
                    if start != str(offset):
                        os.remove(tmp)
                        raise RuntimeError("Server returned an invalid resume position")
                else:
                    offset = 0  # Server ignored Range; restart the file cleanly.

                length = int(response.headers.get("Content-Length") or 0)
                total = offset + length if length else 0
                done = offset
                with open(tmp, "ab" if partial else "wb") as output:
                    while True:
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        output.write(chunk)
                        done += len(chunk)
                        if total:
                            _report(progress, done / total,
                                    f"{label} {done / 1e6:.1f} / {total / 1e6:.1f} MB")
                if total and done != total:
                    raise RuntimeError(f"Transfer stopped after {done / 1e6:.1f} of {total / 1e6:.1f} MB")
            os.replace(tmp, dest)
            return
        except (OSError, urllib.error.URLError, http.client.IncompleteRead, RuntimeError) as exc:
            last_error = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (408, 429) and exc.code < 500:
                break  # Permanent HTTP errors should go straight to a mirror.
            if attempt < 2:
                _report(progress, 0.0, f"{label}: interrupted, retrying ({attempt + 2}/3)...")
                time.sleep(0.5 * (attempt + 1))

    raise RuntimeError(f"{label} failed from {url}: {last_error}") from last_error


def ensure_file(path: str, url: str, min_bytes: int = 1_000_000,
                progress: ProgressFn | None = None, label: str = "Downloading model") -> str:
    """Return ``path``, downloading it first if it is missing or truncated."""
    if os.path.exists(path) and os.path.getsize(path) >= min_bytes:
        return path
    _download(url, path, progress, label)
    if os.path.getsize(path) < min_bytes:
        os.remove(path)
        raise RuntimeError(f"Downloaded file is too small: {url}")
    return path


def model_dir_ready(path: str) -> bool:
    """A Vosk model directory is usable once it contains its acoustic model."""
    return os.path.isdir(path) and os.path.exists(os.path.join(path, "am", "final.mdl"))


def _validate_archive(archive: str, min_bytes: int, expected_sha256: str | None) -> None:
    if os.path.getsize(archive) < min_bytes:
        raise RuntimeError("Voice model archive is incomplete. Try again or import a downloaded ZIP.")
    if expected_sha256:
        digest = hashlib.sha256()
        with open(archive, "rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest().lower() != expected_sha256.lower():
            raise RuntimeError("Voice model archive checksum mismatch. Try another source.")
    if not zipfile.is_zipfile(archive):
        raise RuntimeError("Voice model is not a valid ZIP archive.")


def _extract_archive(archive: str, temp_dir: str, destination: str) -> None:
    folder = os.path.basename(os.path.normpath(destination))
    with zipfile.ZipFile(archive) as zf:
        members = zf.infolist()
        total_size = 0
        if not members or len(members) > 10_000:
            raise RuntimeError("Unexpected archive layout for the voice model.")
        for member in members:
            parts = PurePosixPath(member.filename).parts
            if not parts or parts[0] != folder or ".." in parts or member.filename.startswith("/"):
                raise RuntimeError("Unexpected archive layout for the voice model.")
            if ((member.external_attr >> 16) & 0o170000) == 0o120000:
                raise RuntimeError("Voice model archive contains a symlink.")
            total_size += member.file_size
            if total_size > 1_000_000_000:
                raise RuntimeError("Voice model archive is unexpectedly large.")
        if zf.testzip() is not None:
            raise RuntimeError("Voice model archive is corrupt. Try downloading it again.")
        zf.extractall(temp_dir)

    extracted = os.path.join(temp_dir, folder)
    if not model_dir_ready(extracted):
        raise RuntimeError("Unexpected archive layout for the voice model (missing am/final.mdl).")
    if os.path.exists(destination):
        shutil.rmtree(destination)
    shutil.move(extracted, destination)


def ensure_zip_dir(dir_path: str, url: str, min_bytes: int,
                   progress: ProgressFn | None = None, label: str = "Downloading voice model",
                   *, mirrors: Sequence[str] = (), archive_path: str | None = None,
                   expected_sha256: str | None = None) -> str:
    """Install a Vosk ZIP using network fallbacks or an already-downloaded ZIP."""
    if model_dir_ready(dir_path):
        _report(progress, 1.0, "Voice model is already installed")
        return dir_path

    parent = os.path.dirname(os.path.abspath(dir_path)) or "."
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp_dir:
        if archive_path is not None:
            archive = os.path.abspath(archive_path)
            if not os.path.isfile(archive):
                raise FileNotFoundError(f"Voice model ZIP not found: {archive}")
            _report(progress, 0.82, "Verifying the selected voice model ZIP...")
            _validate_archive(archive, min_bytes, None)
        else:
            archive = os.path.join(tmp_dir, "model.zip")
            sources = (url, *mirrors)
            last_error: Exception | None = None
            for index, source in enumerate(sources):
                try:
                    if index:
                        _report(progress, 0.0, f"Trying another voice model server ({index + 1}/{len(sources)})...")
                    _download(source, archive,
                              lambda fraction, text: _report(progress, fraction * 0.80, text), label)
                    _report(progress, 0.82, "Verifying voice model archive...")
                    _validate_archive(archive, min_bytes, expected_sha256)
                    break
                except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
                    last_error = exc
                    for path in (archive, archive + ".part"):
                        if os.path.exists(path):
                            os.remove(path)
            else:
                raise RuntimeError(
                    "Could not download the voice model from any source. "
                    f"Last error: {last_error}. Check the connection, or use Import ZIP.") from last_error

        _report(progress, 0.88, "Unpacking voice model...")
        _extract_archive(archive, tmp_dir, dir_path)
        _report(progress, 1.0, "Voice model installed")
    return dir_path

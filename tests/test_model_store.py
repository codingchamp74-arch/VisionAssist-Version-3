"""Tests for model downloads: the zip unpacking that installs the Vosk voice model."""

from __future__ import annotations

import os
import hashlib
import io
import zipfile

import pytest

from src import model_store


def _fake_vosk_zip(path, folder: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{folder}/am/final.mdl", b"x" * 64)
        zf.writestr(f"{folder}/conf/model.conf", "--sample-frequency=16000\n")
        zf.writestr(f"{folder}/graph/HCLr.fst", b"y" * 32)


def test_model_dir_ready_requires_acoustic_model(tmp_path):
    assert not model_store.model_dir_ready(str(tmp_path / "missing"))
    (tmp_path / "empty").mkdir()
    assert not model_store.model_dir_ready(str(tmp_path / "empty"))


def test_zip_is_unpacked_into_expected_folder(tmp_path, monkeypatch):
    folder = "vosk-model-small-en-us-0.15"
    source = tmp_path / "source.zip"
    _fake_vosk_zip(source, folder)

    def fake_download(url, dest, progress, label):
        with open(source, "rb") as src, open(dest, "wb") as out:
            out.write(src.read())

    monkeypatch.setattr(model_store, "_download", fake_download)
    target = tmp_path / "models" / folder
    result = model_store.ensure_zip_dir(str(target), "http://example/model.zip", min_bytes=10)

    assert result == str(target)
    assert model_store.model_dir_ready(str(target))
    assert os.path.exists(target / "conf" / "model.conf")
    # no temporary folders left behind next to the model
    leftovers = [p for p in (tmp_path / "models").iterdir() if p.name != folder]
    assert leftovers == []


def test_zip_with_wrong_layout_is_rejected(tmp_path, monkeypatch):
    source = tmp_path / "bad.zip"
    with zipfile.ZipFile(source, "w") as zf:
        zf.writestr("something-else/readme.txt", "nope")

    def fake_download(url, dest, progress, label):
        with open(source, "rb") as src, open(dest, "wb") as out:
            out.write(src.read())

    monkeypatch.setattr(model_store, "_download", fake_download)
    with pytest.raises(RuntimeError, match="layout"):
        model_store.ensure_zip_dir(str(tmp_path / "models" / "vosk-model"), "http://x", min_bytes=1)


def test_existing_model_is_not_downloaded_again(tmp_path, monkeypatch):
    folder = tmp_path / "vosk-model"
    (folder / "am").mkdir(parents=True)
    (folder / "am" / "final.mdl").write_bytes(b"x")

    def boom(*_args, **_kwargs):
        raise AssertionError("should not download")

    monkeypatch.setattr(model_store, "_download", boom)
    assert model_store.ensure_zip_dir(str(folder), "http://x", min_bytes=1) == str(folder)


def test_falls_back_to_mirror_after_failed_download(tmp_path, monkeypatch):
    folder = "vosk-model-small-en-us-0.15"
    archive = tmp_path / "source.zip"
    _fake_vosk_zip(archive, folder)
    calls = []

    def fake_download(url, dest, progress, label):
        calls.append(url)
        if url == "https://primary.example/model.zip":
            raise RuntimeError("Connection timed out")
        with open(archive, "rb") as source, open(dest, "wb") as output:
            output.write(source.read())

    monkeypatch.setattr(model_store, "_download", fake_download)
    target = tmp_path / "models" / folder
    model_store.ensure_zip_dir(
        str(target), calls_url := "https://primary.example/model.zip", min_bytes=10,
        mirrors=("https://mirror.example/model.zip",))

    assert calls == [calls_url, "https://mirror.example/model.zip"]
    assert model_store.model_dir_ready(str(target))


def test_imports_existing_zip_without_network(tmp_path, monkeypatch):
    folder = "vosk-model-small-en-us-0.15"
    archive = tmp_path / "downloaded-model.zip"
    _fake_vosk_zip(archive, folder)
    monkeypatch.setattr(model_store, "_download", lambda *_: pytest.fail("Network should not be used"))
    target = tmp_path / "models" / folder

    model_store.ensure_zip_dir(
        str(target), "https://primary.example/model.zip", min_bytes=10,
        archive_path=str(archive))

    assert model_store.model_dir_ready(str(target))
    assert archive.exists()  # Importing never deletes the user's ZIP.


def test_invalid_checksum_tries_next_server(tmp_path, monkeypatch):
    folder = "vosk-model-small-en-us-0.15"
    archive = tmp_path / "good.zip"
    _fake_vosk_zip(archive, folder)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    calls = []

    def fake_download(url, dest, progress, label):
        calls.append(url)
        with open(dest, "wb") as output:
            output.write(b"not the same archive" if url == "bad" else archive.read_bytes())

    monkeypatch.setattr(model_store, "_download", fake_download)
    target = tmp_path / "models" / folder
    model_store.ensure_zip_dir(str(target), "bad", min_bytes=1,
                               mirrors=("good",), expected_sha256=digest)
    assert calls == ["bad", "good"]
    assert model_store.model_dir_ready(str(target))


def test_retries_truncated_transfer_with_range(tmp_path, monkeypatch):
    payload = b"Vosk model contents"
    requests = []

    class Response(io.BytesIO):
        def __init__(self, data, status, headers):
            super().__init__(data)
            self.status = status
            self.headers = headers

    def fake_urlopen(request, timeout):
        requests.append(request.headers.get("Range"))
        if len(requests) == 1:
            return Response(payload[:6], 200, {"Content-Length": str(len(payload))})
        return Response(payload[6:], 206, {
            "Content-Length": str(len(payload) - 6),
            "Content-Range": f"bytes 6-{len(payload) - 1}/{len(payload)}",
        })

    monkeypatch.setattr(model_store.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(model_store.time, "sleep", lambda *_: None)
    target = tmp_path / "model.zip"
    model_store._download("https://example.com/model.zip", str(target), None, "Model")

    assert requests == [None, "bytes=6-"]
    assert target.read_bytes() == payload
    assert not (tmp_path / "model.zip.part").exists()


def test_rejects_zip_path_traversal(tmp_path):
    folder = "vosk-model-small-en-us-0.15"
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(f"{folder}/am/final.mdl", b"valid")
        zf.writestr(f"{folder}/../outside.txt", b"escape")

    target = tmp_path / "models" / folder
    with pytest.raises(RuntimeError, match="layout"):
        model_store.ensure_zip_dir(str(target), "unused", min_bytes=1,
                                   archive_path=str(archive))
    assert not (tmp_path / "outside.txt").exists()
    assert not target.exists()

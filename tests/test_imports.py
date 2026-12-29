from __future__ import annotations

import io
import stat
import zipfile
from pathlib import Path

import pytest

from forest_atlas.domain.models import AtlasError
from forest_atlas.ui.imports import import_uploaded_files, import_zip


class Uploaded:
    def __init__(self, name: str, data: bytes):
        self.name = name
        self._data = data

    def getvalue(self) -> bytes:
        return self._data


def make_zip(entries: list[tuple[str, bytes]]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return output.getvalue()


def test_directory_upload_preserves_project_files_and_ignores_cache(tmp_path: Path):
    root = import_uploaded_files([
        Uploaded("demo/pkg/main.py", b"def run(): pass\n"),
        Uploaded("demo/pkg/README.md", b"ignored\n"),
        Uploaded("demo/build/generated.py", b"ignored\n"),
        Uploaded("demo/__pycache__/cached.py", b"ignored\n"),
    ], tmp_path)
    assert root.parent == tmp_path / "imports"
    assert (root / "demo/pkg/main.py").read_text(encoding="utf-8") == "def run(): pass\n"
    assert (root / "demo/pkg/README.md").read_text(encoding="utf-8") == "ignored\n"
    assert not (root / "demo/build/generated.py").exists()


def test_directory_upload_ignores_repo_research_assets(tmp_path: Path):
    root = import_uploaded_files([
        Uploaded("demo/main.py", b"def run(): pass\n"),
        Uploaded("demo/.repo_research/requests/ext/requests-logo.ai", b"x" * (2 * 1024 * 1024 + 1)),
    ], tmp_path)
    assert (root / "demo/main.py").exists()
    assert not (root / "demo/.repo_research/requests/ext/requests-logo.ai").exists()


def test_directory_upload_accepts_file_above_legacy_2_mb_limit(tmp_path: Path):
    root = import_uploaded_files([
        Uploaded("demo/main.py", b"def run(): pass\n"),
        Uploaded("demo/assets/source-map.bin", b"x" * (2 * 1024 * 1024 + 1)),
    ], tmp_path)
    assert (root / "demo/assets/source-map.bin").stat().st_size == 2 * 1024 * 1024 + 1


def test_directory_upload_rejects_file_above_25_mb_limit(tmp_path: Path):
    with pytest.raises(AtlasError, match="25 MB"):
        import_uploaded_files([
            Uploaded("demo/main.py", b"def run(): pass\n"),
            Uploaded("demo/assets/too-large.bin", b"x" * (25 * 1024 * 1024 + 1)),
        ], tmp_path)


def test_zip_upload_accepts_file_above_legacy_2_mb_limit(tmp_path: Path):
    root = import_zip(make_zip([
        ("demo/main.py", b"def run(): pass\n"),
        ("demo/assets/source-map.bin", b"x" * (2 * 1024 * 1024 + 1)),
    ]), "demo.zip", tmp_path)
    assert (root / "demo/assets/source-map.bin").stat().st_size == 2 * 1024 * 1024 + 1


def test_zip_import_rejects_traversal_and_symlinks(tmp_path: Path):
    with pytest.raises(AtlasError, match="路径"):
        import_zip(make_zip([("../escape.py", b"x")]), "bad.zip", tmp_path)

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        info = zipfile.ZipInfo("link.py")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, b"target.py")
    with pytest.raises(AtlasError, match="符号链接"):
        import_zip(output.getvalue(), "bad.zip", tmp_path)


def test_zip_import_copies_assets_and_rejects_project_without_python(tmp_path: Path):
    root = import_zip(make_zip([
        ("project/src/main.py", b"print('ok')\n"),
        ("project/notes.txt", b"ignored"),
        ("project/.ruff_cache/cache.py", b"ignored"),
    ]), "demo.zip", tmp_path)
    assert (root / "project/src/main.py").exists()
    assert (root / "project/notes.txt").read_text(encoding="utf-8") == "ignored"
    assert not (root / "project/.ruff_cache/cache.py").exists()

    with pytest.raises(AtlasError, match="Python"):
        import_zip(make_zip([("readme.md", b"none")]), "empty.zip", tmp_path)


def test_upload_keeps_project_metadata_but_skips_environment_secrets(tmp_path: Path):
    root = import_uploaded_files([
        Uploaded("demo/pyproject.toml", b"[project]\nname='demo'\n"),
        Uploaded("demo/.env", b"TOKEN=private\n"),
        Uploaded("demo/main.py", b"print('ok')\n"),
    ], tmp_path)
    assert (root / "demo/pyproject.toml").exists()
    assert not (root / "demo/.env").exists()


def test_upload_rejects_absolute_and_duplicate_paths(tmp_path: Path):
    with pytest.raises(AtlasError, match="路径"):
        import_uploaded_files([Uploaded("C:/outside.py", b"x")], tmp_path)
    with pytest.raises(AtlasError, match="重复"):
        import_uploaded_files([
            Uploaded("pkg/main.py", b"x"),
            Uploaded("pkg\\main.py", b"y"),
        ], tmp_path)


def test_directory_upload_accepts_2000_files(tmp_path: Path):
    files = [Uploaded(f"pkg/{index}.py", b"x") for index in range(2000)]
    root = import_uploaded_files(files, tmp_path)
    assert (root / "pkg/1999.py").exists()


def test_zip_upload_accepts_2000_files(tmp_path: Path):
    archive = make_zip([(f"pkg/{index}.py", b"x") for index in range(2000)])
    root = import_zip(archive, "large.zip", tmp_path)
    assert (root / "pkg/1999.py").exists()


def test_upload_rejects_source_total_over_50_mb(tmp_path: Path):
    chunk = b"x" * (2 * 1024 * 1024)
    files = [Uploaded(f"pkg/{index}.py", chunk) for index in range(25)]
    files.append(Uploaded("pkg/over-limit.py", b"x"))
    with pytest.raises(AtlasError, match="50 MB"):
        import_uploaded_files(files, tmp_path)

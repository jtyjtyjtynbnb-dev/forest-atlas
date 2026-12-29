from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def sample_project(tmp_path: Path) -> Path:
    root = tmp_path / "中文 空格 项目"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pkg" / "__init__.py").write_text("from .core import run\n", encoding="utf-8")
    (root / "pkg" / "store.py").write_text(
        "import sqlite3\n\n\n"
        "class Repository:\n"
        "    def __init__(self, path):\n"
        "        self.path = path\n\n"
        "    def save(self, value):\n"
        "        with sqlite3.connect(self.path) as conn:\n"
        "            conn.execute('insert into t values (?)', (value,))\n"
        "        return self.count()\n\n"
        "    def count(self):\n"
        "        return 1\n",
        encoding="utf-8",
    )
    (root / "pkg" / "core.py").write_text(
        "from dataclasses import dataclass\n"
        "from .store import Repository\n\n\n"
        "@dataclass\n"
        "class Item:\n"
        "    value: int\n\n\n"
        "def binary_search(values, target):\n"
        "    low, high = 0, len(values) - 1\n"
        "    while low <= high:\n"
        "        mid = (low + high) // 2\n"
        "        if values[mid] == target:\n"
        "            return mid\n"
        "        if values[mid] < target:\n"
        "            low = mid + 1\n"
        "        else:\n"
        "            high = mid - 1\n"
        "    return -1\n\n\n"
        "def run(x):\n"
        "    try:\n"
        "        index = binary_search([1, 2, 3], x)\n"
        "        return Repository(':memory:').save(index)\n"
        "    except Exception:\n"
        "        return 0\n",
        encoding="utf-8",
    )
    (root / "tests" / "test_core.py").write_text(
        "from pkg.core import run\n\n\n"
        "def test_run():\n"
        "    assert run(2) is not None\n",
        encoding="utf-8",
    )
    return root

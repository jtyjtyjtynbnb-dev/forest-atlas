from __future__ import annotations

import time
from pathlib import Path

from forest_atlas.adapters.python_parser import ParserConfig, PythonParser
from forest_atlas.domain.models import Snapshot


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _parse(root: Path):
    result = PythonParser(root, project_id="p").parse()
    names = {node.key: node.qualified_name for node in result.nodes}
    edges = {(edge.kind, names[edge.source], names[edge.target]) for edge in result.edges}
    evidence = {(names[item.node_key], item.predicate, item.value) for item in result.evidence}
    return result, names, edges, evidence


def test_parser_does_not_execute_target(tmp_path: Path):
    marker = tmp_path / "executed"
    (tmp_path / "danger.py").write_text(f"open({str(marker)!r}, 'w').write('bad')\n\ndef f(x):\n    return x\n",
                                        encoding="utf-8")
    result = PythonParser(tmp_path, project_id="p").parse()
    assert not marker.exists()
    assert any(n.qualified_name == "f" for n in result.nodes)


def test_parser_accepts_file_above_legacy_2_mb_limit(tmp_path: Path):
    (tmp_path / "large.py").write_text("#" + "x" * (2 * 1024 * 1024), encoding="utf-8")
    result = PythonParser(tmp_path).parse()
    assert result.counts["parsed"] == 1
    assert result.coverage == "complete"


def test_shadowed_call_is_unresolved(tmp_path: Path):
    (tmp_path / "a.py").write_text("def target(): pass\ndef caller(target):\n    target()\n", encoding="utf-8")
    result = PythonParser(tmp_path, project_id="p").parse()
    assert not [e for e in result.edges if e.kind == "call"]
    assert result.counts["unresolved_calls"] == 1


def test_relative_import_module_call_is_resolved(tmp_path: Path):
    _write(tmp_path, {
        "sample/__init__.py": "from .core import run\n",
        "sample/helpers.py": "def answer():\n    return True\n",
        "sample/core.py": "from . import helpers\n\ndef run():\n    return helpers.answer()\n",
    })
    _, _, edges, _ = _parse(tmp_path)
    assert ("import", "sample.core", "sample.helpers") in edges
    assert ("call", "run", "answer") in edges


def test_self_super_and_inherited_method_resolution(tmp_path: Path):
    _write(tmp_path, {
        "pkg/__init__.py": "",
        "pkg/base.py": "import abc\n\nclass Base(abc.ABC):\n    def save(self):\n        return self.count()\n"
                       "    def count(self):\n        return 1\n",
        "pkg/child.py": "from .base import Base\n\nclass Child(Base):\n    def save(self):\n"
                        "        return super().save() + self.extra() + self.count()\n"
                        "    def extra(self):\n        return 2\n",
    })
    result, _, edges, evidence = _parse(tmp_path)
    assert ("inherits", "Child", "Base") in edges
    assert ("call", "Base.save", "Base.count") in edges
    assert ("call", "Child.save", "Base.save") in edges
    assert ("call", "Child.save", "Child.extra") in edges
    assert ("call", "Child.save", "Base.count") in edges
    assert ("Base", "base", "abc.ABC") in evidence and ("Child", "base", "pkg.base.Base") in evidence
    assert result.counts["unresolved_calls"] == 0


def test_complexity_identifiers_and_parent_chain(tmp_path: Path):
    _write(tmp_path, {"m.py": (
        'class Shop:\n    def pick(self, items, limit):\n        """Pick cheap items."""\n'
        "        chosen = [i for i in items if i.price < limit and i.stock]\n"
        "        for item in chosen:\n            if item.hot:\n                return item\n"
        "        return None\n"
    )})
    result, names, _, _ = _parse(tmp_path)
    by_name = {node.qualified_name: node for node in result.nodes}
    pick = by_name["Shop.pick"]
    assert pick.complexity == 1 + 2 + 1 + 1 + 1
    assert names[pick.parent] == "Shop" and names[by_name["Shop"].parent] == "m"
    assert by_name["m"].parent == ""
    tokens = pick.identifiers.split()
    assert {"pick", "items", "limit", "chosen", "price", "stock", "Pick"} <= set(tokens)
    assert "self" not in tokens and pick.loc == pick.end_line - pick.line + 1


def test_evidence_normalisation(tmp_path: Path):
    _write(tmp_path, {"app.py": (
        "import numpy as np\nfrom collections import deque\nfrom dataclasses import dataclass\nimport functools\n\n"
        "@dataclass\nclass Item:\n    value: int\n\n"
        "@functools.lru_cache(maxsize=8)\ndef fib(n):\n    return n if n < 2 else fib(n - 1) + fib(n - 2)\n\n"
        "def gen(xs):\n    q = deque(xs)\n    np.array(xs)\n    yield from sorted(q)\n\n"
        "def outer():\n    def inner():\n        try:\n            pass\n        except ValueError:\n            raise\n"
        "    return inner\n"
    )})
    _, _, _, evidence = _parse(tmp_path)
    assert ("app", "import", "collections") in evidence and ("app", "import", "collections.deque") in evidence
    assert ("Item", "decorator", "dataclasses.dataclass") in evidence
    assert ("fib", "decorator", "functools.lru_cache") in evidence
    assert ("fib", "syntax", "Recursion") in evidence
    assert ("gen", "call", "collections.deque") in evidence and ("gen", "call", "numpy.array") in evidence
    assert ("gen", "call", "sorted") in evidence and ("gen", "syntax", "Yield") in evidence
    assert ("outer.inner", "syntax", "Try") in evidence and ("outer", "syntax", "Try") not in evidence


def test_external_calls_are_not_counted_as_unresolved(tmp_path: Path):
    (tmp_path / "x.py").write_text("import json\n\ndef f(conn):\n    json.dumps({})\n    len([])\n"
                                   "    conn.execute('x')\n", encoding="utf-8")
    result = PythonParser(tmp_path, project_id="p").parse()
    assert result.counts["call_sites"] == 3
    assert result.counts["external_calls"] == 2
    assert result.counts["unresolved_calls"] == 1


def test_snapshot_from_parser_output_validates(sample_project: Path):
    result = PythonParser(sample_project, project_id="p").parse()
    snapshot = Snapshot(project_id="p", analysis_id="a", created_at="t", runtime_version="3.12", config={},
                        catalog={"schema_version": 2, "rules_version": "t", "nodes": [], "rules": [], "edges": []},
                        files=result.files, nodes=result.nodes, edges=result.edges, diagnostics=result.diagnostics,
                        evidence=result.evidence, candidates=(), counts=result.counts, coverage=result.coverage)
    snapshot.validate()
    names = {node.key: node.qualified_name for node in result.nodes}
    calls = {(names[e.source], names[e.target]) for e in result.edges if e.kind == "call"}
    assert ("Repository.save", "Repository.count") in calls and ("run", "binary_search") in calls


def test_parser_reports_monotonic_progress_until_complete(tmp_path: Path):
    (tmp_path / "main.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    updates: list[tuple[int, str]] = []
    PythonParser(tmp_path).parse(progress=lambda value, label: updates.append((value, label)))
    assert updates[0][0] == 0 and updates[-1][0] == 100
    assert [value for value, _ in updates] == sorted(value for value, _ in updates)


def test_syntax_error_is_isolated_and_marks_partial(tmp_path: Path):
    (tmp_path / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    (tmp_path / "good.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    result = PythonParser(tmp_path).parse()
    assert result.coverage == "partial"
    assert any(n.qualified_name == "ok" for n in result.nodes)


def test_parser_scales_linearly(tmp_path: Path):
    for index in range(300):
        body = "\n".join(f"def f{j}():\n    return f{(j + 1) % 20}() + m{(index + 1) % 300}.f{j}()" for j in range(20))
        (tmp_path / f"m{index}.py").write_text(f"import m{(index + 1) % 300}\n{body}\n", encoding="utf-8")
    started = time.perf_counter()
    result = PythonParser(tmp_path, config=ParserConfig(max_files=1000)).parse()
    assert time.perf_counter() - started < 20
    assert result.counts["call_sites"] == 12000 and result.counts["resolved_calls"] == 12000

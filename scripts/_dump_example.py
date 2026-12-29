from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forest_atlas.adapters.python_parser import PythonParser  # noqa: E402

root = Path(__file__).resolve().parents[1] / "example"
result = PythonParser(root, project_id="p").parse()
by_key = {node.key: node for node in result.nodes}
evidence = defaultdict(list)
for item in result.evidence:
    evidence[item.node_key].append(f"{item.predicate}:{item.value}@{item.line}")
for node in sorted(result.nodes, key=lambda n: (n.path, n.line)):
    parent = by_key[node.parent].qualified_name if node.parent else "-"
    print(f"{node.path} | {node.kind} | {node.qualified_name} | parent={parent} | cx={node.complexity}")
    if "-v" in sys.argv:
        print("    ids:", node.identifiers[:200])
    print("    ev:", " ".join(evidence[node.key]))
print(len(result.nodes), "nodes", len(result.evidence), "evidence", len(result.edges), "edges")

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_RULES = Path(__file__).parent / "rules" / "defaults.yaml"


def load_rules_config(path: str | Path | None = None) -> dict:
    """defaults.yaml is written in JSON syntax (a YAML subset) so no YAML dependency is needed."""
    return json.loads(Path(path or DEFAULT_RULES).read_text(encoding="utf-8"))

"""Copy all data between two storage backends (e.g. default SQLite → MySQL)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from forest_atlas.adapters.repository_factory import describe_url, open_repository
from forest_atlas.domain.models import AtlasError


def migrate(source_url: str, target_url: str, data_dir: str | Path, replace: bool = False) -> int:
    """Returns the number of rows written. Existing primary keys are kept unless ``replace``."""
    if (source_url or "sqlite").strip() == (target_url or "sqlite").strip():
        raise AtlasError("invalid_migration", "源和目标是同一个存储。")
    source = open_repository(source_url or "sqlite", data_dir)
    target = open_repository(target_url or "sqlite", data_dir)
    return target.import_rows(source.export_rows(), replace=replace)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forest-atlas-migrate", description="在两个存储后端之间复制 Forest Atlas 数据")
    parser.add_argument("--from", dest="source", default="sqlite", help="源地址，默认 sqlite（数据目录下的 atlas.sqlite3）")
    parser.add_argument("--to", dest="target", required=True, help="目标地址，如 mysql+pymysql://user:pass@host/db")
    parser.add_argument("--data-dir", default=None, help="数据目录，默认 ~/.forest-atlas")
    parser.add_argument("--replace", action="store_true", help="覆盖目标中已存在的同主键记录")
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir or os.getenv("FOREST_ATLAS_DATA_DIR") or Path.home() / ".forest-atlas").expanduser()
    try:
        written = migrate(args.source, args.target, data_dir, args.replace)
    except AtlasError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 2
    print(f"已从 {describe_url(args.source)} 复制 {written} 行到 {describe_url(args.target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

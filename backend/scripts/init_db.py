"""独立建表脚本（可在后端未启动时验证四表 + WAL）。

用法：在 backend/ 目录下执行  python scripts/init_db.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.database import EXPECTED_TABLES, Database  # noqa: E402


async def main() -> None:
    settings.ensure_dirs()
    db = Database()
    await db.connect()
    await db.init_schema()
    tables = await db.table_names()
    mode = await db.journal_mode()
    print(f"db_path      : {db.db_path}")
    print(f"journal_mode : {mode}")
    print(f"tables       : {', '.join(tables)}")
    missing = [t for t in EXPECTED_TABLES if t not in tables]
    print(f"schema check : {'PASS' if not missing else 'FAIL missing=' + str(missing)}")
    await db.close()
    if missing:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())

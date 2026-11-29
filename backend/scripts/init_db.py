"""独立建表脚本（可在后端未启动时验证 M0 四表 + V1.1 四表 + WAL）。

V1.1 起 init_schema() 内会执行幂等迁移（增 sessions.profile_id、写内置预设与
预置伴侣种子、旧会话归并到默认伴侣）；V1.1.1 增 profiles.gender 与
preset_companions.gender 两列，并按只读种子回填性别。本脚本也用于验证迁移可重复执行。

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

"""V1.2 用户档案服务（T1.28 / D7）。

user_profile 全局单行（id = 1）：name / nickname / gender / avatar / birthday / signature。
- get()    读取并规范化（age 由 birthday 自动推导，不入库）
- update() 部分更新，字段级校验，沿用既有错误码（1002）

昵称由 compile_system_prompt 读取（CompanionService._user_row），本模块不依赖伴侣服务，
避免循环引用。
"""
from __future__ import annotations

from typing import Any

from loguru import logger

from app.profile.seeds import DEFAULT_USER_PROFILE
from app.profile.service import _gender, _now, _text, calc_age, validate_birthday
from app.utils.exceptions import BadRequestError


class UserService:
    """用户档案读写（单行）。"""

    # 可编辑字段及长度上限；birthday 单独走格式校验
    _FIELDS = (
        ("name", 30), ("nickname", 30), ("avatar", 8), ("signature", 100),
    )

    def __init__(self, db: Any) -> None:
        self.db = db

    def _dict(self, row: dict[str, Any] | None) -> dict[str, Any]:
        row = row or {}
        birthday = (row.get("birthday") or "").strip()
        return {
            "name": row.get("name") or DEFAULT_USER_PROFILE["name"],
            "nickname": row.get("nickname") or "",
            "gender": _gender(row.get("gender")),
            "avatar": row.get("avatar") or DEFAULT_USER_PROFILE["avatar"],
            "birthday": birthday,
            "age": calc_age(birthday),
            "signature": row.get("signature") or "",
            "created_at": row.get("created_at"),
            "updated_at": row.get("updated_at"),
        }

    async def get(self) -> dict[str, Any]:
        """读取用户档案；异常兜底：缺行时按默认值补建，保证接口永不为空。"""
        row = await self.db.fetch_one("SELECT * FROM user_profile WHERE id = 1")
        if row is None:
            logger.warning("[user] user_profile row missing, re-creating default")
            from app.profile.migration import migrate_v12

            await migrate_v12(self.db, first_run=False)
            row = await self.db.fetch_one("SELECT * FROM user_profile WHERE id = 1")
        return self._dict(row)

    async def update(self, data: dict[str, Any]) -> dict[str, Any]:
        columns: list[str] = []
        params: list[Any] = []
        for key, limit in self._FIELDS:
            if key not in data:
                continue
            value = _text(data.get(key), limit)
            if key == "name" and not value:
                raise BadRequestError("名称不能为空")
            if key == "avatar" and not value:
                value = DEFAULT_USER_PROFILE["avatar"]
            columns.append(f"{key} = ?")
            params.append(value)
        if "gender" in data:
            columns.append("gender = ?")
            params.append(_gender(data.get("gender")))
        if "birthday" in data:
            columns.append("birthday = ?")
            params.append(validate_birthday(data.get("birthday")) or None)
        if not columns:
            raise BadRequestError("没有可更新的字段")
        params.append(_now())
        await self.db.execute(
            f"UPDATE user_profile SET {', '.join(columns)}, updated_at = ? WHERE id = 1",
            tuple(params),
        )
        logger.info(f"[user] updated fields={[c.split(' ')[0] for c in columns]}")
        return await self.get()

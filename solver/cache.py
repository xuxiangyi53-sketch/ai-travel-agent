"""矩阵响应文件缓存；key 已为 sha256，TTL 6 小时。"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from .constants import CACHE_TTL_SEC


class JsonCache:
    def __init__(self, directory: str | Path, ttl_sec: int = CACHE_TTL_SEC):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.ttl_sec = ttl_sec

    def _path(self, key: str) -> Path:
        return self.dir / f"{key}.json"

    def get(self, key: str, now_epoch: float | None = None) -> dict | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        now_epoch = time.time() if now_epoch is None else now_epoch
        if now_epoch - float(data.get("fetchedAtEpoch", 0)) > self.ttl_sec:
            return None
        return data

    def set(self, key: str, payload: dict, now_epoch: float | None = None) -> None:
        now_epoch = time.time() if now_epoch is None else now_epoch
        data = {"fetchedAtEpoch": now_epoch, "payload": payload}
        path = self._path(key)
        fd, tmp_name = tempfile.mkstemp(prefix=path.name, dir=str(self.dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp_name, path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

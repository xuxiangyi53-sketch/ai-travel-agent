"""plan 目录、原子状态写入、owner hash 与快照。"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import secrets
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable

from . import POLICY_VERSION


def owner_token() -> str:
    return secrets.token_urlsafe(32)


def owner_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def make_plan_id(now_ms: int | None = None) -> str:
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)
    return f"plan_{now_ms}_{secrets.token_hex(4)}"


def make_snapshot_id(plan_id: str, recorded_at_ms: int, suffix: int | None = None) -> str:
    base = f"{plan_id}-{recorded_at_ms}"
    return base if suffix is None else f"{base}-{suffix}"


class PlanStore:
    def __init__(self, root: str | Path = "runtime/plan"):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def dir_for(self, plan_id: str) -> Path:
        # 防止路径穿越；plan_id 由服务端生成。
        if not plan_id.replace("_", "").replace("-", "").isalnum():
            raise ValueError("invalid plan id")
        path = self.root / plan_id
        path.mkdir(parents=True, exist_ok=True)
        (path / "snapshots").mkdir(exist_ok=True)
        return path

    def _atomic_write(self, path: Path, data: dict) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def create(self, plan_id: str, initial_state: dict) -> Path:
        path = self.dir_for(plan_id)
        self._atomic_write(path / "state.json", initial_state)
        self._atomic_write(path / "request.json", initial_state.get("request", {}))
        return path

    def read_state(self, plan_id: str) -> dict | None:
        path = self.dir_for(plan_id) / "state.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    @contextmanager
    def _state_lock(self, plan_id: str):
        path = self.dir_for(plan_id)
        lock_path = path / ".state.lock"
        with lock_path.open("a+") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def write_state(self, plan_id: str, state: dict) -> None:
        path = self.dir_for(plan_id)
        with self._state_lock(plan_id):
            self._atomic_write(path / "state.json", state)

    def update_state(self, plan_id: str, mutator: Callable[[dict], None]) -> dict | None:
        """加锁执行 read-modify-write；mutator 原地修改最新 state。"""
        path = self.dir_for(plan_id) / "state.json"
        with self._state_lock(plan_id):
            if not path.exists():
                return None
            state = json.loads(path.read_text(encoding="utf-8"))
            mutator(state)
            state["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            self._atomic_write(path, state)
            return state

    def write_result(self, plan_id: str, result: dict) -> None:
        path = self.dir_for(plan_id)
        self._atomic_write(path / "result.json", result)
        self._atomic_write(path / "legs.json", {"days": result.get("days", [])})

    def save_snapshot(self, plan_id: str, snapshot: dict) -> str:
        path = self.dir_for(plan_id) / "snapshots"
        recorded_ms = int(time.time() * 1000)
        snapshot_id = make_snapshot_id(plan_id, recorded_ms)
        candidate = path / f"{snapshot_id}.json"
        suffix = 2
        while candidate.exists():
            if suffix > 99:
                time.sleep(0.001)
                recorded_ms = int(time.time() * 1000)
                suffix = 2
                snapshot_id = make_snapshot_id(plan_id, recorded_ms)
                candidate = path / f"{snapshot_id}.json"
                continue
            snapshot_id = make_snapshot_id(plan_id, recorded_ms, suffix)
            candidate = path / f"{snapshot_id}.json"
            suffix += 1
        snapshot["snapshotId"] = snapshot_id
        snapshot["policyVersion"] = POLICY_VERSION
        self._atomic_write(candidate, snapshot)
        return snapshot_id

    def read_snapshot(self, plan_id: str, snapshot_id: str) -> dict | None:
        if not snapshot_id.replace("-", "").replace("_", "").isalnum():
            return None
        path = self.dir_for(plan_id) / "snapshots" / f"{snapshot_id}.json"
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def logical_delete(self, plan_id: str) -> None:
        state = self.read_state(plan_id)
        if state is None:
            return
        state["deletedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        self.write_state(plan_id, state)

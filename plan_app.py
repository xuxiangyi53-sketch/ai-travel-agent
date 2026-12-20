"""巷味旅行 P0 solver 的独立开发入口，端口 5051。

正式集成入口是原 Flask 应用的 5050 端口（/solver/）；本文件仅用于
脱离旧站页面和路由进行 solver 开发、调试与测试。读取同一 .env。
"""
from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from solver.service import PlanService
from solver_web.routes_plan import bp


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def create_app() -> Flask:
    root = Path(__file__).resolve().parent
    load_env(root / ".env")

    app = Flask(__name__)
    runtime_dir = root / "runtime" / "plan"
    app.config["PLAN_SERVICE"] = PlanService(
        runtime_dir=runtime_dir,
        amap_key=os.environ.get("AMAP_WEB_KEY"),
    )
    app.register_blueprint(bp)
    return app


app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5051, debug=False)

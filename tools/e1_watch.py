"""E1 盘中提醒 CLI：账本里「待买入 / 未到期持仓」→ 实时价对照，只读不写。

用法：
    # 盘中跑一次（默认读实时行情，不写日 K、不改账本）
    backend\\.venv\\Scripts\\python.exe tools/e1_watch.py

    # 不联网，只看账本里还欠什么
    backend\\.venv\\Scripts\\python.exe tools/e1_watch.py --offline

    # 指定数据目录 / 机器可读
    backend\\.venv\\Scripts\\python.exe tools/e1_watch.py --data-dir D:\\...\\data --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))


def main() -> int:
    ap = argparse.ArgumentParser(description="E1 盘中提醒（只读）")
    ap.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    ap.add_argument("--offline", action="store_true", help="不拉实时行情，只看账本")
    ap.add_argument("--json", action="store_true", help="输出 JSON（给脚本/通知用）")
    args = ap.parse_args()

    from app.services.e1_watch import run_watch

    result = run_watch(Path(args.data_dir), quotes={} if args.offline else None)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    print(result["text"])
    if result.get("quote_error"):
        print(f"（行情提示：{result['quote_error']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

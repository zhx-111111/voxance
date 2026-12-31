"""快捷多步操作（内部叫宏）：把「先点 143、再点 154」这种连续动作录下来，存成一句话。

为什么需要：网格点两下只是重复劳动，用户真正要的是「打开板中板」这四个字。

步骤只有三种，覆盖目前的点击手段：
  {"kind": "cell", "value": 143}   网格格子（点击时自动关遮罩再点）
  {"kind": "mark", "value": "提交"} 命名标记
  {"kind": "move", "value": 154}   只移动不点的格子

每条还可以带一个 "pause"：两步之间停多久，只认 0.1 和 0.25 两档；
不带就用配置里的默认值（VOXANCE_MACRO_PAUSE，默认 0.25）。

存 data/macros.json：

    {"打开板中板": {"steps": [{"kind": "cell", "value": 143},
                              {"kind": "cell", "value": 154}],
                    "created": "2026-12-31 10:20:00"}}
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("voxance.macros")

KINDS = ("cell", "mark", "move")
PAUSES = (0.1, 0.25)          # 只放这两档，别的值一律拉回 0.25


def clean_pause(value: Any, default: float = 0.25) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    for p in PAUSES:
        if abs(v - p) < 1e-6:
            return p
    return default


def norm(name: str) -> str:
    return "".join((name or "").split()).lower()


class MacroStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._data: dict[str, dict[str, Any]] = {}
        self.load()

    # ---------------- 存取 ----------------

    def load(self) -> None:
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._data = {k: v for k, v in data.items()
                                  if isinstance(v, dict) and isinstance(v.get("steps"), list)}
        except Exception as e:
            log.warning("读宏失败：%s", e)

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:
            log.warning("写宏失败：%s", e)

    # ---------------- 增删查 ----------------

    def add(self, name: str, steps: list[dict[str, Any]], pause: float = 0.25) -> None:
        clean = [s for s in steps if isinstance(s, dict) and s.get("kind") in KINDS]
        if not name or not clean:
            return
        self._data[name] = {"steps": clean, "pause": clean_pause(pause),
                            "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        self.save()

    def set_pause(self, name: str, pause: float) -> bool:
        hit = self.find(name)
        if not hit:
            return False
        self._data[hit]["pause"] = clean_pause(pause)
        self.save()
        return True

    def pause_of(self, name: str, default: float = 0.25) -> float:
        hit = self.find(name)
        macro = self._data.get(hit) if hit else None
        return clean_pause(macro.get("pause"), default) if macro else default

    def remove(self, name: str) -> bool:
        hit = self.find(name)
        if not hit:
            return False
        self._data.pop(hit, None)
        self.save()
        return True

    def find(self, name: str) -> str | None:
        """先用原名，再用归一化名（「打开板中板」和「打开 板中板」等价）。"""
        if name in self._data:
            return name
        key = norm(name)
        for k in self._data:
            if norm(k) == key:
                return k
        return None

    def get(self, name: str) -> dict[str, Any] | None:
        hit = self.find(name)
        return self._data.get(hit) if hit else None

    def names(self) -> list[str]:
        return list(self._data.keys())

    def __len__(self) -> int:
        return len(self._data)


def replay(steps: list[dict[str, Any]], cell: Callable[[int], Any], mark: Callable[[str], Any],
           move: Callable[[int], Any], pause: float = 0.25,
           sleep: Callable[[float], None] = time.sleep) -> int:
    """按顺序执行，返回成功执行的步数。

    步骤之间留 pause：不少界面（希沃白板切换板中板）第一下点完要有展开动画，
    立刻点第二下会点空。
    """
    done = 0
    for i, step in enumerate(steps):
        kind = step.get("kind")
        value = step.get("value")
        try:
            if kind == "cell":
                cell(int(value))
            elif kind == "mark":
                mark(str(value))
            elif kind == "move":
                move(int(value))
            else:
                continue
            done += 1
        except Exception as e:
            log.warning("宏第 %d 步失败：%s", i + 1, e)
            break
        if i < len(steps) - 1 and pause > 0:
            sleep(pause)
    return done

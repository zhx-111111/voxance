"""屏幕目标：数字网格 + 命名标记（来自 Vocalance 的 Mark / Grid 设计）。

大模型靠坐标点屏幕有两个问题：小按钮算不准、每次都要传截图给模型（贵且慢）。
所以另开两条确定的路：

  1. 网格：把屏幕切成 N 个编号格子，播报编号，用户报编号，直接点格子中心。
     精度不如看得见但足够点“那个角上的叉”；不需要模型，也不会因为截图压缩算错。

  2. 标记：光标停在按钮上，说“标记 提交按钮”，以后直接说“提交按钮”。
     标记存磁盘，下次开机还在。
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("voxance.targets")


def grid_layout(width: int, height: int, cells: int = 500) -> tuple[int, int]:
    """根据屏幕比例与期望格子数，算出行列数（尽量接近方形）。"""
    cells = max(9, int(cells))
    aspect = (width / height) if height else 16 / 9
    cols = max(1, round(math.sqrt(cells * aspect)))
    rows = max(1, math.ceil(cells / cols))
    return cols, rows


def cell_center(index: int, cols: int, rows: int, width: int, height: int) -> tuple[int, int]:
    """1-based 编号 -> 格子中心像素坐标。"""
    idx = max(1, min(int(index), cols * rows)) - 1
    row, col = divmod(idx, cols)
    cw, ch = width / cols, height / rows
    x = int(col * cw + cw / 2)
    y = int(row * ch + ch / 2)
    return x, y


def numbering(cols: int, rows: int) -> list[list[int]]:
    """返回行列矩阵形式的编号，便于绘制标签。"""
    return [[r * cols + c + 1 for c in range(cols)] for r in range(rows)]


def parse_index(text: str) -> int | None:
    """从“一四三”/“143”/“第 143 个”里取出编号。"""
    import re

    cn = {ch: str(i) for i, ch in enumerate("零一二三四五六七八九")}
    t = text.strip()
    t = re.sub(r"[第号个格子\s]", "", t)
    t = "".join(cn.get(ch, ch) for ch in t)
    m = re.search(r"\d+", t)
    return int(m.group()) if m else None


@dataclass
class Mark:
    name: str
    x: int
    y: int


class MarkStore:
    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from . import paths

            path = paths.ensure_data_dir() / "marks.json"
        self.path = path
        self._marks: dict[str, Mark] = {}
        self.load()

    def load(self) -> None:
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._marks = {
                    k: Mark(k, int(v["x"]), int(v["y"])) for k, v in raw.items()
                }
        except Exception as e:
            log.warning("读取标记失败：%s", e)
            self._marks = {}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {k: {"x": m.x, "y": m.y} for k, m in self._marks.items()}
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            log.warning("保存标记失败：%s", e)

    def add(self, name: str, x: int, y: int) -> Mark:
        m = Mark(name.strip(), int(x), int(y))
        self._marks[m.name] = m
        self.save()
        return m

    def get(self, name: str) -> Mark | None:
        return self._marks.get(name.strip())

    def remove(self, name: str) -> bool:
        ok = self._marks.pop(name.strip(), None) is not None
        if ok:
            self.save()
        return ok

    def names(self) -> list[str]:
        return list(self._marks)

    def __len__(self) -> int:
        return len(self._marks)

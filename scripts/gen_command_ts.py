"""把 voxance/cmdhelp.py 导出成网页端的 src/commands.ts（两边文案同源）。

用法（仓库根目录）：python3 scripts/gen_command_ts.py <输出路径>
默认输出 console/src/commands.ts；加 --check 只校验不写入。
"""
from __future__ import annotations

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from voxance import cmdhelp  # noqa: E402

HEAD = """// 这个文件由 scripts/gen_command_ts.py 从 voxance/cmdhelp.py 生成，别手改。
// 真正的指令表在 Python 侧 commands.py，客户端「指令」页读的是同一份。

export type Cmd = {
  key: string;
  action: string;
  value: string;
  group: string;
  label: string;
  zh: string[];
  en: string;
  desc: string;
  repeatable: boolean;
  note: string;
};

export type CmdGroup = { group: string; name: string; use: string; items: Cmd[] };

"""


def main() -> int:
    check = '--check' in sys.argv[1:]
    paths = [arg for arg in sys.argv[1:] if arg != '--check']
    out = pathlib.Path(paths[0] if paths else
                       pathlib.Path(__file__).resolve().parents[1] / 'console/src/commands.ts')
    groups = cmdhelp.groups()
    total = sum(len(g['items']) for g in groups)
    body = "export const COMMAND_GROUPS: CmdGroup[] = " + json.dumps(groups, ensure_ascii=False, indent=2) + ";\n\n"
    body += f"export const COMMAND_COUNT = {total};\n"
    content = HEAD + body
    if check:
        if not out.exists() or out.read_text(encoding='utf-8') != content:
            print('commands.ts 与 Python 指令表不一致；运行 python3 scripts/gen_command_ts.py', file=sys.stderr)
            return 1
        print('commands.ts OK:', len(groups), 'groups', total, 'commands')
        return 0
    out.write_text(content, encoding='utf-8')
    print('wrote', out, 'groups', len(groups), 'commands', total)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

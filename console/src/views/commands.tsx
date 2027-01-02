import { useState, type ReactNode } from 'react';
import { Card, Btn } from '../ui';
import { COMMAND_GROUPS } from '../commands';
import * as Ic from '../icons';

const GROUP_ICON: Record<string, ReactNode> = {
  browser: <Ic.IcSteps />,
  edit: <Ic.IcCopy />,
  mouse: <Ic.IcPin />,
  window: <Ic.IcApps />,
  system: <Ic.IcChip />,
  file: <Ic.IcCloud />,
  voice: <Ic.IcMic />,
};

/** 指令页：按分组列出全部固定命令，每条下面一个「详情」展开人话说明 */
export function CommandViews() {
  const [open, setOpen] = useState<Record<string, boolean>>({});

  return (
    <>
      {COMMAND_GROUPS.map((g) => (
        <Card
          key={g.group}
          icon={GROUP_ICON[g.group] ?? <Ic.IcCommand />}
          title={g.name}
          tail={<span className="pill">{g.items.length} 条</span>}
        >
          {g.items.map((c) => {
            const on = !!open[c.key];
            return (
              <div className="cmd" key={c.key}>
                <div className="cmd-row">
                  <span className="cmd-name">{c.label}</span>
                  <span className="cmd-act">{c.desc}</span>
                  <Btn
                    tone="quiet"
                    onClick={() => setOpen((prev) => ({ ...prev, [c.key]: !prev[c.key] }))}
                    icon={<Ic.IcChevron style={{ transform: on ? 'rotate(180deg)' : undefined }} />}
                  >
                    详情
                  </Btn>
                </div>
                {on && (
                  <div className="cmd-detail">
                    <div>
                      <b>怎么说：</b>
                      {c.zh.join(' / ') || c.label}
                      {c.zh.length ? ` ／ 英文：${c.en}` : ` ／ ${c.en}`}
                    </div>
                    <div>
                      <b>执行什么：</b>
                      {c.desc}
                    </div>
                    <div>
                      <b>连说：</b>
                      {c.repeatable ? `可以带次数，说「${c.label}三下」就连做三次` : '一次一句'}
                    </div>
                    {c.note && (
                      <div>
                        <b>什么时候用：</b>
                        {c.note}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </Card>
      ))}
    </>
  );
}

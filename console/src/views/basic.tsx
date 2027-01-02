import { useEffect, useState, type ReactNode } from 'react';
import { Card, Btn, Field, TextInput, Readout } from '../ui';
import { useStore } from '../store';
import type { Macro, Step } from '../data';
import { runMacroStep } from '../data';
import * as Ic from '../icons';

export type TabKey =
  | 'macros'
  | 'marks'
  | 'apps'
  | 'aliases'
  | 'hotwords'
  | 'commands'
  | 'voiceprint'
  | 'tts'
  | 'wake'
  | 'llm'
  | 'sync';

/** 输入框里改、离焦才落库：不要每敲一个字都往云端写一次 */
function EditText({
  value,
  onCommit,
  placeholder,
  className = '',
  size = 'sm',
}: {
  value: string;
  onCommit: (v: string) => void;
  placeholder?: string;
  className?: string;
  size?: 'sm' | 'md' | 'lg';
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return (
    <TextInput
      size={size}
      value={draft}
      onChange={setDraft}
      placeholder={placeholder}
      className={className}
      onBlur={() => {
        const v = draft.trim();
        if (v !== value) onCommit(v);
        else setDraft(value);
      }}
      onEnter={() => {
        const v = draft.trim();
        if (v !== value) onCommit(v);
      }}
    />
  );
}

/* ------------------------------------------------------------------ 快捷多步操作 */

const KIND_LABEL: Record<Step['kind'], string> = { cell: '格子', mark: '标记', move: '悬停' };

function Macros() {
  const { data, commit, toast, password, device } = useStore();
  const names = Object.keys(data.macros).sort();
  const [newKind, setNewKind] = useState<Step['kind']>('cell');
  const [newVal, setNewVal] = useState('');

  const patch = (name: string, fn: (m: Macro) => Macro) =>
    commit('macros', (m) => ({ ...m, [name]: fn(m[name]) }));

  const create = async () => {
    let name = '新操作';
    let n = 2;
    while (data.macros[name]) name = '新操作' + n++;
    await commit('macros', (m) => ({ ...m, [name]: { steps: [], pause: 0.25, created: new Date().toISOString() } }));
  };

  const addStep = async (name: string) => {
    const raw = newVal.trim();
    if (!raw) {
      toast('先填编号或标记名');
      return;
    }
    const value = newKind === 'mark' ? raw : Number(raw);
    if (newKind !== 'mark' && !Number.isFinite(value)) {
      toast('格子编号要数字');
      return;
    }
    await patch(name, (m) => ({ ...m, steps: [...(m.steps || []), { kind: newKind, value }] }));
    setNewVal('');
  };

  return (
    <>
      <Card
        icon={<Ic.IcPlus />}
        title="新建一条"
        tail={<span className="pill">{names.length} 条</span>}
      >
        <div className="row">
          <Btn tone="primary" icon={<Ic.IcPlus />} onClick={create}>
            新建快捷多步操作
          </Btn>
        </div>
      </Card>

      {names.length === 0 && (
        <Card>
          <p className="hint" style={{ margin: 0 }}>
            还没有快捷多步操作。先新建一条，再按顺序往里加「格子 / 标记」步骤。
          </p>
        </Card>
      )}

      {names.map((name) => {
        const macro = data.macros[name];
        const steps = macro?.steps || [];
        const pause = Number(macro?.pause) === 0.1 ? 0.1 : 0.25;
        const moveStep = (i: number, d: -1 | 1) => {
          const j = i + d;
          if (j < 0 || j >= steps.length) return;
          void patch(name, (m) => {
            const next = steps.slice();
            [next[i], next[j]] = [next[j], next[i]];
            return { ...m, steps: next };
          });
        };
        return (
          <Card
            key={name}
            icon={<Ic.IcSteps />}
            title={
              <div style={{ width: 'min(46vw, 260px)' }}>
                <EditText
                  size="md"
                  value={name}
                  onCommit={async (v) => {
                    if (!v || v === name) return;
                    if (data.macros[v]) {
                      toast('重名了');
                      return;
                    }
                    await commit('macros', (m) => {
                      const next = { ...m };
                      next[v] = next[name];
                      delete next[name];
                      return next;
                    });
                  }}
                />
              </div>
            }
            tail={
              <>
                <select
                  className="ctl"
                  value={String(pause)}
                  onChange={(e) => {
                    const p = Number(e.target.value) === 0.1 ? 0.1 : 0.25;
                    void patch(name, (m) => ({ ...m, pause: p }));
                    toast(p === 0.1 ? '这条改成 0.1 秒间隔' : '这条改成 0.25 秒间隔');
                  }}
                >
                  <option value="0.1">间隔 0.1s</option>
                  <option value="0.25">间隔 0.25s</option>
                </select>
                <Btn
                  tone="danger"
                  icon={<Ic.IcTrash />}
                  onClick={() => commit('macros', (m) => {
                    const next = { ...m };
                    delete next[name];
                    return next;
                  })}
                >
                  删除
                </Btn>
              </>
            }
          >
            <div className="steps">
              {steps.length === 0 && <span className="hint" style={{ margin: 0 }}>还没有步骤</span>}
              {steps.map((s, i) => (
                <span className="step" key={i}>
                  <span className="no">{i + 1}</span>
                  <select
                    className="ctl"
                    style={{ padding: '2px 20px 2px 6px', fontSize: 12, borderRadius: 8, background: 'transparent', border: 0 }}
                    value={s.kind}
                    onChange={(e) =>
                      void patch(name, (m) => {
                        const next = steps.slice();
                        next[i] = { ...next[i], kind: e.target.value as Step['kind'] };
                        return { ...m, steps: next };
                      })
                    }
                  >
                    <option value="cell">格子</option>
                    <option value="mark">标记</option>
                    <option value="move">悬停</option>
                  </select>
                  <input
                    className="val"
                    defaultValue={String(s.value)}
                    key={`${name}-${i}-${s.kind}`}
                    onBlur={(e) => {
                      const raw = e.target.value.trim();
                      const v = s.kind === 'mark' ? raw : Number(raw);
                      if (s.kind !== 'mark' && !Number.isFinite(v)) {
                        toast('格子编号要数字');
                        e.target.value = String(s.value);
                        return;
                      }
                      void patch(name, (m) => {
                        const next = steps.slice();
                        next[i] = { ...next[i], value: v };
                        return { ...m, steps: next };
                      });
                    }}
                  />
                  <button type="button" title="上移这一步" aria-label={`上移第 ${i + 1} 步`} disabled={i === 0} onClick={() => moveStep(i, -1)}>↑</button>
                  <button type="button" title="下移这一步" aria-label={`下移第 ${i + 1} 步`} disabled={i === steps.length - 1} onClick={() => moveStep(i, 1)}>↓</button>
                  <button type="button" title={device ? '在 Windows 上只试跑这一步' : '先让 Windows 客户端连接云端'} aria-label={`试跑第 ${i + 1} 步`} disabled={!device} onClick={() => void runMacroStep(password, name, i).then(() => toast('已发给 Windows；客户端在线时只执行这一步')).catch((e) => toast(e.message, 3000))}>试跑</button>
                  <button
                    type="button"
                    title="去掉这一步"
                    onClick={() =>
                      void patch(name, (m) => ({ ...m, steps: steps.filter((_, k) => k !== i) }))
                    }
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>

            <div className="row tight" style={{ marginTop: 4 }}>
              <select className="ctl" value={newKind} onChange={(e) => setNewKind(e.target.value as Step['kind'])}>
                <option value="cell">格子</option>
                <option value="mark">标记</option>
                <option value="move">悬停格子</option>
              </select>
              <div style={{ width: 170 }}>
                <TextInput size="sm" value={newVal} onChange={setNewVal} placeholder="143 或 标记名" onEnter={() => addStep(name)} />
              </div>
              <Btn icon={<Ic.IcPlus />} onClick={() => addStep(name)}>
                加一步
              </Btn>
              <span className="hint" style={{ margin: 0 }}>
                说「{name}」就按这个顺序点
              </span>
            </div>
          </Card>
        );
      })}
    </>
  );
}

/* ------------------------------------------------------------------ 标记 */

function Marks() {
  const { data, commit } = useStore();
  const names = Object.keys(data.marks).sort();
  const [name, setName] = useState('');
  const [x, setX] = useState('');
  const [y, setY] = useState('');

  return (
    <>
      <Card icon={<Ic.IcPin />} title="加一个标记" tail={<span className="pill">{names.length} 个</span>}>
        <div className="row">
          <div style={{ width: 220 }}>
            <TextInput size="sm" value={name} onChange={setName} placeholder="标记名，例如 提交按钮" />
          </div>
          <div style={{ width: 96 }}>
            <TextInput size="sm" value={x} onChange={setX} placeholder="x" />
          </div>
          <div style={{ width: 96 }}>
            <TextInput size="sm" value={y} onChange={setY} placeholder="y" />
          </div>
          <Btn
            tone="primary"
            icon={<Ic.IcPlus />}
            onClick={async () => {
              const n = name.trim();
              const nx = Number(x);
              const ny = Number(y);
              if (!n || !Number.isFinite(nx) || !Number.isFinite(ny)) return;
              await commit('marks', (m) => ({ ...m, [n]: { x: Math.round(nx), y: Math.round(ny) } }));
              setName('');
              setX('');
              setY('');
            }}
          >
            加标记
          </Btn>
        </div>
      </Card>

      {names.map((n) => {
        const m = data.marks[n] || { x: 0, y: 0 };
        return (
          <Card
            key={n}
            icon={<Ic.IcPin />}
            title={
              <div style={{ width: 'min(44vw, 240px)' }}>
                <EditText
                  size="md"
                  value={n}
                  onCommit={(v) =>
                    void commit('marks', (all) => {
                      if (!v || all[v]) return all;
                      const next = { ...all };
                      next[v] = next[n];
                      delete next[n];
                      return next;
                    })
                  }
                />
              </div>
            }
            tail={
              <Btn
                tone="danger"
                icon={<Ic.IcTrash />}
                onClick={() =>
                  void commit('marks', (all) => {
                    const next = { ...all };
                    delete next[n];
                    return next;
                  })
                }
              >
                删除
              </Btn>
            }
          >
            <div className="row">
              <Field label="x">
                <input
                  className="ctl"
                  style={{ width: 96, textAlign: 'center' }}
                  defaultValue={String(m.x ?? '')}
                  onBlur={(e) =>
                    void commit('marks', (all) => ({
                      ...all,
                      [n]: { ...all[n], x: Math.round(Number(e.target.value) || 0) },
                    }))
                  }
                />
              </Field>
              <Field label="y">
                <input
                  className="ctl"
                  style={{ width: 96, textAlign: 'center' }}
                  defaultValue={String(m.y ?? '')}
                  onBlur={(e) =>
                    void commit('marks', (all) => ({
                      ...all,
                      [n]: { ...all[n], y: Math.round(Number(e.target.value) || 0) },
                    }))
                  }
                />
              </Field>
              <Readout>像素坐标</Readout>
            </div>
          </Card>
        );
      })}
    </>
  );
}

/* ------------------------------------------------------------------ 应用别名 */

function Apps() {
  const { data, commit } = useStore();
  const names = Object.keys(data.apps).sort();
  const [alias, setAlias] = useState('');

  return (
    <>
      <Card icon={<Ic.IcApps />} title="加一个别名" tail={<span className="pill">{names.length} 个</span>}>
        <div className="row">
          <div style={{ width: 240 }}>
            <TextInput size="sm" value={alias} onChange={setAlias} placeholder="口头说法，例如 白板" />
          </div>
          <Btn
            tone="primary"
            icon={<Ic.IcPlus />}
            onClick={async () => {
              const a = alias.trim();
              if (!a) return;
              await commit('apps', (all) => ({ ...all, [a]: all[a] || [] }));
              setAlias('');
            }}
          >
            加别名
          </Btn>
        </div>
      </Card>

      {names.map((a) => (
        <Card
          key={a}
          icon={<Ic.IcApps />}
          title={
            <div style={{ width: 'min(44vw, 240px)' }}>
              <EditText
                size="md"
                value={a}
                onCommit={(v) =>
                  void commit('apps', (all) => {
                    if (!v || all[v]) return all;
                    const next = { ...all };
                    next[v] = next[a];
                    delete next[a];
                    return next;
                  })
                }
              />
            </div>
          }
          tail={
            <Btn
              tone="danger"
              icon={<Ic.IcTrash />}
              onClick={() =>
                void commit('apps', (all) => {
                  const next = { ...all };
                  delete next[a];
                  return next;
                })
              }
            >
              删除
            </Btn>
          }
        >
          <textarea
            className="ctl short"
            defaultValue={Array.isArray(data.apps[a]) ? (data.apps[a] as string[]).join('\n') : String(data.apps[a] ?? '')}
            placeholder="启动目标，一行一个"
            onBlur={(e) =>
              void commit('apps', (all) => ({
                ...all,
                [a]: e.target.value
                  .split('\n')
                  .map((s) => s.trim())
                  .filter(Boolean),
              }))
            }
          />
        </Card>
      ))}
    </>
  );
}

/* ------------------------------------------------------------------ 听写别名 / 识别热词（同一套增删改） */

function PairList({
  keyName,
  title,
  icon,
  intro,
  placeholders,
  footer,
}: {
  keyName: 'aliases' | 'hotwords';
  title: string;
  icon: ReactNode;
  intro: string;
  placeholders: [string, string];
  footer?: ReactNode;
}) {
  const { data, commit } = useStore();
  const rows = data[keyName] || {};
  const keys = Object.keys(rows).sort();
  const [k, setK] = useState('');
  const [v, setV] = useState('');

  const add = async () => {
    const kk = k.trim();
    const vv = v.trim();
    if (!kk || !vv) return;
    await commit(keyName, (all) => ({ ...all, [kk]: vv }));
    setK('');
    setV('');
  };

  return (
    <>
      <Card icon={icon} title={title} tail={<span className="pill">{keys.length} 条</span>}>
        <div className="row">
          <div style={{ flex: 1, minWidth: 150 }}>
            <TextInput size="sm" value={k} onChange={setK} placeholder={placeholders[0]} onEnter={add} />
          </div>
          <Ic.IcSwap size={14} style={{ opacity: 0.5 }} />
          <div style={{ flex: 1, minWidth: 150 }}>
            <TextInput size="sm" value={v} onChange={setV} placeholder={placeholders[1]} onEnter={add} />
          </div>
          <Btn tone="primary" icon={<Ic.IcPlus />} onClick={add}>
            加一条
          </Btn>
        </div>
      </Card>

      {keys.length > 0 && (
        <Card icon={icon} title="已有替换">
          {keys.map((old) => (
            <div className="item" key={old}>
              <div className="row tight">
                <div style={{ flex: 1, minWidth: 130 }}>
                  <EditText
                    value={old}
                    onCommit={(nv) =>
                      void commit(keyName, (all) => {
                        if (!nv || all[nv]) return all;
                        const next = { ...all };
                        next[nv] = next[old];
                        delete next[old];
                        return next;
                      })
                    }
                  />
                </div>
                <Ic.IcSwap size={13} style={{ opacity: 0.45 }} />
                <div style={{ flex: 1, minWidth: 130 }}>
                  <EditText
                    value={String(rows[old])}
                    onCommit={(nv) => void commit(keyName, (all) => ({ ...all, [old]: nv }))}
                  />
                </div>
                <Btn
                  tone="danger"
                  icon={<Ic.IcTrash />}
                  onClick={() =>
                    void commit(keyName, (all) => {
                      const next = { ...all };
                      delete next[old];
                      return next;
                    })
                  }
                />
              </div>
            </div>
          ))}
        </Card>
      )}
      {footer}
    </>
  );
}

/* ------------------------------------------------------------------ 出口 */

export function BasicViews({ tab }: { tab: TabKey }) {
  if (tab === 'macros') return <Macros />;
  if (tab === 'marks') return <Marks />;
  if (tab === 'apps') return <Apps />;
  if (tab === 'aliases')
    return (
      <PairList
        keyName="aliases"
        title="加一条听写替换"
        icon={<Ic.IcSpell />}
        intro="听写通道的替换表"
        placeholders={['听错的样子', '改成什么']}
      />
    );
  return (
    <PairList
      keyName="hotwords"
      title="加一条热词纠错"
      icon={<Ic.IcFlame />}
      intro="专有名词纠错"
      placeholders={['听错的样子，例如 板中班', '改成什么，例如 板中板']}
    />
  );
}

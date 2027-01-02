import { useEffect, useRef, useState } from 'react';
import { Card, Btn, Hint, Field, TextInput, Toggle, Slider, Readout } from '../ui';
import { useStore } from '../store';
import { clearCrashes, cleanPhrases, deliverKey, listCrashes, MAX_WAKE_LEN, MAX_WAKE_PHRASES, type CrashReport, type Provider } from '../data';
import * as Ic from '../icons';
import type { TabKey } from './basic';

/** 滑条拖动时别每帧写云端：停手 650ms 才落库 */
function useSliderCommit(min: number, max: number, value: number, onCommit: (v: number) => void) {
  const [local, setLocal] = useState(value);
  const timer = useRef<number>(0);
  useEffect(() => setLocal(value), [value]);
  const change = (v: number) => {
    const clamped = Math.max(min, Math.min(max, v));
    setLocal(clamped);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => onCommit(clamped), 650);
  };
  return [local, change] as const;
}

/* ------------------------------------------------------------------ 声纹 */

function Voiceprint() {
  const { data, commit } = useStore();
  const v = data.voiceprint;

  const [th, setTh] = useSliderCommit(0.3, 0.9, v.threshold, (n) =>
    void commit('voiceprint', (x) => ({ ...x, threshold: Math.round(n * 100) / 100 })),
  );
  const [fu, setFu] = useSliderCommit(5, 120, v.followup, (n) =>
    void commit('voiceprint', (x) => ({ ...x, followup: Math.round(n) })),
  );

  return (
    <>
      <Card
        icon={<Ic.IcFinger />}
        title="总开关"
        tail={
          <>
            <span className={`pill ${v.enabled ? 'good' : 'bad'}`}>{v.enabled ? '已开启' : '已关闭'}</span>
            <span className={`pill ${v.enrolled_at ? 'good' : 'bad'}`}>
              {v.enrolled_at ? '本机已注册 · ' + v.enrolled_at : '本机还没注册'}
            </span>
          </>
        }
      >
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <Toggle
            checked={v.enabled}
            label={v.enabled ? '只认注册过的那个人' : '谁喊都应'}
            onChange={(on) => {
              void commit('voiceprint', (x) => ({ ...x, enabled: on }));
            }}
          />
          <span className="hint" style={{ margin: 0, maxWidth: 420 }}>
            关掉时这项功能等于不存在，唤醒词照旧谁喊都应。开着但本机还没注册，会一律放行（日志里会提醒你跑注册脚本）。
          </span>
        </div>
      </Card>

      <Card icon={<Ic.IcMic />} title="判定阈值" tail={<Readout>{th.toFixed(2)}</Readout>}>
        <Slider label="相似度门槛" value={th} onChange={setTh} min={0.3} max={0.9} step={0.01} />
      </Card>

      <Card icon={<Ic.IcSpeaker />} title="免唤醒续说" tail={<Readout>{Math.round(fu)} 秒</Readout>}>
        <Slider label="续说窗口" value={fu} onChange={setFu} min={5} max={120} step={5} />
      </Card>

    </>
  );
}

/* ------------------------------------------------------------------ 朗读 */

const TTS_VOICES = ['Huihui', 'Xiaoxiao', 'Yaoyao', 'Kangkang', 'Yunxi', 'Yunyang', 'Xiaoyi', 'Zira', 'David', 'Mark', 'Jenny', 'Aria'];

function Tts() {
  const { data, commit } = useStore();
  const t = data.tts;
  const [rate, setRate] = useSliderCommit(120, 320, t.rate, (n) =>
    void commit('tts', (x) => ({ ...x, rate: Math.round(n / 10) * 10 })),
  );

  return (
    <>
      <Card
        icon={<Ic.IcSpeaker />}
        title="念不念"
        tail={
          <>
            <span className={`pill ${t.enabled ? 'good' : 'bad'}`}>{t.enabled ? '开' : '关'}</span>
            <span className="pill">{t.voice ? t.voice : '未指定（中文 Huihui）'}</span>
          </>
        }
      >
        <Toggle
          checked={t.enabled}
          label={t.enabled ? '回话会念出来' : '只看提示条，不出声'}
          onChange={(on) => void commit('tts', (x) => ({ ...x, enabled: on }))}
        />
      </Card>

      <Card icon={<Ic.IcMic />} title="音色">
        <div className="row">
          <div style={{ flex: 1, minWidth: 220 }}>
            <TextInput
              value={t.voice}
              onChange={(v) => void commit('tts', (x) => ({ ...x, voice: v }))}
              placeholder="音色关键字，例如 Huihui / Xiaoxiao，留空=按语言默认"
            />
          </div>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          {TTS_VOICES.map((v) => (
            <button
              key={v}
              type="button"
              className={`pill ${t.voice === v ? 'good' : ''}`}
              style={{ cursor: 'pointer' }}
              onClick={() => void commit('tts', (x) => ({ ...x, voice: v }))}
            >
              {v}
            </button>
          ))}
        </div>
      </Card>

      <Card icon={<Ic.IcSteps />} title="语速" tail={<Readout>{Math.round(rate)}</Readout>}>
        <Slider label="每秒音节" value={rate} onChange={setRate} min={120} max={320} step={10} />
      </Card>

    </>
  );
}

/* ------------------------------------------------------------------ AI 模型 */

const PRESETS: [string, string, string][] = [
  ['OpenAI', 'https://api.openai.com/v1', 'gpt-4o-mini'],
  ['DeepSeek', 'https://api.deepseek.com/v1', 'deepseek-chat'],
  ['通义千问', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-vl-max'],
  ['智谱 GLM', 'https://open.bigmodel.cn/api/paas/v4', 'glm-4v'],
  ['本地 Ollama', 'http://127.0.0.1:11434/v1', 'qwen3:8b'],
];

function Llm() {
  const { data, commit, toast, device, password } = useStore();
  const [list, setList] = useState<Provider[]>(data.llm.providers);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  useEffect(() => setList(data.llm.providers), [data.llm.providers]);
  const set = (i: number, patch: Partial<Provider>) => setList((prev) => prev.map((p, k) => k === i ? { ...p, ...patch } : p));
  const move = (i: number, d: -1 | 1) => {
    const j = i + d; if (j < 0 || j >= list.length) return;
    setList((prev) => { const next = prev.slice(); [next[i], next[j]] = [next[j], next[i]]; return next; });
  };
  const usable = list.filter((p) => p.key_hint && p.model).length;
  const save = async () => {
    if (Object.values(keys).some(Boolean) && !device?.public_key) { toast('先让 Windows 客户端连接云端，再加密投递 Key', 3500); return; }
    const bad = list.find((p) => !/^[A-Za-z_][A-Za-z0-9_]*$/.test(p.api_key_env));
    if (bad) { toast('环境变量名只能用字母、数字、下划线，且不能以数字开头', 3500); return; }
    setBusy(true);
    try {
      const clean = list.map((p) => ({ ...p, max_tokens: Math.round(Number(p.max_tokens) || 1024), temperature: Number.isFinite(Number(p.temperature)) ? Number(p.temperature) : 0.2, vision: p.vision !== false, key_hint: p.key_hint || '' }));
      await commit('llm', () => ({ providers: clean }));
      for (const provider of clean) {
        const value = keys[provider.id]?.trim();
        if (value && device) await deliverKey(password, device, provider.id, value);
      }
      setKeys({});
      toast(Object.values(keys).some(Boolean) ? '配置已保存；Key 已加密投递，Windows 接收后写入环境变量' : '模型配置已保存', 4200);
    } catch (e: any) { toast('保存失败：' + e.message, 3500); }
    finally { setBusy(false); }
  };
  return <>
    <Card icon={<Ic.IcChip />} title="模型通道" tail={<span className="pill">{list.length} 条 · 已配置 Key {usable} 条</span>}>
    </Card>
    {list.map((p, i) => <Card key={p.id} icon={<Ic.IcChip />} title={i === 0 ? '主力通道' : '备用 ' + i} tail={<>
      <span className={`pill ${p.key_hint ? 'good' : ''}`}>{p.key_hint ? `Key ${p.key_hint}` : keys[p.id] ? '待加密投递' : '未配置 Key'}</span>
      <Btn icon={<Ic.IcUp size={14} />} onClick={() => move(i, -1)} disabled={i === 0} tone="quiet" title="上移" />
      <Btn icon={<Ic.IcDown size={14} />} onClick={() => move(i, 1)} disabled={i === list.length - 1} tone="quiet" title="下移" />
      <Btn tone="danger" icon={<Ic.IcTrash />} onClick={() => setList((prev) => prev.filter((_, k) => k !== i))} title="删除通道" />
    </>}>
      <div className="row tight" style={{ marginBottom: 10 }}>{PRESETS.map(([n, url, model]) => <button key={n} type="button" className="pill" style={{ cursor: 'pointer' }} onClick={() => { set(i, { base_url: url, model, name: n }); toast('已填入 ' + n); }}>{n}</button>)}</div>
      <div className="grid2">
        <Field label="通道名称"><TextInput value={p.name || ''} onChange={(v) => set(i, { name: v })} placeholder="主力模型" /></Field>
        <Field label="接口地址 base_url"><TextInput value={p.base_url} onChange={(v) => set(i, { base_url: v })} placeholder="https://open.bigmodel.cn/api/paas/v4" /></Field>
        <Field label="模型名"><TextInput value={p.model} onChange={(v) => set(i, { model: v })} placeholder="glm-4.6v-flash" /></Field>
        <Field label="Windows 环境变量名"><TextInput value={p.api_key_env} onChange={(v) => set(i, { api_key_env: v })} placeholder="VOXANCE_API_KEY_1" /></Field>
      </div>
      <div style={{ marginTop: 10 }}><Field label={p.key_hint ? `更新 API Key（当前 ${p.key_hint}）` : 'API Key（只加密投递，不保存明文）'}>
        <TextInput type="password" autoComplete="new-password" value={keys[p.id] || ''} onChange={(v) => setKeys((old) => ({ ...old, [p.id]: v }))} placeholder={device ? '输入后点保存；不会显示或回读' : '等待 Windows 设备公钥'} readOnly={!device?.public_key} />
      </Field></div>
      <div className="row" style={{ marginTop: 10 }}>
        <Toggle checked={p.vision !== false} label="能看图" onChange={(on) => set(i, { vision: on })} />
        <Field label="max_tokens" className="w-28"><input aria-label="max_tokens" className="ctl" style={{ width: 96, textAlign: 'center' }} defaultValue={String(p.max_tokens ?? '')} onBlur={(e) => set(i, { max_tokens: e.target.value ? Number(e.target.value) || 0 : '' })} /></Field>
        <Field label="temperature" className="w-28"><input aria-label="temperature" className="ctl" style={{ width: 96, textAlign: 'center' }} defaultValue={String(p.temperature ?? '')} onBlur={(e) => set(i, { temperature: e.target.value ? Number(e.target.value) || 0 : '' })} /></Field>
      </div>
    </Card>)}
    <div className="row" style={{ marginTop: 4 }}>
      <Btn icon={<Ic.IcPlus />} onClick={() => { const id = crypto.randomUUID(); setList((prev) => [...prev, { id, name: '', base_url: '', model: '', api_key_env: `VOXANCE_API_KEY_${prev.length + 1}`, key_hint: '', vision: true, max_tokens: 1024, temperature: 0.2 }]); }}>加一条通道</Btn>
      <Btn tone="primary" icon={<Ic.IcCheck />} onClick={() => void save()} disabled={busy}>{busy ? '保存中…' : '保存并加密投递'}</Btn>
    </div>
  </>;
}

/* ------------------------------------------------------------------ 导入导出 */

function Sync() {
  const { data, commit, password, toast, reload } = useStore();
  const [dump, setDump] = useState('');
  const [raw, setRaw] = useState('');
  const [err, setErr] = useState('');

  useEffect(() => setDump(JSON.stringify(data, null, 1)), [data]);

  const doImport = async () => {
    setErr('');
    try {
      const parsed = JSON.parse(raw);
      const keys = ['macros', 'marks', 'apps', 'aliases', 'llm', 'hotwords', 'voiceprint', 'tts'];
      const hit = keys.filter((k) => parsed[k] && typeof parsed[k] === 'object');
      if (hit.length) {
        for (const k of hit) {
          await commit(k as any, () => parsed[k]);
        }
      } else {
        await commit('macros', () => parsed);
      }
      toast('导入完成');
      setRaw('');
      await reload();
    } catch (e: any) {
      setErr('解析或写入失败：' + e.message);
    }
  };

  return (
    <>
      <Card icon={<Ic.IcSwap />} title="导出" tail={<span className="pill">整包 JSON</span>}>
        <textarea className="ctl" readOnly value={dump} style={{ minHeight: 190 }} />
        <div className="row" style={{ marginTop: 10 }}>
          <Btn
            icon={<Ic.IcCopy />}
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(dump);
                toast('已复制');
              } catch {
                toast('浏览器不让直接复制，手动全选吧');
              }
            }}
          >
            复制
          </Btn>
        </div>
      </Card>

      <Card icon={<Ic.IcSwap />} title="导入">
        <textarea
          className="ctl"
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          placeholder='{"macros": {...}, "marks": {...}}'
          style={{ minHeight: 150 }}
        />
        <div className="row" style={{ marginTop: 10 }}>
          <Btn tone="primary" icon={<Ic.IcCheck />} onClick={doImport}>
            导入并保存
          </Btn>
          {err && <span style={{ color: 'var(--bad)', fontSize: 12.5 }}>{err}</span>}
        </div>
      </Card>

    </>
  );
}

/* ------------------------------------------------------------------ 出口 */

export function CrashView() {
  const { password, toast } = useStore();
  const [items, setItems] = useState<CrashReport[]>([]);
  const [busy, setBusy] = useState(false);
  const load = async () => { setBusy(true); try { setItems(await listCrashes(password)); } catch (e: any) { toast(e.message, 3000); } finally { setBusy(false); } };
  useEffect(() => { void load(); }, [password]);
  return <>
    <Card icon={<Ic.IcShield />} title="已同意上传的诊断" tail={<Btn onClick={() => void load()} disabled={busy}>{busy ? '读取中…' : '刷新'}</Btn>}>
      {!items.length && <div className="hint">没有报告。</div>}
      {items.map((item) => <details key={item.id} className="crash-item"><summary>{item.created_at} · {item.device_id} · v{item.version}<br /><span>{item.message}</span></summary><pre>{item.stack}</pre></details>)}
    </Card>
    {items.length > 0 && <Btn tone="danger" icon={<Ic.IcTrash />} onClick={() => { if (!window.confirm('清空全部崩溃报告？')) return; void clearCrashes(password).then(() => { setItems([]); toast('报告已清空'); }); }}>清空报告</Btn>}
  </>;
}


/* ------------------------------------------------------------------ 唤醒词 */

/** 唤醒词输入：本地先记，离焦或回车才落库，别每敲一个字写一次云端 */
function PhraseInput({ value, onCommit }: { value: string; onCommit: (v: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return (
    <TextInput
      size="sm"
      value={text}
      onChange={setText}
      onBlur={() => onCommit(text)}
      onEnter={() => onCommit(text)}
      placeholder="唤醒词"
    />
  );
}

function Wake() {
  const { data, commit, toast } = useStore();
  const w = data.wake;
  const [draft, setDraft] = useState('');
  const [th, setTh] = useSliderCommit(0.1, 0.6, w.threshold, (n) =>
    void commit('wake', (x) => ({ ...x, threshold: Math.round(n * 100) / 100 })),
  );
  const save = (phrases: string[]) => {
    const next = cleanPhrases(phrases);
    if (!next.length) { toast('至少留一个唤醒词'); return; }
    void commit('wake', (x) => ({ ...x, phrases: next }));
  };
  const add = () => {
    if (!draft.trim()) return;
    if (w.phrases.length >= MAX_WAKE_PHRASES) { toast(`最多 ${MAX_WAKE_PHRASES} 个`); return; }
    save([...w.phrases, draft]);
    setDraft('');
  };

  return (
    <>
      <Card icon={<Ic.IcMic />} title="唤醒词" tail={<span className="pill">{w.phrases.length} 个</span>}>
        <div className="row">
          <div style={{ flex: 1, minWidth: 160 }}>
            <TextInput value={draft} onChange={setDraft} placeholder="新唤醒词" onEnter={add} />
          </div>
          <Btn tone="primary" icon={<Ic.IcPlus />} onClick={add}>加一个</Btn>
        </div>
      </Card>

      <Card icon={<Ic.IcCommand />} title="已启用">
        {w.phrases.map((ph, i) => (
          <div className="item" key={`${ph}-${i}`}>
            <div className="row tight">
              <div style={{ flex: 1, minWidth: 140 }}>
                <PhraseInput value={ph} onCommit={(nv) => {
                  const text = nv.trim().slice(0, MAX_WAKE_LEN);
                  if (!text || text === ph) return;
                  const next = [...w.phrases];
                  next[i] = text;
                  save(next);
                }} />
              </div>
              <Btn tone="danger" icon={<Ic.IcTrash />} disabled={w.phrases.length <= 1} onClick={() => save(w.phrases.filter((_, k) => k !== i))} />
            </div>
          </div>
        ))}
      </Card>

      <Card icon={<Ic.IcSpeaker />} title="唤醒灵敏度" tail={<Readout>{th.toFixed(2)}</Readout>}>
        <Slider label="阈值" value={th} onChange={setTh} min={0.1} max={0.6} step={0.01} />
      </Card>
    </>
  );
}

export function SystemViews({ tab }: { tab: TabKey }) {
  if (tab === 'voiceprint') return <Voiceprint />;
  if (tab === 'tts') return <Tts />;
  if (tab === 'wake') return <Wake />;
  if (tab === 'llm') return <Llm />;
  return <Sync />;
}

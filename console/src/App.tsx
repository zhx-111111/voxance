import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { GlassDialog, GlassDialogContent, GlassDialogDescription, GlassDialogFooter, GlassDialogTitle } from '@/components/liquid-glass/glass-dialog';
import { GlassTabs } from '@/components/liquid-glass/glass-tabs';
import { Btn, TextInput } from './ui';
import { ConflictError, authState, empty, getActiveDevice, listDevices, loadAll, login, logout as apiLogout, register, saveKey, setActiveDevice, type Device, type Key, type State } from './data';
import { StoreCtx, type Store } from './store';
import * as Ic from './icons';
import { BasicViews, type TabKey } from './views/basic';
import { CrashView, SystemViews } from './views/system';
import { CommandViews } from './views/commands';

const SESSION_KEY = 'voxance.session';
const THEME_KEY = 'voxance.theme';
type ThemeMode = 'auto' | 'light' | 'dark';
type ViewKey = TabKey | 'crashes';
const TABS: { key: ViewKey; label: string; icon: ReactNode; hint: string }[] = [
  { key: 'macros', label: '快捷多步操作', icon: <Ic.IcSteps />, hint: '按顺序点一串格子' },
  { key: 'marks', label: '标记', icon: <Ic.IcPin />, hint: '给屏幕坐标起名' },
  { key: 'apps', label: '应用别名', icon: <Ic.IcApps />, hint: '一句话打开某个程序' },
  { key: 'aliases', label: '听写别名', icon: <Ic.IcSpell />, hint: '整句听错就换掉' },
  { key: 'hotwords', label: '识别热词', icon: <Ic.IcFlame />, hint: '专有名词纠错' },
  { key: 'voiceprint', label: '声纹', icon: <Ic.IcFinger />, hint: '只认我' },
  { key: 'tts', label: '语音朗读', icon: <Ic.IcSpeaker />, hint: '把回话念出来' },
  { key: 'wake', label: '唤醒词', icon: <Ic.IcMic />, hint: '说什么能叫醒助手' },
  { key: 'llm', label: 'AI 模型', icon: <Ic.IcChip />, hint: '接口与环境变量' },
  { key: 'sync', label: '导入导出', icon: <Ic.IcSwap />, hint: '整包备份' },
  { key: 'commands', label: '指令', icon: <Ic.IcCommand />, hint: '说一句就走本地' },
  { key: 'crashes', label: '崩溃报告', icon: <Ic.IcShield />, hint: '只看你同意上传的脱敏报告' },
];

function useTheme() {
  const [mode, setMode] = useState<ThemeMode>(() => {
    const v = localStorage.getItem(THEME_KEY) as ThemeMode | null;
    return v === 'light' || v === 'dark' ? v : 'auto';
  });
  const [systemDark, setSystemDark] = useState(() => window.matchMedia('(prefers-color-scheme: dark)').matches);
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const on = (e: MediaQueryListEvent) => setSystemDark(e.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  const isDark = mode === 'dark' || (mode === 'auto' && systemDark);
  useEffect(() => {
    localStorage.setItem(THEME_KEY, mode);
    document.documentElement.classList.toggle('dark', isDark);
    document.documentElement.style.colorScheme = isDark ? 'dark' : 'light';
  }, [mode, isDark]);
  return { mode, setMode, isDark };
}

export default function App() {
  const theme = useTheme();
  const [ticket, setTicket] = useState('');
  const [state, setState] = useState<State>(empty());
  const stateRef = useRef(state);
  const [phase, setPhase] = useState<'boot' | 'locked' | 'ready'>('boot');
  const [needRegister, setNeedRegister] = useState(false);
  const [lockMsg, setLockMsg] = useState('');
  const [sessionOpen, setSessionOpen] = useState(false);
  const [toastMsg, setToastMsg] = useState('');
  const [tab, setTab] = useState<ViewKey>('macros');
  const [navOpen, setNavOpen] = useState(false);
  const [devices, setDevices] = useState<Device[]>([]);
  const [device, setDevice] = useState<Device | null>(null);
  const toastTimer = useRef<number>(0);
  const navRef = useRef<HTMLElement>(null);
  const menuButtonRef = useRef<HTMLSpanElement>(null);
  const ticketRef = useRef('');
  ticketRef.current = ticket;

  useEffect(() => {
    if (!navOpen) return;
    const previous = document.activeElement as HTMLElement | null;
    const first = navRef.current?.querySelector<HTMLElement>('button');
    first?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNavOpen(false);
      if (e.key === 'Tab' && navRef.current) {
        const items = Array.from(navRef.current.querySelectorAll<HTMLElement>('button,[href],input,select,[tabindex]:not([tabindex="-1"])')).filter((x) => !x.hasAttribute('disabled'));
        const firstItem = items[0], lastItem = items[items.length - 1];
        if (e.shiftKey && document.activeElement === firstItem) { e.preventDefault(); lastItem?.focus(); }
        else if (!e.shiftKey && document.activeElement === lastItem) { e.preventDefault(); firstItem?.focus(); }
      }
    };
    const onResize = () => { if (window.innerWidth > 1024) setNavOpen(false); };
    window.addEventListener('keydown', onKey);
    window.addEventListener('resize', onResize);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', onResize);
      previous?.focus();
    };
  }, [navOpen]);

  const toast = useCallback((msg: string, ms = 1700) => {
    setToastMsg(msg);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToastMsg(''), ms);
  }, []);
  const apply = useCallback((next: State) => { stateRef.current = next; setState(next); }, []);

  const establish = useCallback(async (session: string) => {
    const list = await listDevices(session);
    setDevices(list);
    const wanted = list.find((d) => d.id === getActiveDevice()) || list[0] || null;
    setDevice(wanted);
    setActiveDevice(wanted?.id || '');
    const next = wanted ? await loadAll(session, wanted.id) : empty();
    apply(next);
    setTicket(session);
    sessionStorage.setItem(SESSION_KEY, session);
    setPhase('ready');
    setLockMsg('');
    if (!wanted) toast('先在 Windows 客户端「体检」页连接一次云端', 4200);
  }, [apply, toast]);

  const unlock = useCallback(async (pw: string) => {
    if (!pw.trim()) { setLockMsg('先输密码'); return false; }
    try {
      if (needRegister) {
        await register(pw);
        setNeedRegister(false);
      }
      const session = await login(pw);
      const value = session.ticket || session.session;
      if (!value) throw new Error('后端没有返回会话票');
      await establish(value);
      return true;
    } catch (e: any) {
      setLockMsg(e.message || '登录失败');
      setPhase('locked');
      return false;
    }
  }, [establish, needRegister]);

  useEffect(() => {
    // 先问后端「设过密码吗」：没设过就把登录框换成首次注册，别让人猜密码是什么
    authState().then((a) => setNeedRegister(!a.registered)).catch(() => setNeedRegister(false));
    const saved = sessionStorage.getItem(SESSION_KEY) || '';
    if (!saved) { setPhase('locked'); return; }
    establish(saved).catch((e) => {
      sessionStorage.removeItem(SESSION_KEY);
      setLockMsg(e.message || '会话已过期，请重新登录');
      setPhase('locked');
    });
  }, [establish]);

  const save = useCallback(async (key: Key) => {
    try {
      await saveKey(ticketRef.current, key, stateRef.current[key]);
      toast('已保存到云端');
    } catch (e: any) {
      if (e instanceof ConflictError) {
        const overwrite = window.confirm('另一端刚修改过这一项。要保留当前网页的修改并覆盖吗？\n选“取消”会改用另一端的新版本。');
        if (overwrite) {
          await saveKey(ticketRef.current, key, stateRef.current[key], e.currentUpdatedAt);
          toast('已按你的确认覆盖另一端');
        } else {
          const next = await loadAll(ticketRef.current);
          apply(next);
          toast('已采用另一端的新版本');
        }
        return;
      }
      toast('保存失败：' + e.message, 3400);
      throw e;
    }
  }, [apply, toast]);
  const commit = useCallback(async <K extends Key>(key: K, fn: (v: State[K]) => State[K]) => {
    const next = { ...stateRef.current, [key]: fn(stateRef.current[key]) } as State;
    apply(next);
    await save(key);
  }, [apply, save]);
  const reload = useCallback(async () => apply(await loadAll(ticketRef.current)), [apply]);
  const logout = async () => {
    await apiLogout(ticketRef.current);
    sessionStorage.removeItem(SESSION_KEY);
    setActiveDevice('');
    setTicket(''); setDevice(null); setDevices([]); setSessionOpen(false);
    apply(empty()); setLockMsg('已退出，服务端会话票已吊销'); setPhase('locked');
  };
  const chooseDevice = async (id: string) => {
    const nextDevice = devices.find((d) => d.id === id) || null;
    setDevice(nextDevice); setActiveDevice(id); apply(empty());
    try { apply(await loadAll(ticketRef.current, id)); toast(`已切换到 ${nextDevice?.name || '设备'}`); }
    catch (e: any) { toast(e.message, 3000); }
  };
  const store: Store = useMemo(() => ({ data: state, password: ticket, device, commit, save, toast, reload }), [state, ticket, device, commit, save, toast, reload]);
  const counts: Partial<Record<ViewKey, number>> = {
    macros: Object.keys(state.macros).length, marks: Object.keys(state.marks).length,
    apps: Object.keys(state.apps).length, aliases: Object.keys(state.aliases).length,
    hotwords: Object.keys(state.hotwords).length, voiceprint: state.voiceprint.enabled ? 1 : 0,
    tts: state.tts.enabled ? 1 : 0, llm: state.llm.providers.length, wake: state.wake.phrases.length,
  };
  const current = TABS.find((t) => t.key === tab)!;

  return (
    <StoreCtx.Provider value={store}>
      <div className="sky" aria-hidden><i className="a" /><i className="b" /><i className="c" /></div>
      {phase !== 'ready' ? <LockScreen phase={phase} register={needRegister} message={lockMsg} onSubmit={unlock} /> : (
        <div className="shell">
          <div className="side-mask" data-on={navOpen} onClick={() => setNavOpen(false)} aria-hidden />
          <aside className="side" data-open={navOpen} ref={navRef} aria-label="管理站导航">
            <div className="brand"><img className="brand-logo" src="./icon.png" alt="希沃语音" /><div><div className="brand-name">希沃语音</div><div className="brand-sub">voxance 管理站</div></div><span className="brand-ver">PRO</span></div>
            <nav className="nav" aria-label="页签" id="main-navigation">
              {TABS.map((t) => <button key={t.key} type="button" className="nav-item" data-on={t.key === tab} aria-current={t.key === tab ? 'page' : undefined} onClick={() => { setTab(t.key); setNavOpen(false); }} title={t.hint}>{t.icon}<span>{t.label}</span>{counts[t.key] ? <span className="nav-badge">{counts[t.key]}</span> : null}</button>)}
            </nav>
            <div className="nav-foot only-desktop"><ThemeSwitch mode={theme.mode} setMode={theme.setMode} /></div>
          </aside>
          <main className="main" id="main-content">
            <div className="page-head">
              <div><div className="eyebrow-row"><span className="eyebrow">VOXANCE · CONTROL CENTER</span><span className="sync-chip"><i /> 短时会话 · 设备隔离</span></div><h1 className="page-title">{current.label}</h1></div>
              <div className="head-actions">
                <select className="device-select" aria-label="当前 Windows 设备" value={device?.id || ''} onChange={(e) => void chooseDevice(e.target.value)}>
                  {!devices.length && <option value="">等待 Windows 连接</option>}
                  {devices.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                </select>
                <span className="only-mobile" ref={menuButtonRef}><Btn tone="quiet" icon={<Ic.IcMenu />} onClick={() => setNavOpen((v) => !v)} title="展开页签"><span className="btn-label">菜单</span></Btn></span>
                <span className="only-mobile"><ThemeMini mode={theme.mode} setMode={theme.setMode} /></span>
                <Btn icon={<Ic.IcLock />} onClick={() => setSessionOpen(true)} tone="quiet" title="查看会话状态"><span className="btn-label">会话</span></Btn>
                <Btn icon={<Ic.IcLogout />} onClick={() => void logout()} tone="quiet"><span className="btn-label">退出</span></Btn>
              </div>
            </div>
            {tab === 'commands' ? <CommandViews /> : tab === 'crashes' ? <CrashView /> : tab === 'voiceprint' || tab === 'tts' || tab === 'llm' || tab === 'sync' ? <SystemViews tab={tab} /> : <BasicViews tab={tab} />}
          </main>
        </div>
      )}
      <SessionDialog open={sessionOpen} onClose={() => setSessionOpen(false)} device={device} />
      <div className="toast" data-on={!!toastMsg} role="status" aria-live="polite">{toastMsg}</div>
    </StoreCtx.Provider>
  );
}

function ThemeMini({ mode, setMode }: { mode: ThemeMode; setMode: (m: ThemeMode) => void }) {
  const order: ThemeMode[] = ['auto', 'light', 'dark'];
  const next = order[(order.indexOf(mode) + 1) % 3];
  const label = mode === 'dark' ? '深色' : mode === 'light' ? '浅色' : '自动';
  return <Btn tone="quiet" icon={mode === 'dark' ? <Ic.IcMoon /> : mode === 'light' ? <Ic.IcSun /> : <Ic.IcAuto />} onClick={() => setMode(next)} title={`当前${label}，点一下换下一个`}>{label}</Btn>;
}
function ThemeSwitch({ mode, setMode }: { mode: ThemeMode; setMode: (m: ThemeMode) => void }) {
  return <GlassTabs aria-label="明暗模式" value={mode} onValueChange={(v) => setMode(v as ThemeMode)} options={[{ value: 'auto', label: '自动', icon: <Ic.IcAuto size={14} /> }, { value: 'light', label: '浅色', icon: <Ic.IcSun size={14} /> }, { value: 'dark', label: '深色', icon: <Ic.IcMoon size={14} /> }]} size="sm" />;
}

function LockScreen({ phase, register: reg, message, onSubmit }: { phase: 'boot' | 'locked'; register: boolean; message: string; onSubmit: (pw: string) => Promise<boolean> }) {
  const [pw, setPw] = useState(''); const [again, setAgain] = useState(''); const [busy, setBusy] = useState(false); const [err, setErr] = useState(message);
  useEffect(() => setErr(message), [message]);
  const go = async () => {
    if (busy) return;
    if (reg) {
      if (pw.trim().length < 8) { setErr('密码至少 8 位'); return; }
      if (pw !== again) { setErr('两次输入不一致'); return; }
    }
    setBusy(true); setErr(''); const ok = await onSubmit(pw); setPw(''); setAgain(''); setBusy(false);
    if (!ok) setErr((prev) => prev || (reg ? '设置失败' : '登录失败'));
  };
  return <GlassDialog open onOpenChange={() => {}}><GlassDialogContent dim={0.3} tint={0.68} blur={18}>
    <div className="locked-brand"><img src="./icon.png" alt="" /><div><div className="brand-name" style={{ fontSize: 18 }}>希沃语音 · voxance</div><div className="brand-sub">Windows 语音助手的配置台</div></div></div>
    <GlassDialogTitle>{reg ? '第一次使用：设置进入密码' : '输入进入密码'}</GlassDialogTitle>
    <div style={{ marginTop: 14 }}><TextInput type="password" value={pw} onChange={setPw} placeholder={reg ? '新密码（至少 8 位）' : '进入密码'} autoComplete={reg ? 'new-password' : 'current-password'} autoFocus onEnter={reg ? undefined : go} /></div>
    {reg && <div style={{ marginTop: 10 }}><TextInput type="password" value={again} onChange={setAgain} placeholder="再输一次" autoComplete="new-password" onEnter={go} /></div>}
    <div className="hint" style={{ minHeight: 20, color: err ? 'var(--bad)' : undefined }} role="alert">
      {phase === 'boot' ? '正在连接同步后端…' : err}
    </div>
    <GlassDialogFooter><Btn tone="primary" size="md" onClick={go} className="flex-1" disabled={busy}>{busy ? (reg ? '设置中…' : '连接中…') : (reg ? '设置并进入' : '进入')}</Btn></GlassDialogFooter>
  </GlassDialogContent></GlassDialog>;
}

function SessionDialog({ open, onClose, device }: { open: boolean; onClose: () => void; device: Device | null }) {
  return <GlassDialog open={open} onOpenChange={(v: boolean) => !v && onClose()}><GlassDialogContent dim={0.28} tint={0.8} blur={14}>
    <GlassDialogTitle>当前登录会话</GlassDialogTitle>
    <div className="hint" style={{ marginTop: 16 }}>当前设备：{device?.name || '尚未连接 Windows 客户端'}<br />会话状态：有效 · 密码与 API Key 均不可见</div>
    <GlassDialogFooter><Btn tone="primary" onClick={onClose}>好</Btn></GlassDialogFooter>
  </GlassDialogContent></GlassDialog>;
}

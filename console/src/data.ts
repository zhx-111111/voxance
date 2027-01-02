import { BACKEND } from './config';

export type Step = { kind: 'cell' | 'mark' | 'move'; value: string | number };
export type Macro = { steps: Step[]; pause: number; created?: string };
export type Mark = { x: number; y: number };
export type Provider = {
  id: string;
  name?: string;
  base_url: string;
  model: string;
  api_key_env: string;
  key_hint: string;
  vision: boolean;
  max_tokens: number | string;
  temperature: number | string;
};
export type Voiceprint = { enabled: boolean; threshold: number; followup: number; enrolled_at: string };
export type Tts = { enabled: boolean; rate: number; voice: string };
export type Wake = { phrases: string[]; threshold: number };
export type State = {
  macros: Record<string, Macro>;
  marks: Record<string, Mark>;
  apps: Record<string, string | string[]>;
  aliases: Record<string, string>;
  llm: { providers: Provider[] };
  hotwords: Record<string, string>;
  voiceprint: Voiceprint;
  tts: Tts;
  wake: Wake;
};
export const KEYS = ['macros', 'marks', 'apps', 'aliases', 'llm', 'hotwords', 'voiceprint', 'tts', 'wake'] as const;
export type Key = (typeof KEYS)[number];
export type Device = { id: string; name: string; public_key: string; last_seen: string };
export type CrashReport = { id: number; device_id: string; version: string; message: string; stack: string; created_at: string };

export const empty = (): State => ({
  macros: {}, marks: {}, apps: {}, aliases: {}, llm: { providers: [] }, hotwords: {},
  voiceprint: { enabled: false, threshold: 0.62, followup: 30, enrolled_at: '' },
  tts: { enabled: true, rate: 200, voice: '' },
  wake: { phrases: ['希沃希沃', 'seewoseewo'], threshold: 0.25 },
});

export function normLlm(v: any): { providers: Provider[] } {
  const m = v && typeof v === 'object' ? v : {};
  let list: any[] = Array.isArray(m.providers) ? m.providers.filter((p) => p && typeof p === 'object') : [];
  // 旧版扁平配置只迁移非秘密字段；旧 api_key 明文一律丢弃，不再回写。
  if (!list.length && (m.base_url || m.model)) list = [m];
  return {
    providers: list.map((p, i) => ({
      id: String(p.id || p.name || `provider-${i + 1}`),
      name: typeof p.name === 'string' ? p.name : '',
      base_url: typeof p.base_url === 'string' ? p.base_url : '',
      model: typeof p.model === 'string' ? p.model : '',
      api_key_env: typeof p.api_key_env === 'string' && p.api_key_env ? p.api_key_env : `VOXANCE_API_KEY_${i + 1}`,
      key_hint: typeof p.key_hint === 'string' ? p.key_hint.replace(/[A-Za-z0-9]/g, '•') : '',
      vision: p.vision !== false,
      max_tokens: p.max_tokens ?? 1024,
      temperature: p.temperature ?? 0.2,
    })),
  };
}

export function normVoiceprint(v: any): Voiceprint {
  const o = v && typeof v === 'object' ? v : {};
  const enabled = o.enabled === true || String(o.enabled || '').toLowerCase() === 'true';
  let threshold = Number(o.threshold);
  if (!Number.isFinite(threshold) || threshold <= 0.05 || threshold >= 0.95) threshold = 0.62;
  let followup = parseInt(o.followup, 10);
  if (!Number.isFinite(followup)) followup = 30;
  return { enabled, threshold: Math.round(threshold * 100) / 100, followup: Math.max(5, Math.min(120, followup)), enrolled_at: typeof o.enrolled_at === 'string' ? o.enrolled_at : '' };
}
export function normTts(v: any): Tts {
  const o = v && typeof v === 'object' ? v : {};
  let rate = parseInt(o.rate, 10);
  if (!Number.isFinite(rate)) rate = 200;
  return { enabled: !(o.enabled === false || String(o.enabled).toLowerCase() === 'false'), rate: Math.max(120, Math.min(320, rate)), voice: typeof o.voice === 'string' ? o.voice.trim() : '' };
}
export const MAX_WAKE_PHRASES = 6;
export const MAX_WAKE_LEN = 20;

export function cleanPhrases(value: any): string[] {
  const raw: any[] = typeof value === 'string' ? String(value).split(/[，,;；|、]+/) : Array.isArray(value) ? value : [];
  const out: string[] = [];
  for (const item of raw) {
    if (typeof item !== 'string') continue;
    const text = item.trim().slice(0, MAX_WAKE_LEN);
    if (!text) continue;
    if (out.some((x) => x.toLowerCase() === text.toLowerCase())) continue;
    out.push(text);
    if (out.length >= MAX_WAKE_PHRASES) break;
  }
  return out;
}

export function normWake(v: any): Wake {
  const o = v && typeof v === 'object' ? v : {};
  const phrases = cleanPhrases(o.phrases ?? o.phrase);
  let threshold = Number(o.threshold);
  if (!Number.isFinite(threshold) || threshold < 0.1 || threshold > 0.6) threshold = 0.25;
  return {
    phrases: phrases.length ? phrases : ['希沃希沃', 'seewoseewo'],
    threshold: Math.round(threshold * 100) / 100,
  };
}
export function normalise(items: any): State {
  const base = empty();
  const src = items && typeof items === 'object' ? items : {};
  for (const k of KEYS) {
    const v = src[k];
    if (v !== undefined && v !== null && typeof v === 'object') (base as any)[k] = v;
  }
  base.llm = normLlm(base.llm);
  base.voiceprint = normVoiceprint(base.voiceprint);
  base.tts = normTts(base.tts);
  base.wake = normWake(base.wake);
  for (const k of ['macros', 'marks', 'apps', 'aliases', 'hotwords'] as const) {
    if (!base[k] || typeof base[k] !== 'object') (base as any)[k] = {};
  }
  return base;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const root = () => BACKEND.replace(/\/+$/, '');
let remoteVersion = '';
let activeDevice = sessionStorage.getItem('voxance.device') || '';
export function setActiveDevice(id: string) {
  remoteVersion = '';
  if (id) {
    activeDevice = id;
    sessionStorage.setItem('voxance.device', id);
  } else {
    // 退出只吊销会话，不抹掉设备选择；下次登录仍回到上次那台电脑。
    activeDevice = '';
  }
}
export function getActiveDevice() { return activeDevice || sessionStorage.getItem('voxance.device') || ''; }

export class ConflictError extends Error {
  currentUpdatedAt: string;
  items: Record<string, unknown>;
  constructor(currentUpdatedAt: string, items: Record<string, unknown>) {
    super('另一端刚修改过配置');
    this.name = 'ConflictError';
    this.currentUpdatedAt = currentUpdatedAt;
    this.items = items;
  }
}

async function request(path: string, method: 'GET' | 'POST' | 'DELETE', ticket = '', payload?: any) {
  const headers: Record<string, string> = {};
  if (ticket) headers['X-Voxance-Session'] = ticket;
  let body: string | undefined;
  if (payload !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(payload);
  }
  let lastErr = '';
  for (const wait of [0, 1200, 2600]) {
    if (wait) await sleep(wait);
    try {
      const res = await fetch(root() + path, { method, headers, body, credentials: 'same-origin' });
      const data = await res.json().catch(() => ({}));
      if (res.ok) return data;
      if (res.status === 409 && path.startsWith('/state')) throw new ConflictError(data.current_updated_at || '', data.items || {});
      lastErr = data.error || (res.status >= 500 ? `后端正在启动（HTTP ${res.status}）` : `请求失败（HTTP ${res.status}）`);
      if (res.status < 500) break;
    } catch (e: any) {
      if (e instanceof ConflictError) throw e;
      lastErr = '连不上同步后端，稍后重试';
    }
  }
  throw new Error(lastErr || '请求失败');
}

export async function authState(): Promise<{ registered: boolean; source: 'db' | 'env' | 'none' }> {
  const body = await request('/auth', 'GET');
  return { registered: !!body.registered, source: body.source || (body.registered ? 'db' : 'none') };
}
export async function register(password: string): Promise<{ ok: boolean }> {
  return request('/register', 'POST', '', { password });
}
export async function login(password: string) {
  return request('/session', 'POST', '', { password, client: 'web' }) as Promise<{ ok: true; ticket?: string; session?: string; expires_in?: number }>;
}
export async function logout(ticket: string) {
  if (ticket) await request('/logout', 'POST', ticket).catch(() => ({}));
}
export async function listDevices(ticket: string): Promise<Device[]> {
  const body = await request('/devices', 'GET', ticket);
  return body.devices || [];
}
export async function loadAll(ticket: string, deviceId = activeDevice): Promise<State> {
  if (!deviceId) return empty();
  const body = await request('/state?device=' + encodeURIComponent(deviceId), 'GET', ticket);
  remoteVersion = body.updated_at || '';
  return normalise(body.items || {});
}
export async function saveKey(ticket: string, key: Key, value: unknown, overrideVersion?: string) {
  if (!activeDevice) throw new Error('先选择一台 Windows 设备');
  const body = await request('/state?device=' + encodeURIComponent(activeDevice), 'POST', ticket, {
    items: { [key]: value ?? {} }, base_updated_at: overrideVersion ?? remoteVersion,
  });
  remoteVersion = body.updated_at || '';
  return body;
}
export async function deliverKey(ticket: string, device: Device, providerId: string, apiKey: string) {
  const binary = Uint8Array.from(atob(device.public_key), (c) => c.charCodeAt(0));
  const publicKey = await crypto.subtle.importKey('spki', binary, { name: 'RSA-OAEP', hash: 'SHA-256' }, false, ['encrypt']);
  const encrypted = await crypto.subtle.encrypt({ name: 'RSA-OAEP' }, publicKey, new TextEncoder().encode(apiKey));
  let cipher = '';
  const bytes = new Uint8Array(encrypted);
  for (let i = 0; i < bytes.length; i += 0x8000) cipher += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return request('/key-deliveries', 'POST', ticket, { device_id: device.id, provider_id: providerId, ciphertext: btoa(cipher) });
}
export async function listCrashes(ticket: string): Promise<CrashReport[]> {
  return (await request('/crash', 'GET', ticket)).reports || [];
}
export async function clearCrashes(ticket: string) { return request('/crash', 'DELETE', ticket); }
export async function runMacroStep(ticket: string, name: string, stepIndex: number) {
  if (!activeDevice) throw new Error('先选择设备');
  return request('/macro-run', 'POST', ticket, { device_id: activeDevice, name, step_index: stepIndex });
}

export function appTargets(v: string | string[] | undefined): string {
  return Array.isArray(v) ? v.join('\n') : typeof v === 'string' ? v : '';
}

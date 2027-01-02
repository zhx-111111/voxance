import { createContext, useContext } from 'react';
import type { Device, Key, State } from './data';

export type Store = {
  data: State;
  password: string;
  device: Device | null;
  /** 改一份数据并立刻写云端（脏值已在视图里夹好） */
  commit: <K extends Key>(key: K, fn: (v: State[K]) => State[K]) => Promise<void>;
  /** 只把当前值推上去，不改编 */
  save: (key: Key) => Promise<void>;
  toast: (msg: string, ms?: number) => void;
  reload: () => Promise<void>;
};

export const StoreCtx = createContext<Store>(null as unknown as Store);

export function useStore() {
  const s = useContext(StoreCtx);
  if (!s) throw new Error('StoreCtx 没挂上');
  return s;
}

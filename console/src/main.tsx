import { createRoot } from 'react-dom/client';
import './theme.css';
import App from './App';

/* 没有 WebGL2 就把兜底样式挂上（组件内部也会降级，这里只负责外壳的质感） */
try {
  const probe = document.createElement('canvas');
  if (!probe.getContext('webgl2')) document.documentElement.classList.add('no-webgl');
} catch {
  document.documentElement.classList.add('no-webgl');
}

const root = document.getElementById('app');
if (root) createRoot(root).render(<App />);

if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('./sw.js').catch(() => {
      // 不支持或被浏览器策略禁用时，网页仍按普通在线页面工作。
    });
  });
}

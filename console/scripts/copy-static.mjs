// index.html 现在由 vite 自己产出，这里只补图标
import { copyFile, mkdir } from 'node:fs/promises';

await mkdir('dist', { recursive: true });
await copyFile('public/icon.png', 'dist/icon.png');
console.log('static copied: icon.png');

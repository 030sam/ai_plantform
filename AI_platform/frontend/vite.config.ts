/// <reference types="vitest" />
import { defineConfig, type Plugin } from 'vite';
import vue from '@vitejs/plugin-vue';
import path from 'path';
import { isBlockedDevRequest } from './src/utils/devServerGuard';

// D-070：開發伺服器擋掉其他網站觸發的請求（例如 /__open-in-editor 會叫你的編輯器開檔案）。
// configureServer 加的中介層排在 Vite 內建的中介層（CORS、/api proxy、開啟編輯器）前面。
function blockCrossSiteDevRequests(): Plugin {
  return {
    name: 'ai-platform-block-cross-site-dev-requests',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (isBlockedDevRequest(req.headers, req.url)) {
          res.statusCode = 403;
          res.setHeader('Content-Type', 'text/plain; charset=utf-8');
          res.end('Cross-site request blocked (D-070)');
          return;
        }
        next();
      });
    },
  };
}

export default defineConfig({
  plugins: [vue(), blockCrossSiteDevRequests()],
  test: {
    globals: true,
    environment: 'jsdom',
    testTimeout: 300000,
    hookTimeout: 300000,
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // D-069：前端與 /api 都走同一個來源（127.0.0.1:5173），不需要 CORS。
    // Vite 預設會對「任何 localhost／127.0.0.1 埠」的網頁加上允許跨來源讀取的標頭，連 /api proxy 的回應也會加，
    // 等於本機其他網頁程式（例如另一個 localhost:3000 的介面）可以讀出全部對話，所以關掉。
    cors: false,
    // 依規範設定 Proxy，避免 Vite Proxy 對 SSE 串流造成內部緩衝
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        configure: (proxy, _options) => {
          proxy.on('proxyRes', (proxyRes) => {
            // 針對串流標頭停用加速緩衝
            if (proxyRes.headers['content-type']?.includes('text/event-stream')) {
              proxyRes.headers['cache-control'] = 'no-cache';
              proxyRes.headers['x-accel-buffering'] = 'no';
            }
          });
        },
      },
    },
  },
});

import fs from 'node:fs';
import path from 'node:path';
import type { IncomingMessage, ServerResponse } from 'node:http';
import { fileURLToPath } from 'node:url';
import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const externalDataDir = path.resolve(__dirname, '../data');

const MIME_TYPES: Record<string, string> = {
  '.json': 'application/json; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8',
  '.csv': 'text/csv; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
};

function normalizeBasePath(rawBase: string | undefined): string {
  const value = (rawBase || '/paper_daily/').trim();
  if (!value || value === '/') return '/';
  const withLeading = value.startsWith('/') ? value : `/${value}`;
  return withLeading.endsWith('/') ? withLeading : `${withLeading}/`;
}

function createExternalDataMiddleware(basePath: string) {
  const prefixes = Array.from(
    new Set([
      `${basePath}data/`,
      '/paper_daily/data/',
      '/data/',
    ])
  );

  return (req: IncomingMessage, res: ServerResponse, next: () => void) => {
    if (!req.url || (req.method !== 'GET' && req.method !== 'HEAD')) {
      next();
      return;
    }

    const pathname = decodeURIComponent(req.url.split('?')[0]);
    const matchedPrefix = prefixes.find((prefix) => pathname.startsWith(prefix));
    if (!matchedPrefix) {
      next();
      return;
    }

    const relPath = pathname.slice(matchedPrefix.length);
    if (!relPath || relPath.includes('\0')) {
      next();
      return;
    }

    const targetPath = path.resolve(externalDataDir, relPath);
    const relativeToRoot = path.relative(externalDataDir, targetPath);
    if (relativeToRoot.startsWith('..') || path.isAbsolute(relativeToRoot)) {
      res.statusCode = 403;
      res.setHeader('Content-Type', 'application/json; charset=utf-8');
      res.end(JSON.stringify({ error: 'Forbidden path' }));
      return;
    }

    if (!fs.existsSync(targetPath) || !fs.statSync(targetPath).isFile()) {
      res.statusCode = 404;
      res.setHeader('Content-Type', 'application/json; charset=utf-8');
      res.end(JSON.stringify({ error: `Data file not found: ${relPath}` }));
      return;
    }

    const ext = path.extname(targetPath).toLowerCase();
    res.statusCode = 200;
    res.setHeader('Content-Type', MIME_TYPES[ext] || 'application/octet-stream');
    res.setHeader('Cache-Control', 'no-cache');
    if (req.method === 'HEAD') {
      res.end();
      return;
    }
    fs.createReadStream(targetPath).pipe(res);
  };
}

function localDataPlugin(basePath: string): Plugin {
  const middleware = createExternalDataMiddleware(basePath);
  return {
    name: 'embodied-paper-hub-local-data',
    configureServer(server) {
      server.middlewares.use(middleware);
    },
    configurePreviewServer(server) {
      server.middlewares.use(middleware);
    },
  };
}

export default defineConfig(() => {
  const basePath = normalizeBasePath(process.env.VITE_BASE_PATH);
  return {
    base: basePath,
    plugins: [react(), localDataPlugin(basePath)],
    server: {
      port: 5173,
      strictPort: false,
    },
    build: {
      outDir: 'dist',
      sourcemap: false,
    },
  };
});

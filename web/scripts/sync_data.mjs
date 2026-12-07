import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const sourceDir = path.resolve(__dirname, '../../data');
const targetDir = path.resolve(__dirname, '../public/data');

function copyRecursive(src, dst) {
  let fileCount = 0;
  fs.mkdirSync(dst, { recursive: true });

  const entries = fs.readdirSync(src, { withFileTypes: true });
  for (const entry of entries) {
    const srcPath = path.join(src, entry.name);
    const dstPath = path.join(dst, entry.name);
    if (entry.isDirectory()) {
      fileCount += copyRecursive(srcPath, dstPath);
    } else if (entry.isFile()) {
      fs.copyFileSync(srcPath, dstPath);
      fileCount += 1;
    }
  }
  return fileCount;
}

function main() {
  fs.mkdirSync(targetDir, { recursive: true });

  if (!fs.existsSync(sourceDir)) {
    console.log(`[sync_data] Source directory not found (${sourceDir}); ensured empty ${targetDir}.`);
    return;
  }

  try {
    fs.rmSync(targetDir, { recursive: true, force: true });
  } catch (err) {
    console.warn(`[sync_data] Warning cleaning target directory: ${err instanceof Error ? err.message : String(err)}`);
  }

  const copied = copyRecursive(sourceDir, targetDir);
  console.log(`[sync_data] Synced ${copied} file(s) from ${sourceDir} -> ${targetDir}`);
}

main();

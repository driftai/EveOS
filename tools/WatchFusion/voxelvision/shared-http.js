import os from 'node:os';
import { spawnSync } from 'node:child_process';

export const MIME_TYPES = Object.freeze({
  '.html': 'text/html; charset=UTF-8',
  '.css': 'text/css; charset=UTF-8',
  '.js': 'text/javascript; charset=UTF-8',
  '.mjs': 'text/javascript; charset=UTF-8',
  '.json': 'application/json; charset=UTF-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.mp4': 'video/mp4',
  '.m4v': 'video/x-m4v',
  '.webm': 'video/webm',
  '.mov': 'video/quicktime',
  '.gz': 'application/gzip',
  '.zip': 'application/zip',
  '.bin': 'application/octet-stream',
  '.wasm': 'application/wasm'
});

export function buildContentSecurityPolicy({ allowFraming = false } = {}) {
  const directives = [
    "default-src 'self'",
    "base-uri 'none'",
    "object-src 'none'",
    ...(allowFraming ? [] : ["frame-ancestors 'none'"]),
    "form-action 'none'",
    "script-src 'self' 'wasm-unsafe-eval' blob: https://cdn.jsdelivr.net",
    "style-src 'self'",
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "worker-src 'self' blob:",
    "connect-src 'self' blob: https://cdn.jsdelivr.net https://huggingface.co https://*.huggingface.co https://*.hf.co https://*.xethub.hf.co"
  ];
  return directives.join('; ');
}

export function runTextCommand(command, args = []) {
  try {
    const result = spawnSync(command, args, {
      encoding: 'utf8',
      windowsHide: true,
      timeout: 5000,
      maxBuffer: 1024 * 1024
    });
    if (result.error || result.status !== 0) return '';
    return String(result.stdout || '').trim();
  } catch {
    return '';
  }
}

export function detectSystemGpus() {
  let output = '';
  if (process.platform === 'win32') {
    output = runTextCommand('powershell.exe', [
      '-NoProfile',
      '-NonInteractive',
      '-Command',
      "$ErrorActionPreference='SilentlyContinue'; Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"
    ]);
  } else if (process.platform === 'darwin') {
    output = runTextCommand('sh', ['-lc', "system_profiler SPDisplaysDataType 2>/dev/null | awk -F': ' '/Chipset Model/{print $2}'"]);
  } else if (process.platform === 'linux') {
    output = runTextCommand('sh', ['-lc', "lspci 2>/dev/null | grep -Ei 'VGA|3D|Display' | sed 's/^.*: //' "]);
  }
  return [...new Set(output.split(/\r?\n/).map(line => line.trim()).filter(Boolean))].slice(0, 8);
}

export function getSystemHardware() {
  const cpus = os.cpus() || [];
  return Object.freeze({
    platform: process.platform,
    arch: process.arch,
    cpuModel: cpus[0]?.model?.trim() || null,
    logicalCores: cpus.length || null,
    totalMemoryGb: Math.round((os.totalmem() / (1024 ** 3)) * 10) / 10,
    gpuLabels: detectSystemGpus()
  });
}

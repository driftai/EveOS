'use strict';

const fs = require('node:fs');
const path = require('node:path');

const NOVAWATCH_DIR = __dirname;
const EVEOS_ROOT = path.resolve(__dirname, '..', '..');
const NEXUS_ROOT = path.join(EVEOS_ROOT, 'tools', 'Nexus-Browser');
const DATA_DIR = process.env.NOVAWATCH_DATA_DIR
  ? path.resolve(process.env.NOVAWATCH_DATA_DIR)
  : path.join(EVEOS_ROOT, 'data', 'runtime', 'novawatch');

function ensureDataDir(dir = DATA_DIR) {
  fs.mkdirSync(dir, { recursive: true });
  return dir;
}

module.exports = { NOVAWATCH_DIR, EVEOS_ROOT, NEXUS_ROOT, DATA_DIR, ensureDataDir };

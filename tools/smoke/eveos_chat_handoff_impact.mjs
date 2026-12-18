import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';

export function createDexHandoffImpact(ROOT, RESULT_DIR, { run, npmCommand }) {
  function dexImpactArgs(args, scoped) {
    const flags = ['--dex-impact', '--dex-impact-sha256'];
    const values = new Map();
    for (let i = 0; i < args.length; i++) {
      const [flag, value] = args[i].split(/=(.*)/s);
      if (!flags.includes(flag)) continue;
      const supplied = value ?? args[++i];
      if (values.has(flag) || !supplied || supplied.startsWith('-')) {
        throw new Error('Provide each DEX impact option exactly once with a value.');
      }
      values.set(flag, supplied);
    }
    if (!values.size) return [];
    if (!scoped || args.includes('--final')) {
      throw new Error('DEX impact inputs require affected handoff without --final.');
    }
    const [receipt, pin] = flags.map(flag => values.get(flag));
    if (!receipt || !/^[0-9a-f]{64}$/i.test(pin || '')) {
      throw new Error('Provide --dex-impact together with a 64-hex --dex-impact-sha256 digest.');
    }
    return formatDexImpactArgs(receipt, pin);
  }

  function formatDexImpactArgs(receipt, pin) {
    // npmCommand uses cmd.exe on Windows. The new path must be a literal, not shell syntax.
    if (process.platform === 'win32' && (!/^[A-Za-z0-9_./\\: -]+$/.test(receipt) || receipt.endsWith('\\'))) {
      throw new Error('Use a supported literal Windows path for the DEX impact receipt.');
    }
    const pathArg = process.platform === 'win32' ? '"' + receipt + '"' : receipt;
    return ['--dex-impact', pathArg, '--dex-impact-sha256', pin.toLowerCase()];
  }

  function scorecardImpactPair(args, scoped, explicit) {
    const key = '--dex-impact-scorecards';
    const hits = args.flatMap((arg, i) => arg === key || arg.startsWith(key + '=') ? [i] : []);
    if (!hits.length) return null;
    const values = args.slice(hits[0] + 1, hits[0] + 5);
    if (hits.length !== 1 || args[hits[0]] !== key || values.length !== 4
        || values.some(value => !value || value.startsWith('-'))
        || [values[1], values[3]].some(pin => !/^[0-9a-f]{64}$/i.test(pin))) {
      throw new Error('Provide --dex-impact-scorecards with prior directory, prior SHA-256, current directory and current SHA-256.');
    }
    if (!scoped || args.includes('--final') || explicit.length) {
      throw new Error('Scorecard impact requires affected handoff without --final or explicit DEX impact.');
    }
    return [path.resolve(ROOT, values[0]), values[1].toLowerCase(), path.resolve(ROOT, values[2]), values[3].toLowerCase()];
  }

  function generateDexImpact(pair, base, planOnly, invoke = run) {
    const result = invoke('python', ['-B', path.join(ROOT, 'tools', 'dex', 'pinned_scorecard_impact.py'),
      '--repo', ROOT, '--base', base, '--scorecard-pair', ...pair], { timeout: 30_000 });
    if (result.status !== 0) throw new Error(result.stderr || result.error || 'Pinned scorecard impact generation failed.');
    const digest = createHash('sha256').update(result.stdout, 'utf8').digest('hex');
    const staging = planOnly ? os.tmpdir() : RESULT_DIR;
    if (!planOnly) fs.mkdirSync(staging, { recursive: true });
    const directory = fs.mkdtempSync(path.join(staging, 'dex-impact-'));
    const receipt = path.join(directory, 'impact.json');
    try {
      const args = formatDexImpactArgs(receipt, digest);
      fs.writeFileSync(receipt, result.stdout, { flag: 'wx' });
      return { args, receipt, directory, digest };
    } catch (error) {
      fs.rmSync(receipt, { force: true });
      fs.rmdirSync(directory);
      throw error;
    }
  }

  function previewScopedHandoff(scopedArgs, pair, base, {
    invoke = run,
    preview = args => npmCommand('qualify:affected:timed', process.env, 30_000, args)
  } = {}) {
    const generated = pair && generateDexImpact(pair, base, true, invoke);
    try {
      const result = preview([...scopedArgs, ...(generated ? generated.args : []), '--plan']);
      if (result.status !== 0) throw new Error(result.stderr || result.error || 'Affected plan failed.');
      return { affected: JSON.parse(result.stdout), digest: generated?.digest };
    } finally {
      if (generated) {
        fs.unlinkSync(generated.receipt);
        fs.rmdirSync(generated.directory);
      }
    }
  }

  return { dexImpactArgs, scorecardImpactPair, generateDexImpact, previewScopedHandoff };
}

'use strict';

const fs = require('fs');
const path = require('path');
const { randomUUID } = require('node:crypto');
const { spawnSync } = require('node:child_process');

function publishOwnedReport(root, destination, name, report) {
    const timedRoot = path.join(root, 'data', 'runtime', 'smoke-results', 'timed-qualification');
    const dir = path.resolve(destination);
    const relative = path.relative(timedRoot, dir).split(path.sep);
    let partial;
    try {
        if (relative.length !== 2 || relative[0] === '..' || path.isAbsolute(relative[0]) ||
            !/^[a-z0-9-]+[.]child-reports$/.test(relative[1]) || !/^[a-z0-9-]{1,80}$/.test(name) ||
            path.relative(path.dirname(dir), fs.realpathSync(path.dirname(dir))))
            throw new Error('invalid timed evidence owner');
        fs.mkdirSync(dir, { recursive: true });
        if (path.relative(dir, fs.realpathSync(dir))) throw new Error('redirected timed evidence owner');
        const finalName = path.join(dir, name + '-' + randomUUID() + '.json');
        partial = finalName + '.pending';
        const ownedRun = process.env.EVEOS_EVENT_BUS_OWNED_RUN;
        const bound = ownedRun && ['smoke-profile-fast', 'scraper-event-bus-boot'].includes(name)
            ? { ...report, ownedRun } : report;
        fs.writeFileSync(partial, JSON.stringify(bound, null, 2), { flag: 'wx' });
        fs.renameSync(partial, finalName);
        partial = undefined;
    } catch {
        // Timing is diagnostic: do not fail a suite or publish an ambiguous shared report.
        console.warn('Timed child report unavailable: ' + name);
    } finally {
        if (partial) {
            try { fs.rmSync(partial, { force: true }); } catch { /* best-effort owned scratch cleanup */ }
        }
    }
}

function createQuietChildSuite({ root, name, artifactDirectory }) {
    const verbose = process.argv.includes('--verbose');
    const results = [];
    const directory = path.resolve(root, artifactDirectory);

    function run(runtime, relative, extraArgs = []) {
        const command = runtime === 'python'
            ? (process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3'))
            : process.execPath;
        const started = process.hrtime.bigint();
        const result = spawnSync(command, [path.join(root, relative), ...extraArgs], {
            cwd: root, encoding: 'utf8', env: process.env, maxBuffer: 32 * 1024 * 1024
        });
        const seconds = Number(process.hrtime.bigint() - started) / 1e9;
        const record = {
            id: relative, runtime, seconds: Number(seconds.toFixed(3)),
            exitCode: result.status, stdout: result.stdout || '', stderr: result.stderr || '',
            error: result.error ? String(result.error.stack || result.error) : ''
        };
        results.push(record);
        if (verbose && record.exitCode === 0) process.stdout.write(record.stdout);
        if (result.error || result.status !== 0) {
            writeReport(false);
            const lines = `${record.stdout}\n${record.stderr}\n${record.error}`.trim().split(/\r?\n/).slice(-40);
            throw new Error(`${relative} failed with exit ${result.status}\n${lines.join('\n')}`);
        }
        return record;
    }

    function writeReport(ok) {
        const report = {
            schema: 'eveos.quiet-child-suite.v1', name, ok,
            totalSeconds: Number(results.reduce((sum, item) => sum + item.seconds, 0).toFixed(3)),
            results: results.map(({ stdout, stderr, ...item }) => ({
                ...item, stdoutLines: stdout.split(/\r?\n/).filter(Boolean).length,
                stderrLines: stderr.split(/\r?\n/).filter(Boolean).length,
                ...(ok ? {} : { stdout, stderr })
            }))
        };
        const timed = process.env.EVEOS_TIMED_CHILD_REPORT_DIR;
        if (timed !== undefined) publishOwnedReport(root, timed, name, report);
        else {
            fs.mkdirSync(directory, { recursive: true });
            fs.writeFileSync(path.join(directory, 'latest.json'), JSON.stringify(report, null, 2));
        }
        return report;
    }

    function finish(summary) {
        const report = writeReport(true);
        const slowest = [...report.results].sort((a, b) => b.seconds - a.seconds).slice(0, 3)
            .map(item => `${path.basename(item.id)}=${item.seconds.toFixed(2)}s`).join(',');
        console.log(`${summary} children=${results.length} childSeconds=${report.totalSeconds.toFixed(2)} slowest=${slowest}`);
        return report;
    }

    return { runNode: (relative, ...args) => run('node', relative, args),
        runPython: (relative, ...args) => run('python', relative, args), finish };
}

module.exports = { createQuietChildSuite, publishOwnedReport };

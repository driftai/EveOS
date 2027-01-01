import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import path from 'node:path';

// Only the mocked acceptance entry sees this replacement for node:path.
// All reads of inputs and application assets continue to use their original paths.
export function isolatedAcceptanceResults(t) {
  const parent = fileURLToPath(new URL('../../data/runtime/smoke-results/', import.meta.url));
  fs.mkdirSync(parent, {recursive: true});
  const dir = fs.mkdtempSync(path.join(parent, 'mock-acceptance-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const source = `import path from 'node:path';
    export default {...path, join(...args) {
      if (args[1] === 'data/runtime/smoke-results') {
        return path.join(${JSON.stringify(dir)}, ...args.slice(2));
      }
      return path.join(...args);
    }};`;
  return {
    dir,
    pathModule: { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(source) }
  };
}

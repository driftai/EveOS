import test from "node:test";
import assert from "node:assert/strict";
import { loadCountryGeography, loadCountryGeographyIndex } from "../assets/js/geo/country-geography-store.js";

for (const [load, path] of [
  [() => loadCountryGeography("us"), "assets/data/country-geography/US.json"],
  [loadCountryGeographyIndex, "assets/data/country-geography/index.json"],
]) test(`${path} shares in-flight work and retries a transient failure`, async t => {
  const previous = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async requested => {
    assert.equal(requested, path);
    return ++calls === 1 ? { ok: false, status: 503 } : { ok: true, json: async () => ({ path }) };
  };
  t.after(() => { globalThis.fetch = previous; });
  const failed = await Promise.allSettled([load(), load()]);
  assert.ok(failed.every(result => result.status === "rejected" && /503/.test(result.reason.message)));
  assert.equal(calls, 1, "concurrent failing fetch is shared");
  const [a, b] = await Promise.all([load(), load()]);
  assert.deepEqual(a, { path }); assert.equal(a, b);
  assert.equal(await load(), a, "successful fetch is cached");
  assert.equal(calls, 2, "only one retry is issued");
});

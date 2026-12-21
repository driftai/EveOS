import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const parent = new EventTarget();
const browser = new EventTarget();
const doc = new EventTarget();
doc.getElementById = () => null;
globalThis.document = doc;
globalThis.window = browser;
let fullSnapshots = 0;
let projected = 0;
browser.PianoSheetProgressProjection = {
  buildPreview(text, profile, index) {
    assert.equal(text, "abc");
    assert.equal(profile, "letter_grid");
    projected++;
    return {text, events: [], currentStart: index - 1, currentEnd: index};
  }
};
const source = await readFile(process.argv[2] || new URL("../web/piano_frontend_extended_port.js", import.meta.url), "utf8");
const child = await readFile(new URL("../web/piano_scope_port_v9b.js", import.meta.url), "utf8");
const dataModule = text => "data:text/javascript," + encodeURIComponent(text);
const linked = source.replace("./piano_scope_port_v9b.js", dataModule(child));
const {setupExtendedPianoFrontendPort} = await import(dataModule(linked));
const snapshots = [];
setupExtendedPianoFrontendPort({
  api: {songs: async () => ({songs: []})},
  parent,
  reply: payload => { if (payload.progress) snapshots.push(payload.progress); },
  media: () => { fullSnapshots++; return {sheet:"abc", timing_profile:"letter_grid", performance:Array(1954).fill({})}; },
  notation: () => ({sheet:"abc", timing_profile:"letter_grid"})
});
const before = fullSnapshots;
const projectsBefore = projected;
for (let i = 1; i <= 30; i++) {
  browser.dispatchEvent(new CustomEvent("piano:sheet-progress-status", {
    detail: {status:"playing", current_index:(i - 1) % 3 + 1, total_events:3}
  }));
}
assert.equal(fullSnapshots - before, 0, "progress does not copy full song snapshots");
assert.equal(projected - projectsBefore, 30);
assert.equal(snapshots.at(-1).sheetPreview, "abc");
assert.deepEqual(snapshots.at(-1).sheetHighlight, {start:2,end:3});
console.log("PIANO_FRONTEND_PROGRESS_PAYLOAD PASS ticks=30 copied_song_snapshots=0");
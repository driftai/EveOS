import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../web/sheet_progress.js", import.meta.url), "utf8");
const esm = `${source.replace("export function buildSheetEventRanges", "function buildSheetEventRanges")}\nexport { buildSheetEventRanges };`;
const { buildSheetEventRanges, buildSheetProgressPreview } = await import(`data:text/javascript;charset=utf-8,${encodeURIComponent(esm)}`);

const kinds = (text, profile = "expressive") => buildSheetEventRanges(text, profile).map(event => event.kind);
const spans = (text, profile = "expressive") => buildSheetEventRanges(text, profile).map(event => text.slice(event.start, event.end));

assert.deepEqual(kinds("  a b  "), ["note", "pause", "note"]);
assert.deepEqual(spans("  a b  "), ["a", " ", "b"]);
assert.deepEqual(kinds("[ab]"), ["chord"]);
assert.deepEqual(spans("[ab]"), ["[ab]"]);
assert.deepEqual(kinds("[a b]"), ["fast", "fast"]);
assert.deepEqual(spans("[a b]"), ["a", "b"]);
assert.deepEqual(kinds("a--| b"), ["note", "pause", "pause", "pause", "note"]);
assert.deepEqual(spans("a--| b"), ["a", "--", "|", " ", "b"]);
assert.deepEqual(kinds("a  b [cd] {ef} --", "grid"), ["note", "note", "chord", "fast", "fast", "pause"]);
assert.deepEqual(kinds("a b [cd] --", "letter_grid"), ["note", "note", "chord", "pause"]);

const ranges = buildSheetEventRanges("abc [de]");
assert.deepEqual(ranges.map(event => event.index), [1, 2, 3, 4, 5]);
assert.equal(typeof ranges[3].start, "number");
assert.equal(typeof ranges[3].end, "number");

const sheet = "abcd  efgh  ijkl  mnop  ".repeat(122) + "ab";
const longRanges = buildSheetEventRanges(sheet, "letter_grid");
let pageChanges = 0;
let previous;
for (const event of longRanges) {
  const next = buildSheetProgressPreview(sheet, "letter_grid", event.index, longRanges.length);
  assert.ok(next.text.length <= 600);
  assert.ok(next.events.length <= 160);
  const current = next.events.find(item => item.index === event.index);
  assert.equal(current?.start, next.currentStart, "current event is present and keeps its absolute seek id");
  assert.equal(next.text.slice(next.currentStart, next.currentEnd), sheet.slice(event.start, event.end));
  if (next.events[0]?.index !== previous) pageChanges++;
  previous = next.events[0]?.index;
}
assert.ok(pageChanges < longRanges.length / 10, "long sheets only switch windows occasionally");
const unmapped = buildSheetProgressPreview(sheet, "letter_grid", 256, 42);
assert.equal(unmapped.mapped, false);
assert.deepEqual(unmapped.events, [], "unverified indices are never offered as seek targets");
assert.ok(unmapped.currentEnd > unmapped.currentStart);
console.log("sheet_progress parser-alignment smoke: PASS");

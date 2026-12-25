import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { DISASTERS, HABITS, before, recover } from "../jars/rules.js";

const read = (name) => readFileSync(new URL(name, import.meta.url), "utf8");
const proof = JSON.parse(read("../jars/proof.json"));
const times = read("../sources/usgs-2026-10.csv")
  .split("\n")
  .slice(1)
  .filter(Boolean)
  .map((line) => Date.parse(line.slice(0, line.indexOf(","))))
  .sort((a, b) => a - b);
const DAY = 864e5;
const mixes = Array.from({ length: 32 }, (_, n) => n.toString(2).padStart(5, "0"));
const set = (mix) => new Set(HABITS.map(([id]) => id).filter((_, i) => mix[i] === "1"));

test("the page’s rules match what the real database gave back, all 384 times", () => {
  let checked = 0;
  for (const [text, { there, back }] of Object.entries(proof)) {
    const when = Date.parse(text + "Z");
    assert.equal(before(times, when), there);
    for (const [disaster] of DISASTERS)
      for (const mix of mixes) {
        assert.equal(before(times, recover(set(mix), disaster, when).to), back[disaster][mix], `${text} ${disaster} ${mix}`);
        checked++;
      }
  }
  assert.equal(checked, 384);
});

test("a tested nightly copy with one unplugged never costs more than a day, and nothing smaller does that", () => {
  const worst = (mix, when) => Math.max(...DISASTERS.map(([d]) => { const { to } = recover(set(mix), d, when); return to === null ? Infinity : when - to; }));
  const when = Date.UTC(2026, 9, 17, 23, 59);
  for (const mix of mixes) {
    const has = set(mix);
    const enough = has.has("nightly") && has.has("away") && (has.has("tested") || has.has("journal") || has.has("twin"));
    assert.equal(worst(mix, when) <= DAY, enough, mix);
  }
});

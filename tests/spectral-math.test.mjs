import { test } from "node:test";
import assert from "node:assert/strict";
import { waveHeight, spectralColor } from "../frontend/ui/dashboard/spectral-math.mjs";
test("all rhythms remain finite and within their geometric envelope", () => {
  for (let mode = 0; mode < 4; mode++)
    for (let i = 0; i < 32; i++)
      for (const time of [0, 0.5, 3, 50]) {
        const height = waveHeight(i / 31, time, mode, 0.5, 1, 1.4);
        assert.ok(Number.isFinite(height) && height >= (mode === 3 ? 10 : 18) && height <= 116);
      }
});
test("time and rhythm change the waveform, while hover affects a local region", () => {
  assert.notEqual(waveHeight(0.43, 0), waveHeight(0.43, 1));
  assert.notEqual(waveHeight(0.43, 1, 0), waveHeight(0.43, 1, 1));
  assert.ok(waveHeight(0.5, 1, 0, 0.5) > waveHeight(0.5, 1, 0));
  assert.ok(
    Math.abs(waveHeight(0.05, 1, 0, 0.5) - waveHeight(0.05, 1, 0)) < 0.01,
  );
});
test("color presets and hover brightness produce distinct safe colors", () => {
  assert.notEqual(spectralColor(0.4, 0), spectralColor(0.4, 1));
  assert.notEqual(spectralColor(0.4, 0, 0), spectralColor(0.4, 0, 1));
  assert.match(spectralColor(0.4, 2, 1), /^hsl\([\d.]+ 88% [\d.]+%\)$/);
});

test("light and dark share the same spectrum and all five palettes are distinct", () => {
 assert.equal(spectralColor(.4,0,0,true),spectralColor(.4,0,0,false));
 assert.equal(new Set(Array.from({length:5},(_,p)=>spectralColor(.4,p,0,true))).size, 5);
 assert.notEqual(spectralColor(.4,0,0,true),spectralColor(.4,0,1,true));
});

test("spectrum and dark hover colors stay unchanged", () => {
  assert.equal(spectralColor(.4,0,0,false), "hsl(310.0 88% 62.0%)");
  assert.equal(spectralColor(.4,0,1,false), "hsl(310.0 88% 78.0%)");
});
test("beat, resonance, and DJ volume have distinct motion profiles", () => {
  const sample = mode => Array.from({length:40},(_,i)=>waveHeight(.48,i*.04,mode));
  const spread = values => Math.max(...values) - Math.min(...values);
  const movement = values => values.slice(1).reduce((total,value,i)=>total+Math.abs(value-values[i]),0);
  assert.ok(movement(sample(1)) > movement(sample(2)));
  assert.ok(spread(sample(3)) > spread(sample(0)));
  for (const time of [0.2, 0.8, 1.5]) {
    const djBars = Array.from({length:48},(_,i)=>waveHeight(i/47,time,3));
    assert.ok(Math.max(...djBars.slice(1).map((value,i)=>Math.abs(value-djBars[i]))) < 9);
  }
});

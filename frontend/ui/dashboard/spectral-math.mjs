export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
export function waveHeight(
  u,
  time,
  mode = 0,
  hover = -1,
  impulse = 0,
  gain = 1,
) {
  const envelope = 0.32 + 0.68 * Math.sin(Math.PI * u) ** 0.7;
  let wave;
  if (mode === 1) {
    const beat = Math.max(0, Math.sin(time * 4.3)) ** 8;
    const offbeat = Math.max(0, Math.sin(time * 4.3 - 2.1)) ** 10;
    wave = 0.08 + (beat * 0.95 + offbeat * 0.38) * (0.8 + 0.2 * Math.abs(Math.sin(u * 11)));
  } else if (mode === 2)
    wave =
      0.48 +
      0.35 * Math.sin(u * Math.PI * 3 - time * 1.15) +
      0.12 * Math.sin(u * Math.PI * 6 + time * 0.45);
  else if (mode === 3) {
    const band = (center, width) => Math.exp(-(((u - center) / width) ** 2));
    const bass = Math.max(0, Math.sin(time * 5.2)) ** 2;
    const mid = Math.abs(Math.sin(time * 3.8 + 0.8));
    const high = Math.abs(Math.sin(time * 4.6 + 1.7));
    wave = 0.1 + 0.72 * bass * band(0.2, 0.25) +
      0.62 * mid * band(0.52, 0.26) + 0.54 * high * band(0.82, 0.23);
  }
  else
    wave =
      0.46 +
      0.27 * Math.sin(u * 8 - time * 1.2) +
      0.15 * Math.sin(u * 19 + time * 0.65);
  const detail = mode === 3 ? 0 :
    0.065 * Math.sin(u * 63 - time * 2.1) +
    0.035 * Math.sin(u * 103 + time * 1.7);
  wave += detail;
  const near = hover < 0 ? 0 : Math.exp(-(((u - hover) / 0.12) ** 2));
  if (mode === 3)
    return clamp(
      10 + envelope * (8 + wave * 92) * gain + near * (18 + impulse * 22),
      10,
      116,
    );
  if (mode === 1)
    return clamp(
      17 + envelope * (18 + wave * 82) * gain + near * (18 + impulse * 22),
      18,
      116,
    );
  return clamp(22 + envelope * (22 + wave * 57) * gain + near * (18 + impulse * 22), 18, 116);
}
export function spectralColor(u, palette = 0, active = 0, _light = false) {
  const hue =
    palette === 1
      ? 140 + u * 110
      : palette === 2
        ? 275 + u * 140
        : palette === 3
          ? 205 + u * 65
          : palette === 4
            ? 65 + u * 95
        : 170 + u * 350;
  return `hsl(${hue.toFixed(1)} 88% ${(62 + active * 16).toFixed(1)}%)`;
}

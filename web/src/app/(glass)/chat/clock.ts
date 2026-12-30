/** The sky for the "By the clock" look. It goes by the device's own clock and never asks where you are,
 *  so sunrise is taken as 6 and sunset as 18 everywhere. */

export type Sky = {
  x: number;
  y: number;
  r: number;
  night: number;
  deep: number;
  moon: number;
  clear: number;
  waves: number;
};

const clamp = (v: number) => Math.min(1, Math.max(0, v));
const ease = (a: number, b: number, v: number) => {
  const t = clamp((v - a) / (b - a));
  return t * t * (3 - 2 * t);
};

/** How high the sun is: 1 at noon, 0 at sunrise and sunset, below 0 at night. */
const height = (hour: number) => Math.sin((Math.PI * (hour - 6)) / 12);

/** Below this the sun is well under the water, and the moon has the sky. */
const MOONRISE = -0.28;

export const hourNow = (d = new Date()) => d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600;

export function skyAt(hour: number, small: boolean): Sky {
  const up = height(hour);
  if (up <= MOONRISE) {
    const t = clamp(((hour + 24 - 19.1) % 24) / 9.8);
    return {
      x: 0.2 + 0.62 * t,
      y: 1.12 - 0.86 * Math.sin(Math.PI * t),
      r: small ? 0.17 : 0.12,
      night: 1,
      deep: 1,
      moon: 1,
      clear: 1,
      waves: 0.6,
    };
  }
  return {
    x: small ? 0.2 + 0.6 * clamp((hour - 5) / 14) : 0.24 + 0.62 * clamp((hour - 5) / 14),
    y: 0.84 - (up > 0 ? 0.62 : 1.35) * up,
    r: (small ? 0.3 : 0.25) + 0.05 * (1 - Math.abs(up)),
    night: 1 - ease(-0.2, 0.5, up),
    deep: 1 - ease(MOONRISE, -0.02, up),
    moon: 0,
    clear: ease(0.1, 0.28, -up), // the ridges leave the glass, so the stars come through
    waves: 0.6,
  };
}

/** What the glass does at that hour: which look it wears, its tint, and the side the light comes from. */
export function glassAt(hour: number, sky: Sky) {
  const up = height(hour);
  const low = Math.exp(-(((up - 0.1) / 0.26) ** 2));
  const evening = sky.night > 0.6;
  const tint = sky.moon
    ? "rgba(70,150,185,.05)"
    : evening
      ? `rgba(42,12,30,${(0.34 * low).toFixed(3)})`
      : `rgba(255,214,150,${(0.24 * low).toFixed(3)})`;
  return { evening, moon: sky.moon === 1, tint, from: `${Math.round(135 + (sky.x - 0.5) * 150)}deg` };
}

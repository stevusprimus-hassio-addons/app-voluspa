export type Palette = {
  red: string;
  green: string;
  orange: string;
  low: number;
  high: number;
};
export function scoreColor(score: number | null, p: Palette) {
  return score === null
    ? "#9099a8"
    : score <= p.low
      ? p.red
      : score >= p.high
        ? p.green
        : p.orange;
}
export function bytes(n: number) {
  return n >= 1024 ** 3
    ? (n / 1024 ** 3).toFixed(1) + " GiB"
    : (n / 1024 ** 2).toFixed(1) + " MiB";
}
export function tagPosition(
  box: { x: number; y: number },
  image: { width: number; height: number },
  detail = false,
) {
  const width = detail ? 178 : 114;
  return {
    left:
      "clamp(0px, " +
      (100 * box.x) / image.width +
      "%, max(0px, 100% - " +
      width +
      "px))",
    top:
      "max(0px, calc(" +
      (100 * box.y) / image.height +
      "% - " +
      (detail ? 25 : 21) +
      "px))",
  };
}

// Rows of near-by faces use separate label lanes. Keep the selected label on top.
export function labelStyle(
  faces: { box: { x: number; y: number; width: number; height: number } }[],
  i: number,
  image: { width: number; height: number },
  detail = false,
) {
  const box = faces[i].box;
  const style = tagPosition(box, image, detail);
  const earlier = faces
    .slice(0, i)
    .filter(
      ({ box: b }) =>
        Math.abs(b.x - box.x) < image.width * 0.45 &&
        Math.abs(b.y - box.y) < image.height * 0.18,
    );
  if (!earlier.length) return style;
  const line = detail ? 25 : 21;
  const below =
    (box.y + box.height) / image.height < 0.8 || box.y / image.height < 0.35;
  const base = (100 * (below ? box.y + box.height : box.y)) / image.height;
  style.top =
    "clamp(0px, calc(" +
    base +
    "% + " +
    (below ? (earlier.length - 1) * line : -(earlier.length + 1) * line) +
    "px), max(0px, 100% - " +
    line +
    "px))";
  return style;
}

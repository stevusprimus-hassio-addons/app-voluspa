import { expect, test } from "vitest";
import { scoreColor, tagPosition, labelStyle } from "./review";
const palette = { low: 20, high: 80, red: "r", green: "g", orange: "o" };
test("inclusive color limits and no gallery", () => {
  expect(
    [19, 20, 21, 79, 80, 81, null].map((s) => scoreColor(s, palette)),
  ).toEqual(["r", "r", "o", "o", "g", "g", "#9099a8"]);
  expect(scoreColor(80, { ...palette, high: 90 })).toBe("o");
  expect(scoreColor(80.01, { ...palette, green: "custom" })).toBe("custom");
});
test("edge labels are clamped within the image", () => {
  const label = tagPosition(
    { x: 990, y: 0 },
    { width: 1000, height: 500 },
    true,
  );
  expect(label.left).toContain("clamp(0px, 99%");
  expect(label.top).toContain("max(0px, calc(0%");
});
test("overlapping boxes get different label positions", () => {
  const faces = [
    { box: { x: 490, y: 160, width: 90, height: 95 } },
    { box: { x: 510, y: 160, width: 85, height: 96 } },
  ];
  const image = { width: 900, height: 500 };
  for (const detail of [true, false]) {
    expect(labelStyle(faces, 0, image, detail).top).not.toEqual(
      labelStyle(faces, 1, image, detail).top,
    );
  }
});

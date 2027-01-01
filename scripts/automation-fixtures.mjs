// Run from the repository root using Node 24.
import { mkdirSync, writeFileSync } from "node:fs";
import { automationYaml } from "../voluspa/ui/automation.ts";

mkdirSync("local/automation-tests", { recursive: true });
for (const [trigger, cooldown, notification] of [
  ["binary_sensor", 0, "unknown"],
  ["input_button", 2, "faces"],
  ["event", 0, "errors"],
]) {
  const yaml = automationYaml(
    "local-voluspa",
    "camera.front",
    trigger + ".bell",
    cooldown,
    notification,
  );
  writeFileSync("local/automation-tests/" + trigger + ".yaml", yaml + "\n");
}

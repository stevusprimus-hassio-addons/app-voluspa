// @vitest-environment jsdom
import { mount, flushPromises } from "@vue/test-utils";
import { expect, test, vi } from "vitest";
import CameraSetup from "./CameraSetup.vue";

const data = {
  host: "cdcaa8fd-voluspa",
  cameras: ["camera.drive", "camera.front_door", "camera.side"],
  triggers: ["binary_sensor.doorbell"],
  unavailable: ["camera.side"],
};

test("discovery is explicit and generates YAML only for allowed cameras", async () => {
  const load = vi.fn().mockResolvedValue(data);
  const w = mount(CameraSetup, {
    props: {
      allowed: ["camera.front_door", "camera.side", "camera.gone"],
      load,
    },
  });
  expect(load).not.toHaveBeenCalled();
  await w.get("button").trigger("click");
  await flushPromises();
  expect(w.find("pre").exists()).toBe(false);
  const [camera, trigger] = w.findAll("select");
  await trigger.setValue("binary_sensor.doorbell");
  const yaml = w.get("pre").text();
  expect(yaml).toContain(
    "http://cdcaa8fd-voluspa:8787/v1/recognize?camera=camera.front_door",
  );
  expect(yaml).toContain("Authorization: !secret voluspa_authorization");
  expect(yaml).toContain("entity_id: binary_sensor.doorbell");
  expect(yaml).toContain("('camera.front_door:' ~ trigger.entity_id");
  await camera.setValue("camera.side");
  expect(w.get("pre").text()).toContain("('camera.side:' ~ trigger.entity_id");
  expect(w.get("[role=alert]").text()).toContain("unavailable");
  await camera.setValue("camera.drive");
  expect(w.find("pre").exists()).toBe(false);
  expect(w.text()).toContain("Configuration");
  await camera.setValue("camera.gone");
  expect(w.text()).toContain("not found");
});

test("discovery shows empty results and can retry a failed lookup", async () => {
  const load = vi
    .fn()
    .mockRejectedValueOnce(new Error("Core unavailable"))
    .mockResolvedValueOnce({ ...data, cameras: [] });
  const w = mount(CameraSetup, { props: { allowed: [], load } });
  await w.get("button").trigger("click");
  await flushPromises();
  expect(w.get("[role=alert]").text()).toContain("Core unavailable");
  await w.get("button").trigger("click");
  await flushPromises();
  expect(w.text()).toContain("No cameras found");
});

test("preselecting a test camera requires a separate action and preserves setup", async () => {
  const w = mount(CameraSetup, {
    props: {
      allowed: ["camera.front_door", "camera.side"],
      load: async () => data,
    },
  });
  await w.get("button").trigger("click");
  await flushPromises();
  expect(w.emitted("test")).toBeUndefined();
  await w.findAll("button")[1].trigger("click");
  expect(w.emitted("test")).toEqual([["camera.front_door"]]);
  await w.get("select").setValue("camera.side");
  expect(w.text()).not.toContain("Test snapshot");
});

test("supports event entities, cooldown and optional notifications", async () => {
  const w = mount(CameraSetup, {
    props: {
      allowed: ["camera.front_door"],
      load: async () => ({
        ...data,
        triggers: ["event.door", "input_button.test"],
      }),
    },
  });
  await w.get("button").trigger("click");
  await flushPromises();
  await w.findAll("select")[1].setValue("event.door");
  expect(w.get("pre").text()).toContain("trigger.from_state is not none");
  expect(w.get("pre").text()).not.toContain("persistent_notification");
  await w.get("input").setValue("8");
  await w.findAll("select")[2].setValue("unknown");
  const yaml = w.get("pre").text();
  expect(yaml).toContain("seconds: 8");
  expect(yaml).toContain("mode: single");
  expect(yaml).toContain("event_type: voluspa_result");
  expect(yaml).toContain("source: camera.front_door");
  expect(yaml).toContain("selectattr('name', 'none')");
  await w.get("input").setValue("3601");
  expect(w.find("pre").exists()).toBe(false);
  await w.get("input").setValue("0");
  await w.findAll("select")[1].setValue("input_button.test");
  expect(w.get("pre").text()).toContain("entity_id: input_button.test");
});

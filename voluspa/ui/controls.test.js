// @vitest-environment jsdom
import { mount } from "@vue/test-utils";
import { expect, test, vi } from "vitest";
import Tags from "./Tags.vue";
import Photos from "./Photos.vue";

function controlled(component, props) {
  const wrapper = mount(component, {
    props: {
      ...props,
      modelValue: [],
      "onUpdate:modelValue": (v) => wrapper.setProps({ modelValue: v }),
    },
  });
  return wrapper;
}

test("existing tag suggestions, keyboard selection, comma paste and removal", async () => {
  const w = controlled(Tags, { options: ["Family", "DoorOpen", "family"] });
  const i = w.get("input");
  await i.trigger("focus");
  expect(w.findAll("[role=option]")).toHaveLength(2);
  await i.setValue("fam");
  expect(w.get("[role=option]").text()).toBe("Family");
  await i.trigger("keydown", { key: "ArrowDown" });
  await i.trigger("keydown", { key: "Enter" });
  await i.setValue("family,dooropen,Guest");
  expect(w.props("modelValue")).toEqual(["Family", "DoorOpen", "Guest"]);
  await w.get('[aria-label="Remove Guest"]').trigger("click");
  await i.trigger("keydown", { key: "Backspace" });
  expect(w.props("modelValue")).toEqual(["Family"]);
  await w.get("[role=option]").trigger("click");
  expect(w.props("modelValue")).toEqual(["Family", "DoorOpen"]);
});
test("multiple photos can be added across selections, deduplicated and removed", async () => {
  URL.createObjectURL = vi.fn((f) => "blob:" + f.name);
  URL.revokeObjectURL = vi.fn();
  const w = controlled(Photos, { busy: false });
  const input = w.get("input");
  expect(input.element.multiple).toBe(true);
  const [a, b, c] = ["a", "b", "c"].map(
    (n) => new File(["test"], n + ".jpg", { type: "image/jpeg" }),
  );
  for (const files of [
    [a, b],
    [b, c],
  ]) {
    Object.defineProperty(input.element, "files", {
      value: files,
      configurable: true,
    });
    await input.trigger("change");
  }
  expect(w.props("modelValue")).toEqual([a, b, c]);
  expect(w.findAll("img")).toHaveLength(3);
  await w.get('[aria-label="Remove b.jpg"]').trigger("click");
  expect(w.props("modelValue")).toEqual([a, c]);
  w.unmount();
  expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:c.jpg");
});

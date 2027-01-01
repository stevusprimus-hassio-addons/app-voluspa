// @vitest-environment jsdom
import { mount, flushPromises } from "@vue/test-utils";
import { expect, test, vi } from "vitest";
import App from "./App.vue";

test("People edits and Review enrollment keep greeting names and tags per person", async () => {
  const person = {
    name: "Alex Example",
    greeting_name: "Lex",
    tags: ["Family"],
    refs: ["photo"],
  };
  const state = {
    people: [person],
    cameras: [],
    display: { low: 20, high: 80 },
    usage: {},
    events: [
      {
        event_id: "door",
        request_id: "motion",
        source: "camera.front",
        status: "completed",
        created: 1800000000,
        faces: [
          { name: null, confidence: null, tags: [], greeting_name: null },
          {
            name: person.name,
            confidence: 100,
            tags: ["Greet"],
            greeting_name: "Alex",
          },
        ],
      },
    ],
  };
  const writes = [];
  vi.stubGlobal("fetch", async (url, opts) => {
    if (opts.body) writes.push([url, JSON.parse(opts.body)]);
    return { ok: true, json: async () => structuredClone(state) };
  });
  const w = mount(App, { global: { stubs: { Comparisons: true } } });
  try {
    const dialog = w.get("dialog").element;
    dialog.showModal = () => (dialog.open = true);
    dialog.close = () => (dialog.open = false);
    const click = async (text) => {
      await w
        .findAll("button")
        .find((b) => b.text().startsWith(text))
        .trigger("click");
      await flushPromises();
    };
    await flushPromises();
    await click("People");
    await w.get(".profile").trigger("click");
    const greeting = w.get('dialog input[placeholder="Alex Example"]');
    expect(greeting.element.value).toBe("Lex");
    await greeting.setValue("Alex");
    await w.get("#tag-entry").trigger("focus");
    await click("Greet");
    await w.get("#tag-entry").trigger("focus");
    await click("DoorOpen");
    await w.get("dialog form").trigger("submit");
    await flushPromises();
    expect(writes[0]).toEqual([
      "ui/person?name=Alex%20Example",
      {
        name: person.name,
        greeting_name: "Alex",
        tags: ["Family", "Greet", "DoorOpen"],
      },
    ]);
    await click("Review");
    await w.get(".card").trigger("click");
    await click("2. Alex");
    expect(dialog.textContent).toContain("Greeting name Alex");
    expect(dialog.textContent).toContain("Tags Greet");
    await click("1. Unknown");
    expect(dialog.textContent).not.toContain("Tags Greet");
    const inputs = w.findAll("dialog input[maxlength='80']");
    expect(inputs[1].element.value).toBe("");
    await inputs[0].setValue("Sam Example");
    await inputs[1].setValue("Sam");
    await w.get("#tag-entry").setValue("Greet,");
    await w.get("dialog form").trigger("submit");
    await flushPromises();
    expect(writes[1]).toEqual([
      "ui/assign/door/0",
      { name: "Sam Example", greeting_name: "Sam", tags: ["Greet"] },
    ]);
  } finally {
    w.unmount();
    vi.unstubAllGlobals();
  }
});

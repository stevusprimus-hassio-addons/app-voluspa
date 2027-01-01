// @vitest-environment jsdom
import { mount, flushPromises } from "@vue/test-utils";
import { expect, test, vi } from "vitest";
import App from "./App.vue";

test("camera tests require confirmation, preserve YAML and expose delivery retries", async () => {
  const shot = {
    created: 1800000000,
    event_id: "event-front",
    request_id: "trace-front",
    source: "camera.front",
    status: "completed",
    faces: [],
    delivery: {
      status: "retrying",
      attempts: 1,
      next_try: Date.now() / 1000 + 300,
    },
  };
  const state = {
    people: [],
    events: [],
    cameras: ["camera.front"],
    display: {
      low: 20,
      high: 80,
      green: "#00ff00",
      red: "#ff0000",
      orange: "#ffaa00",
    },
    days: 7,
    storage: 512,
    detection: 0.85,
    threshold: 0.5,
    usage: { used: 0, limit: 1024, free: 2048, queued: 0 },
    cloud: { region: "test", status: "synced", bound: true },
  };
  const posts = [];
  vi.stubGlobal("fetch", async (url, opts) => {
    if (opts.method === "POST") {
      posts.push(url);
      state.events = [
        shot,
        {
          ...shot,
          event_id: "other",
          session_id: "other",
          attempts: 10,
          max_attempts: 10,
          selected_attempt: 3,
          request_id: "other",
          delivery: { status: "delivered", attempts: 1 },
        },
      ];
    }
    const data =
      url === "ui/state"
        ? state
        : url === "ui/cameras"
          ? {
              host: "local-voluspa",
              cameras: state.cameras,
              unavailable: [],
              triggers: ["event.bell"],
            }
          : shot;
    return { ok: true, json: async () => structuredClone(data) };
  });
  const w = mount(App);
  try {
    const dialog = w.get("dialog").element;
    dialog.showModal = () => (dialog.open = true);
    dialog.close = () => (dialog.open = false);
    const click = async (text) => {
      await w
        .findAll("button")
        .find((b) => b.text() === text)
        .trigger("click");
      await flushPromises();
    };
    await flushPromises();
    await click("Settings");
    await click("Find cameras");
    await w.findAll(".setup select")[1].setValue("event.bell");
    const yaml = w.get("pre").text();
    await click("Test snapshot…");
    expect(w.get("dialog select").element.value).toBe("camera.front");
    expect(dialog.textContent).toContain("AWS Rekognition");
    expect(posts).toHaveLength(0);
    await w.get("dialog form").trigger("submit");
    await vi.waitFor(() =>
      expect(w.get(".delivery").text()).toContain("trace-front"),
    );
    expect(posts).toHaveLength(1);
    expect(posts[0]).toMatch(
      /^v1\/recognize\?request_id=.+&camera=camera.front$/,
    );
    await click("Retry delivery now");
    expect(posts.slice(1)).toEqual(["ui/event/event-front/retry"]);
    await w.get("dialog").trigger("cancel");
    expect(w.get("pre").text()).toBe(yaml);
    await click("Events");
    expect(w.findAll(".card")).toHaveLength(2);
    const session = w.findAll(".card")[1];
    expect(session.text()).toContain("10 / 10 attempts");
    await session.trigger("click");
    expect(dialog.textContent).toContain("Photo from attempt 3");
    await w.get("dialog").trigger("cancel");
    await w.get('select[aria-label="Result"]').setValue("retrying");
    expect(w.findAll(".card")).toHaveLength(1);
    const search = w.get("input[type=search]");
    await search.setValue("other");
    expect(w.findAll(".card")).toHaveLength(0);
    for (const id of ["trace-front", "event-front"]) {
      await search.setValue(id);
      expect(w.findAll(".card")).toHaveLength(1);
    }
  } finally {
    w.unmount();
    vi.unstubAllGlobals();
  }
});

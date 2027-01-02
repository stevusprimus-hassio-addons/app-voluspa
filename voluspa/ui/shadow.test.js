// @vitest-environment jsdom
import { mount, flushPromises } from "@vue/test-utils";
import { expect, test, vi } from "vitest";
import App from "./App.vue";
import { preview, summarize } from "./shadow";

const member = {
  name: "Alex Example",
  greeting_name: "Alex",
  tags: ["DoorOpen", "Greet"],
  confidence: 99.85,
};
const unknown = {
  name: null,
  assigned: "Alex Example",
  tags: ["DoorOpen", "Greet"],
  confidence: 96,
};
const session = {
  status: "completed",
  source: "camera.front",
  profile: "door",
  provider: "aws",
  created: 1700000000,
  session_id: "abc",
  event_id: "abc",
  request_id: "abc",
  attempts: 3,
  aws_searches: 4,
  faces: [member],
};
test("only accepted identities and capture-time tags count, independently for each face", () => {
  const plan = preview({
    ...session,
    faces: [
      unknown,
      { name: "Sam", tags: ["Greet"] },
      { name: "Jo", tags: ["DoorOpen"] },
      member,
      member,
      { name: "Pat", tags: ["dooropen"] },
    ],
  });
  expect(plan.openers).toEqual(["Jo", "Alex Example"]);
  expect(plan.greetings).toEqual([
    "Hallo Sam! Die Familie wurde benachrichtigt.",
    "Willkommen zu Hause, Alex!",
  ]);
  expect(plan.notify).toBe(true);
  for (const face of [unknown, { name: "Sam", tags: [] }]) {
    expect(preview({ ...session, faces: [face] })).toMatchObject({
      notify: true,
      openers: [],
      greetings: [],
    });
  }
});
test("exclude tests, uploads and unfinished work, suppress expired and failed results", () => {
  for (const patch of [
    { test: true },
    { source: "upload" },
    { session_id: null },
    { status: "queued" },
  ]) {
    expect(preview({ ...session, ...patch })).toBeNull();
  }
  for (const patch of [
    { status: "failed" },
    { expired: true },
    { faces: [] },
  ]) {
    expect(preview({ ...session, ...patch })).toMatchObject({
      notify: false,
      openers: [],
      greetings: [],
    });
  }
});
test("session statistics use only face-bearing sessions for the unknown rate", () => {
  expect(
    summarize([
      session,
      { ...session, faces: [unknown], aws_searches: undefined },
      { ...session, faces: [], aws_searches: 0 },
      { ...session, expired: true },
      { ...session, test: true },
    ]),
  ).toMatchObject({
    total: 4,
    rate: "50%",
    average: "3.0",
    searches: 8,
    missing: 1,
    doors: 1,
    greetings: 1,
    empty: 1,
    failed: 1,
  });
  expect(summarize([]).rate).toBe("—");
});
test("the opt-in preview and profile filter never issue action requests", async () => {
  const state = {
    people: [],
    events: [
      session,
      { ...session, event_id: "two", profile: "back", faces: [unknown] },
    ],
    profiles: [],
    cameras: ["camera.front"],
    display: { low: 20, high: 80 },
    usage: { used: 0, limit: 10, free: 30, queued: 0 },
  };
  const fetch = vi.fn(async (url) => ({
    ok: true,
    json: async () =>
      url === "ui/state"
        ? structuredClone(state)
        : { original: true, reports: [] },
  }));
  vi.stubGlobal("fetch", fetch);
  const w = mount(App);
  try {
    await flushPromises();
    expect(w.text()).not.toContain("Would open");
    await w.get(".trial select").setValue("door");
    await w.get(".trial-toggle button").trigger("click");
    expect(w.text()).toContain("Would notify · 1");
    const dialog = w.get("dialog").element;
    dialog.showModal = () => (dialog.open = true);
    await w.get(".greetings input").setValue("Guten Tag, {name}!");
    await w.get(".trial-item").trigger("click");
    await flushPromises();
    expect(w.get(".shadow-preview").text()).toContain("Guten Tag, Alex!");
    expect(
      fetch.mock.calls.every(
        ([, opts]) => !opts?.method || opts.method === "GET",
      ),
    ).toBe(true);
  } finally {
    w.unmount();
    localStorage.clear();
    vi.unstubAllGlobals();
  }
});

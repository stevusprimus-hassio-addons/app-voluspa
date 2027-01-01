// @vitest-environment jsdom
import { mount, flushPromises } from "@vue/test-utils";
import { expect, test, vi } from "vitest";
import RecognitionProfiles from "./RecognitionProfiles.vue";

const profile = {
  profile: "alp600",
  camera: "camera.front",
  initial_delay: 2,
  interval: 2,
  max_attempts: 10,
};
function setup(profiles = []) {
  const api = vi.fn().mockResolvedValue({});
  const refresh = vi.fn();
  const w = mount(RecognitionProfiles, {
    props: {
      allowed: ["camera.front", "camera.back"],
      cloud: true,
      profiles,
      events: [],
      api,
      refresh,
    },
  });
  async function click(text) {
    await w
      .findAll("button")
      .find((b) => b.text().startsWith(text))
      .trigger("click");
    await flushPromises();
  }
  async function submit() {
    await w.get("form").trigger("submit");
    await flushPromises();
  }
  return { w, api, refresh, click, submit };
}
test("new profile validates the timing, previews capture window and handles duplicate IDs", async () => {
  const { w, api, refresh, click, submit } = setup();
  await click("New profile");
  const [id, delay, interval, count] = w.findAll("input");
  expect([delay, interval, count].map((x) => x.element.value)).toEqual([
    "2",
    "2",
    "10",
  ]);
  await id.setValue("alp600");
  expect(w.text()).toContain("20 s");
  await interval.setValue("0");
  expect(w.get("form button").element.disabled).toBe(true);
  await interval.setValue("3");
  expect(w.text()).toContain("29 s");
  api.mockRejectedValueOnce(new Error("Already in use"));
  await submit();
  expect(w.get("[role=alert]").text()).toContain("Already in use");
  expect(id.element.value).toBe("alp600");
  await submit();
  expect(api).toHaveBeenLastCalledWith("ui/profiles", "POST", {
    ...profile,
    interval: 3,
  });
  expect(refresh).toHaveBeenCalledOnce();
});
test("editing keeps a stable ID and deleting requires explicit confirmation", async () => {
  const { w, api, click, submit } = setup([profile]);
  await click("Edit");
  expect(w.get("input").element.disabled).toBe(true);
  await w.get("select").setValue("camera.back");
  await submit();
  expect(api).toHaveBeenCalledWith("ui/profiles", "PUT", {
    ...profile,
    camera: "camera.back",
  });
  await click("Delete");
  await click("Cancel");
  expect(api).toHaveBeenCalledOnce();
  await click("Delete");
  await submit();
  expect(api).toHaveBeenLastCalledWith("ui/profiles/alp600", "DELETE");
});
test("profile tests require confirmation and link to the latest test rather than a live session", async () => {
  const { w, api, click, submit } = setup([profile]);
  await click("Test session");
  expect(w.text()).toContain("AWS Rekognition");
  expect(w.text()).toContain("will not publish");
  expect(api).not.toHaveBeenCalled();
  await submit();
  expect(api).toHaveBeenCalledWith("ui/profiles/test", "POST", profile);
  const event = {
    event_id: "test",
    profile: "alp600",
    status: "queued",
    attempts: 2,
    max_attempts: 10,
    test: true,
  };
  await w.setProps({
    events: [{ ...event, event_id: "live", test: false }, event],
  });
  expect(w.text()).toContain("2 / 10");
  expect(w.get("article button").element.disabled).toBe(true);
  await click("Last test");
  expect(w.emitted("open")).toEqual([["test"]]);
  await w.setProps({ allowed: [], events: [] });
  expect(w.get("article button").element.disabled).toBe(true);
});

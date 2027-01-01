<script setup lang="ts">
import { computed, ref } from "vue";
import { Plus, Pencil, Trash2, Play, Check } from "@lucide/vue";

export type Profile = {
  profile: string;
  camera: string;
  initial_delay: number;
  interval: number;
  max_attempts: number;
};
type Progress = {
  event_id: string;
  profile?: string;
  test?: boolean;
  status: string;
  attempts?: number;
  max_attempts?: number;
  outcome?: string;
};
const props = defineProps<{
  profiles: Profile[];
  allowed: string[];
  cloud: boolean;
  events: Progress[];
  api: (url: string, method: string, body?: unknown) => Promise<any>;
  refresh: () => Promise<void>;
}>();
const emit = defineEmits<{ open: [id: string] }>();
const draft = ref<Profile>();
const action = ref<"new" | "edit" | "delete" | "test">("new");
const busy = ref(false),
  error = ref(""),
  message = ref("");
const fields = [
  { key: "initial_delay", label: "Initial delay (s)", min: 0 },
  { key: "interval", label: "Interval (s)", min: 1 },
  { key: "max_attempts", label: "Max attempts", min: 1 },
] as const;
function begin(mode: typeof action.value, p?: Profile) {
  action.value = mode;
  message.value = error.value = "";
  draft.value = p
    ? { ...p }
    : {
        profile: "",
        camera: props.allowed[0],
        initial_delay: 2,
        interval: 2,
        max_attempts: 10,
      };
}
const valid = computed(() => {
  const p = draft.value;
  return (
    p &&
    /^[a-z][a-z0-9_-]{0,47}$/.test(p.profile) &&
    props.allowed.includes(p.camera) &&
    fields.every(
      ({ key, min }) =>
        Number.isInteger(p[key]) && p[key] >= min && p[key] <= 60,
    )
  );
});
function duration(p: Profile) {
  return p.initial_delay + (p.max_attempts - 1) * p.interval;
}
const rows = computed(() => {
  const byProfile = new Map<string, Progress>();
  for (const e of props.events)
    if (e.test && e.profile && !byProfile.has(e.profile))
      byProfile.set(e.profile, e);
  return props.profiles.map((p) => ({ p, last: byProfile.get(p.profile) }));
});
async function submit() {
  const p = draft.value,
    mode = action.value;
  if (!p || busy.value || (mode !== "delete" && !valid.value)) return;
  busy.value = true;
  error.value = "";
  try {
    if (mode === "delete")
      await props.api("ui/profiles/" + p.profile, "DELETE");
    else if (mode === "test") await props.api("ui/profiles/test", "POST", p);
    else await props.api("ui/profiles", mode === "new" ? "POST" : "PUT", p);
    message.value =
      p.profile +
      (mode === "test"
        ? " test started."
        : mode === "delete"
          ? " deleted."
          : " saved.");
    draft.value = undefined;
    await props.refresh();
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <section class="panel profiles">
    <div class="row">
      <h2>Recognition profiles</h2>
      <button v-if="allowed.length && !draft" @click="begin('new')">
        <Plus />New profile
      </button>
    </div>
    <p>
      Keep checking after motion until someone is recognized. If nobody matches,
      keep the clearest unknown face. Saving a profile does not start a camera
      or change your automations.
    </p>
    <p v-if="!allowed.length">
      Add a camera under Settings → Apps → Voluspa → Configuration and restart
      Voluspa.
    </p>
    <p role="status" v-if="message">{{ message }}</p>
    <article v-for="{ p, last } in rows" :key="p.profile">
      <strong>{{ p.profile }}</strong> · {{ p.camera }}
      <p>
        {{ p.initial_delay }} s delay · every {{ p.interval }} s · up to
        {{ p.max_attempts }} attempts
      </p>
      <p v-if="!allowed.includes(p.camera)" class="alert">
        Camera no longer allowed. Edit this profile before use.
      </p>
      <div class="actions" v-if="!draft">
        <button
          @click="begin('test', p)"
          :disabled="!allowed.includes(p.camera) || last?.status === 'queued'"
        >
          <Play />Test session…
        </button>
        <button @click="begin('edit', p)"><Pencil />Edit</button>
        <button class="danger" @click="begin('delete', p)">
          <Trash2 />Delete
        </button>
      </div>

      <button class="link" v-if="last" @click="emit('open', last.event_id)">
        Last test · {{ last.outcome?.replaceAll("_", " ") || last.status }} ·
        {{ last.attempts }} / {{ last.max_attempts }} attempts
      </button>
    </article>
    <form v-if="draft" @submit.prevent="submit">
      <fieldset :disabled="busy">
        <template v-if="action === 'delete'">
          <h3>Delete {{ draft.profile }}?</h3>
          <p>
            Automations using this ID will stop working. Running sessions and
            saved events are kept.
          </p>
        </template>
        <template v-else-if="action === 'test'">
          <h3>Test {{ draft.profile }}?</h3>
          <p>
            Take up to {{ draft.max_attempts }} snapshots from
            {{ draft.camera }} and save one event. This test will not publish a
            result to Home Assistant.
          </p>
          <p v-if="cloud" class="alert">
            Detected face crops will be sent to AWS Rekognition. Charges may
            apply.
          </p>
        </template>
        <template v-else>
          <h3>
            {{ action === "new" ? "New profile" : "Edit " + draft.profile }}
          </h3>
          <label
            >Profile ID<input
              v-model.trim="draft.profile"
              required
              maxlength="48"
              placeholder="alp600"
              :disabled="action === 'edit'"
          /></label>
          <small
            >Start with a lowercase letter. Use lowercase letters, digits,
            hyphens or underscores. The ID stays fixed for automations.</small
          >
          <label
            >Camera<select v-model="draft.camera" required>
              <option
                v-if="!allowed.includes(draft.camera)"
                disabled
                :value="draft.camera"
              >
                {{ draft.camera }} · Unavailable
              </option>
              <option v-for="id in allowed" :key="id">{{ id }}</option>
            </select></label
          >
          <div class="timing">
            <label v-for="f in fields" :key="f.key"
              >{{ f.label
              }}<input
                type="number"
                v-model.number="draft[f.key]"
                required
                :min="f.min"
                max="60"
                step="1"
            /></label>
          </div>
          <p v-if="valid">
            First capture after {{ draft.initial_delay }} s · last planned
            capture at {{ duration(draft) }} s. Changes apply to new sessions.
          </p>
          <p v-else-if="draft.profile" class="alert">
            Check the ID and camera. Use whole numbers up to 60. Only the
            initial delay can be zero.
          </p>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="actions">
          <button
            :class="action === 'delete' ? 'danger' : 'primary'"
            :disabled="action !== 'delete' && !valid"
          >
            <Check />{{
              action === "delete"
                ? "Delete profile"
                : action === "test"
                  ? "Start test"
                  : "Save profile"
            }}
          </button>
          <button type="button" @click="draft = undefined">Cancel</button>
        </div>
      </fieldset>
    </form>
  </section>
</template>
<style scoped>
.profiles {
  min-width: 0;
  overflow-wrap: anywhere;
}
article,
form {
  border-top: 1px solid var(--line);
  padding-top: 16px;
  margin-top: 16px;
}
.actions,
.timing {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
fieldset {
  min-width: 0;
  border: 0;
  padding: 0;
  margin: 0;
}
label {
  display: grid;
  gap: 6px;
  min-width: 0;
  margin: 12px 0;
  font-weight: 550;
}
.timing label {
  flex: 1 1 120px;
}
.profiles label input,
.profiles label select {
  width: 100%;
  min-width: 0;
  font-weight: 400;
}
h2,
h3 {
  margin: 0;
}
</style>

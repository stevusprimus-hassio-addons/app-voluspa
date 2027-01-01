<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { automationYaml, type NotificationMode } from "./automation";
import { Camera, Copy, RefreshCw } from "@lucide/vue";

type Sources = {
  host: string;
  cameras: string[];
  triggers: string[];
  unavailable: string[];
};
const props = defineProps<{
  allowed: string[];
  load: () => Promise<Sources>;
}>();
const emit = defineEmits<{ test: [camera: string] }>();
const cooldown = ref(0),
  notify = ref<NotificationMode>("none");
const sources = ref<Sources>(),
  loading = ref(false),
  error = ref("");
const camera = ref(""),
  trigger = ref(""),
  feedback = ref("");
const options = computed(() =>
  Array.from(new Set([...(sources.value?.cameras || []), ...props.allowed])),
);
const allowed = computed(() => props.allowed.includes(camera.value));
const found = computed(() => sources.value?.cameras.includes(camera.value));
const offline = computed(() =>
  sources.value?.unavailable.includes(camera.value),
);
const validHost = computed(() =>
  /^[a-z0-9][a-z0-9-]*-voluspa$/.test(sources.value?.host || ""),
);
async function discover() {
  loading.value = true;
  error.value = "";
  try {
    sources.value = await props.load();
    if (!options.value.includes(camera.value))
      camera.value =
        options.value.find((c) => props.allowed.includes(c)) ||
        options.value[0] ||
        "";
    if (!sources.value.triggers.includes(trigger.value)) trigger.value = "";
  } catch (e) {
    sources.value = undefined;
    error.value = e instanceof Error ? e.message : "Camera discovery failed";
  } finally {
    loading.value = false;
  }
}
const yaml = computed(() => {
  if (
    !sources.value ||
    !validHost.value ||
    !found.value ||
    !allowed.value ||
    !trigger.value
  )
    return "";
  return automationYaml(
    sources.value.host,
    camera.value,
    trigger.value,
    cooldown.value,
    notify.value,
  );
});
watch(yaml, () => (feedback.value = ""));
async function copy() {
  try {
    await navigator.clipboard.writeText(yaml.value);
    feedback.value = "Copied";
  } catch {
    feedback.value = "Select the YAML below and copy it manually.";
  }
}
</script>

<template>
  <section class="panel setup">
    <h2>Camera automations</h2>
    <p>
      Connect a doorbell or motion sensor to a camera snapshot. Discovery only
      reads entity IDs and camera availability.
    </p>
    <button :disabled="loading" @click="discover">
      <RefreshCw v-if="sources" /><Camera v-else />
      {{ loading ? "Checking…" : sources ? "Refresh cameras" : "Find cameras" }}
    </button>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-if="sources && !loading">
      <p v-if="!options.length">
        No cameras found. Add a camera in Home Assistant first.
      </p>
      <template v-else>
        <label
          >Camera
          <select v-model="camera">
            <option v-for="id in options" :key="id" :value="id">
              {{ id }} ·
              {{ props.allowed.includes(id) ? "Allowed" : "Not allowed" }}
            </option>
          </select>
        </label>
        <p v-if="!found">
          This configured camera was not found. Check the entity ID in Home
          Assistant.
        </p>
        <p v-else-if="!allowed">
          Add <code>{{ camera }}</code> to <strong>cameras</strong> under
          Settings → Apps → Voluspa → Configuration. Save and restart Voluspa.
        </p>
        <p v-else-if="!validHost">
          Cannot determine the internal Voluspa hostname. Check the app
          documentation for manual setup.
        </p>
        <template v-else>
          <p v-if="offline" role="alert">
            Home Assistant reports this camera is unavailable. Reconnect it
            before testing.
          </p>
          <button v-if="!offline" @click="emit('test', camera)">
            <Camera />Test snapshot…
          </button>
          <p v-if="!sources.triggers.length">
            No triggers found. Create an input button helper in Home Assistant
            to test a press.
          </p>
          <label v-else
            >Trigger
            <select v-model="trigger">
              <option value="">Select a sensor, event or input button</option>
              <option v-for="id in sources.triggers" :key="id">{{ id }}</option>
            </select>
          </label>
          <template v-if="trigger">
            <small v-if="trigger.startsWith('event.')"
              >Any new event from this entity triggers a snapshot. Use a
              dedicated doorbell entity if your device also reports
              motion.</small
            >
            <div class="automation-options">
              <label
                >Cooldown (seconds)
                <input
                  type="number"
                  min="0"
                  max="3600"
                  step="1"
                  v-model.number="cooldown"
                />
              </label>
              <label
                >Home Assistant notification
                <select v-model="notify">
                  <option value="none">Off</option>
                  <option value="unknown">Unknown faces</option>
                  <option value="faces">Any face</option>
                  <option value="errors">Recognition failures</option>
                </select>
              </label>
            </div>
            <small v-if="!yaml" role="alert"
              >Use a whole number between 0 and 3600.</small
            >
            <small v-else-if="cooldown"
              >Further triggers are ignored for {{ cooldown }} s after
              submitting a snapshot.</small
            >
            <p v-if="notify !== 'none'">
              Persistent notifications cover all results from this camera,
              including tests. They stay in Home Assistant until dismissed. Add
              only one notification automation per camera.
            </p>
          </template>
          <template v-if="yaml">
            <p>
              Set <code>voluspa_authorization</code> in
              <code>secrets.yaml</code> to
              <code>Bearer YOUR_API_KEY</code> using your Voluspa API key. Merge
              these entries into the existing sections in
              <code>configuration.yaml</code>. Reuse the same REST command for
              additional sensors on this camera.
            </p>
            <button @click="copy"><Copy />Copy YAML</button>
            <small role="status">{{ feedback }}</small>
            <pre>{{ yaml }}</pre>
            <p>
              Validate the configuration and restart Home Assistant. Listen for
              <code>voluspa_result</code> in Developer Tools → Events, then
              {{
                trigger.startsWith("binary_sensor.")
                  ? "switch the sensor from off to on"
                  : "trigger a new event or press the input button"
              }}.
            </p>
          </template>
        </template>
      </template>
    </template>
  </section>
</template>

<style scoped>
.setup {
  overflow-wrap: anywhere;
  min-width: 0;
}
.setup label {
  display: grid;
  gap: 6px;
  margin-top: 16px;
  font-weight: 550;
}
.automation-options {
  display: grid;
  gap: 0 16px;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr));
  margin-bottom: 12px;
}
.setup label {
  min-width: 0;
  margin-right: 0;
}
input,
select {
  width: 100%;
  font-weight: 400;
}
pre {
  overflow: auto;
  padding: 14px;
  background: var(--bg);
  border-radius: 9px;
  user-select: all;
  line-height: 1.55;
}
</style>

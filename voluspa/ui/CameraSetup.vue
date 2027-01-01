<script setup lang="ts">
import { computed, ref, watch } from "vue";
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
  const command = "voluspa_" + camera.value.slice(7);
  return `rest_command:
  ${command}:
    url: "http://${sources.value.host}:8787/v1/recognize?camera=${camera.value}&request_id={{ request_id }}"
    method: POST
    headers:
      Authorization: !secret voluspa_authorization

automation:
  - alias: "Voluspa · ${trigger.value} → ${camera.value}"
    triggers:
      - trigger: state
        entity_id: ${trigger.value}
        from: "off"
        to: "on"
    actions:
      - action: rest_command.${command}
        data:
          request_id: "{{ ('${camera.value}:' ~ trigger.entity_id ~ ':' ~ trigger.to_state.last_changed.isoformat()) | sha256 }}"
    mode: queued`;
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
          <p v-if="!sources.triggers.length">
            No binary sensors found. You can still test this camera using
            Analyze photos.
          </p>
          <label v-else
            >Trigger
            <select v-model="trigger">
              <option value="">Select a binary sensor</option>
              <option v-for="id in sources.triggers" :key="id">{{ id }}</option>
            </select>
          </label>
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
              trigger the sensor from off to on.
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

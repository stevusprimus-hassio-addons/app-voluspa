<script setup lang="ts">
import { computed } from "vue";
import { preview, type defaults } from "./shadow";
import { Bell, DoorOpen, Volume2 } from "@lucide/vue";
const props = defineProps<{
  shot: Parameters<typeof preview>[0];
  messages: typeof defaults;
}>();
const plan = computed(() => preview(props.shot, props.messages));
</script>
<template>
  <section class="shadow-preview" v-if="plan">
    <strong>Shadow mode · Preview only</strong>
    <p v-if="plan.reason">{{ plan.reason }} · No actions</p>
    <template v-else>
      <p v-for="(face, i) in shot.faces" :key="i">
        {{ i + 1 }}. {{ face.name || "Unknown"
        }}<template v-if="face.confidence != null">
          · {{ face.confidence }}%</template
        >
        <span v-if="face.name && face.tags?.length">
          · {{ face.tags.join(" · ") }}</span
        >
      </p>
      <p>
        <DoorOpen />
        {{
          plan.openers.length
            ? "Would open once for " + plan.openers.join(", ")
            : "Would keep the door closed"
        }}
      </p>
      <p v-for="(message, i) in plan.greetings" :key="i">
        <Volume2 /> Would play “{{ message }}”
      </p>
      <p v-if="!plan.greetings.length"><Volume2 /> No greeting</p>
      <p v-if="plan.notify"><Bell /> Would send one notification</p>
    </template>
    <small
      >Based on the original recognition. This preview performs no
      actions.</small
    >
  </section>
</template>
<style scoped>
.shadow-preview {
  padding: 16px;
  background: var(--wash);
  border-radius: 12px;
  margin: 14px 0;
  overflow-wrap: anywhere;
}
.shadow-preview strong {
  color: var(--brand);
}
.shadow-preview p {
  margin: 7px 0;
  color: var(--ink);
}
.shadow-preview svg {
  width: 16px;
  height: 16px;
  vertical-align: middle;
  margin-right: 5px;
}
</style>

<script setup lang="ts">
import Tags from "./Tags.vue";

const name = defineModel<string>("name", { required: true });
const greeting = defineModel<string>("greeting", { required: true });
const tags = defineModel<string[]>("tags", { required: true });
defineProps<{ options: string[] }>();
</script>

<template>
  <label>Name<input v-model.trim="name" maxlength="80" required /></label>
  <label
    >Greeting name (optional)
    <input
      v-model.trim="greeting"
      maxlength="80"
      :placeholder="name || 'Use full name'"
    />
  </label>
  <Tags v-model="tags" :options="[...options, 'Greet', 'DoorOpen']" />
  <small
    >When a match is accepted, Home Assistant receives the greeting name and all
    tags. Leave the greeting name blank to use the full name.</small
  >
</template>

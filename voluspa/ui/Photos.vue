<script setup lang="ts">
import { watch, ref } from "vue";
import { Upload, X } from "@lucide/vue";
const files = defineModel<File[]>({ required: true });
defineProps<{ reference?: boolean; busy: boolean }>();
const previews = ref<string[]>([]);
watch(
  files,
  (list, _, cleanup) => {
    const urls = list.map((f) => URL.createObjectURL(f));
    previews.value = urls;
    cleanup(() => urls.forEach((url) => URL.revokeObjectURL(url)));
  },
  { immediate: true },
);
function choose(e: Event) {
  const input = e.target as HTMLInputElement;
  const list = [...files.value];
  for (const file of Array.from(input.files || [])) {
    if (
      !list.some(
        (f) =>
          f.name === file.name &&
          f.lastModified === file.lastModified &&
          f.size === file.size,
      )
    )
      list.push(file);
  }
  files.value = list;
  input.value = "";
}
</script>
<template>
  <label class="drop"
    ><Upload />{{
      files.length
        ? "Add more photos"
        : reference
          ? "Choose reference photos"
          : "Choose photos"
    }}
    <small
      >JPEG or PNG · 8 MiB each{{
        reference ? " · One face per photo" : ""
      }}</small
    >
    <input
      type="file"
      multiple
      accept="image/jpeg,image/png"
      :disabled="busy"
      @change="choose"
    />
  </label>
  <div v-if="files.length" class="selected">
    <strong
      >{{ files.length }}
      {{ files.length === 1 ? "photo" : "photos" }} selected</strong
    >
    <div class="row" v-for="(file, i) in files" :key="previews[i]">
      <img :src="previews[i]" alt="" /><span>{{ file.name }}</span
      ><button
        type="button"
        :disabled="busy"
        :aria-label="'Remove ' + file.name"
        @click="files = files.filter((f) => f !== file)"
      >
        <X />
      </button>
    </div>
  </div>
</template>
<style scoped>
.drop {
  cursor: pointer;
  position: relative;
  text-align: center;
}
.drop:focus-within {
  outline: 2px solid var(--brand);
}
.drop input {
  opacity: 0;
  position: absolute;
  inset: 0;
  max-width: none;
  height: 100%;
  cursor: pointer;
}
.selected {
  margin-bottom: 16px;
}
.selected div {
  padding: 6px 0;
  border-bottom: 1px solid var(--line);
}
.selected span {
  flex: 1;
  overflow-wrap: anywhere;
}
.selected img {
  width: 46px;
  height: 46px;
  object-fit: cover;
  border-radius: 7px;
}
.selected button {
  padding: 6px;
}
</style>

<script setup lang="ts">
import { computed, ref } from "vue";
import { X } from "@lucide/vue";
const tags = defineModel<string[]>({ required: true });
const props = defineProps<{ options: string[] }>();
const query = ref(""),
  focused = ref(false),
  active = ref(-1),
  input = ref<HTMLInputElement>();
const norm = (s: string) => s.trim().toLowerCase();
const suggestions = computed(() => {
  const used = new Set(tags.value.map(norm));
  return props.options
    .filter((t) => {
      const key = norm(t);
      if (used.has(key) || !key.includes(norm(query.value))) return false;
      used.add(key);
      return true;
    })
    .slice(0, 8);
});
function add(value: string) {
  const next = [...tags.value];
  for (const raw of value.split(/[,\n]/)) {
    const key = norm(raw);
    if (key && !next.some((t) => norm(t) === key))
      next.push(props.options.find((t) => norm(t) === key) || raw.trim());
  }
  tags.value = next;
  query.value = "";
  active.value = -1;
}
function change(e: Event) {
  query.value = (e.target as HTMLInputElement).value;
  active.value = -1;
  focused.value = true;
  if (query.value.includes(",")) add(query.value);
}
function keydown(e: KeyboardEvent) {
  if (e.isComposing) return;
  const n = suggestions.value.length;
  if (e.key === "Enter") {
    e.preventDefault();
    add(suggestions.value[active.value] ?? query.value);
  } else if (e.key === "Backspace" && !query.value)
    tags.value = tags.value.slice(0, -1);
  else if (e.key === "Escape" && focused.value && n) {
    e.preventDefault();
    e.stopPropagation();
    focused.value = false;
    active.value = -1;
  } else if (n && ["ArrowDown", "ArrowUp"].includes(e.key)) {
    e.preventDefault();
    focused.value = true;
    active.value =
      e.key === "ArrowDown"
        ? (active.value + 1) % n
        : active.value <= 0
          ? n - 1
          : active.value - 1;
  }
}
</script>
<template>
  <div class="tagfield">
    <label for="tag-entry">Tags</label>
    <div class="tokens" @click.self="input?.focus()">
      <button
        type="button"
        v-for="tag in tags"
        :key="tag"
        :aria-label="'Remove ' + tag"
        @click="tags = tags.filter((t) => t !== tag)"
      >
        {{ tag }} <X />
      </button>
      <input
        ref="input"
        id="tag-entry"
        role="combobox"
        autocomplete="off"
        aria-autocomplete="list"
        aria-controls="tag-options"
        :aria-expanded="focused && !!suggestions.length"
        :aria-activedescendant="active >= 0 ? 'tag-' + active : undefined"
        :value="query"
        placeholder="Add a tag…"
        @focus="focused = true"
        @blur="
          add(query);
          focused = false;
        "
        @keydown="keydown"
        @input="change"
      />
    </div>
    <div v-if="focused && suggestions.length" id="tag-options" role="listbox">
      <button
        type="button"
        role="option"
        tabindex="-1"
        v-for="(tag, i) in suggestions"
        :id="'tag-' + i"
        :key="tag"
        :aria-selected="active === i"
        :class="{ active: active === i }"
        @mousedown.prevent
        @click="
          add(tag);
          input?.focus();
        "
      >
        {{ tag }}
      </button>
    </div>
    <small>Press Enter or comma to add a tag.</small>
  </div>
</template>
<style scoped>
.tagfield {
  position: relative;
  margin: 16px 0;
}
.tagfield label {
  margin: 0 0 6px;
}
.tokens {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 6px 10px;
  cursor: text;
}
.tokens:focus-within {
  outline: 2px solid var(--brand);
}
.tokens input {
  flex: 1;
  min-width: 110px;
  outline: none;
  border: none;
  padding: 5px 2px;
}
.tokens button {
  padding: 5px 10px;
  background: var(--wash);
  border: none;
  border-radius: 20px;
  color: var(--brand);
  max-width: 100%;
  overflow-wrap: anywhere;
}
.tokens svg {
  width: 14px;
  height: 14px;
}
.tagfield small {
  display: block;
  margin-top: 5px;
}
#tag-options {
  position: absolute;
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 6px;
  box-shadow: 0 8px 26px #0002;
  width: 100%;
  z-index: 5;
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  max-height: 155px;
  overflow: auto;
}
#tag-options button {
  padding: 7px 12px;
}
</style>

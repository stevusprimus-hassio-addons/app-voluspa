<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { UserRound } from "@lucide/vue";
type Score = { ref: string; name: string; photo: number; similarity: number };
type Report = {
  provider?: string;
  reason: "empty" | "threshold" | "margin" | "accepted";
  threshold: number;
  margin: number;
  scores: Score[];
};
const props = defineProps<{ eventId: string; index: number; refs: string[] }>();
const result = ref<{ original: boolean; reports: (Report | null)[] }>();
const failed = ref(false);
const report = computed(() => result.value?.reports[props.index]);
const percent = (value: number) =>
  (100 * value).toFixed(report.value?.provider === "aws" ? 2 : 1) + "%";
watch(
  () => props.eventId,
  async (id, _, cleanup) => {
    const controller = new AbortController();
    cleanup(() => controller.abort());
    result.value = undefined;
    failed.value = false;
    try {
      const response = await fetch("ui/comparisons/" + id, {
        signal: controller.signal,
      });
      if (!response.ok) throw Error();
      const data = await response.json();
      if (!controller.signal.aborted) result.value = data;
    } catch {
      if (!controller.signal.aborted) failed.value = true;
    }
  },
  { immediate: true },
);
</script>
<template>
  <section class="scores" aria-live="polite">
    <div class="row">
      <strong>Reference comparisons</strong
      ><small v-if="result">{{
        result.original ? "At capture" : "Current gallery"
      }}</small>
    </div>
    <p v-if="!result">
      {{ failed ? "Comparison unavailable." : "Comparing references…" }}
    </p>
    <template v-else>
      <p v-if="!result.original">
        This older event saved only its top score. The list uses today’s
        references and settings.
      </p>
      <p v-if="!report">Could not locate this face again.</p>
      <p v-else-if="!report.scores.length">
        {{
          report.provider === "aws"
            ? "No reference matches returned."
            : "No reference photos to compare."
        }}
      </p>
      <template v-else>
        <div class="ranking">
          <div
            class="score"
            v-for="(score, i) in report.scores"
            :key="score.ref"
          >
            <img
              v-if="refs.includes(score.ref)"
              loading="lazy"
              :src="'ui/image/ref/' + score.ref + '?thumb=true'"
              alt=""
            />
            <UserRound v-else />
            <div class="identity">
              <strong>{{ score.name }}</strong><small
                >Photo {{ score.photo
                }}{{ refs.includes(score.ref) ? "" : " · Removed" }}</small
              >
            </div>
            <b v-if="score.similarity === report.scores[0].similarity"
              >Highest</b
            >
            <strong>{{ percent(score.similarity) }}</strong>
          </div>
        </div>
        <p v-if="report.reason === 'threshold'">
          Unknown · Highest similarity below the
          {{ percent(report.threshold) }} minimum.
        </p>
        <p v-else-if="report.reason === 'margin'">
          Unknown · The top two people are tied or less than
          {{ (report.margin * 100).toFixed(1) }} points apart.
        </p>
        <p v-else>
          Matched · The highest score meets the
          {{ percent(report.threshold) }} minimum and passes the lead check.
        </p>
        <small
          >Each person’s best photo counts. A match must lead other people by
          {{ (report.margin * 100).toFixed(1) }} points.
          {{
            report.provider === "aws"
              ? "Scores are AWS similarity values for returned matches."
              : "Scores show cosine similarity, not probability."
          }}</small
        >
      </template>
    </template>
  </section>
</template>
<style scoped>
.scores {
  margin: 16px 0;
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 12px;
}
.ranking {
  max-height: 232px;
  overflow: auto;
  margin: 8px 0;
}
.score {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0;
  border-top: 1px solid var(--line);
  font-variant-numeric: tabular-nums;
}
.score img,
.score svg {
  width: 44px;
  height: 44px;
  border-radius: 8px;
  object-fit: cover;
}
.identity {
  display: grid;
  flex: 1;
  overflow-wrap: anywhere;
  min-width: 0;
}
.score b {
  font-size: 11px;
  margin: 0;
}
.scores > small {
  display: block;
  line-height: 1.45;
}
@media (max-width: 440px) {
  .scores {
    padding: 10px;
  }
  .score {
    gap: 6px;
  }
  .score img,
  .score svg {
    width: 32px;
    height: 32px;
  }
  .scores .row {
    flex-wrap: wrap;
  }
}
</style>

<script setup lang="ts">
import ShadowPreview from "./ShadowPreview.vue";
import { defaults, live, preview, summarize } from "./shadow";
import Comparisons from "./Comparisons.vue";
import RecognitionProfiles, { type Profile } from "./RecognitionProfiles.vue";
import CameraSetup from "./CameraSetup.vue";
import eyeIcon from "./voluspa.svg";
import { bytes, scoreColor, labelStyle } from "./review";
import PersonFields from "./PersonFields.vue";
import Photos from "./Photos.vue";
import { ref, computed, onMounted, onUnmounted, watch } from "vue";
import {
  ScanFace,
  LayoutDashboard,
  Images,
  Users,
  ScanSearch,
  Settings2,
  Upload,
  ChevronRight,
  ChevronLeft,
  Plus,
  X,
  Trash2,
  Camera,
  Eye,
  EyeOff,
  Check,
  UserRound,
  Search,
  ImageOff,
  LoaderCircle,
  ArrowUpRight,
  RefreshCw,
} from "@lucide/vue";
type Face = {
  greeting_name?: string | null;
  tags?: string[];
  name: string | null;
  assigned?: string;
  linked?: string;
  dismissed?: boolean;
  detection_confidence?: number;
  confidence: number | null;
  box: { x: number; y: number; width: number; height: number };
};
type Shot = {
  provider?: string;
  event_id: string;
  session_id?: string;
  profile?: string;
  test?: boolean;
  outcome?: string;
  attempts?: number;
  max_attempts?: number;
  selected_attempt?: number;
  failed_attempts?: number;
  expired?: boolean;
  request_id: string;
  delivery?: {
    status: "processing" | "pending" | "retrying" | "delivered" | "local";
    attempts: number;
    next_try: number | null;
  };
  created: number;
  status: string;
  source: string;
  faces: Face[];
  error?: string;
  duration_ms: number;
  aws_searches?: number;
  image?: { width: number; height: number };
};
type Person = {
  name: string;
  greeting_name: string | null;
  tags: string[];
  refs: string[];
};
type Display = {
  low: number;
  high: number;
  green: string;
  orange: string;
  red: string;
};
type State = {
  profiles: Profile[];
  events: Shot[];
  people: Person[];
  display: Display;
  cameras: string[];
  notification_images: boolean;
  days: number;
  storage: number;
  usage: {
    used: number;
    limit: number;
    free: number;
    queued: number;
    low_disk: boolean;
    cleanup_failed: boolean;
    next_expiry: number | null;
  };
  threshold: number;
  provider: string;
  detection: number;
  cloud: {
    status: string;
    region: string;
    collection: string | null;
    rejected?: string;
    bound: boolean;
    rebuild: {
      phase: string;
      indexed: number;
      total: number;
      removed?: number;
      error?: string;
    } | null;
  } | null;
};
const tabs = [
  ["Overview", LayoutDashboard],
  ["Events", Images],
  ["People", Users],
  ["Review", ScanSearch],
  ["Settings", Settings2],
] as const;
const tab = ref("Overview"),
  state = ref<State>(),
  error = ref(""),
  busy = ref(false),
  online = ref(false),
  search = ref(""),
  page = ref(0),
  camera = ref(""),
  date = ref("");
const dialog = ref<HTMLDialogElement>(),
  modal = ref(""),
  shot = ref<Shot>(),
  index = ref(0),
  overlay = ref(true);
const name = ref(""),
  greeting = ref(""),
  original = ref(""),
  tags = ref<string[]>([]),
  files = ref<File[]>([]),
  existing = ref(""),
  display = ref<Display>(),
  notice = ref("");
const person = computed(() =>
  state.value?.people.find((p) => p.name === original.value),
);
const face = computed(() => shot.value?.faces[index.value]);
const pending = (f: Face) => !f.name && !f.assigned && !f.dismissed;
const resultFilter = ref(""),
  cameraFilter = ref(""),
  personFilter = ref(""),
  tagFilter = ref("");
const picking = ref(false),
  selected = ref<string[]>([]),
  purge = ref(false);
const deletePlan = ref<{
  name: string;
  ref: string;
  ids: string[];
  groups: number;
}>();
const sources = computed(() =>
  [...new Set(events.value.map((e) => e.source))].sort(),
);
const linkedEvents = computed(() =>
  events.value.filter((e) => e.faces.some((f) => f.linked === original.value)),
);
function resultMatches(e: Shot) {
  switch (resultFilter.value) {
    case "pending":
      return e.faces.some(pending);
    case "dismissed":
      return e.faces.some((f) => f.dismissed);
    case "known":
      return e.faces.some((f) => f.name);
    case "assigned":
      return e.faces.some((f) => f.assigned);
    case "empty":
      return e.status === "completed" && !e.faces.length;
    case "failed":
      return e.status === "failed";
    case "retrying":
      return e.delivery?.status === "retrying";
    default:
      return true;
  }
}
function resetFilters() {
  search.value =
    date.value =
    resultFilter.value =
    cameraFilter.value =
    personFilter.value =
    tagFilter.value =
      "";
}
function dismiss() {
  const target = shot.value!,
    i = index.value,
    undo = !!face.value?.dismissed;
  run(async () => {
    await api(
      "ui/dismiss/" + target.event_id + "/" + i + "?undo=" + undo,
      "POST",
    );
    target.faces[i].dismissed = !undo;
    const next = target.faces.findIndex(pending);
    if (!undo && next >= 0) select(next);
    else {
      close();
      notice.value = undo
        ? "Face returned to Review."
        : "Face marked as a visitor. No reference was added.";
    }
  });
}
function previewDelete() {
  const p = person.value!;
  deletePlan.value = {
    name: p.name,
    ref: p.refs[0],
    ids: linkedEvents.value.map((e) => e.event_id),
    groups: linkedEvents.value.filter((e) => e.faces.length > 1).length,
  };
  purge.value = false;
  open("delete-person");
}
function deletePerson() {
  const plan = deletePlan.value!;
  run(async () => {
    await api(
      "ui/ref/" + plan.ref + "?whole=true",
      "DELETE",
      purge.value ? plan.ids : undefined,
    );
    close();
    notice.value = "Profile deleted.";
  });
}
function deleteBatch() {
  const ids = [...selected.value];
  run(async () => {
    const r = await api("ui/events/delete", "POST", ids);
    close();
    selected.value = [];
    picking.value = false;
    notice.value = r.removed + " events deleted.";
  });
}
function cleanup() {
  run(async () => {
    const r = await api("ui/cleanup", "POST");
    notice.value = "Cleanup complete. Events removed: " + r.removed;
  });
}

const events = computed(() => state.value?.events || []);
const shadow = ref(false);
const scope = ref("");
const sessionEvents = computed(() => events.value.filter(live));
const scopes = computed(() =>
  Array.from(
    new Set([
      ...(state.value?.profiles || []).map((p) => p.profile),
      ...sessionEvents.value.flatMap((s) => (s.profile ? [s.profile] : [])),
    ]),
  ).sort(),
);
const scoped = computed(() =>
  sessionEvents.value.filter((s) => !scope.value || s.profile === scope.value),
);
const metrics = computed(() => summarize(scoped.value));
const openings = computed(() =>
  scoped.value.filter((s) => preview(s)?.openers.length),
);
const messages = ref({ ...defaults });
const shadowKey = "voluspa.shadow.v1";
onMounted(() => {
  try {
    shadow.value = localStorage.getItem(shadowKey) === "on";
    messages.value.welcome =
      localStorage.getItem(shadowKey + ".welcome") ?? defaults.welcome;
    messages.value.visitor =
      localStorage.getItem(shadowKey + ".visitor") ?? defaults.visitor;
  } catch {
    /* session only */
  }
});
watch(
  [shadow, messages],
  ([value]) => {
    try {
      localStorage.setItem(shadowKey, value ? "on" : "off");
      localStorage.setItem(shadowKey + ".welcome", messages.value.welcome);
      localStorage.setItem(shadowKey + ".visitor", messages.value.visitor);
    } catch {
      /* session only */
    }
  },
  { deep: true },
);

const unknown = computed(() =>
  events.value.reduce((n, e) => n + e.faces.filter(pending).length, 0),
);
const people = computed(
  () =>
    state.value?.people.filter((p) =>
      matches([p.name, p.greeting_name || "", ...p.tags]),
    ) || [],
);
const matches = (list: string[]) =>
  list.join(" ").toLowerCase().includes(search.value.trim().toLowerCase());
const source = (e: Shot) =>
  e.source === "upload"
    ? "Image upload"
    : e.source.replace("camera.", "").replaceAll("_", " ");
const when = (e: Shot) =>
  new Date(e.created * 1000).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const filtered = computed(() =>
  events.value.filter(
    (e) =>
      (tab.value !== "Review" || e.faces.some(pending)) &&
      (!cameraFilter.value || e.source === cameraFilter.value) &&
      resultMatches(e) &&
      ((!personFilter.value && !tagFilter.value) ||
        e.faces.some(
          (f) =>
            (!personFilter.value || f.linked === personFilter.value) &&
            (!tagFilter.value ||
              state.value?.people
                .find((p) => p.name === f.linked)
                ?.tags.includes(tagFilter.value)),
        )) &&
      (!date.value ||
        new Date(e.created * 1000).toLocaleDateString("sv-SE") ===
          date.value) &&
      matches([
        e.event_id,
        e.request_id,
        e.profile || "",
        source(e),
        e.source,
        ...e.faces.flatMap((f) => {
          let n = f.linked || f.assigned || f.name || "Unknown";
          return [
            n,
            ...(state.value?.people.find((p) => p.name === n)?.tags || []),
          ];
        }),
      ]),
  ),
);
const visible = computed(() =>
  tab.value === "Overview"
    ? events.value.slice(0, 6)
    : filtered.value.slice(page.value * 12, page.value * 12 + 12),
);
const colors = ["red", "orange", "green"] as const;
function color(f: Face) {
  return scoreColor(f.confidence, state.value!.display);
}
function label(f: Face) {
  const score = f.confidence === null ? "N/A" : f.confidence + "%";
  return (
    (f.assigned || f.name || "Unknown") +
    " · " +
    score +
    (f.assigned ? " · Reviewed" : f.dismissed ? " · Visitor" : "")
  );
}
function fit(e: Shot) {
  const ratio = e.image!.width / e.image!.height / (16 / 9);
  return {
    width: Math.min(1, ratio) * 100 + "%",
    height: Math.min(1, 1 / ratio) * 100 + "%",
  };
}
function box(e: Shot, f: Face) {
  const b = f.box,
    i = e.image!;
  return {
    left: (100 * b.x) / i.width + "%",
    top: (100 * b.y) / i.height + "%",
    width: (100 * b.width) / i.width + "%",
    height: (100 * b.height) / i.height + "%",
    borderColor: color(f),
  };
}
const img = (e: Shot) => "ui/image/event/" + e.event_id;
const portrait = (id: string) => "ui/image/ref/" + id + "?thumb=true";
async function api(url: string, method = "GET", body?: unknown) {
  const r = await fetch(url, {
    method,
    headers: {
      "X-Voluspa": "1",
      ...(body && !(body instanceof File)
        ? { "Content-Type": "application/json" }
        : {}),
    },
    body: body instanceof File ? body : JSON.stringify(body),
  });
  if (!r.ok) {
    let detail = (await r.json().catch(() => ({}))).detail;
    throw Error(
      typeof detail === "string"
        ? detail
        : "Request failed (" + r.status + "). Check your settings.",
    );
  }
  return r.json();
}
let seq = 0;
async function refresh() {
  const id = ++seq;
  try {
    const data = await api("ui/state");
    if (id === seq) {
      state.value = data;
      online.value = true;
      display.value ??= { ...data.display };
    }
  } catch {
    online.value = false;
  }
}
let interval: number;
onMounted(() => {
  refresh();
  interval = window.setInterval(() => {
    if (!document.hidden && !busy.value) refresh();
  }, 5000);
});
onUnmounted(() => clearInterval(interval));
watch(
  [search, date, cameraFilter, personFilter, tagFilter, resultFilter],
  () => {
    page.value = 0;
    selected.value = [];
  },
);
watch(
  () => filtered.value.length,
  (n) => {
    page.value = Math.min(page.value, Math.max(0, Math.ceil(n / 12) - 1));
  },
);
watch(events, (list) => {
  if (modal.value === "detail" && shot.value) {
    const updated = list.find((e) => e.event_id === shot.value?.event_id);
    if (updated) shot.value = updated;
    else close();
  }
});
function go(t: string) {
  resetFilters();
  picking.value = false;
  selected.value = [];
  tab.value = t;
  search.value = date.value = notice.value = error.value = "";
  page.value = 0;
  if (state.value) display.value = { ...state.value.display };
}
function open(kind: string) {
  modal.value = kind;
  error.value = notice.value = "";
  files.value = [];
  if (!dialog.value?.open) dialog.value?.showModal();
}
function close() {
  dialog.value?.close();
  modal.value = "";
  error.value = "";
}
function edit(p?: Person) {
  name.value = original.value = p?.name || "";
  greeting.value = p?.greeting_name || "";
  tags.value = [...(p?.tags || [])];
  open("person");
}
function select(i: number) {
  index.value = i;
  name.value = greeting.value = existing.value = "";
  tags.value = [];
}
function openTest(id: string) {
  const event = events.value.find((e) => e.event_id === id);
  if (event) detail(event);
}
function detail(e: Shot) {
  shot.value = e;
  select(Math.max(0, e.faces.findIndex(pending)));
  overlay.value = true;
  open("detail");
}
const options = computed(
  () => state.value?.people.flatMap((p) => p.tags) || [],
);
function tagList() {
  if (tags.value.length > 30) throw Error("Use up to 30 tags.");
  return tags.value;
}
async function run(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = notice.value = "";
  try {
    await fn();
    await refresh();
  } catch (e) {
    error.value = String((e as Error).message);
    await refresh();
  } finally {
    busy.value = false;
  }
}
function retryDelivery(eventId: string) {
  run(async () => {
    await api("ui/event/" + eventId + "/retry", "POST");
  });
}
function analyze() {
  run(async () => {
    const fromSetup = tab.value === "Settings";
    const batch = camera.value ? [undefined] : [...files.value];
    const failures: string[] = [];
    let result: Shot | undefined;
    for (const file of batch) {
      try {
        const id = Array.from(crypto.getRandomValues(new Uint32Array(4))).join(
          "-",
        );
        const job = await api(
          "v1/recognize?request_id=" +
            id +
            (camera.value ? "&camera=" + encodeURIComponent(camera.value) : ""),
          "POST",
          file,
        );
        if (file) files.value = files.value.filter((f) => f !== file);
        if (batch.length === 1) {
          for (let i = 0; i < 35; i++) {
            await new Promise((r) => setTimeout(r, 350));
            result = await api("v1/events/" + job.event_id);
            if (result?.status !== "queued") break;
          }
        }
      } catch (e) {
        failures.push((file ? file.name + ": " : "") + (e as Error).message);
      }
    }
    if (failures.length) throw Error(failures.join(" · "));
    close();
    if (!fromSetup) go("Events");
    if (result && result.status !== "queued") detail(result);
    else notice.value = batch.length + " submitted for recognition.";
  });
}
function savePerson() {
  run(async () => {
    let target = name.value.trim();
    tagList();
    if (
      target !== original.value &&
      state.value!.people.some((p) => p.name === target)
    )
      throw Error(
        "This person already exists. Open their profile to add photos.",
      );
    const update = () =>
      api("ui/person?name=" + encodeURIComponent(original.value), "PUT", {
        name: target,
        greeting_name: greeting.value || null,
        tags: tagList(),
      });
    if (original.value) {
      await update();
      original.value = target;
    }
    let failures: string[] = [];
    for (const file of [...files.value]) {
      try {
        await api(
          "v1/references?name=" + encodeURIComponent(target),
          "POST",
          file,
        );
        files.value = files.value.filter((f) => f !== file);
        if (!original.value) {
          original.value = target;
          await update();
        }
      } catch (e) {
        failures.push(file.name + ": " + (e as Error).message);
      }
    }
    if (failures.length) throw Error(failures.join(" · "));
    close();
    go("People");
    notice.value = "Profile saved.";
  });
}
function assign() {
  run(async () => {
    let p = state.value!.people.find((p) => p.name === existing.value);
    if (!p && state.value!.people.some((p) => p.name === name.value.trim()))
      throw Error("Select this person from the list.");
    await api("ui/assign/" + shot.value!.event_id + "/" + index.value, "POST", {
      name: p?.name || name.value.trim(),
      ...(!p ? { tags: tagList(), greeting_name: greeting.value || null } : {}),
    });
    close();
    notice.value = "Face saved as a reference.";
  });
}
function remove(url: string, message: string) {
  if (confirm(message))
    run(async () => {
      await api(url, "DELETE");
      close();
    });
}
const rebuilding = computed(() =>
  ["queued", "indexing", "cleaning"].includes(
    state.value?.cloud?.rebuild?.phase || "",
  ),
);
const referenceIds = computed(
  () => state.value?.people.flatMap((p) => p.refs) || [],
);
const plan = ref<{ collection: string; refs: string[] }>();
function previewRebuild() {
  const collection = state.value?.cloud?.collection;
  if (!collection || rebuilding.value) return;
  plan.value = { collection, refs: [...referenceIds.value] };
  open("rebuild");
}
function rebuild() {
  const confirmed = plan.value;
  if (!confirmed || rebuilding.value) return;
  run(async () => {
    await api(
      "ui/aws/rebuild?collection=" + encodeURIComponent(confirmed.collection),
      "POST",
      confirmed.refs,
    );
    close();
  });
}
function save() {
  run(async () => {
    await api("ui/display", "PUT", display.value);
    notice.value = "Overlay settings saved.";
  });
}
</script>
<template>
  <header>
    <div class="wrap">
      <strong
        ><img :src="eyeIcon" alt="" width="32" height="32" /> Voluspa</strong
      ><small class="status"
        ><i :class="{ offline: !online }" />{{
          online ? "Engine online" : "Connecting"
        }}</small
      >
    </div>
    <nav class="wrap">
      <button
        v-for="[title, icon] in tabs"
        :key="title"
        :class="{ active: tab === title }"
        @click="go(title)"
      >
        <component :is="icon" />{{ title
        }}<b v-if="title === 'Review' && unknown">{{ unknown }}</b>
      </button>
    </nav>
  </header>
  <main class="wrap">
    <div class="row heading">
      <h1>{{ tab }}</h1>
      <button v-if="tab === 'People'" class="primary" @click="edit()">
        <Plus />Add person</button
      ><button
        v-else-if="tab !== 'Settings'"
        class="primary"
        @click="
          camera = '';
          open('scan');
        "
      >
        <Upload />Analyze photos
      </button>
    </div>
    <p v-if="!online" class="alert">
      Waiting for the local recognition engine…
    </p>
    <p v-if="error && !modal" class="alert">{{ error }}</p>
    <p v-if="notice" class="success">{{ notice }}</p>
    <template v-if="state">
      <p v-if="state.usage.low_disk" class="alert">
        Low disk space. New captures are paused until space is available.
      </p>
      <p v-if="state.usage.cleanup_failed" class="alert">
        Cleanup interrupted. Retrying in 30 seconds.
      </p>
      <p v-if="state.cloud && state.cloud.status !== 'synced'" class="alert">
        AWS reference sync · {{ state.cloud.status.replaceAll("_", " ") }}.
        Recognition requires a synchronized gallery.
      </p>
      <template v-if="tab === 'Overview'">
        <section class="stats">
          <button
            v-for="[title, value, icon, dest] in [
              ['Saved events', events.length, Images, 'Events'],
              ['People', state.people.length, Users, 'People'],
              ['To review', unknown, ScanSearch, 'Review'],
            ] as const"
            :key="title"
            @click="go(dest)"
          >
            <span><component :is="icon" /></span>
            <div>
              {{ title }}<strong>{{ value }}</strong>
            </div>
            <ArrowUpRight />
          </button>
        </section>
        <section class="panel trial">
          <div class="trial-head">
            <h2>Recognition sessions</h2>
            <select
              v-model="scope"
              aria-label="Filter session statistics by profile"
            >
              <option value="">All profiles and cameras</option>
              <option v-for="id in scopes" :key="id" :value="id">
                {{ id }}
              </option>
            </select>
          </div>
          <p>
            {{ metrics.total }} retained live sessions ·
            {{ metrics.recognized }} recognized · {{ metrics.unknown }} unknown
            · {{ metrics.empty }} no face · {{ metrics.failed }} failed or
            expired
          </p>
          <div class="trial-stats">
            <div>
              Unknown rate<strong>{{ metrics.rate }}</strong
              ><small>Of {{ metrics.withFaces }} sessions with faces</small>
            </div>
            <div>
              Attempts to match<strong>{{ metrics.average }}</strong
              ><small>Average for recognized sessions</small>
            </div>
            <div>
              AWS searches<strong>{{
                metrics.missing && metrics.missing === metrics.total
                  ? "—"
                  : metrics.searches
              }}</strong>
              <small>{{
                metrics.missing
                  ? metrics.missing + " older AWS sessions uncounted"
                  : "All attempts, excluding SDK retries"
              }}</small>
            </div>
          </div>
          <div class="trial-head trial-toggle">
            <div>
              <h3>Shadow mode</h3>
              <small
                >Preview door, greeting and notification rules in session
                details. No actions are sent.</small
              >
            </div>
            <button
              type="button"
              :aria-pressed="shadow"
              @click="shadow = !shadow"
            >
              <component :is="shadow ? Eye : EyeOff" />
              {{ shadow ? "Preview on" : "Preview off" }}
            </button>
          </div>
          <template v-if="shadow">
            <p>
              Would open · {{ metrics.doors }} &nbsp; Would greet ·
              {{ metrics.greetings }} &nbsp; Would notify ·
              {{ metrics.withFaces }}
            </p>
            <details class="greetings">
              <summary>Greeting templates</summary>
              <p>
                Use {name} for the greeting name. Preview preferences are saved
                in this browser.
              </p>
              <label
                >Greet + DoorOpen<input
                  v-model="messages.welcome"
                  maxlength="240"
                  :placeholder="defaults.welcome"
              /></label>
              <label
                >Greet only<input
                  v-model="messages.visitor"
                  maxlength="240"
                  :placeholder="defaults.visitor"
              /></label>
              <button @click="messages = { ...defaults }">
                Reset greetings
              </button>
            </details>
            <details v-if="openings.length">
              <summary>
                Review potential door openings ({{ openings.length }})
              </summary>
              <button
                class="link trial-item"
                v-for="s in openings"
                :key="s.event_id"
                @click="detail(s)"
              >
                {{ when(s) }} · {{ s.profile || source(s) }} ·
                {{ preview(s)?.openers.join(", ") }} <ChevronRight />
              </button>
            </details>
            <button
              v-if="scoped.length"
              class="link"
              @click="detail(scoped[0]!)"
            >
              Review latest session <ChevronRight />
            </button>
          </template>
        </section>
        <div v-if="!state.people.length" class="intro">
          <ScanFace />
          <div>
            <h2>Teach Voluspa a face</h2>
            <p>Add a name and a clear photo to start recognizing people.</p>
          </div>
          <button @click="edit()">Add person<ChevronRight /></button>
        </div>
        <div class="row">
          <h2>Recent events</h2>
          <button class="link" @click="go('Events')">
            View all<ChevronRight />
          </button>
        </div>
      </template>
      <div v-if="['People', 'Events', 'Review'].includes(tab)" class="filters">
        <label
          ><Search /><input
            type="search"
            v-model="search"
            :placeholder="
              tab === 'People'
                ? 'Search names or tags'
                : 'Search people, tags, cameras or IDs'
            " /></label
        ><input
          v-if="tab !== 'People'"
          aria-label="Event date"
          type="date"
          v-model="date"
        />
      </div>
      <template v-if="['Overview', 'Events', 'Review'].includes(tab)">
        <section v-if="tab !== 'Overview'" class="event-tools">
          <div class="refine">
            <select aria-label="Source" v-model="cameraFilter">
              <option value="">All sources</option>
              <option v-for="src in sources" :key="src" :value="src">
                {{ src === "upload" ? "Image upload" : src }}
              </option>
            </select>
            <select
              v-if="tab === 'Events'"
              v-model="resultFilter"
              aria-label="Result"
            >
              <option value="">All results</option>
              <option value="pending">Needs review</option>
              <option value="known">Recognized</option>
              <option value="assigned">Assigned</option>
              <option value="dismissed">Visitors</option>
              <option value="empty">No faces</option>
              <option value="failed">Failed</option>
              <option value="retrying">Retrying delivery</option>
            </select>
            <select v-model="personFilter" aria-label="Person">
              <option value="">All people</option>
              <option v-for="p in state.people" :key="p.name">
                {{ p.name }}
              </option>
            </select>
            <select v-model="tagFilter" aria-label="Tag">
              <option value="">All tags</option>
              <option v-for="tag in new Set(options)" :key="tag">
                {{ tag }}
              </option>
            </select>
          </div>
          <div class="tools">
            <small
              >{{ filtered.length }}
              {{ filtered.length === 1 ? "event" : "events" }} ·
              {{ state.days }} days max</small
            >
            <button
              class="link"
              v-if="
                search ||
                date ||
                resultFilter ||
                cameraFilter ||
                tagFilter ||
                personFilter
              "
              @click="resetFilters"
            >
              Clear filters
            </button>
            <button
              @click="
                picking = !picking;
                selected = [];
              "
            >
              {{ picking ? "Cancel" : "Select" }}
            </button>
            <button
              v-if="picking"
              @click="
                selected = visible
                  .filter((e) => e.status !== 'queued')
                  .map((e) => e.event_id)
              "
            >
              Select page
            </button>
            <button
              v-if="picking"
              class="danger"
              :disabled="!selected.length"
              @click="open('batch')"
            >
              <Trash2 />Delete ({{ selected.length }})
            </button>
          </div>
        </section>
        <div class="grid">
          <button
            class="card"
            v-for="e in visible"
            :key="e.event_id"
            :disabled="picking && e.status === 'queued'"
            :aria-pressed="picking ? selected.includes(e.event_id) : undefined"
            @click="
              picking
                ? (selected = selected.includes(e.event_id)
                    ? selected.filter((id) => id !== e.event_id)
                    : [...selected, e.event_id])
                : detail(e)
            "
          >
            <div class="preview">
              <span v-if="picking" class="pick"
                ><Check v-if="selected.includes(e.event_id)"
              /></span>
              <div class="surface" v-if="e.image" :style="fit(e)">
                <img loading="lazy" :src="img(e) + '?thumb=true'" alt="" />
                <template v-for="(f, i) in e.faces" :key="i">
                  <span class="outline" :style="box(e, f)"></span>
                  <span
                    class="score-label"
                    :style="{
                      ...labelStyle(e.faces, i, e.image),
                      borderColor: color(f),
                    }"
                    ><span>{{ f.assigned || f.name || "Unknown" }}</span
                    >{{
                      f.confidence === null ? "N/A" : f.confidence + "%"
                    }}</span
                  >
                </template>
              </div>
              <ImageOff v-else /><span
                class="badge"
                v-if="e.status === 'completed'"
                ><ScanFace />{{ e.faces.length }}</span
              >
            </div>
            <div class="caption">
              <div class="row">
                <strong>{{ source(e) }}</strong><small>{{ when(e) }}</small>
              </div>
              <small v-if="e.session_id"
                >{{ e.test ? "Test" : "Session" }} {{ e.profile }} ·
                {{ e.attempts }} / {{ e.max_attempts }} attempts</small
              >
              <p>
                {{
                  e.status !== "completed"
                    ? e.status
                    : e.faces.map(label).join(", ") || "No faces detected"
                }}
              </p>
            </div>
          </button>
        </div>
        <div class="empty" v-if="!visible.length">
          <ScanSearch />
          <h2>
            {{
              search || date
                ? "No matching events"
                : tab === "Review"
                  ? "All caught up"
                  : "No events yet"
            }}
          </h2>
          <p>
            {{
              tab === "Review"
                ? "Unknown faces appear here for review."
                : "Analyze a photo or trigger a camera snapshot."
            }}
          </p>
        </div>
        <div class="row" v-if="tab !== 'Overview' && filtered.length > 12">
          <button :disabled="page === 0" @click="page--">
            <ChevronLeft />Previous</button
          >{{ page + 1 }} / {{ Math.ceil(filtered.length / 12)
          }}<button
            :disabled="(page + 1) * 12 >= filtered.length"
            @click="page++"
          >
            Next<ChevronRight />
          </button>
        </div>
      </template>
      <template v-if="tab === 'People'">
        <div class="grid">
          <button
            class="profile"
            v-for="p in people"
            :key="p.name"
            @click="edit(p)"
          >
            <img :src="portrait(p.refs[0])" alt="" />
            <div>
              <h2>{{ p.name }}</h2>
              <small v-if="p.greeting_name"
                >Greeting · {{ p.greeting_name }}</small
              >
              <p>
                {{ p.refs.length }} reference photo{{
                  p.refs.length === 1 ? "" : "s"
                }}
              </p>
              <b v-for="tag in p.tags" :key="tag">{{ tag }}</b>
            </div>
          </button>
        </div>
        <div class="empty" v-if="!people.length">
          <Users />
          <h2>{{ search ? "No matching people" : "Your gallery is empty" }}</h2>
          <p>Use one or more photos with a single face per person.</p>
        </div>
      </template>
      <template v-if="tab === 'Settings' && display">
        <form class="panel" @submit.prevent="save">
          <h2>Face overlays</h2>
          <p>
            Box colors use the displayed similarity score. They do not change
            who is recognized.
          </p>
          <div class="row" v-for="(key, i) in colors" :key="key">
            <input
              type="color"
              :aria-label="key + ' color'"
              v-model="display[key]"
            /><label>{{
              [
                "Low · at or below",
                "Middle · between limits",
                "High · at or above",
              ][i]
            }}</label
            ><input
              v-if="key !== 'orange'"
              type="number"
              min="0"
              max="100"
              required
              v-model.number="display[key === 'red' ? 'low' : 'high']"
            /><span v-if="key !== 'orange'">%</span>
          </div>
          <p v-if="display.low >= display.high" class="alert">
            Low must be below high.
          </p>
          <button
            class="primary"
            :disabled="busy || display.low >= display.high"
          >
            <Check />Save changes
          </button>
        </form>
        <RecognitionProfiles
          :profiles="state.profiles || []"
          :allowed="state.cameras"
          :cloud="!!state.cloud"
          :events="events"
          :api="api"
          :refresh="refresh"
          @open="openTest"
        />
        <CameraSetup
          :allowed="state.cameras"
          :load="() => api('ui/cameras')"
          @test="
            (id) => {
              camera = id;
              open('scan');
            }
          "
        />
        <section class="panel">
          <div class="row">
            <h2>Event storage</h2>
            <button @click="cleanup" :disabled="busy">
              <RefreshCw />Run cleanup
            </button>
          </div>
          <progress
            :value="state.usage.used"
            :max="state.usage.limit"
            aria-label="Event image usage"
          />
          <div class="row">
            <strong
              >{{ bytes(state.usage.used) }} of
              {{ bytes(state.usage.limit) }}</strong
            ><small>{{ bytes(state.usage.free) }} free on disk</small>
          </div>
          <p v-if="state.usage.used >= state.usage.limit * 0.9" class="alert">
            Near the image limit. New captures may evict older events.
          </p>
          <p>
            {{ state.usage.queued }} pending · {{ state.days }} days maximum.
            Oldest completed or failed events are removed first. References are
            kept separately.
          </p>
          <p v-if="state.usage.next_expiry">
            Next age limit ·
            {{ new Date(state.usage.next_expiry * 1000).toLocaleString() }}
          </p>
          <small
            >Cleanup applies the current limits. Backups and copies in Home
            Assistant are unaffected.</small
          >
        </section>
        <section class="panel">
          <h2>Recognition & storage</h2>
          <p v-if="state.cloud">
            AWS Rekognition · {{ state.cloud.region }} · {{ state.cloud.status
            }}<br />{{ state.cloud.collection }}<br />Only locally detected face
            crops are sent. AWS receives no profile names or tags.
          </p>
          <p v-else>
            Local recognition is active. To use AWS Rekognition, configure the
            AWS credentials and region, then select the aws provider. This
            indexes all saved reference crops in a new private collection.
          </p>
          <p>
            Configured in Home Assistant under Settings → Apps → Voluspa →
            Configuration.
          </p>
          <div
            class="row"
            v-for="(val, key) in {
              Provider: state.cloud ? 'AWS Rekognition' : 'Local SFace',
              'Local detection minimum':
                (100 * state.detection).toFixed(1) + '%',
              'Minimum similarity': (100 * state.threshold).toFixed(1) + '%',
              'Event retention': state.days + ' days',
              'Event image budget': state.storage + ' MiB',
              'Notification pictures': state.notification_images
                ? 'On · 1 hour'
                : 'Off',
              'Allowed cameras': state.cameras.join(', ') || 'None',
            }"
            :key="key"
          >
            {{ key }}<strong>{{ val }}</strong>
          </div>
        </section>
        <section class="panel" v-if="state.cloud">
          <h2>AWS collection</h2>
          <p>
            Rebuild from {{ referenceIds.length }} local reference photos. This
            replaces all AWS face entries, including duplicates and unlinked
            faces. Recognition waits while the rebuild runs.
          </p>
          <p v-if="!referenceIds.length">
            Add a reference photo before rebuilding.
          </p>
          <p v-else-if="!state.cloud.bound && !rebuilding">
            Connect to the configured collection first.
          </p>
          <template v-if="state.cloud.rebuild">
            <div aria-live="polite">
              <p
                class="success"
                v-if="state.cloud.rebuild.phase === 'complete'"
              >
                Last rebuild verified ·
                {{ state.cloud.rebuild.indexed }} indexed ·
                {{ state.cloud.rebuild.removed }} old entries removed
              </p>
              <p
                class="alert"
                v-else-if="state.cloud.rebuild.phase === 'failed'"
              >
                Rebuild failed ·
                {{ state.cloud.rebuild.error?.replaceAll("_", " ") }}. Check the
                sync status before retrying.
              </p>
              <p v-else>
                {{
                  state.cloud.rebuild.phase === "cleaning"
                    ? "Verifying cleanup"
                    : "Rebuilding"
                }}
                · {{ state.cloud.rebuild.indexed }} /
                {{ state.cloud.rebuild.total }}
              </p>
            </div>
          </template>
          <button
            type="button"
            class="primary"
            style="margin-top: 14px"
            :disabled="
              busy ||
              rebuilding ||
              !state.cloud.bound ||
              !referenceIds.length ||
              state.cloud.status === 'syncing'
            "
            @click="previewRebuild"
          >
            <component :is="rebuilding ? LoaderCircle : RefreshCw" />
            {{ rebuilding ? "Rebuilding…" : "Rebuild AWS collection" }}
          </button>
        </section>
      </template>
    </template>
  </main>
  <dialog ref="dialog" @cancel="busy ? $event.preventDefault() : close()">
    <div class="row">
      <h2>
        {{
          modal === "scan"
            ? "Analyze photos"
            : modal === "person"
              ? original
                ? "Edit person"
                : "Add person"
              : modal === "rebuild"
                ? "Rebuild AWS collection?"
                : modal === "batch"
                  ? "Delete selected events?"
                  : modal === "delete-person"
                    ? "Delete profile?"
                    : "Event details"
        }}
      </h2>
      <button aria-label="Close" :disabled="busy" @click="close()">
        <X />
      </button>
    </div>
    <section v-if="modal === 'batch'">
      <p>
        Permanently delete {{ selected.length }} selected events, their photos
        and comparisons? Enrolled references are kept.
      </p>
      <div class="row">
        <button @click="close" :disabled="busy">Cancel</button
        ><button class="danger" :disabled="busy" @click="deleteBatch">
          Delete selected events
        </button>
      </div>
    </section>
    <section v-if="modal === 'delete-person' && deletePlan">
      <p>
        Remove {{ deletePlan.name }} and all reference photos? This cannot be
        undone.
      </p>
      <label class="purge" v-if="deletePlan.ids.length"
        ><input type="checkbox" v-model="purge" />Also delete
        {{ deletePlan.ids.length }} linked events</label
      >
      <p v-if="purge && deletePlan.groups" class="alert">
        {{ deletePlan.groups }} group photos will be deleted in full, including
        other faces.
      </p>
      <p>
        Other events can retain historical names and comparison scores. Backups
        and exported data are unaffected.
      </p>
      <div class="row">
        <button @click="close" :disabled="busy">Cancel</button
        ><button class="danger" :disabled="busy" @click="deletePerson">
          Delete profile{{ purge ? " and events" : "" }}
        </button>
      </div>
    </section>
    <section v-if="modal === 'rebuild' && plan">
      <p>
        Collection <strong>{{ plan.collection }}</strong> ·
        {{ state?.cloud?.region }}
      </p>
      <p>
        Voluspa will upload
        <strong>{{ plan.refs.length }} local face crops</strong> with fresh
        UUIDs and verify them. AWS charges may apply.
      </p>
      <p>
        All previous face entries in this collection will then be permanently
        removed, including duplicates and unlinked faces. Local photos, profiles
        and events stay intact.
      </p>
      <div class="row" style="margin-top: 20px">
        <button :disabled="busy" @click="close()">Cancel</button>
        <button class="primary" :disabled="busy || rebuilding" @click="rebuild">
          Confirm rebuild
        </button>
      </div>
    </section>
    <form v-if="modal === 'scan'" @submit.prevent="analyze">
      <p v-if="camera">
        This saves a snapshot and sends a result to Home Assistant. It can
        trigger automations.
        <template v-if="state?.cloud"
          >Detected face crops will be sent to AWS Rekognition.</template
        >
      </p>
      <label v-if="state?.cameras.length"
        >Source<select v-model="camera">
          <option value="">Upload photo</option>
          <option v-for="cam in state.cameras" :key="cam">{{ cam }}</option>
        </select></label
      >
      <Photos v-if="!camera" v-model="files" :busy="busy" />
      <button class="primary" :disabled="busy || (!camera && !files.length)">
        <Camera />Analyze
      </button>
    </form>
    <form v-if="modal === 'person'" @submit.prevent="savePerson">
      <PersonFields
        v-model:name="name"
        v-model:greeting="greeting"
        v-model:tags="tags"
        :options="options"
      />
      <div class="refs">
        <div v-for="id in person?.refs" :key="id">
          <img :src="portrait(id)" alt="Reference" /><small
            v-if="state?.cloud?.rejected === id"
            class="alert"
            >AWS rejected</small
          ><button
            type="button"
            aria-label="Remove photo"
            @click="
              person?.refs.length === 1
                ? previewDelete()
                : remove('ui/ref/' + id, 'Remove this photo?')
            "
          >
            <X />
          </button>
        </div>
      </div>
      <Photos v-model="files" :busy="busy" reference />
      <div class="row">
        <button
          class="primary"
          :disabled="busy || !name || (!person && !files.length)"
        >
          Save person</button
        ><button
          class="danger"
          type="button"
          v-if="person"
          @click="previewDelete"
        >
          <Trash2 />Delete
        </button>
      </div>
    </form>
    <template v-if="modal === 'detail' && shot">
      <p>
        {{ source(shot) }} ·
        {{ shot.provider === "aws" ? "AWS Rekognition" : "Local SFace" }} ·
        {{ when(shot) }} · {{ shot.duration_ms || 0 }} ms
      </p>
      <p v-if="shot.session_id">
        {{ shot.test ? "Test" : "Session" }} {{ shot.profile }} ·
        {{ shot.attempts }} / {{ shot.max_attempts }} attempts
        <span v-if="shot.selected_attempt">
          · Photo from attempt {{ shot.selected_attempt }}</span
        >
        <span v-if="shot.failed_attempts">
          · {{ shot.failed_attempts }} failed</span
        >
        <span v-if="shot.expired"> · Expired</span>
      </p>
      <div class="frame" v-if="shot.image">
        <img :src="img(shot)" alt="Event snapshot" /><template v-if="overlay">
          <template v-for="(f, i) in shot.faces" :key="i">
            <button
              :style="{ ...box(shot, f), zIndex: i === index ? 2 : 1 }"
              :aria-label="'Face ' + (i + 1) + ' ' + label(f)"
              @click="select(i)"
            ></button>
            <span
              class="score-label"
              :style="{
                ...labelStyle(shot.faces, i, shot.image, true),
                borderColor: color(f),
                zIndex: i === index ? 4 : 3,
              }"
              ><span>{{ i + 1 }}. {{ f.assigned || f.name || "Unknown" }}</span
              >{{ f.confidence === null ? "N/A" : f.confidence + "%" }}</span
            >
          </template>
        </template>
      </div>
      <div class="row">
        <strong>{{
          shot.error ||
          (shot.status === "queued"
            ? "Processing"
            : shot.faces.length +
              (shot.faces.length === 1 ? " face detected" : " faces detected"))
        }}</strong><button v-if="shot.faces.length" @click="overlay = !overlay">
          <component :is="overlay ? EyeOff : Eye" />{{
            overlay ? "Hide" : "Show"
          }}
          boxes
        </button>
      </div>
      <ShadowPreview :messages="messages" v-if="shadow" :shot="shot" />
      <details
        class="delivery"
        v-if="shot.delivery"
        :class="{ retrying: shot.delivery.status === 'retrying' }"
      >
        <summary>
          Home Assistant ·
          {{
            {
              processing: "Waiting for recognition",
              pending: "Sending result",
              retrying: "Retrying delivery",
              delivered: "Result delivered",
              local: "Local only",
            }[shot.delivery.status]
          }}
        </summary>
        <p v-if="shot.delivery.status === 'retrying'">
          Voluspa will retry automatically. A repeated delivery uses the same
          event ID.
          <template v-if="shot.delivery.next_try">
            Next attempt from
            {{ new Date(shot.delivery.next_try * 1000).toLocaleTimeString() }}.
          </template>
          <button
            v-if="
              shot.delivery.next_try &&
              shot.delivery.next_try * 1000 > Date.now()
            "
            :disabled="busy"
            @click="retryDelivery(shot.event_id)"
          >
            Retry delivery now
          </button>
        </p>
        <p v-if="shot.delivery.attempts">
          Delivery attempts · {{ shot.delivery.attempts }}
        </p>
        <p>
          Source <code>{{ shot.source }}</code>
        </p>
        <p>
          Event ID <code>{{ shot.event_id }}</code>
        </p>
        <p>
          Request ID <code>{{ shot.request_id }}</code>
        </p>
        <small
          >Listen for <code>voluspa_result</code> in Developer Tools → Events
          before triggering a snapshot. Delivery confirms receipt by Home
          Assistant, not the outcome of an automation.</small
        >
      </details>
      <div class="faces">
        <button
          v-for="(f, i) in shot.faces"
          :key="i"
          :class="{ active: i === index }"
          @click="select(i)"
        >
          <i :style="{ background: color(f) }" />{{ i + 1 }}. {{ label(f) }}
        </button>
      </div>
      <p v-if="face?.detection_confidence != null">
        Face detection {{ face.detection_confidence }}% · Identity similarity
        {{ face.confidence === null ? "N/A" : face.confidence + "%" }}
      </p>
      <p v-if="face?.name && face.tags">
        At capture · Greeting name {{ face.greeting_name }} ·
        {{ face.tags.length ? "Tags " + face.tags.join(", ") : "No tags" }}
      </p>
      <button
        v-if="face && !face.name && !face.assigned"
        :disabled="busy"
        @click="dismiss"
      >
        <Check />{{ face.dismissed ? "Return to review" : "Mark as visitor" }}
      </button>
      <Comparisons
        v-if="face && state"
        :event-id="shot.event_id"
        :index="index"
        :refs="state.people.flatMap((p) => p.refs)"
      />
      <form v-if="face && pending(face)" @submit.prevent="assign">
        <label
          >Save face {{ index + 1 }} as a reference<select v-model="existing">
            <option value="">New person</option>
            <option v-for="p in state?.people" :key="p.name">
              {{ p.name }}
            </option>
          </select></label
        >
        <PersonFields
          v-if="!existing"
          v-model:name="name"
          v-model:greeting="greeting"
          v-model:tags="tags"
          :options="options"
        />
        <button class="primary" :disabled="busy || (!existing && !name)">
          <UserRound />Save reference
        </button>
      </form>
      <button
        v-if="shot.status !== 'queued'"
        class="danger"
        @click="
          remove(
            'ui/event/' + shot.event_id,
            'Permanently delete this event? Saved references will remain.',
          )
        "
      >
        <Trash2 />Delete event
      </button>
    </template>
    <p v-if="busy"><LoaderCircle /> Working…</p>
    <p class="alert" v-if="error">{{ error }}</p>
  </dialog>
</template>

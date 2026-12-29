<script setup lang="ts">
import Comparisons from "./Comparisons.vue";
import Tags from "./Tags.vue";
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
  name: string | null;
  assigned?: string;
  confidence: number | null;
  box: { x: number; y: number; width: number; height: number };
};
type Shot = {
  provider?: string;
  event_id: string;
  created: number;
  status: string;
  source: string;
  faces: Face[];
  error?: string;
  duration_ms: number;
  image?: { width: number; height: number };
};
type Person = { name: string; tags: string[]; refs: string[] };
type Display = {
  low: number;
  high: number;
  green: string;
  orange: string;
  red: string;
};
type State = {
  events: Shot[];
  people: Person[];
  display: Display;
  cameras: string[];
  days: number;
  storage: number;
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
const pending = (f: Face) => !f.name && !f.assigned;
const events = computed(() => state.value?.events || []);
const unknown = computed(() =>
  events.value.reduce((n, e) => n + e.faces.filter(pending).length, 0),
);
const people = computed(
  () => state.value?.people.filter((p) => matches([p.name, ...p.tags])) || [],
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
      (!date.value ||
        new Date(e.created * 1000).toLocaleDateString("sv-SE") ===
          date.value) &&
      matches([
        source(e),
        e.source,
        ...e.faces.flatMap((f) => {
          let n = f.assigned || f.name || "Unknown";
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
  let d = state.value!.display;
  return f.confidence === null
    ? "#9099a8"
    : f.confidence <= d.low
      ? d.red
      : f.confidence >= d.high
        ? d.green
        : d.orange;
}
function label(f: Face) {
  const score = f.confidence === null ? "N/A" : f.confidence + "%";
  return (
    (f.assigned || f.name || "Unknown") +
    " · " +
    score +
    (f.assigned ? " · Reviewed" : "")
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
watch([search, date], () => (page.value = 0));
function go(t: string) {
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
  tags.value = [...(p?.tags || [])];
  open("person");
}
function select(i: number) {
  index.value = i;
  name.value = existing.value = "";
  tags.value = [];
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
function analyze() {
  run(async () => {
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
    go("Events");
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
      tags: p?.tags || tagList(),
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
      <strong><ScanFace :size="29" /> Voluspa</strong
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
                : 'Search people, tags or cameras'
            " /></label
        ><input
          v-if="tab !== 'People'"
          aria-label="Event date"
          type="date"
          v-model="date"
        />
      </div>
      <template v-if="['Overview', 'Events', 'Review'].includes(tab)">
        <div class="grid">
          <button
            class="card"
            v-for="e in visible"
            :key="e.event_id"
            @click="detail(e)"
          >
            <div class="preview">
              <div class="surface" v-if="e.image" :style="fit(e)">
                <img loading="lazy" :src="img(e) + '?thumb=true'" alt="" />
                <template v-for="(f, i) in e.faces" :key="i">
                  <span class="outline" :style="box(e, f)"></span>
                  <span
                    class="score-label"
                    :style="{
                      left:
                        'clamp(0px, ' +
                        (100 * f.box.x) / e.image.width +
                        '%, max(0px, 100% - 114px))',
                      top:
                        'max(0px, calc(' +
                        (100 * f.box.y) / e.image.height +
                        '% - 21px))',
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
                : "Event details"
        }}
      </h2>
      <button aria-label="Close" :disabled="busy" @click="close()">
        <X />
      </button>
    </div>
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
      <label>Name<input v-model.trim="name" maxlength="80" required /></label
      ><Tags v-model="tags" :options="options" />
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
              remove(
                'ui/ref/' + id,
                person?.refs.length === 1
                  ? 'Delete the last photo and profile?'
                  : 'Remove this photo?',
              )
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
          @click="
            remove(
              'ui/ref/' + person.refs[0] + '?whole=true',
              'Delete this person and all their references? Historical events will remain.',
            )
          "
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
      <div class="frame" v-if="shot.image">
        <img :src="img(shot)" alt="Event snapshot" /><template v-if="overlay"
          ><button
            v-for="(f, i) in shot.faces"
            :key="i"
            :style="box(shot, f)"
            @click="select(i)"
          >
            <span
              :style="{
                borderColor: color(f),
                top: f.box.y / shot.image.height < 0.12 ? '0' : '-24px',
              }"
              >{{ label(f) }}</span
            >
          </button></template
        >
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
        <template v-if="!existing"
          ><label
            >Name<input required maxlength="80" v-model.trim="name" /></label
          ><Tags v-model="tags" :options="options"
        /></template>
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

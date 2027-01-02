// Pure review logic. Never read a current profile, manual assignment or runner-up score.
type Snapshot = {
  source: string;
  session_id?: string;
  profile?: string;
  expired?: boolean;
  test?: boolean;
  status: string;
  provider?: string;
  attempts?: number;
  aws_searches?: number;
  faces: {
    name: string | null;
    greeting_name?: string | null;
    tags?: string[];
    confidence: number | null;
  }[];
};

export function live(s: Snapshot) {
  return (
    !!s.session_id &&
    s.source.startsWith("camera.") &&
    !s.test &&
    (s.status === "completed" || s.status === "failed")
  );
}

export const defaults = {
  welcome: "Willkommen zu Hause, {name}!",
  visitor: "Hallo {name}! Die Familie wurde benachrichtigt.",
};
export function preview(s: Snapshot, messages = defaults) {
  if (!live(s)) return null;
  if (s.expired || s.status !== "completed" || !s.faces.length) {
    return {
      reason: s.expired
        ? "Expired session"
        : s.status === "failed"
          ? "Capture failed"
          : "No face detected",
      openers: [],
      greetings: [],
      notify: false,
    };
  }
  const openers: string[] = [];
  const greetings: string[] = [];
  const seen = new Set<string>();
  for (const f of s.faces) {
    if (!f.name || seen.has(f.name)) continue;
    seen.add(f.name);
    const open = f.tags?.includes("DoorOpen");
    if (open) openers.push(f.name);
    if (f.tags?.includes("Greet")) {
      const name = f.greeting_name?.trim() || f.name;
      const key = open ? "welcome" : "visitor";
      const pattern = messages[key].trim() || defaults[key];
      greetings.push(pattern.replaceAll("{name}", () => name));
    }
  }
  return { reason: "", openers, greetings, notify: true };
}

export function summarize(shots: Snapshot[]) {
  let recognized = 0,
    unknown = 0,
    empty = 0,
    failed = 0,
    attempts = 0,
    searches = 0,
    missing = 0,
    doors = 0,
    greetings = 0;
  for (const s of shots) {
    const plan = preview(s);
    if (!plan) continue;
    if (s.aws_searches != null) searches += s.aws_searches;
    else if (s.provider === "aws") missing++;
    if (s.expired || s.status === "failed") failed++;
    else if (!s.faces.length) empty++;
    else if (s.faces.some((f) => f.name)) {
      recognized++;
      attempts += s.attempts || 0;
      if (plan.openers.length) doors++;
      if (plan.greetings.length) greetings++;
    } else unknown++;
  }
  const withFaces = recognized + unknown;
  return {
    recognized,
    unknown,
    empty,
    failed,
    searches,
    missing,
    doors,
    greetings,
    total: withFaces + empty + failed,
    withFaces,
    rate: withFaces ? Math.round((100 * unknown) / withFaces) + "%" : "—",
    average: recognized ? (attempts / recognized).toFixed(1) : "—",
  };
}

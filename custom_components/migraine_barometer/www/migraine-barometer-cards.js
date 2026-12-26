/*
 * Migraine Barometer Log card and Forecast card for Home Assistant.
 *
 * One card shows one person's whole flow: the big Start button, the
 * follow-ups while an attack is open, and History (edit, add, delete,
 * recent attacks, CSV export).
 *
 * It's part of the Migraine Barometer integration, which serves this file and
 * adds it to every page (card.py). CARD_VERSION is the integration's version.
 *
 * Plain JavaScript, no build step, no third-party code. It talks only to
 * the Home Assistant it runs in: the integration's actions (with
 * return_response where needed) and its websocket commands
 * (migraine_barometer/people, /entry, /subscribe, /forecast).
 * It stores nothing in the browser and never shows coordinates.
 */

const CARD_VERSION = "0.3.0";
const DOMAIN = "migraine_barometer";
const TAG = "migraine-barometer-log-card";
const EDITOR_TAG = "migraine-barometer-log-card-editor";

const OTHER = "__other__";
const FOLLOW_HINT = "Now (follows the clock until you change it)";
const RECENT_COUNT = 10;
// A saved attack with no end time counts as "not closed out" for this
// long after its onset: 72 hours, the longest a migraine attack lasts
// (ICHD-3). After that the main screen goes back to normal.
const UNFINISHED_HOURS = 72;
const CLOCK_SLACK_MS = 5 * 60 * 1000; // a phone's clock can be this far behind Home Assistant's
/** The box a button sits in, for its message: its buttons change once it's done. */
const BOX_OF = {
  "aura-ended": "#aura-box", "no-aura": "#aura-box", "no-aura-undo": "#aura-box",
  "eased-now": "#eased-box", "eased-slept": "#eased-box", conclude: "#conclude-box",
};
const STEP_BOX = { onset: "#onset-box", aura: "#aura-box", end: "#eased-box" };
/** How every success starts. Shown only once Home Assistant has confirmed it. */
const SAVED = "✓ Saved";
const STARTED = `${SAVED}. The log has started.`;

/*
 * The integration's check-ins, Conclude and add_dose. The card looks
 * for each action in hass.services and hides what isn't there yet. The
 * names below are the agreed contract, kept in one place.
 */
const AURA_HELP =
  "All visual aura is gone (no zigzags, shimmering, flashing, blind spots or blurry patches) and your vision is back to normal.";
const EASED_HELP = "The headache is no worse than mild and isn't coming back.";
const CHECK_IN_TITLES = {
  two_hour: "2-hour check-in",
  after_dose: "Check-in after your last dose",
  next_day: "Next-day check-in",
  manual: "Check-in",
};
const PAIN_CHOICES = [["none", "None"], ["mild", "Mild"], ["moderate", "Moderate"], ["severe", "Severe"]];
const FUNCTION_CHOICES = [["normal", "Normal"], ["slowed", "Slowed down"], ["lie_down", "Need to lie down"]];
const BACK_CHOICES = [["yes", "Yes"], ["mostly", "Mostly"], ["not_yet", "Not yet"]];
// end_time_source: "user" (Now or Earlier…), "slept_it_off", or "checkin"
// (set by the integration from a check-in with no more than mild pain).
const EASED_SOURCES = { slept_it_off: "Slept it off", checkin: "From your check-in" };
const ENTITY_GRACE_MS = 20 * 1000; // a missing entity just after a reconnect says "Connecting…" this long
const HOLD_START_MS = 60 * 1000; // never keep the start button off longer than this while loads fail
const MISSING_AFTER_MS = 60 * 1000; // a person still not listed after this, with Home Assistant running, is "can't find"
const MESSAGE_SECONDS = 10; // how long a success shows on a long screen
const CLOSE_MS = 300; // how long a message takes to close its space
const TOUCH_WAIT_MS = 1500; // a message waits this long after a touch to close
const LIST_WAIT_MS = 10 * 1000; // a screen without the list that's open waits at most this long
const PICKER_COUNT = 100;

// The open-attack screen shows these at the top; the rest go under
// "More details".
const QUICK_FIELDS = new Set(["headache_severity", "notes", "end_time"]);

/* ------------------------------------------------------------------ */
/* Labels (English, matching the integration's strings.json)           */
/* ------------------------------------------------------------------ */

const GROUP_LABELS = {
  core: "Times",
  basics: "Basics",
  common_triggers: "Common triggers",
  symptom_detail: "Symptom detail",
  track_menstrual_cycle: "Menstrual cycle",
};

const FIELD_LABELS = {
  aura_side: ["Side of vision affected (aura)", ""],
  headache_severity: ["Severity (0–10)", "0 is none, 10 is the worst."],
  nausea: ["Nausea", ""],
  sleep_hours: ["Sleep the night before", ""],
  last_meal: ["Last meal", "When you last ate before the attack."],
  stress: ["Stress (0–10)", "0 is none, 10 is the worst."],
  notes: ["Notes", "Anything else worth remembering."],
  alcohol: ["Alcohol", "In the day before."],
  bright_light: ["Bright light", "Bright or flickering light."],
  strong_smells: ["Strong smells", ""],
  skipped_caffeine: ["Skipped caffeine", "Less caffeine than usual."],
  screen_time: ["Screen time", "A lot of screen time."],
  dehydration: ["Dehydration", "Not enough to drink."],
  light_sensitivity: ["Light sensitivity", "Light bothered you during the attack."],
  sound_sensitivity: ["Sound sensitivity", "Sound bothered you during the attack."],
  aura_type: ["Aura type", "Pick one or more."],
  headache_location: ["Headache location", "Pick one or more."],
  end_time: ["Headache eased", "Can't be before the onset."],
  cycle_day: ["Cycle day", "Day 1 is the first day of your period."],
  cycle_phase: ["Cycle phase", ""],
};

const OPTION_LABELS = {
  aura_side: { left: "Left", right: "Right", both: "Both sides", none: "No aura" },
  aura_type: {
    visual: "Visual (zigzags, flashes, blind spots)",
    sensory: "Sensory (tingling or numbness)",
    speech: "Speech (trouble finding or saying words)",
  },
  headache_location: {
    left: "Left side",
    right: "Right side",
    forehead: "Forehead",
    temples: "Temples",
    behind_eyes: "Behind the eyes",
    top: "Top of the head",
    back: "Back of the head",
    neck: "Neck",
  },
  cycle_phase: {
    menstrual: "During my period",
    follicular: "After my period (follicular)",
    ovulation: "Around ovulation",
    luteal: "Before my next period (luteal)",
  },
};

const fieldLabel = (key) => FIELD_LABELS[key]?.[0] || key.replace(/_/g, " ");
const fieldHint = (key) => FIELD_LABELS[key]?.[1] || "";
const optionLabel = (key, option) => OPTION_LABELS[key]?.[option] || option.replace(/_/g, " ");

/* ------------------------------------------------------------------ */
/* Small helpers                                                       */
/* ------------------------------------------------------------------ */

const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

const pad = (n) => String(n).padStart(2, "0");

/** The time zone the user sees times in (their profile setting). */
function timeZoneOf(hass) {
  const zone = hass?.locale?.time_zone;
  if (zone === "server" && hass?.config?.time_zone) return hass.config.time_zone;
  return undefined; // the browser's own zone
}

function partsIn(date, tz) {
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
  const out = {};
  for (const part of fmt.formatToParts(date)) out[part.type] = part.value;
  return {
    y: Number(out.year),
    m: Number(out.month),
    d: Number(out.day),
    h: Number(out.hour) % 24,
    mi: Number(out.minute),
  };
}

/** A Date as the value of an <input type="datetime-local"> in a zone. */
function toInput(date, tz) {
  if (!date) return "";
  const p = partsIn(date, tz);
  return `${p.y}-${pad(p.m)}-${pad(p.d)}T${pad(p.h)}:${pad(p.mi)}`;
}

/** An <input type="datetime-local"> value, read as wall time in a zone. */
function fromInput(value, tz) {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(value || "");
  if (!match) return null;
  const [y, m, d, h, mi] = match.slice(1).map(Number);
  const wall = Date.UTC(y, m - 1, d, h, mi);
  let guess = wall;
  for (let i = 0; i < 2; i += 1) {
    const p = partsIn(new Date(guess), tz);
    const shown = Date.UTC(p.y, p.m - 1, p.d, p.h, p.mi);
    guess += wall - shown;
  }
  return new Date(guess);
}

function parseTime(value) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * 12- or 24-hour clock, from the user's profile (hass.locale.time_format):
 * "12", "24", "system" (the browser's own choice) or "language" (the
 * language's usual clock: undefined lets Intl pick it).
 */
function hour12(hass) {
  const format = hass?.locale?.time_format;
  if (format === "12") return true;
  if (format === "24") return false;
  if (format === "system") {
    return new Intl.DateTimeFormat(undefined, { hour: "numeric" }).resolvedOptions().hour12;
  }
  return undefined;
}

function fmtTime(hass, date) {
  if (!date) return "";
  return new Intl.DateTimeFormat(hass?.locale?.language || undefined, {
    timeZone: timeZoneOf(hass),
    hour: "numeric",
    minute: "2-digit",
    hour12: hour12(hass),
  }).format(date);
}

function fmtDay(hass, date) {
  if (!date) return "";
  const tz = timeZoneOf(hass);
  return new Intl.DateTimeFormat(hass?.locale?.language || undefined, {
    timeZone: tz,
    weekday: "short",
    day: "numeric",
    month: "short",
    year: partsIn(date, tz).y === partsIn(new Date(), tz).y ? undefined : "numeric",
  }).format(date);
}

const fmtDayTime = (hass, date) => (date ? `${fmtDay(hass, date)}, ${fmtTime(hass, date)}` : "");

/**
 * An entry's summary with times in the user's own format, built from the
 * full entry (the integration's summary text always uses 24-hour times).
 * Same parts as the integration's: severity, medications, aura end.
 */
function entrySummary(hass, entry) {
  const parts = [];
  const severity = entry?.fields?.headache_severity;
  if (severity !== undefined && severity !== null) parts.push(`Severity ${severity}/10`);
  const meds = entry?.medications || [];
  if (meds.length) {
    parts.push(`Medication: ${meds.map((m) => `${m.name} ${fmtTime(hass, parseTime(m.time))}`).join(", ")}`);
  }
  const aura = parseTime(entry?.aura_end);
  if (aura) parts.push(`Aura ended ${fmtTime(hass, aura)}`);
  if (!parts.length) parts.push("No severity or medication recorded");
  return parts.join("; ");
}

/**
 * The integration's summary text (list_entries has no times of its own)
 * with each 24-hour "HH:MM" shown in the user's format. Those times are
 * in Home Assistant's time zone, on or just before the onset's day.
 */
function localizeSummary(hass, text, onsetIso) {
  const clean = cleanSummary(text);
  const onset = parseTime(onsetIso);
  if (!onset) return clean;
  const haZone = hass?.config?.time_zone || undefined;
  const day = toInput(onset, haZone).slice(0, 10);
  return clean.replace(/\b([01]\d|2[0-3]):([0-5]\d)\b/g, (all, h, m) => {
    const when = fromInput(`${day}T${h}:${m}`, haZone);
    return when ? fmtTime(hass, when) : all;
  });
}

function errorText(err) {
  if (!err) return "Something went wrong.";
  if (typeof err === "string") return err;
  if (err === 3 || err.code === 3 || err.error?.code === 3) return "Lost the connection to Home Assistant. Try again in a moment.";
  if (err.translation_key === "entry_not_found") return "That log was deleted somewhere else, so this wasn't saved.";
  return err.message || err.error?.message || "Something went wrong.";
}

/** A check-in's kind, from the contract's name or a near spelling of it. */
function checkInKind(kind) {
  const k = String(kind || "").toLowerCase().replace(/[^a-z0-9]+/g, "_");
  if (k === "2h" || k === "2_hour" || k === "two_hours") return "two_hour";
  if (k === "last_dose" || k === "after_last_dose" || k === "dose") return "after_dose";
  return CHECK_IN_TITLES[k] ? k : "manual";
}

const choiceLabel = (choices, value) => choices.find(([v]) => v === value)?.[1] || "";

/** "45 min" or "2 h 30 min" after the onset, for a check-in's timeline row. */
function sinceOnset(onset, time) {
  if (!onset || !time) return "";
  const minutes = Math.max(0, Math.round((time - onset) / 60000));
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** One past check-in, as a short line: "2 h · Mild · Slowed down". */
function checkInLine(checkIn, onset) {
  const kind = checkInKind(checkIn.kind);
  const time = parseTime(checkIn.time ?? checkIn.at ?? checkIn.answered_at);
  const when = kind === "next_day" ? "Next day" : sinceOnset(onset, time) || "Check-in";
  const parts = [when, choiceLabel(PAIN_CHOICES, checkIn.pain), choiceLabel(FUNCTION_CHOICES, checkIn.function)];
  const back = choiceLabel(BACK_CHOICES, checkIn.back_to_normal);
  if (back) parts.push(`Back to normal: ${back}`);
  return parts.filter(Boolean).join(" · ");
}

/** How the headache-eased time was set (now, earlier, slept_off, check_in). */
function easedSource(entry) {
  const source = String(entry?.end_time_source ?? entry?.fields?.end_time_source ?? "");
  return source.startsWith("check") ? "checkin" : source;
}

/** "just now", "25 min ago", "2 h 5 min ago": how long since a dose. */
function agoText(time, now) {
  const minutes = Math.floor((now - time) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} h ${rest} min ago` : `${hours} h ago`;
}

/** Whether an onset is recent enough for its attack to count as not closed out. */
function unfinishedOnset(onsetIso, now) {
  const onset = parseTime(onsetIso);
  if (!onset) return false;
  const age = now - onset;
  return age > -CLOCK_SLACK_MS && age < UNFINISHED_HOURS * 3600 * 1000;
}

/** The summary without the trailing "In progress" the integration adds. */
const cleanSummary = (text) =>
  String(text || "")
    .replace(/;?\s*In progress$/, "")
    .trim();

const isEmpty = (value) =>
  value === undefined || value === null || value === "" || (Array.isArray(value) && value.length === 0);

const sameValue = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

/** A selector that finds the same control again after a re-render. */
function focusSelector(el) {
  if (!el || el.tagName === "DIALOG") return null;
  if (el.id) return `#${CSS.escape(el.id)}`;
  const d = el.dataset || {};
  if (!d.action) return null;
  return ["action", "step", "index", "scope", "key"]
    .filter((name) => d[name] !== undefined)
    .map((name) => `[data-${name}="${CSS.escape(d[name])}"]`)
    .join("");
}

/** On a phone or tablet, a list (select) that's given the focus can open its picker again. */
function opensPicker(el) {
  return el?.tagName === "SELECT" && Boolean(window.matchMedia?.("(pointer: coarse)")?.matches);
}

/**
 * The edit_entry data for History's draft: changed values are sent, and
 * emptied ones go in "clear". Returns {data} or {error} (a message).
 */
function buildEditRequest(entryId, draft) {
  const data = { entry_id: entryId };
  const clear = [];
  if (draft.onset) data.onset = draft.onset;
  if (draft.aura_end === null) clear.push("aura_end");
  else if (draft.aura_end) data.aura_end = draft.aura_end;
  if (draft.medications !== undefined) {
    const nameless = draft.medications.findIndex((m) => !String(m.name || "").trim());
    if (nameless >= 0) {
      return { error: "Give each medication a name, or remove it.", field: `hm-name-${nameless}` };
    }
    if (draft.medications.length === 0) clear.push("medications");
    else {
      data.medications = draft.medications.map((m) => {
        const item = { name: m.name.trim() };
        if (m.time) item.time = m.time;
        return item;
      });
    }
  }
  for (const [key, value] of Object.entries(draft.fields || {})) {
    if (value === null) clear.push(key);
    else data[key] = value;
  }
  if (clear.length) data.clear = clear;
  return { data };
}

/* ------------------------------------------------------------------ */
/* Finding the person                                                  */
/* ------------------------------------------------------------------ */

/** People of this integration, from the registries every user's browser has. */
function listPeople(hass) {
  const people = [];
  for (const entry of Object.values(hass?.entities || {})) {
    if (entry.platform !== DOMAIN || entry.translation_key !== "attack_in_progress") continue;
    const device = hass.devices?.[entry.device_id];
    people.push({
      entity_id: entry.entity_id,
      device_id: entry.device_id,
      name: device?.name_by_user || device?.name || entry.entity_id,
    });
  }
  return people.sort((a, b) => a.name.localeCompare(b.name));
}

/** The person's own entities by translation key, from their device. */
function personEntities(hass, attackEntity) {
  const start = hass?.entities?.[attackEntity];
  if (!start || start.platform !== DOMAIN || !start.device_id) return null;
  const byKey = {};
  for (const entry of Object.values(hass.entities)) {
    if (entry.device_id === start.device_id && entry.platform === DOMAIN && entry.translation_key) {
      byKey[entry.translation_key] = entry.entity_id;
    }
  }
  const device = hass.devices?.[start.device_id];
  return {
    deviceId: start.device_id,
    name: device?.name_by_user || device?.name || "",
    byKey,
  };
}

/* ------------------------------------------------------------------ */
/* Styles                                                              */
/* ------------------------------------------------------------------ */

const STYLES = `
:host {
  --mb-text: var(--primary-text-color);
  --mb-muted: var(--secondary-text-color);
  --mb-accent: var(--primary-color);
  --mb-on-accent: var(--text-primary-color, #fff);
  --mb-start: var(--primary-color);
  --mb-on-start: var(--text-primary-color, #fff);
  --mb-surface: var(--secondary-background-color, rgba(127,127,127,0.12));
  --mb-field: var(--card-background-color, transparent);
  --mb-line: var(--divider-color, rgba(127,127,127,0.3));
  --mb-error: var(--error-color, #db4437);
  --mb-ready: var(--warning-color, #F2A93B);
  --mb-on-ready: #1b1b1b;
  --mb-progress: #F2A93B;
  --mb-on-progress: #1A1300;
  --mb-radius: var(--ha-card-border-radius, 12px);
  /* Send's outline: one green with at least 3:1 against the card in light
     (#fff, 3.41:1), dark (#1c1c1c, 5.0:1) and Calm (#1F3A5F, 3.37:1). */
  --mb-go: #3A9D5D;
  /* Behind white button text: the theme's primary, darkened so 16 px
     text reaches 4.5:1 (HA blue #009ac7 3.26:1 -> about 5.7:1). */
  --mb-accent-fill: color-mix(in srgb, var(--mb-accent) 72%, black);
  /* Amber lines and outlines (never fills): the theme's warning color;
     darker in light mode, where #ffa600 is 1.96:1 on white (-> 4.4:1). */
  --mb-mark: var(--mb-ready);
  /* Red as text: lighter in dark mode, darker in light, for 4.5:1. */
  --mb-error-text: color-mix(in srgb, var(--mb-error) 80%, white);
  /* Edges of text boxes and drop-downs: 3:1 or better (the divider
     color is about 1.3:1). */
  --mb-edge: var(--mb-muted);
  display: block;
}
:host([light]:not([calm])) {
  --mb-mark: color-mix(in srgb, var(--mb-ready) 65%, black);
  --mb-error-text: color-mix(in srgb, var(--mb-error) 85%, black);
}
:host([calm]) {
  --mb-accent-fill: var(--mb-accent);
  --mb-error-text: var(--mb-error);
  --mb-text: #E6EEF7;
  --mb-muted: #B4C6DB;
  --mb-accent: #8FB6E0;
  --mb-on-accent: #10233B;
  --mb-start: #F2A93B;
  --mb-on-start: #1A1300;
  --mb-surface: #2A4A73;
  --mb-field: #183150;
  --mb-line: #6B8DBA;
  --mb-error: #F4A6A0;
  --mb-ready: #F2A93B;
  --mb-on-ready: #1A1300;
}
ha-card {
  padding: 16px;
  color: var(--mb-text);
  font-size: 16px;
  line-height: 1.45;
}
:host([calm]) ha-card { background: #1F3A5F; color-scheme: dark; }
* { box-sizing: border-box; }
h2:focus { outline: none; }
h2:focus-visible { outline: 3px solid var(--mb-accent); outline-offset: 2px; }
h2, h3 { margin: 0 0 8px; line-height: 1.25; font-weight: 600; }
h2 { font-size: 24px; }
h3 { font-size: 18px; margin-top: 4px; }
p { margin: 0 0 8px; }
code { font-size: 15px; }
.muted { color: var(--mb-muted); }
.stack { display: flex; flex-direction: column; gap: 12px; }
.row { display: flex; gap: 12px; flex-wrap: wrap; }
.row > * { flex: 1 1 140px; }
section { display: flex; flex-direction: column; gap: 14px; padding: 14px 0; border-top: 1px solid var(--mb-line); }
section:first-of-type { border-top: 0; padding-top: 0; }

button, .button {
  font: inherit;
  font-size: 16px;
  font-weight: 600;
  min-height: 48px;
  padding: 10px 16px;
  border-radius: var(--mb-radius);
  border: 1px solid var(--mb-line);
  background: var(--mb-surface);
  color: var(--mb-text);
  cursor: pointer;
  text-align: center;
  text-decoration: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
button.primary, .button.primary { background: var(--mb-accent-fill); color: var(--mb-on-accent); border-color: transparent; }
/* Send: a green outline, not filled, so it doesn't look like a picked answer.
   The inner shadow makes the line 2px without changing the button's size. */
button.go { background: transparent; border-color: var(--mb-go); box-shadow: inset 0 0 0 1px var(--mb-go); }
button.danger { color: var(--mb-error-text); border-color: var(--mb-error); background: transparent; }
button.quiet { background: transparent; }
button.block { width: 100%; }
.conclude-offer { display: flex; flex-direction: column; gap: 8px; padding-top: 4px; }
.conclude-offer p { margin: 0; }
button.small { min-height: 44px; padding: 6px 12px; font-weight: 500; flex: 0 0 auto; }
button:disabled, [aria-disabled="true"] { opacity: 0.5; cursor: default; }
:focus-visible { outline: 3px solid var(--mb-accent); outline-offset: 2px; }
.start {
  width: 100%;
  min-height: 220px;
  flex-direction: column;
  font-size: 26px;
  background: var(--mb-start);
  color: var(--mb-on-start);
  border: 0;
  border-radius: calc(var(--mb-radius) * 1.5);
}
.start svg { width: 88px; height: 88px; }
.checkin { border: 2px solid var(--mb-mark); border-radius: var(--mb-radius); padding: 14px 10px; }
section.checkin:first-of-type { padding-top: 14px; border-top: 2px solid var(--mb-mark); }
/* The check-in's few short answers: one even row for each question. Where the
   card is too narrow for the words, four become two by two and three stack. */
.checkin { container-type: inline-size; }
.even { display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 4px; }
.even .chip { display: flex; }
.even .chip span { flex: 1; min-width: 0; min-height: 56px; padding: 4px 2px; font-size: 15px; line-height: 1.2; border-radius: var(--mb-radius); }
/* "Moderate" is about 65px wide: four need 295px. */
@container (max-width: 295px) { .even:not(.three) { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@container (max-width: 250px) { .even.three { grid-template-columns: minmax(0, 1fr); } }
.badge {
  display: inline-block; padding: 2px 10px; border-radius: 999px;
  background: var(--mb-progress); color: var(--mb-on-progress); font-weight: 600;
}
.ready { background: var(--mb-ready); color: var(--mb-on-ready); border-color: transparent; }

label, .field, fieldset > legend { font-weight: 600; }
label, .field { display: flex; flex-direction: column; gap: 6px; }
.hint { font-weight: 400; font-size: 15px; color: var(--mb-muted); }
input, select, textarea {
  font: inherit;
  font-size: 16px;
  min-height: 48px;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid var(--mb-edge);
  background: var(--mb-field);
  color: var(--mb-text);
  width: 100%;
}
input[type="range"] { padding: 0; border: 0; background: transparent; accent-color: var(--mb-accent); }
textarea { min-height: 96px; resize: vertical; }
.with-clear { display: flex; gap: 8px; align-items: center; }
.with-clear > input { flex: 1 1 auto; min-width: 0; }
.unit { display: flex; gap: 8px; align-items: center; }
.unit > input { flex: 1 1 auto; }
.severity { display: flex; align-items: center; gap: 12px; }
.severity output { min-width: 4.2em; font-size: 20px; font-weight: 700; text-align: right; }
/* "Not set": a plain track with no handle, so it can't be read as 0. */
input[type="range"].unset { -webkit-appearance: none; appearance: none; min-height: 44px; cursor: pointer;
  background: linear-gradient(var(--mb-edge), var(--mb-edge)) center / 100% 4px no-repeat; }
input[type="range"].unset::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 0; height: 0; border: 0; }
input[type="range"].unset::-moz-range-thumb { width: 0; height: 0; border: 0; background: transparent; }
input[type="range"].unset:focus-visible { outline: 3px solid var(--mb-accent); outline-offset: 2px; }

fieldset { border: 0; margin: 0; padding: 0; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; }
.chip { position: relative; display: inline-flex; flex-direction: row; font-weight: 500; }
.chip input { position: absolute; opacity: 0; width: 100%; height: 100%; margin: 0; min-height: 0; cursor: pointer; }
.chip span {
  display: inline-flex; align-items: center; justify-content: center; text-align: center; min-height: 44px; padding: 8px 14px;
  border-radius: 999px; border: 1px solid var(--mb-line); background: var(--mb-surface);
}
/* Picked: the fill, and an outline in the text color for anyone who can't
   tell the fills apart. Same weight and border width, so nothing moves. */
.chip input:checked + span { background: var(--mb-accent-fill); color: var(--mb-on-accent); border-color: var(--mb-text); }
/* High-contrast modes drop our colors, so use the system's own for "picked". */
@media (forced-colors: active) {
  .chip input:checked + span { forced-color-adjust: none; background: Highlight; color: HighlightText; }
}
.chip input:focus-visible + span { outline: 3px solid var(--mb-accent); outline-offset: 2px; }

details { border: 1px solid var(--mb-line); border-radius: var(--mb-radius); padding: 0 12px; }
details[open] { padding-bottom: 12px; }
summary { min-height: 48px; display: flex; align-items: center; gap: 10px; cursor: pointer; font-weight: 600; font-size: 17px; list-style: none; }
summary::-webkit-details-marker { display: none; }
/* An arrow that turns when open, so it reads as something to expand. */
summary::before { content: ""; flex: none; width: 8px; height: 8px; margin: 0 4px 0 2px; border-right: 2px solid currentColor; border-bottom: 2px solid currentColor; transform: rotate(-45deg); transition: transform 0.15s ease; }
details[open] > summary::before { transform: rotate(45deg); }
@media (prefers-reduced-motion: reduce) { summary::before { transition: none; } }
details > .stack { margin-top: 4px; }

.step { border: 1px solid var(--mb-line); border-radius: var(--mb-radius); padding: 12px; display: flex; flex-direction: column; gap: 10px; }
.step.done .hint { color: var(--mb-text); }
.step-head { display: flex; gap: 12px; align-items: center; font-size: 17px; }
.mark {
  flex: 0 0 auto; width: 34px; height: 34px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  border: 2px solid currentColor; font-weight: 700;
}
.step.done .mark { background: var(--mb-accent-fill); color: var(--mb-on-accent); border-color: transparent; }
label.inline { flex-direction: row; align-items: center; gap: 12px; font-weight: 500; min-height: 44px; }
label.inline input[type="checkbox"] { width: 26px; height: 26px; min-height: 0; flex: 0 0 auto; accent-color: var(--mb-accent); }
.status { padding: 12px; border-radius: var(--mb-radius); background: var(--mb-surface); }
/* In the flow next to the control that caused it: it never covers one. */
/* A success has an amber outline, on every screen. */
.unsure:not(:empty) { margin-bottom: 12px; padding: 10px 12px; border: 1px solid var(--mb-line); border-left: 8px solid var(--mb-accent); border-radius: var(--mb-radius); display: flex; flex-direction: column; gap: 8px; }
.message {
  padding: 12px; border-radius: var(--mb-radius); border: 2px solid var(--mb-mark);
  background: var(--mb-field);
}
:host(:not([calm])) .message { background: var(--card-background-color, #fff); }
/* An error differs by more than color: a thick left edge, a warning
   sign and bold text. The sign is decoration (the live region says it). */
.message.error { border-color: var(--mb-error); border-left-width: 8px; color: var(--mb-error-text); font-weight: 600; }
.message.error::before { content: "⚠\\FE0E  "; content: "⚠\\FE0E  " / ""; }
/* A question's own "Saved" sits beside its name, so answering the next one
   doesn't move under the finger. */
.message.saved { display: inline-block; margin-left: 10px; padding: 0; border: 0; background: none; font-size: 15px; font-weight: 600; white-space: nowrap; }
.big { font-size: 22px; font-weight: 700; }
ul.recent { list-style: none; margin: 0; padding: 0; }
ul.recent li { padding: 8px 0; border-top: 1px solid var(--mb-line); }
ul.recent li:first-child { border-top: 0; }
.med-row { display: flex; flex-direction: column; gap: 8px; padding: 10px; border: 1px solid var(--mb-line); border-radius: 8px; }
.nav { display: flex; align-items: center; gap: 8px; }
.nav h2 { margin: 0; }

dialog {
  border: 1px solid var(--mb-line);
  border-radius: var(--mb-radius);
  background: var(--card-background-color, #fff);
  color: var(--primary-text-color);
  max-width: min(92vw, 420px);
  padding: 20px;
  font-size: 16px;
}
:host([calm]) dialog { background: #1F3A5F; color: var(--mb-text); }
dialog::backdrop { background: rgba(0, 0, 0, 0.5); }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
`;

// A simple head-and-spark mark, drawn for this card (no icon font needed).
const HEAD_ICON = `<svg viewBox="0 0 64 64" aria-hidden="true" focusable="false">
<path d="M34 8c-12 0-21 9-21 20 0 6 2 10 5 13v15h18v-7h6c3 0 5-2 5-5v-6l5-2-5-9c0-11-6-19-13-19z" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linejoin="round"/>
<path d="M33 18l-6 12h7l-4 11 10-15h-7l4-8z" fill="currentColor"/>
</svg>`;

const emptyCheckIn = () => ({ pain: "", function: "", back: "", note: "" });

const emptyMed = () => ({ choice: "", other: "", time: null, follow: true, remember: true });

/**
 * What Log cards were showing when Home Assistant took them off the page.
 * When the connection comes back, Home Assistant builds every card again:
 * the new one carries on from here, so nothing typed is lost. In memory
 * only (never browser storage), and only for a moment.
 */
const LOG_HANDOVER = [];
const LOG_HANDOVER_MS = 10 * 1000;

/* --- Saves, and what to do when one gets no answer ------------------- */

/** Actions that only read. Every other one is a save (see _save). */
const READS = new Set(["list_entries", "export_csv"]);
/** Saves that add something: saved twice, it's there twice. */
const ADDS = new Set(["medication", "add_dose", "check_in", "add_entry"]);
/** Saves that go to the open attack, and to the one in progress (open or saved). */
const TO_OPEN = new Set(["medication", "update", "aura_ended", "save", "discard"]);
const TO_CURRENT = new Set(["conclude", "check_in", "add_dose"]);
/** The answers that mean Home Assistant looked at a save and turned it down. */
const REFUSED = new Set(["service_validation_error", "invalid_format", "unauthorized", "not_found"]);

const REPLY_MS = 5 * 1000; // no reply for this long: send it again
const HOLD_MS = 12 * 1000; // the buttons are never off for longer than this
const GIVE_UP_MS = 3 * 60 * 1000; // after this, only send it again if the person says so

/**
 * Saves not confirmed yet, by person. For the whole page, so one isn't
 * forgotten when the card is replaced. In memory only.
 */
const UNSURE = new Map();

/** A new ID for each save. Not randomUUID: that needs https. */
const newRequestId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

/** An error the card asks about (a dialog) instead of showing. */
const asking = (dialog) => Object.assign(new Error(dialog.text), { ask: dialog });
/** No answer. unsent: it certainly never left. */
const lost = (unsent = false) => Object.assign(new Error("Lost the connection to Home Assistant."), { lost: true, unsent });

/** What a save is called in a message. */
function saveLabel(hass, service, data, at) {
  const time = fmtTime(hass, data.time ? parseTime(data.time) : at);
  const words = { medication: `${data.name} (${time})`, add_dose: `${data.name} (${time})`, check_in: `the check-in (${time})`, start: "the new log", add_entry: "the past attack" };
  return words[service] || "that change";
}

/** What History's draft would overwrite that changed since it was begun. */
function draftClashes(base, now, draft) {
  const differ = (a, b) => !sameValue(isEmpty(a) ? null : a, isEmpty(b) ? null : b);
  const time = (v) => parseTime(v)?.getTime() ?? null;
  const meds = (list) => JSON.stringify((list || []).map((m) => [m.name, time(m.time)]));
  const names = [];
  if (draft.onset !== undefined && time(base?.onset) !== time(now?.onset) && time(draft.onset) !== time(now?.onset)) names.push("Onset");
  if (draft.aura_end !== undefined && time(base?.aura_end) !== time(now?.aura_end) && time(draft.aura_end) !== time(now?.aura_end)) names.push("Aura ended");
  if (draft.medications !== undefined && meds(base?.medications) !== meds(now?.medications) && meds(draft.medications) !== meds(now?.medications)) names.push("Medications");
  for (const [key, value] of Object.entries(draft.fields || {})) {
    const stored = now?.fields?.[key];
    if (differ(base?.fields?.[key], stored) && differ(value, stored)) names.push(fieldLabel(key));
  }
  return names;
}

const emptyHistory = () => ({
  loaded: false,
  loading: null,
  again: false,
  entries: [],
  picked: null,
  userPicked: false,
  full: null,
  base: null, // the entry as it was stored when the draft was begun
  draft: { fields: {} },
  pastOnset: "",
  export: null,
});

/* ------------------------------------------------------------------ */
/* The card                                                            */
/* ------------------------------------------------------------------ */

class MigraineBarometerCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._view = "main"; // "main" or "history"
    this._busy = false;
    this._message = null; // {text, error, anchor, focus, reveal, announce, main}
    this._touch = { down: false, at: 0 }; // a finger or button on the card, and when
    this._anchor = null; // a selector for the control the user last used
    this._signature = "";
    // null: not asked yet; "checking"; "unknown" (asked, no answer yet:
    // Home Assistant may be starting); true; false (an older integration,
    // still asked again now and then).
    this._api = null;
    this._apiTry = 0; // failed attempts in a row, for the back-off
    this._apiTimer = null;
    this._subRetryAt = 0; // no new subscribe attempt before this (ms)
    this._subTry = 0;
    this._onReady = () => this._onReconnect();
    this._missingSince = 0; // when Home Assistant was running but the person wasn't listed (ms)
    this._loadTry = 0; // failed or doubtful loads of the log in progress, for the back-off
    this._loadTimer = null;
    this._person = null; // this person, from migraine_barometer/people
    this._openEntry = null; // the open entry in full
    this._med = { choice: "", other: "", time: null, follow: true, remember: true };
    this._stepEdit = null; // "aura" or "end" while its time is being set
    this._stepValue = "";
    this._typing = {}; // what's being typed in a text or number box, by element id
    this._typedFrom = {}; // for those: {entry, value}, the attack and what was stored when typing began
    this._focusKey = null; // a selector for the control that has the focus
    this._focusBox = null; // that control
    this._restored = null; // set while text carried over a reconnect waits to be checked
    this._heir = null; // the card that carried on from this one
    this._settling = false; // just taken over, and not painted yet
    this._openSections = new Set(); // which <details> are open
    this._history = emptyHistory();
    this._unfinished = null; // the newest saved attack, in full, if it has no end time
    this._unfinishedLoading = false;
    this._unfinishedAgain = false;
    // {id, entry, from}: the saved attack on the attack screen. from: "main"
    // (the one in progress, see _showCurrent) or "history" (an older one).
    this._finish = null;
    this._shownId = null; // the attack the attack screen last showed
    this._newest = null; // the newest saved attack as listed, for Reopen
    this._newestStale = true;
    this._endKnown = new Map(); // entry ID -> whether its log is concluded
    this._checkIn = emptyCheckIn(); // the check-in being answered (memory only)
    this._checkInManual = false; // "Check in now" was tapped
    this._dialog = null;
    this._picking = null; // the list (select) in use: its picker may be open
    this._pickTimer = null; // a screen without that list is waiting…
    this._pickSince = 0; // …since then
    this._owed = false; // draw again once that list is left
    this._unsub = null;
    this._subFor = null;
    this._tick = null;
    this._onClick = this._onClick.bind(this);
    this._onPointer = this._onPointer.bind(this);
    this._onChange = this._onChange.bind(this);
    this._onInput = this._onInput.bind(this);
    this._onKey = this._onKey.bind(this);
    this._onToggle = this._onToggle.bind(this);
    this._onFocusIn = this._onFocusIn.bind(this);
    this._onFocusOut = this._onFocusOut.bind(this);
  }

  /* --- Home Assistant hooks ------------------------------------------ */

  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("Invalid configuration");
    if (config.person != null && typeof config.person !== "string") {
      throw new Error("person must be the person's Attack in progress entity");
    }
    const changed = this._config?.person !== config.person;
    this._config = { ...config };
    if (this._config.calm) this.setAttribute("calm", "");
    else this.removeAttribute("calm");
    if (changed) {
      this._person = null;
      this._openEntry = null;
      this._lastOpenId = undefined;
      this._typing = {};
      this._history = emptyHistory();
      this._unfinished = null;
      this._finish = null;
      this._newest = null;
      this._newestStale = true;
      this._endKnown = new Map();
      if (this._view === "finish") this._view = "main";
      this._unsubscribe();
      if (this._api === true) this._refreshPerson().then(() => this._render());
    }
    this._signature = "";
    this._update();
  }

  set hass(hass) {
    const had = this._hass;
    const oldConnection = this._hass?.connection;
    this._hass = hass;
    markLight(this, hass);
    if (oldConnection !== hass?.connection) {
      oldConnection?.removeEventListener?.("ready", this._onReady);
      if (this.isConnected) hass?.connection?.addEventListener?.("ready", this._onReady);
    }
    if (this._api === null) this._detectApi();
    if (!had && this.isConnected && this._takeOver()) return;
    this._update();
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, rows: "auto", min_columns: 6 };
  }

  static getConfigElement() {
    return document.createElement(EDITOR_TAG);
  }

  /**
   * A new card's person: the first in the integration's own order (people
   * in the order they were added), else the first by name.
   */
  static async getStubConfig(hass) {
    try {
      const result = await hass.callWS({ type: `${DOMAIN}/people` });
      const first = (result?.people || []).find((p) => p.attack_entity);
      if (first) return { person: first.attack_entity };
    } catch (_err) {
      /* an older integration */
    }
    const first = listPeople(hass)[0];
    return { person: first ? first.entity_id : "" };
  }

  connectedCallback() {
    if (!this._busy) this._heir = null;
    this.shadowRoot.addEventListener("click", this._onClick);
    this.shadowRoot.addEventListener("change", this._onChange);
    this.shadowRoot.addEventListener("input", this._onInput);
    this.shadowRoot.addEventListener("keydown", this._onKey);
    this.shadowRoot.addEventListener("toggle", this._onToggle, true);
    this.shadowRoot.addEventListener("focusin", this._onFocusIn);
    this.shadowRoot.addEventListener("focusout", this._onFocusOut);
    for (const type of ["pointerdown", "pointerup", "pointercancel"]) this.shadowRoot.addEventListener(type, this._onPointer);
    this._tick = window.setInterval(() => this._onTick(), 15000);
    this._hass?.connection?.addEventListener?.("ready", this._onReady);
    this._signature = "";
    if (!this._takeOver()) this._update();
  }

  /** Which handover is this card's: the same settings and the same user. */
  _handoverKey() {
    return JSON.stringify([this._config, this._hass?.user?.id ?? null]);
  }

  /** Leave what's typed and open for the card that may replace this one. */
  _handOver() {
    // Also while the integration isn't answering: in a restart Home Assistant
    // replaces the card more than once before it does.
    if (!this._config || !this._hass || !this._person || this._api === false) return;
    const now = Date.now();
    for (let i = LOG_HANDOVER.length - 1; i >= 0; i -= 1) if (now - LOG_HANDOVER[i].at > LOG_HANDOVER_MS) LOG_HANDOVER.splice(i, 1);
    // The box itself, not one looked up now: leaving the page saves a text
    // box, and that has already drawn a new one with the caret at 0.
    const box = this._focusKey ? this._focusBox : null;
    let caret = null;
    try {
      if (typeof box?.selectionStart === "number") caret = [box.selectionStart, box.selectionEnd];
    } catch (_err) {
      caret = null;
    }
    LOG_HANDOVER.push({ key: this._handoverKey(), at: now, from: this, focus: this._focusKey, caret });
  }

  /**
   * Back on the page: carry on from the card this one replaces (or from
   * this very card, if it was only moved). True if there was one.
   */
  _takeOver() {
    if (!this._config || !this._hass) return false;
    const key = this._handoverKey();
    const fresh = (was) => Date.now() - was.at <= LOG_HANDOVER_MS;
    let i = LOG_HANDOVER.findIndex((was) => was.from === this);
    if (i < 0 && !this._person) i = LOG_HANDOVER.findIndex((was) => was.key === key && fresh(was));
    if (i < 0) return false;
    const [was] = LOG_HANDOVER.splice(i, 1);
    const old = was.from;
    const asking = this._api === "checking"; // already on its way to load everything
    if (old !== this) {
      for (const name of [
        "_view", "_person", "_openEntry", "_lastOpenId", "_lastSaved", "_unfinished", "_finish", "_endKnown",
        "_shownId", "_stepEdit", "_stepValue", "_typing", "_typedFrom", "_openSections", "_med", "_checkIn", "_checkInManual",
        // A save under way, or one that went wrong, is this card's now (see _live).
        "_busy", "_anchor",
      ]) this[name] = old[name];
      if (old._message) {
        this._say(old._message.text, old._message.error); // so that it goes away here too
        Object.assign(this._message, old._message, { reveal: false });
      }
      this._history = { ...old._history, loading: null, again: false, stale: true };
      this._api = true;
      old._heir = this;
      // The old card must not bring its copy back later.
      old._typing = {};
      old._typedFrom = {};
      old._history = emptyHistory();
    }
    this._restored = { current: this._person?.current_entry_id ?? null, tried: new Set() };
    this._settling = true;
    this._render(); // at once, so the page keeps its height
    // Once everything around the card is drawn too: focusing also makes the
    // browser lay out the page, and it must be its full height by then.
    this._afterLayout(() => {
      this._settling = false;
      if (was.focus && fresh(was)) this._refocus(was);
    });
    if (!asking) this._refreshAll();
    return true;
  }

  /**
   * The card on the page now: this one, or the one that carried on from it.
   * Work that waited for Home Assistant finishes there.
   */
  get _live() {
    return this._heir ? this._heir._live : this;
  }

  /** Give the focus and caret back, unless the user has moved on. */
  _refocus({ focus, caret }) {
    const here = document.activeElement;
    if (here && here !== document.body) return;
    const box = this.shadowRoot.querySelector(focus);
    if (!box || opensPicker(box)) return;
    box.focus({ preventScroll: true });
    try {
      if (caret) box.setSelectionRange(caret[0], caret[1]);
    } catch (_err) {
      /* not a text box */
    }
  }

  disconnectedCallback() {
    this._handOver();
    this._owed = false;
    this._letGo();
    this.shadowRoot.removeEventListener("focusin", this._onFocusIn);
    this.shadowRoot.removeEventListener("focusout", this._onFocusOut);
    this.shadowRoot.removeEventListener("click", this._onClick);
    this.shadowRoot.removeEventListener("change", this._onChange);
    this.shadowRoot.removeEventListener("input", this._onInput);
    this.shadowRoot.removeEventListener("keydown", this._onKey);
    this.shadowRoot.removeEventListener("toggle", this._onToggle, true);
    for (const type of ["pointerdown", "pointerup", "pointercancel"]) this.shadowRoot.removeEventListener(type, this._onPointer);
    window.clearInterval(this._tick);
    this._tick = null;
    window.clearTimeout(this._apiTimer);
    this._apiTimer = null;
    window.clearTimeout(this._loadTimer);
    this._loadTimer = null;
    this._hass?.connection?.removeEventListener?.("ready", this._onReady);
    this._unsubscribe();
  }

  /* --- Data ----------------------------------------------------------- */

  get _entityId() {
    return this._config?.person || "";
  }

  get _attack() {
    return this._hass?.states?.[this._entityId];
  }

  get _isOpen() {
    return this._attack?.state === "on";
  }

  _state(key) {
    const id = this._entities?.byKey?.[key];
    return id ? this._hass.states[id] : undefined;
  }

  /** True once we know whether the integration has the card API. */
  get _apiKnown() {
    return this._api === true || this._api === false;
  }

  /**
   * Ask whether the integration has the card API. A failure means "not
   * known yet" (Home Assistant may still be starting, or the connection
   * dropped), and it's asked again soon, backing off. Only "unknown
   * command" once Home Assistant is running means an older integration;
   * even then it's asked again now and then, quietly.
   */
  async _detectApi() {
    if (this._api === "checking" || !this._hass) return;
    const before = this._api;
    this._api = "checking";
    window.clearTimeout(this._apiTimer);
    this._apiTimer = null;
    try {
      const result = await this._hass.callWS({ type: `${DOMAIN}/people` });
      // Right after a restart the command answers before the place is
      // loaded: an empty list. Known only once this card's person is in it.
      if (!this._applyPeople(result)) throw Object.assign(new Error("person not listed yet"), { code: "person_missing" });
      this._api = true;
      this._apiTry = 0;
      this._missingSince = 0;
      this._reloadAfterPerson();
    } catch (err) {
      if (err?.code === "person_missing") this._noteMissing();
      const old = err?.code === "unknown_command" && this._hass?.config?.state === "RUNNING";
      this._api = old ? false : before === false ? false : "unknown";
      this._apiTry += 1;
      this._retryApi();
    }
    this._signature = "";
    this._lastOpenId = undefined; // fetch the open entry now that we can
    this._update();
  }

  /**
   * The person wasn't listed. While Home Assistant runs, remember since
   * when: after a minute the card says it can't find them (and keeps asking).
   */
  _noteMissing() {
    if (this._hass?.config?.state !== "RUNNING") {
      this._missingSince = 0;
      return;
    }
    if (!this._missingSince) this._missingSince = Date.now();
  }

  /** True once the person has been missing for a minute while Home Assistant runs. */
  get _personMissing() {
    return Boolean(this._missingSince) && Date.now() - this._missingSince >= MISSING_AFTER_MS;
  }

  /**
   * The person is known: load everything again, so an empty answer from
   * while the place was still loading can't stick.
   */
  _reloadAfterPerson() {
    this._loadTry = 0;
    if (this._restored && this._person && "current_entry_id" in this._person && (this._person.current_entry_id ?? null) !== this._restored.current) {
      // A check-in goes to the current log, and that's another one now.
      this._checkIn = emptyCheckIn();
      this._checkInManual = false;
      this._restored.current = this._person.current_entry_id ?? null;
    }
    this._loadUnfinished();
    this._lastOpenId = undefined; // the open entry, on the next update
    if (this._view === "finish") this._loadFinish();
    this._history.stale = true;
    if (this._view === "history") this._loadHistory();
  }

  /** Ask again after 2, 4, 8 … seconds, at most a minute (5 for an old integration). */
  _retryApi() {
    if (!this.isConnected || this._apiTimer) return;
    const cap = this._api === false ? 300 : 60;
    const seconds = Math.min(2 ** Math.max(this._apiTry, 1), cap);
    this._apiTimer = window.setTimeout(() => {
      this._apiTimer = null;
      if (this._api !== true) this._detectApi();
    }, seconds * 1000);
  }

  /**
   * The connection is back (Home Assistant restarted, or the network
   * returned): ask again, then refresh everything the card shows. Typed
   * text and a half-answered check-in live in the card, so they stay.
   */
  _onReconnect() {
    if (!this.isConnected) return;
    this._unsubscribe();
    this._subRetryAt = 0;
    this._subTry = 0;
    if (this._api !== true) {
      this._apiTry = 0;
      this._detectApi();
      return;
    }
    this._refreshAll();
  }

  async _refreshAll() {
    const found = await this._refreshPerson();
    if (!found) {
      // The place isn't loaded again yet: back to "not known", and ask again.
      this._api = "unknown";
      this._apiTry = 0;
      this._noteMissing();
      this._retryApi();
      this._signature = "";
      this._update();
      return;
    }
    this._reloadAfterPerson(); // the open entry is fetched again by the update below
    this._signature = "";
    this._update(); // subscribes again
  }

  /** Pick this card's person from a people reply. True if they're in it. */
  _applyPeople(result) {
    const person = this._findPerson(result);
    if (person) this._person = person;
    return Boolean(person);
  }

  _findPerson(result) {
    const people = result?.people || [];
    const deviceId = this._hass?.entities?.[this._entityId]?.device_id;
    return (
      people.find((p) => p.attack_entity === this._entityId) ||
      people.find((p) => deviceId && p.device_id === deviceId) ||
      null
    );
  }

  /** Ask for the person again. True if they were listed; otherwise keep what we had. */
  async _refreshPerson() {
    if (this._api !== true) return false;
    try {
      return this._applyPeople(await this._hass.callWS({ type: `${DOMAIN}/people` }));
    } catch (_err) {
      return false;
    }
  }

  async _fetchEntry(entryId) {
    return (await this._fetchEntryResult(entryId)).entry;
  }

  /** {entry} when found; {gone: true} when the server says it doesn't exist; {} when it couldn't be asked. */
  async _fetchEntryResult(entryId) {
    if (this._api !== true || !entryId) return { entry: null };
    try {
      const entry = await this._hass.callWS({
        type: `${DOMAIN}/entry`,
        entity_id: this._entityId,
        entry_id: entryId,
      });
      return { entry: entry || null };
    } catch (err) {
      return { entry: null, gone: err?.code === "not_found" };
    }
  }

  /** Live updates when this person's log changes anywhere. */
  async _subscribe() {
    if (this._api !== true || !this.isConnected || !this._entityId) return;
    if (this._subFor === this._entityId) return;
    if (Date.now() < this._subRetryAt) return; // after a failure: wait a little
    const entityId = this._entityId;
    this._subFor = entityId;
    try {
      const unsub = await this._hass.connection.subscribeMessage(
        (event) => this._onLogChanged(event),
        { type: `${DOMAIN}/subscribe`, entity_id: entityId },
      );
      this._subTry = 0;
      if (this._subFor === entityId && this.isConnected) this._unsub = unsub;
      else Promise.resolve(unsub()).catch(() => {});
    } catch (_err) {
      // Try again on a later update or tick, backing off up to a minute.
      if (this._subFor === entityId) this._subFor = null;
      this._subTry += 1;
      this._subRetryAt = Date.now() + Math.min(2 ** this._subTry, 60) * 1000;
    }
  }

  _unsubscribe() {
    const unsub = this._unsub;
    this._unsub = null;
    this._subFor = null;
    if (unsub) {
      try {
        Promise.resolve(unsub()).catch(() => {});
      } catch (_err) {
        /* the connection is already gone */
      }
    }
  }

  _onLogChanged(event) {
    const changed = event?.changed || [];
    if (this._lastOpenId && changed.includes(this._lastOpenId)) this._loadOpenEntry(this._lastOpenId);
    if (this._finish && changed.includes(this._finish.id)) this._loadFinish();
    // The event's current log first, so the load below asks for the right one.
    if (event && "check_in_due" in event && this._person) {
      for (const key of ["check_in_due", "next_check_in", "current_entry_id"]) {
        if (key in event) this._person[key] = event[key];
      }
    }
    this._loadUnfinished();
    this._render();
    const before = this._person?.current_entry_id;
    this._refreshPerson().then((found) => {
      if (found && this._person?.current_entry_id !== before) this._loadUnfinished();
      this._render();
    });
    this._history.stale = true;
    if (this._view === "history") this._loadHistory();
  }

  /** The person's fields (enabled groups only), in the integration's order. */
  get _fields() {
    return this._person?.fields || [];
  }

  _field(key) {
    return this._fields.find((f) => f.key === key);
  }

  get _medications() {
    return this._person?.medications || [];
  }

  /** Whether the integration can add a medication to the person's list. */
  get _canRemember() {
    return Boolean(this._hass?.services?.[DOMAIN]?.add_medication);
  }

  /** Every action the card uses. Anything that changes the log goes through _save. */
  _call(service, data = {}, options = {}) {
    return READS.has(service) ? this._send(service, data, options) : this._save(service, data, options);
  }

  async _send(service, data, { response = false, target = true } = {}) {
    const result = await this._hass.callService(
      DOMAIN,
      service,
      data,
      target ? { entity_id: this._entityId } : undefined,
      false,
      response,
    );
    return response ? result?.response : result;
  }

  /** Whether the integration takes IDs, and all that goes with them. */
  get _knowsIds() {
    return this._person?.request_ids >= 2;
  }

  /** This person's saves that aren't confirmed yet. */
  get _unsure() {
    if (!UNSURE.has(this._entityId)) UNSURE.set(this._entityId, []);
    return UNSURE.get(this._entityId);
  }

  /**
   * Save something. Returns only if Home Assistant says it's saved; throws,
   * with words for the person, if not.
   *
   * Each save has its own ID. If no answer comes, it's sent again with the
   * same ID, and the integration applies an ID only once: so the
   * answer is certain, and nothing is saved twice. Saves go one after the
   * other, so an older change can't land on top of a newer one.
   *
   * guard: called with the entry as stored just before sending; may throw,
   * or return more data, made from that entry. If the entry changes before
   * the save arrives, it's refused, and this is done again.
   * clear: empties the form when an older integration gave no answer.
   * seen: for start, the log the person saw in progress ("": none). If it's
   * another one by now, it's refused, not concluded unseen.
   */
  async _save(service, data, options = {}) {
    if (!this._knowsIds) return this._saveOnce(service, data, options);
    const entry = options.seen ?? data.entry_id ?? (TO_OPEN.has(service)
      ? this._lastOpenId
      : TO_CURRENT.has(service) ? this._person.current_entry_id || this._lastOpenId : null);
    const list = this._unsure;
    // The same thing again while the first isn't confirmed: which is it?
    const what = ADDS.has(service) ? JSON.stringify([data.name?.toLowerCase() ?? service, entry, data.onset]) : null;
    const twin = what && list.find((other) => other.what === what);
    if (twin && !twin.another) {
      throw asking({
        title: "Save another one?",
        text: `It isn't confirmed yet whether ${twin.label} was saved. If you mean that one, tap Cancel. Saving now adds another.`,
        cancel: "Cancel",
        confirm: "Save another",
        confirmClass: "primary",
        allow: () => (twin.another = true),
      });
    }
    if (twin) twin.another = false;
    const at = Date.now();
    const save = { id: newRequestId(), at, service, data, entry, what, label: saveLabel(this._hass, service, data, new Date(at)), state: "" };
    const before = list[list.length - 1]?.over;
    save.over = new Promise((done) => (save.done = done));
    list.push(save);
    try {
      await before;
      return await this._settle(save, options);
    } finally {
      save.done();
      list.splice(list.indexOf(save), 1);
    }
  }

  /** Send a save until it's answered. After a few minutes, only if the person says so. */
  async _settle(save, options) {
    const { service, label } = save;
    const show = (state) => {
      save.state = state; // see _renderUnsure
      this._live._render();
    };
    let from = Date.now();
    let maybe = false; // it may have arrived
    let sending = null; // sent again, it has to stay the same
    for (let i = 0; ; i += 1) {
      if (Date.now() - from > GIVE_UP_MS) {
        if (!maybe) throw new Error(`No connection to Home Assistant, so ${label} isn't saved. Try again.`);
        if (!ADDS.has(service)) throw new Error(`Not sure ${label} was saved. Check the log.`);
        save.done(); // later saves needn't wait for the answer
        const again = new Promise((answer) => (save.answer = answer));
        show("asking");
        if (!(await again)) throw Object.assign(new Error("dismissed"), { quiet: true });
        from = Date.now();
      }
      // Seconds since the tap: a dose sent again keeps the time of the tap.
      const request = { request_age: Math.max(0, Math.floor((Date.now() - save.at) / 1000)) };
      if (save.entry != null) request.request_entry = save.entry;
      sending ||= { ...save.data, request_id: save.id };
      let wait = 500;
      try {
        // add_medication adds a name only once, so it takes no ID.
        return await this._try(service, service === "add_medication" ? save.data : Object.assign(sending, request), options, REPLY_MS);
      } catch (err) {
        if (err.translation_key === "entry_changed") {
          sending = null; // not applied, and it can't be any more: look again
          continue;
        }
        // After a restart the integration takes a moment to be there.
        const starting = i > 0 && (err.translation_key === "not_loaded" || err.code === "not_found");
        // An error for an ID sent before means that one didn't arrive either.
        if (err.ask || (!err.lost && !starting && (maybe || REFUSED.has(err.code)))) {
          if (err.translation_key === "attack_changed") this._live._refreshPerson();
          throw i && !err.ask ? Object.assign(new Error(`That wasn't saved: ${label}. ${errorText(err)}`), { translation_key: err.translation_key }) : err;
        }
        if (!err.unsent) {
          maybe = true;
          wait = Math.min(1000 * 2 ** i, 8000);
        }
      }
      if (save.state !== "checking") show("checking");
      await new Promise((done) => window.setTimeout(done, wait));
    }
  }

  /** With an integration that knows no IDs: sent once, and never called saved without an answer. */
  async _saveOnce(service, data, options) {
    try {
      return await this._try(service, { ...data }, options, HOLD_MS - 1000);
    } catch (err) {
      if (!err?.lost) throw err;
      if (err.unsent) throw new Error("Couldn't reach Home Assistant, so this isn't saved. Try again in a moment.");
      options.clear?.();
      throw new Error("Not sure that was saved. Check the log before saving it again.");
    }
  }

  /** Send a save once. Throws Home Assistant's error, or lost() without an answer in time. */
  async _try(service, data, { guard, response }, ms) {
    const card = this._live;
    const inTime = (promise) => {
      let timer;
      const late = new Promise((_ok, no) => (timer = window.setTimeout(() => no(lost()), ms)));
      return Promise.race([promise, late]).finally(() => window.clearTimeout(timer));
    };
    if (card._hass.connection?.connected === false) throw lost(true);
    if (guard && this._api !== false && !data.request_updated) {
      const ask = { type: `${DOMAIN}/entry`, entity_id: this._entityId, entry_id: data.entry_id };
      const entry = await inTime(card._hass.callWS(ask)).catch((err) => {
        if (err?.code !== "not_found") throw lost(true);
        throw Object.assign(new Error("That log was deleted somewhere else, so this wasn't saved."), { code: "service_validation_error" });
      });
      Object.assign(data, guard({ entry }));
      if (data.request_id) data.request_updated = entry.updated;
    }
    try {
      return await inTime(card._send(service, data, { response }));
    } catch (err) {
      throw typeof err?.code === "string" ? err : lost();
    }
  }

  /** Saves that aren't confirmed: still being checked, or waiting for the person. */
  _renderUnsure() {
    return this._unsure
      .map(({ id, label, state }) => state === "asking"
        ? `<p>Couldn't confirm that ${esc(label)} was saved. Check the log, or try again: it won't be added twice.</p>
<div class="row"><button data-action="unsure-again" data-id="${id}">Try again</button><button class="quiet" data-action="unsure-dismiss" data-id="${id}">Dismiss</button></div>`
        : state && `<p>Not sure yet whether ${esc(label)} was saved. Checking with Home Assistant…</p>`)
      .join("");
  }

  /**
   * Run a user action: busy state, a message, then refresh. If it takes too
   * long the buttons come back, and it goes on by itself. If the card is
   * replaced meanwhile, the new one shows how it ended.
   * inline: a success goes beside the question's name (see _placeMessage).
   */
  async _run(fn, success, { inline = false } = {}) {
    if (this._busy) return false;
    this._busy = true;
    this._message = null;
    const anchor = this._anchor;
    this._render();
    let holding = true;
    const timer = window.setTimeout(() => {
      holding = false;
      const card = this._live;
      card._busy = false;
      // Next to the button too: the note about it is at the top, maybe off screen.
      card._say(this._unsure.length ? "Not sure yet whether that was saved. See the top of the card." : "Home Assistant isn't answering yet.", true, anchor);
      card._message.reveal = false;
      card._signature = "";
      card._update();
    }, HOLD_MS);
    let error = null;
    try {
      await fn();
    } catch (err) {
      error = err || new Error();
    }
    window.clearTimeout(timer);
    const card = this._live;
    if (holding) card._busy = false;
    let ask = error?.ask;
    if (ask && card._dialog) {
      ask = null; // don't take the place of a question that's open
      error = new Error("That wasn't saved: it was changed somewhere else. Try again.");
    }
    card._say(ask || error?.quiet ? null : error ? errorText(error) : success, Boolean(error), anchor);
    if (card._message && !error) card._message.inline = inline;
    // Nobody tapped just now, or the person has moved on to the next question: don't move the page.
    if ((card !== this || !holding || card._message?.inline) && card._message) card._message.reveal = false;
    card._signature = "";
    card._update();
    if (ask) {
      card._ask({
        run: () => {
          ask.allow?.();
          card._run(fn, success, { inline });
        },
        ...ask,
      });
    }
    if (card._isOpen && card._api === true) card._loadOpenEntry(card._lastOpenId);
    if (card._view === "finish") card._loadFinish();
    return !error;
  }

  /**
   * Show a message. On the main screen it goes under History and stays
   * until the next tap. On longer screens it goes next to the control that
   * caused it (anchor: a selector); a success closes its space after
   * MESSAGE_SECONDS, an error stays until the user acts.
   */
  _say(text, error = false, anchor = this._anchor, focus = null) {
    if (!text) {
      this._message = null;
      return;
    }
    // Brought into view once, after layout: an error's field (focus: an
    // id) gets focus; otherwise any message off screen is scrolled to.
    // Announced once, through the card's live regions.
    const message = { text, error, anchor, focus, reveal: true, announce: true, main: false };
    this._message = message;
    if (!error) window.setTimeout(() => this._closeMessage(message), MESSAGE_SECONDS * 1000);
  }

  /** Remove the message without re-rendering (a tap, or the user is typing). */
  _dropMessage() {
    if (!this._message) return;
    this._message = null;
    this.shadowRoot?.querySelector(".message")?.remove();
  }

  /** Note when a finger (or mouse button) is on the card. */
  _onPointer(ev) {
    this._touch = { down: ev.type === "pointerdown", at: Date.now() };
    // Before the focus moves: leaving a text box saves it, and that redraws.
    if (this._touch.down && ev.target?.tagName === "SELECT") this._picking = ev.target;
  }

  /**
   * A success on a long screen is done: close its space gently. Things
   * under it move up, so never while a finger is on the card or just
   * after a touch (wait and try again), and keep the page still when the
   * message is above the window.
   */
  _closeMessage(message) {
    if (this._message !== message || message.main) return; // gone, or on the main screen: stays
    if (this._touch?.down || Date.now() - (this._touch?.at || 0) < TOUCH_WAIT_MS) {
      window.setTimeout(() => this._closeMessage(message), TOUCH_WAIT_MS);
      return;
    }
    this._message = null;
    const box = this.shadowRoot.querySelector(".message");
    if (!box) return;
    const parent = box.parentElement;
    const gap = parseFloat(parent ? window.getComputedStyle?.(parent)?.rowGap : 0) || 0;
    const rect = box.getBoundingClientRect?.();
    if (rect && rect.bottom <= 0) {
      // Above the window: remove it and scroll by its space, so nothing
      // the person can see moves.
      const scroller = document.scrollingElement;
      box.remove();
      if (scroller) scroller.scrollTop -= rect.height + gap;
      return;
    }
    const still = message.inline || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
    if (still || !box.animate) {
      box.remove();
      return;
    }
    box.style.overflow = "hidden";
    const animation = box.animate(
      [
        { height: `${box.offsetHeight}px`, opacity: 1, marginTop: "0px" },
        { height: "0px", opacity: 0, paddingTop: "0px", paddingBottom: "0px", borderWidth: "0px", marginTop: `${-gap}px` },
      ],
      { duration: CLOSE_MS, easing: "ease-out", fill: "forwards" },
    );
    animation.onfinish = () => box.remove();
  }

  /** True on the main screen: the big button, a short screen. */
  get _onMain() {
    return this._view === "main" && !this._isOpen;
  }

  /**
   * Put the message in the flow (never over a control): on the main screen
   * right under History, elsewhere right after the control (or its row)
   * that caused it. An answered question shows it beside its name, where it
   * takes no space. No message, no space.
   */
  _placeMessage(root) {
    const m = this._message;
    if (!m) return;
    // The live regions announce it; the box itself has no role, so it
    // isn't read twice.
    const html = `<div class="message ${m.error ? "error" : ""}">${esc(m.text)}</div>`;
    const stack = root.querySelector("ha-card > .stack");
    const history = this._onMain ? stack?.querySelector('[data-action="history"]') : null;
    // Moved off the main screen without a tap (the attack started on
    // another device, say): a success now closes like any other.
    if (m.main && !history && !m.error) window.setTimeout(() => this._closeMessage(m), MESSAGE_SECONDS * 1000);
    m.main = Boolean(history);
    if (history) {
      history.insertAdjacentHTML("afterend", html);
      return;
    }
    let anchor = null;
    try {
      anchor = m.anchor ? root.querySelector(m.anchor) : null;
    } catch (_err) {
      anchor = null;
    }
    const name = m.inline && (anchor?.closest("fieldset") || anchor?.closest(".field, label"))?.querySelector(".q");
    if (name) {
      name.insertAdjacentHTML("beforeend", `<span class="message saved" aria-hidden="true">${esc(m.text)}</span>`);
      return;
    }
    const at = anchor?.closest(".chip")?.closest("fieldset") || anchor?.closest(".row, .med-row, label, .field, fieldset") || anchor;
    if (at) at.insertAdjacentHTML("afterend", html);
    else stack?.insertAdjacentHTML("afterbegin", html);
  }

  /**
   * Announce a new message. The live regions are part of the card's frame,
   * so they exist before their text is set; the text is set a frame later,
   * after being emptied, so the same words twice are read twice.
   */
  _announce(shell) {
    const m = this._message;
    if (!m) {
      shell.say.textContent = "";
      shell.alert.textContent = "";
      return;
    }
    if (!m.announce) return;
    m.announce = false;
    const region = m.error ? shell.alert : shell.say;
    (m.error ? shell.say : shell.alert).textContent = "";
    region.textContent = "";
    const frame = window.requestAnimationFrame?.bind(window) || ((cb) => window.setTimeout(cb, 16));
    frame(() => {
      if (this._message === m) region.textContent = m.text;
    });
  }

  /* --- Updating ------------------------------------------------------- */

  /** Re-render only when something the card shows has changed. */
  _update() {
    if (!this._config || !this._hass) return;
    this._entities = personEntities(this._hass, this._entityId);
    if (this._api === true) this._subscribe();
    const attack = this._attack;
    const exportAttrs = this._state("last_export")?.attributes || {};
    const watched = ["last_attack", "days_since_last_attack", "attacks_last_30_days"]
      .map((k) => this._state(k)?.state ?? "")
      .concat([exportAttrs.url ?? "", exportAttrs.link_expires ?? ""])
      .join(";");
    const signature = [
      this._view,
      attack?.state,
      JSON.stringify(attack?.attributes || {}),
      watched,
      this._api,
      // The integration's actions arrive a moment after a restart, and
      // some wording and buttons depend on them.
      Object.keys(this._hass.services?.[DOMAIN] || {}).sort().join(","),
      this._hass.locale?.language,
      this._hass.locale?.time_format,
      this._hass.locale?.time_zone,
    ].join("#");
    if (signature === this._signature) return;
    this._signature = signature;

    // Missing or unavailable (Home Assistant is restarting) isn't "closed":
    // keep the log in progress, and what's typed in it, until we know.
    const known = attack && attack.state !== "unavailable" && attack.state !== "unknown";
    const openId = attack?.state === "on" ? attack?.attributes?.entry_id || null : null;
    if (known && openId !== this._lastOpenId) {
      if (!openId && this._lastOpenId && this._unfinished?.entry_id === this._lastOpenId) {
        this._carryTyped("o", "f", this._lastOpenId); // saved by an automation, maybe: still in progress
      } else if (openId !== (this._openEntry?.entry_id ?? null)) this._dropTyped("o", openId);
      if (openId && openId !== this._openEntry?.entry_id) {
        this._shows(openId);
        // Medications or groups may have changed under Reconfigure.
        this._refreshPerson().then(() => this._render());
      }
      this._lastOpenId = openId;
      this._loadOpenEntry(openId);
    }
    const saved = this._state("last_attack")?.state;
    if (saved !== this._lastSaved) {
      this._history.stale = true;
      this._loadUnfinished();
    }
    this._lastSaved = saved;
    if (this._view === "history" && (this._history.stale || !this._history.loaded)) this._loadHistory();
    this._render();
  }

  async _loadOpenEntry(entryId) {
    if (!entryId || this._api !== true) {
      // Not able to ask right now: keep what's shown for this same log.
      if (!entryId || this._openEntry?.entry_id !== entryId) this._openEntry = null;
      return;
    }
    const full = await this._fetchEntry(entryId);
    if (entryId !== this._lastOpenId) return; // a newer one took over
    if (full || !this._openEntry || this._openEntry.entry_id !== entryId) this._openEntry = full;
    if (!full) this._retryLoad(); // couldn't load it: ask again soon
    this._render();
    if (full) this._recheckTyped("o");
  }

  /* --- Text not saved yet --------------------------------------------- */

  /** The attack a box on the screen belongs to: {id, entry}. */
  _typedTarget(scope) {
    return scope === "f"
      ? { id: this._finish?.id, entry: this._finish?.entry }
      : { id: this._openEntry?.entry_id, entry: this._openEntry };
  }

  /** Drop text typed for an attack that isn't the one shown any more, and say so. */
  _dropTyped(scope, entryId) {
    let lost = false;
    for (const id of Object.keys(this._typing)) {
      if (!id.startsWith(`${scope}-`)) continue;
      const from = this._typedFrom[id];
      if (from && from.entry === entryId) continue;
      const typed = this._typing[id];
      const shown = this._typedTarget(scope).entry?.fields?.[id.slice(2)]; // already being saved
      if (from && !isEmpty(typed) && typed !== String(from.value ?? "") && typed !== String(shown ?? "")) lost = true;
      delete this._typing[id];
      delete this._typedFrom[id];
    }
    if (lost) this._say("That log was closed or deleted somewhere else, so the text you were typing wasn't saved.", true, null);
  }

  /**
   * The attack in progress went from open to saved, or back: what's being
   * typed goes along, and is saved once the attack is loaded.
   */
  _carryTyped(from, to, entryId) {
    this._dropTyped(from, entryId);
    for (const id of Object.keys(this._typing)) {
      if (!id.startsWith(`${from}-`)) continue;
      const next = `${to}${id.slice(1)}`;
      this._typing[next] = this._typing[id];
      this._typedFrom[next] = this._typedFrom[id];
      delete this._typing[id];
      delete this._typedFrom[id];
    }
    this._recheckLater(to);
  }

  /** Save what's typed for this screen once its attack is loaded (see _recheckTyped). */
  _recheckLater(scope) {
    if (!Object.keys(this._typing).some((id) => id.startsWith(`${scope}-`))) return;
    this._restored ||= { current: this._person?.current_entry_id ?? null, tried: new Set() };
  }

  /** After a reconnect, with the attack loaded again: save what was typed. */
  async _recheckTyped(scope) {
    if (!this._restored) return;
    this._dropTyped(scope, this._typedTarget(scope).id);
    for (const id of Object.keys(this._typing)) {
      if (!id.startsWith(`${scope}-`)) continue;
      if (this.shadowRoot.activeElement?.id === id) continue; // still typing: saved on leaving the box
      if (this._dialog || this._busy) return;
      if (this._restored.tried.has(id)) continue; // once: a refusal is shown, not repeated
      this._restored.tried.add(id);
      await this._saveTyped(scope, id.slice(2));
      // Nobody tapped anything: say it's saved, but don't move the page.
      if (this._message && !this._message.error) this._message.reveal = false;
    }
  }

  /**
   * Save a text or number box of the attack screen, to
   * the attack it was typed for. If that field changed somewhere else since
   * typing began, ask first.
   */
  async _saveTyped(scope, key) {
    const id = `${scope}-${key}`;
    const typed = this._typing[id];
    const { id: entryId, entry } = this._typedTarget(scope);
    if (typed === undefined || !entry) return;
    if (this._busy) {
      window.setTimeout(() => this._saveTyped(scope, key), 300);
      return;
    }
    const from = this._typedFrom[id];
    if (from && from.entry !== entryId) {
      this._dropTyped(scope, entryId);
      this._render();
      return;
    }
    const value = typed === "" ? null : this._field(key)?.kind === "number" ? Number(typed) : typed;
    const stored = isEmpty(entry.fields?.[key]) ? null : entry.fields[key];
    if (sameValue(value, stored)) {
      // Already saved. Don't keep a copy that could hide a later change.
      delete this._typing[id];
      delete this._typedFrom[id];
      return;
    }
    if (from && !sameValue(from.value, stored)) {
      this._ask(this._newerDialog(scope, key, stored));
      return;
    }
    this._anchor = `#${CSS.escape(id)}`; // its message goes by the box
    await this._setField(scope, key, value);
  }

  /** The question when a field being typed in was changed somewhere else. */
  _newerDialog(scope, key, stored) {
    const id = `${scope}-${key}`;
    return {
      title: "Replace the newer text?",
      text: `${fieldLabel(key)} was changed somewhere else while you were typing. It now says: ${String(stored ?? "nothing").slice(0, 200)}`,
      cancel: "Keep editing", // Escape too: never throws text away
      alt: {
        label: "Use the newer one",
        run: () => {
          const card = this._live;
          delete card._typing[id];
          delete card._typedFrom[id];
          card._render();
        },
      },
      confirm: "Save mine",
      confirmClass: "primary",
      run: () => {
        const card = this._live;
        if (card._typedFrom[id]) card._typedFrom[id].value = stored;
        card._saveTyped(scope, key);
      },
    };
  }

  _onFocusIn(ev) {
    this._focusKey = focusSelector(ev.target);
    this._focusBox = ev.target;
    if (ev.target.tagName === "SELECT") this._picking = ev.target;
  }

  /**
   * Leaving a box saves it. Usually its change event has done that; text
   * put back after a reconnect gets none. Looked at a moment later, since a
   * redraw, or the card leaving the page, also takes the focus away.
   */
  _onFocusOut(ev) {
    if (ev.target === this._picking) this._letGo();
    const { id, dataset } = ev.target;
    window.setTimeout(() => {
      const now = this.shadowRoot.activeElement;
      if (!this.isConnected || (now && now.id === id)) return;
      if (!now) this._focusKey = this._focusBox = null;
      if (id && this._typing[id] !== undefined && ["o", "f"].includes(dataset?.scope) && !this._busy && !this._dialog) {
        this._saveTyped(dataset.scope, dataset.key);
      }
    }, 0);
  }

  /* --- Attacks saved before they were closed out ---------------------- */

  /** Remember whether an entry has an end time (for History's marker). */
  _noteEnd(entry) {
    if (entry?.entry_id) this._endKnown.set(entry.entry_id, this._isConcluded(entry));
  }

  /** Why an attack still counts as in progress. */
  _openLogText() {
    return this._has("conclude") ? "The log isn't concluded yet." : "It has no end time yet.";
  }

  /**
   * Whether an entry is the person's log in progress, the one conclude and
   * check_in act on. An integration without conclude has no such notion, so any.
   */
  _isCurrent(entryId) {
    const current = this._person?.current_entry_id;
    return current === undefined || current === entryId;
  }

  /** Whether the integration offers one of its actions (newer ones may not be there). */
  _has(service) {
    return Boolean(this._hass?.services?.[DOMAIN]?.[service]);
  }

  /**
   * Whether a saved attack's log is closed. With Conclude, when
   * it's been concluded; without it, when it has an end time.
   */
  _isConcluded(entry) {
    if (!entry) return false;
    if (this._has("conclude")) return Boolean(entry.concluded_at);
    return Boolean(entry.fields?.end_time);
  }

  /** Whether a listed entry is known to have no end time. */
  _notFinished(listed) {
    // If the integration lists it, that's used directly.
    if (listed && this._has("conclude") && "concluded_at" in listed) return !listed.concluded_at;
    if (listed && !this._has("conclude") && "end_time" in listed) return !listed.end_time;
    return this._endKnown.get(listed?.entry_id) === false;
  }

  /**
   * The saved log in progress, if there is one. Its onset decides
   * whether it still counts (see _unfinishedNow), checked at each render.
   */
  async _loadUnfinished() {
    this._newestStale = true;
    if (this._api !== true || !this._entityId) return;
    if (this._unfinishedLoading) {
      this._unfinishedAgain = true;
      return;
    }
    this._unfinishedLoading = true;
    const person = this._entityId;
    try {
      if (this._person && "current_entry_id" in this._person) {
        // The integration names the log in progress: load exactly that.
        await this._loadCurrent(person);
        return;
      }
      // Older integrations: the newest saved entry.
      const response = await this._call(
        "list_entries",
        { people: [person], status: "saved", limit: 1 },
        { response: true, target: false },
      );
      const newest = (response?.entries || []).filter((e) => e.status === "saved").pop();
      let found = null;
      if (newest && unfinishedOnset(newest.onset, new Date())) {
        if (!this._notFinished(newest) && ("concluded_at" in newest || "end_time" in newest)) found = null;
        else {
          const full = await this._fetchEntry(newest.entry_id);
          this._noteEnd(full);
          found = full && !this._isConcluded(full) ? full : null;
        }
      }
      if (person === this._entityId) this._unfinished = found;
      this._loadOk();
    } catch (_err) {
      // Keep what we had, and ask again soon.
      this._loadFailed();
    } finally {
      this._unfinishedLoading = false;
      if (this._unfinishedAgain) {
        this._unfinishedAgain = false;
        this._loadUnfinished();
      } else this._render();
    }
  }

  /**
   * Load the log current_entry_id names. Not found: ask for the person
   * again and go by the new answer (once; then on the next retry).
   */
  async _loadCurrent(person, again = true) {
    const current = this._person?.current_entry_id || null;
    if (!current) {
      if (person === this._entityId) this._unfinished = null;
      this._checkedCurrent = null;
      this._loadOk();
      return;
    }
    const { entry, gone } = await this._fetchEntryResult(current);
    if (person !== this._entityId) return;
    if (gone) {
      if (this._unfinished?.entry_id === current) this._unfinished = null;
      if (again && (await this._refreshPerson()) && this._person?.current_entry_id !== current) {
        await this._loadCurrent(person, false);
      } else this._loadFailed();
      return;
    }
    if (!entry) {
      this._loadFailed(); // couldn't ask: keep what we had
      return;
    }
    this._noteEnd(entry);
    this._unfinished = this._isConcluded(entry) ? null : entry;
    this._checkedCurrent = current;
    this._loadOk();
  }

  _loadOk() {
    this._loadTry = 0;
    this._loadFailSince = 0;
    if (this._waitingForCurrent) this._retryLoad(); // an older integration's list missed it
  }

  _loadFailed() {
    if (!this._loadFailSince) this._loadFailSince = Date.now();
    this._retryLoad();
  }

  /**
   * The integration says the person has a log that isn't concluded
   * (current_entry_id), but the card hasn't loaded it yet. The start
   * button waits meanwhile, but never more than a minute of failures:
   * someone having a migraine must never be locked out.
   */
  get _waitingForCurrent() {
    const current = this._api === true ? this._person?.current_entry_id : null;
    if (!current || this._isOpen) return false;
    if (this._unfinished?.entry_id === current || this._checkedCurrent === current) return false;
    if (this._loadFailSince && Date.now() - this._loadFailSince >= HOLD_START_MS) return false;
    return true;
  }

  /** Load the log in progress again after 2, 4, 8 … seconds (at most a minute), checking the person too. */
  _retryLoad() {
    if (!this.isConnected || this._loadTimer) return;
    this._loadTry += 1;
    const seconds = Math.min(2 ** this._loadTry, 60);
    this._loadTimer = window.setTimeout(async () => {
      this._loadTimer = null;
      if (this._api !== true) return;
      await this._refreshPerson();
      this._loadUnfinished();
      if (this._isOpen && this._lastOpenId && !this._openEntry) this._loadOpenEntry(this._lastOpenId);
      if (this._view === "finish" && this._finish && !this._finish.entry) this._loadFinish();
    }, seconds * 1000);
  }

  /** The saved attack that's still in progress, if any, right now. */
  get _unfinishedNow() {
    const entry = this._unfinished;
    if (!entry || this._isConcluded(entry) || this._isOpen || !(this._has("conclude") || this._field("end_time"))) return null;
    return unfinishedOnset(entry.onset, new Date()) ? entry : null;
  }

  /** The attack screen is about to show this attack: another one's half-filled forms are done. */
  _shows(entryId) {
    if (this._shownId === entryId) return;
    this._shownId = entryId;
    this._med = emptyMed();
    this._stepEdit = null;
  }

  /**
   * An attack in progress always shows its attack screen, whether it's
   * stored as open or as saved (an automation can save it; before 0.3 the
   * card did). There's no screen in between. Called before each redraw.
   */
  _showCurrent() {
    if (this._view === "finish" && this._finish?.from === "main") {
      const { id, entry } = this._finish;
      if (this._isOpen) {
        if (id === this._lastOpenId) this._carryTyped("f", "o", id); // open again
        else this._dropTyped("f", null);
      } else if (entry && (this._isConcluded(entry) || !unfinishedOnset(entry.onset, new Date()))) {
        if (this._unfinished?.entry_id === id) this._unfinished = null;
        this._dropTyped("f", null);
      } else return;
      this._finish = null;
      this._view = "main";
    }
    // Not while something runs: it may be the one ending this log.
    if (this._view !== "main" || this._busy || this._api !== true || this._attack?.state !== "off") return;
    const entry = this._unfinishedNow;
    if (!entry) return;
    this._shows(entry.entry_id);
    this._dropTyped("f", entry.entry_id);
    this._recheckLater("f");
    this._finish = { id: entry.entry_id, entry, from: "main" };
    this._view = "finish";
    this._loadFinish();
  }

  /** Open the attack screen for a saved attack: an older one from History, or one that isn't loaded yet. */
  _openFinish(entryId, known = null) {
    this._finish = { id: entryId, entry: known?.entry_id === entryId ? known : null, from: this._view === "history" ? "history" : "main" };
    this._shows(entryId);
    this._clearTyping("f-");
    this._view = "finish";
    this._signature = "";
    this._update();
    this._loadFinish();
  }

  async _loadFinish() {
    const id = this._finish?.id;
    if (!id) return;
    const { entry: full, gone } = await this._fetchEntryResult(id);
    if (this._finish?.id !== id) return;
    if (gone) {
      // Deleted elsewhere: back to where it was opened from.
      if (this._unfinished?.entry_id === id) this._unfinished = null;
      this._closeFinish();
      if (!this._busy) this._say("That attack was deleted in another window.", false, null); // else: here, just now
      this._render();
      return;
    }
    if (full) {
      this._finish.entry = full;
      this._noteEnd(full);
      if (this._unfinished?.entry_id === id) this._unfinished = full;
    } else {
      // Couldn't ask (connection, or still loading): keep what's shown, ask again.
      if (!this._finish.entry) this._finish.retrying = true;
      this._retryLoad();
    }
    this._render();
    if (full) this._recheckTyped("f");
  }

  /** Leave a saved attack's screen, back to where it was opened from. */
  _closeFinish() {
    const from = this._finish?.from === "history" ? "history" : "main";
    this._finish = null;
    this._stepEdit = null;
    this._clearTyping("f-");
    this._view = from;
    if (from === "history") this._history.stale = true;
    this._signature = "";
    this._update();
    this._loadUnfinished();
  }

  /**
   * What the attack screen is showing: the open attack ("o": changes go
   * through start's follow-up actions) or a saved one on the Finish
   * screen ("f": changes go through edit_entry).
   */
  _ctx() {
    if (this._view === "finish") {
      const entry = this._finish?.entry || null;
      return {
        finish: true,
        id: this._finish?.id,
        entry,
        onset: parseTime(entry?.onset),
        ended: parseTime(entry?.fields?.end_time),
        scope: "f",
      };
    }
    const attrs = this._attack?.attributes || {};
    return {
      finish: false,
      id: this._lastOpenId,
      entry: this._openEntry,
      onset: parseTime(attrs.onset),
      ended: parseTime(attrs.end_time),
      scope: "o",
      summary: attrs.summary,
      summaryOnset: attrs.onset,
    };
  }

  /**
   * Record when the headache eased, on the open attack (update) or a saved
   * one (edit_entry). With the conclude action, also how: now, earlier or slept_off.
   */
  _setEased(when, source) {
    const data = { end_time: when.toISOString() };
    if (this._has("conclude")) data.end_time_source = source === "slept_off" ? "slept_it_off" : "user";
    return this._view === "finish" ? this._editFinish(data) : this._call("update", data);
  }

  /**
   * Conclude migraine log: ends the log whether or not the headache has
   * eased. Without the conclude action (an older integration), the open attack is
   * saved as before.
   */
  _conclude() {
    const ctx = this._ctx();
    const finishing = ctx.finish;
    if (!this._has("conclude")) {
      if (!finishing) this._run(() => this._call("save"), `${SAVED}. Migraine log concluded.`);
      return;
    }
    this._run(() => this._concludeWork(), `${SAVED}. Migraine log concluded.`);
  }

  /**
   * What Conclude does (with the conclude action): end the person's log in
   * progress, and leave its screen. Every change there is saved as it's made,
   * so nothing unsaved is lost. Used by Conclude and Send and conclude.
   */
  async _concludeWork() {
    const { id } = this._ctx();
    await this._call("conclude");
    this._live._leaveLog(id);
  }

  /** A log was concluded or deleted here: don't show it as in progress any more. */
  _leaveLog(id) {
    if (this._unfinished?.entry_id === id) this._unfinished = null;
    if (this._view === "finish" && this._finish?.id === id) this._closeFinish();
  }

  /** Delete this log: the one on the attack screen, open or saved, after asking. */
  _askDeleteLog() {
    const { finish, id, onset } = this._ctx();
    const when = onset ? ` that ${this._startedText(onset).replace(/^S/, "s")}` : "";
    this._ask({
      title: "Delete this log?",
      text: `The log${when} will be deleted, with its medications, check-ins and notes. This can't be undone.`,
      confirm: "Delete",
      run: () =>
        this._run(async () => {
          if (finish) await this._call("delete_entry", { entry_id: id });
          else await this._call("discard");
          this._live._leaveLog(id);
        }, "Log deleted."),
    });
  }

  /* --- Reopening a concluded log --------------------------------------- */

  /**
   * Whether a listed attack can be reopened: concluded, begun within the last
   * 72 hours, and nothing else in progress. The caller sees to it that it's
   * the newest; the integration checks all of it again.
   */
  _canReopen(listed) {
    if (!this._has("reopen") || this._api !== true || !listed?.concluded_at) return false;
    if (this._isOpen || this._person?.current_entry_id || this._unfinishedNow) return false;
    return unfinishedOnset(listed.onset, new Date());
  }

  /** The newest saved attack, for the main screen's Reopen. Asked for again after each change to the log. */
  async _loadNewest() {
    if (!this._newestStale || this._api !== true || !this._has("reopen")) return;
    this._newestStale = false;
    const person = this._entityId;
    try {
      const response = await this._call(
        "list_entries",
        { people: [person], status: "saved", limit: 1 },
        { response: true, target: false },
      );
      if (person !== this._entityId || this._newestStale) return; // it changed meanwhile
      this._newest = (response?.entries || []).pop() || null;
      this._render();
    } catch (_err) {
      this._newestStale = true; // on a later redraw
    }
  }

  _reopenHtml(listed) {
    const onset = parseTime(listed.onset);
    this._renderAt(new Date(onset.getTime() + UNFINISHED_HOURS * 3600 * 1000)); // not after that
    return `<button data-action="reopen" data-entry="${esc(listed.entry_id)}" aria-describedby="reopen-hint" ${this._disabled()}>Reopen this log</button>
  <p class="hint" id="reopen-hint">${esc(this._startedText(onset))}. Everything recorded in it is kept.</p>`;
  }

  _reopen(entryId) {
    this._run(async () => {
      await this._call("reopen", { entry_id: entryId });
      const card = this._live;
      card._newest = null;
      if (card._view === "history") card._view = "main";
    }, `${SAVED}. The log is open again, with everything recorded in it.`);
  }

  /** edit_entry on the attack being finished. */
  _editFinish(data) {
    return this._call("edit_entry", { entry_id: this._finish.id, ...data });
  }

  /* --- Check-ins --------------------------------- */

  /**
   * The person's next check-in ({kind, due_at, entry_id, ...}) from the
   * people data (kept current by the subscription), else the entry's.
   */
  _checkInNext() {
    if (!this._has("check_in")) return null;
    const entries = [this._finish?.entry, this._openEntry, this._unfinished];
    return this._person?.check_in_due || entries.find((e) => e?.check_in_due)?.check_in_due || null;
  }

  /** Whether the next check-in is due now; if not, when (and whether quiet hours deferred it). */
  _checkInState(now = new Date()) {
    const due = this._checkInNext();
    const next = due || this._person?.next_check_in || null;
    if (!next) return null;
    const dueAt = parseTime(next.due_at);
    return { next, dueAt, due: Boolean(due) && (!dueAt || dueAt <= now), deferred: this._afterQuiet(dueAt) };
  }

  /**
   * Whether a check-in time was moved to the end of quiet hours (the
   * integration moves a time inside them to their end: quiet_end, HH:MM).
   */
  _afterQuiet(dueAt) {
    const end = this._person?.quiet_end;
    if (!dueAt || !end) return false;
    const haZone = this._hass?.config?.time_zone || undefined;
    return toInput(dueAt, haZone).slice(11, 16) === String(end).slice(0, 5);
  }

  /** The check-in prompt at the top of the card, when one is due. */
  _renderCheckInArea() {
    if (!this._has("check_in")) return "";
    const state = this._checkInState();
    if (state?.dueAt && !state.due) this._renderAt(state.dueAt); // show it when it's due
    return state?.due ? this._renderCheckIn(state.next.kind) : "";
  }

  /** Under How it's going: Check in now (or its questions), and when the next one is. */
  _renderCheckInNow(ctx) {
    if (!this._has("check_in") || (ctx.finish && !this._isCurrent(ctx.id))) return "";
    const state = this._checkInState();
    if (state?.due) return ""; // it's at the top
    if (this._checkInManual) return this._renderCheckIn("manual");
    const when = state?.dueAt ? this._startedText(state.dueAt).replace(/^Started /, "") : "";
    return `<div class="stack">
  <button data-action="check-in-manual" ${this._disabled()}>Check in now</button>
  ${when ? `<p class="hint" id="checkin-next">Next check-in ${esc(when)}${state.deferred ? " (after quiet hours)" : ""}</p>` : ""}
</div>`;
  }

  _renderCheckIn(rawKind) {
    const kind = checkInKind(rawKind);
    const draft = this._checkIn;
    const chips = (name, legend, choices, value) => `<fieldset>
  <legend>${esc(legend)}</legend>
  <div class="even ${choices.length === 3 ? "three" : ""}" style="--n: ${choices.length}">${choices
    .map(
      ([v, label], i) => `<label class="chip"><input type="radio" name="${name}" id="${name}-${i}" value="${v}" data-field="${name}"
        ${value === v ? "checked" : ""}><span>${esc(label)}</span></label>`,
    )
    .join("")}</div>
</fieldset>`;
    const nextDay = kind === "next_day";
    const ready = draft.pain && draft.function && (!nextDay || draft.back);
    const offer = this._concludeOffer(kind);
    this._offerNow = offer;
    return `<section class="checkin" id="checkin" aria-labelledby="ci-h">
  <h3 id="ci-h">${esc(CHECK_IN_TITLES[kind])}</h3>
  ${chips("ci-pain", "Pain now", PAIN_CHOICES, draft.pain)}
  ${chips("ci-function", "How are you functioning?", FUNCTION_CHOICES, draft.function)}
  ${
    nextDay
      ? `${chips("ci-back", "Back to normal?", BACK_CHOICES, draft.back)}
  <label for="ci-note">Note <span class="hint">(optional)</span>
    <textarea id="ci-note" data-field="ci-note" maxlength="500">${esc(draft.note)}</textarea>
  </label>`
      : ""
  }
  <div class="row">
    <button class="go" data-action="check-in-send" ${ready && !this._busy ? "" : "disabled"}>Send</button>
    ${kind === "manual" ? `<button class="quiet" data-action="check-in-cancel" ${this._disabled()}>Cancel</button>` : ""}
  </div>
  ${
    offer
      ? `<div class="conclude-offer" id="ci-offer">
    <p>Would you like to conclude this migraine log?</p>
    <button class="block" data-action="check-in-conclude" ${ready && !this._busy ? "" : "disabled"}>Send and conclude</button>
  </div>`
      : ""
  }
</section>`;
  }

  /**
   * Offer "Send and conclude" under Send (so Send and Cancel never move):
   * only for pain None and function Normal (and, on the next-day
   * check-in, not "Not yet" back to normal), only with both actions, and
   * only when the check-in and conclude act on the same log: the person's
   * newest log that isn't concluded.
   */
  _concludeOffer(kind) {
    const draft = this._checkIn;
    if (draft.pain !== "none" || draft.function !== "normal") return false;
    if (checkInKind(kind) === "next_day" && draft.back === "not_yet") return false;
    if (!this._has("check_in") || !this._has("conclude")) return false;
    const current = this._person?.current_entry_id;
    if (!current) return false;
    const state = this._checkInState();
    if (state?.due && state.next?.entry_id && state.next.entry_id !== current) return false;
    return true;
  }

  /** Past check-ins as a short timeline, oldest first. */
  _renderCheckIns(entry) {
    const list = entry?.checkins || entry?.check_ins || [];
    if (!list.length) return "";
    const onset = parseTime(entry.onset);
    const rows = list
      .map((c) => `<li>${esc(checkInLine(c, onset))}${c.note ? `<br><span class="hint">${esc(c.note)}</span>` : ""}</li>`)
      .join("");
    return `<div><h3>Check-ins</h3><ul class="recent" aria-label="Check-ins">${rows}</ul></div>`;
  }

  /** Send the check-in: one tap per answer, then Send. */
  _sendCheckIn() {
    this._run(() => this._checkInWork(), `${SAVED}. Check-in sent, thank you.`);
  }

  /**
   * Send and conclude: the check-in first (with its note and back to
   * normal), then what Conclude does. If the check-in fails, nothing is
   * concluded and the answers stay. If the check-in is sent but conclude
   * fails, the answers are cleared (so it can't be sent twice) and the
   * message says so. A second tap does nothing while the first runs.
   */
  _sendCheckInAndConclude() {
    if (this._busy) return;
    this._run(async () => {
      await this._checkInWork();
      try {
        await this._concludeWork();
      } catch (err) {
        throw new Error(`Check-in sent, but the migraine log isn't concluded: ${errorText(err)}`);
      }
    }, `${SAVED}. Check-in sent and migraine log concluded.`);
  }

  /** The check-in itself; the answers are cleared only once it's sent. */
  async _checkInWork() {
    const state = this._checkInState();
    const manual = !state?.due;
    const kind = manual ? "manual" : state.next.kind;
    const draft = { ...this._checkIn };
    // check_in goes to the person's log in progress.
    const data = { pain: draft.pain, function: draft.function, kind };
    if (checkInKind(kind) === "next_day") {
      data.back_to_normal = draft.back;
      if (draft.note.trim()) data.note = draft.note.trim();
    }
    const clear = () => {
      const card = this._live;
      if (sameValue(card._checkIn, draft)) card._checkIn = emptyCheckIn();
      card._checkInManual = false;
    };
    await this._call("check_in", data, { clear });
    clear();
    const card = this._live;
    if (card._person) card._person.check_in_due = null; // until the integration says what's next
    await card._refreshPerson();
  }

  /* --- Rendering ------------------------------------------------------ */

  _render() {
    if (!this._config || !this._hass) return;
    this._showCurrent();
    this._offerNow = false; // set again if a check-in shows the conclude offer
    const root = this.shadowRoot;
    // Keep focus and caret across a re-render.
    const active = root.activeElement;
    const focusKey = focusSelector(active);
    let caret = null;
    try {
      if (active && typeof active.selectionStart === "number") caret = [active.selectionStart, active.selectionEnd];
    } catch (_err) {
      caret = null;
    }

    let body;
    const starting = this._hass?.config?.state && this._hass.config.state !== "RUNNING";
    const noEntity = !this._entities || !this._attack;
    if (!noEntity) this._entityMissingSince = 0;
    else if (!this._entityMissingSince) this._entityMissingSince = Date.now();
    // Just after a restart the entity can be missing for a moment: wait a little before "Can't find".
    const justMissing = noEntity && Date.now() - this._entityMissingSince < ENTITY_GRACE_MS;
    if (!this._entityId) body = this._renderSetup("Pick a person in the card's settings.");
    else if (((noEntity || !this._apiKnown) && starting) || justMissing) {
      body = this._renderSetup("Connecting to Migraine Barometer…");
    } else if (!this._entities || !this._attack || (this._api !== true && this._personMissing)) {
      body = this._renderSetup(
        `Can't find the Migraine Barometer person for <code>${esc(this._entityId)}</code>. ` +
          "Pick the person again in the card's settings.",
      );
    } else if (this._attack.state === "unavailable") {
      body = this._renderSetup(
        `${esc(this._entities.name)}'s log isn't available right now. Check Settings > Devices &amp; services.`,
      );
    } else if (this._view === "history") body = this._renderHistory();
    else if (this._view === "finish") body = (this._isCurrent(this._finish?.id) ? this._renderCheckInArea() : "") + this._renderFinish();
    else if (this._isOpen) body = this._renderCheckInArea() + this._renderOpen();
    else body = this._renderCheckInArea() + this._renderIdle();

    const old =
      this._api === false
        ? `<p class="hint">Restart Home Assistant to finish updating Migraine Barometer. Until then, some details are missing here.</p>`
        : "";
    // Only the card's inside is redrawn. Making a new <ha-card> each time
    // left the page one frame without the card's content (until ha-card
    // drew itself again), so the page shrank and the browser jumped to
    // the top.
    const shell = this._shell(root);
    // Not measured by a card that has just taken over (or isn't on the page
    // yet): asking makes the browser lay out a page that's short just then,
    // and jump to its top.
    const drawn = shell.drawn && !this._settling && this.isConnected !== false;
    shell.drawn = true;
    const scroller = document.scrollingElement;
    const scrollTop = drawn ? scroller?.scrollTop : undefined;
    const height = drawn ? shell.stack.offsetHeight : 0;
    if (height) shell.stack.style.minHeight = `${height}px`; // no shrink mid-redraw
    shell.card.setAttribute("aria-busy", String(this._busy));
    if (!this._drawAround(shell.stack, `${old}${body}`)) shell.stack.innerHTML = `${old}${body}`;
    shell.live.textContent = this._busy ? "Working…" : "";
    const unsure = this._renderUnsure();
    if (unsure !== (shell.shown || "")) shell.unsure.innerHTML = unsure; // read out once
    shell.shown = unsure;
    // The conclude offer under a check-in: announced once when it appears.
    const offerShown = Boolean(this._offerNow);
    if (offerShown && !this._offerWas && !this._busy) {
      const frame = window.requestAnimationFrame?.bind(window) || ((cb) => window.setTimeout(cb, 16));
      frame(() => {
        shell.live.textContent = "You can also conclude this migraine log: Send and conclude is below Send.";
      });
    }
    this._offerWas = offerShown;
    shell.dialogs.innerHTML = this._renderDialog();
    this._placeMessage(root);
    this._announce(shell);
    if (scroller && scrollTop !== undefined && scroller.scrollTop !== scrollTop) scroller.scrollTop = scrollTop;
    this._afterLayout(() => {
      shell.stack.style.minHeight = "";
    });

    if (active) {
      // Keep focus where it was, so keyboard and screen-reader users aren't
      // sent back to the top of the page after each tap. If that control
      // is gone (the screen changed), move to the new screen's heading.
      const el =
        (focusKey && root.querySelector(focusKey)) ||
        root.querySelector("h2") ||
        root.querySelector('[data-action="start"]');
      if (el && el !== root.activeElement && !opensPicker(el)) {
        el.focus({ preventScroll: true });
        if (caret) {
          try {
            el.setSelectionRange(caret[0], caret[1]);
          } catch (_err) {
            /* not a text box */
          }
        }
      }
    }
    const dialog = root.querySelector("dialog");
    if (dialog) {
      dialog.addEventListener("cancel", () => this._cancelDialog());
      if (this.isConnected !== false) dialog.showModal?.(); // a replaced card can't open one
    } else if (this._message?.reveal) {
      // Only once the redraw has been laid out, or the scroll is measured
      // against a page that isn't its full height yet.
      this._afterLayout(() => this._revealError(root));
    }
  }

  /**
   * Redraw everything but the list (select) in use. An iPhone keeps a list's
   * picker open, and in the way, when the list is replaced under it. False
   * if none is in use: redraw it all.
   */
  _drawAround(stack, html) {
    const list = this._picking;
    if (!list || !stack.contains(list)) return false;
    const next = document.createElement("template");
    next.innerHTML = html;
    const twin = next.content.querySelector(`#${list.id}`);
    window.clearTimeout(this._pickTimer);
    if (!twin) {
      // Another screen (the attack was concluded elsewhere, say): not under
      // an open picker. Messages and questions still show.
      this._owed = true;
      this._pickSince ||= Date.now();
      this._pickTimer = window.setTimeout(() => this._letGo(), Math.max(0, this._pickSince + LIST_WAIT_MS - Date.now()));
      stack.querySelector(".message")?.remove();
      return true;
    }
    this._pickTimer = null;
    this._pickSince = 0;
    for (let was = list, now = twin; was !== stack; was = was.parentNode, now = now.parentNode) {
      for (const node of [...was.parentNode.childNodes]) if (node !== was) node.remove();
      const around = [...now.parentNode.childNodes];
      was.before(...around.slice(0, around.indexOf(now)));
      was.after(...around.slice(around.indexOf(now) + 1));
    }
    const names = (el) => JSON.stringify([...el.options].map((o) => [o.value, o.textContent]));
    this._owed = names(list) !== names(twin); // new options wait until it's left
    const { value } = twin;
    if (list.value !== value) {
      // The card moved on (the picked attack was deleted elsewhere, say):
      // the list has to match what's around it, so its options can't wait.
      if (this._owed) list.replaceChildren(...twin.childNodes);
      list.value = value;
      this._owed = false;
    }
    if (this._busy) list.setAttribute("aria-disabled", "true");
    else list.removeAttribute("aria-disabled");
    return true;
  }

  /** The list isn't in use any more: draw what waited for it. */
  _letGo() {
    this._picking = null;
    window.clearTimeout(this._pickTimer);
    this._pickTimer = null;
    this._pickSince = 0;
    if (!this._owed) return;
    this._owed = false;
    window.setTimeout(() => this._render(), 0); // after the tap that ended it
  }

  /** The card's frame, made once: style, ha-card, its body and live region. */
  _shell(root) {
    if (!this._frame || this._frame.root !== root || !root.contains(this._frame.card)) {
      root.innerHTML = `<style>${STYLES}</style>
<ha-card>
  <div class="unsure" aria-live="polite" data-live="unsure"></div>
  <div class="stack"></div>
  <div class="visually-hidden" aria-live="polite" data-live="busy"></div>
  <div class="visually-hidden" aria-live="polite" data-live="say"></div>
  <div class="visually-hidden" role="alert" data-live="alert"></div>
</ha-card>
<div class="dialogs"></div>`;
      this._frame = {
        root,
        card: root.querySelector("ha-card"),
        stack: root.querySelector("ha-card > .stack"),
        unsure: root.querySelector('[data-live="unsure"]'),
        live: root.querySelector('[data-live="busy"]'),
        say: root.querySelector('[data-live="say"]'),
        alert: root.querySelector('[data-live="alert"]'),
        dialogs: root.querySelector(".dialogs"),
      };
    }
    return this._frame;
  }

  /** Run fn after the browser has laid out and painted (two frames). */
  _afterLayout(fn) {
    const frame = window.requestAnimationFrame?.bind(window) || ((cb) => window.setTimeout(cb, 16));
    frame(() => frame(fn));
  }

  /**
   * A new error is never left off screen: focus its field (the first
   * invalid one) and scroll it to the middle, or else scroll the message
   * into view if it's outside the window. Once per error.
   */
  _revealError(root) {
    const m = this._message;
    if (!m?.reveal) return;
    m.reveal = false;
    const field = m.focus ? root.getElementById?.(m.focus) || root.querySelector(`#${CSS.escape(m.focus)}`) : null;
    if (field) {
      field.focus({ preventScroll: true });
      field.scrollIntoView?.({ block: "center" });
      return;
    }
    const box = root.querySelector(".message");
    if (!box) return;
    const rect = box.getBoundingClientRect?.();
    const height = window.innerHeight || document.documentElement?.clientHeight || 0;
    if (!rect || rect.top < 0 || rect.bottom > height) box.scrollIntoView?.({ block: "center" });
  }

  _renderSetup(text) {
    return `<h2 tabindex="-1">Migraine Barometer</h2><p>${text}</p>`;
  }

  /** While an action runs, controls say so but stay focusable. */
  _disabled() {
    return this._busy ? 'aria-disabled="true"' : "";
  }

  _renderIdle() {
    const name = esc(this._entities.name);
    if (!this._apiKnown || this._waitingForCurrent) {
      // A saved log may exist: no new one until we know.
      return `
<section>
  <button class="start" data-action="start" disabled aria-describedby="start-who">
    ${HEAD_ICON}
    <span>I'm having a migraine</span>
  </button>
  <p id="start-who" class="muted" role="status">${name} · Connecting to Migraine Barometer…</p>
  <button data-action="history" disabled>History</button>
</section>`;
    }
    const days = this._state("days_since_last_attack");
    const daysNum = Number(days?.state);
    const line =
      days && days.state !== "unknown" && days.state !== "unavailable" && !Number.isNaN(daysNum)
        ? `${daysNum} ${daysNum === 1 ? "day" : "days"} since the last attack`
        : "No attacks logged yet";
    this._loadNewest();
    return `
<section>
  <button class="start" data-action="start" ${this._disabled()} aria-describedby="start-who">
    ${HEAD_ICON}
    <span>I'm having a migraine</span>
  </button>
  <p id="start-who" class="muted">${name} · starts now and records the conditions</p>
  <p class="big">${esc(line)}</p>
  <button data-action="history" ${this._disabled()}>History</button>
  ${this._canReopen(this._newest) ? this._reopenHtml(this._newest) : ""}
</section>`;
  }

  /** "Started 7:05 AM", with the day when it wasn't today. */
  _startedText(onset) {
    if (!onset) return "";
    const tz = timeZoneOf(this._hass);
    const today = toInput(new Date(), tz).slice(0, 10) === toInput(onset, tz).slice(0, 10);
    return `Started ${today ? fmtTime(this._hass, onset) : fmtDayTime(this._hass, onset)}`;
  }

  /* --- Field inputs (shared by the open attack and History) ----------- */

  /**
   * One field's input. scope "o" (open attack: each change is saved
   * straight away) or "h" (History: a draft until Save changes).
   */
  _fieldHtml(scope, field, value) {
    const key = field.key;
    const id = `${scope}-${key}`;
    const data = `data-scope="${scope}" data-key="${esc(key)}" data-kind="${esc(field.kind)}"`;
    const hint = fieldHint(key);
    const hintHtml = hint ? `<span class="hint" id="${id}-hint">${esc(hint)}</span>` : "";
    const described = hint ? `aria-describedby="${id}-hint"` : "";
    const tz = timeZoneOf(this._hass);
    const clear = (label) =>
      `<button class="small quiet" data-action="clear-field" ${data} aria-label="Clear ${esc(label)}" ${this._disabled()}>Clear</button>`;

    switch (field.kind) {
      case "boolean":
      case "select": {
        const options =
          field.kind === "boolean"
            ? [["true", "Yes"], ["false", "No"]]
            : (field.options || []).map((o) => [o, optionLabel(key, o)]);
        const current = value === true ? "true" : value === false ? "false" : (value ?? "");
        const chips = [["", "Not recorded"], ...options]
          .map(
            ([v, label], i) => `<label class="chip"><input type="radio" name="${id}" id="${id}-${i}" value="${esc(v)}" ${data}
              ${String(current) === v ? "checked" : ""}><span>${esc(label)}</span></label>`,
          )
          .join("");
        return `<fieldset ${described}><legend class="q">${esc(fieldLabel(key))}</legend>${hintHtml}<div class="chips">${chips}</div></fieldset>`;
      }
      case "multiselect": {
        const picked = Array.isArray(value) ? value : [];
        const chips = (field.options || [])
          .map(
            (o, i) => `<label class="chip"><input type="checkbox" name="${id}" id="${id}-${i}" value="${esc(o)}" ${data}
              ${picked.includes(o) ? "checked" : ""}><span>${esc(optionLabel(key, o))}</span></label>`,
          )
          .join("");
        return `<fieldset ${described}><legend class="q">${esc(fieldLabel(key))}</legend>${hintHtml}<div class="chips">${chips}</div></fieldset>`;
      }
      case "number": {
        const min = field.min ?? 0;
        const max = field.max ?? 10;
        const step = field.step ?? 1;
        if (max - min <= 10 && step === 1) {
          const shown = isEmpty(value) ? "Not set" : `${value}/${max}`;
          // Not a <label>: a browser passes a tap on a label (its name, or
          // the "Not set" beside the slider) on to the slider as a click,
          // which saved 0. aria-labelledby names it instead.
          return `<div class="field"><span class="q" id="${id}-name">${esc(fieldLabel(key))}</span>${hintHtml}
  <span class="severity"><input id="${id}" type="range" aria-labelledby="${id}-name"${isEmpty(value) ? ' class="unset"' : ""} min="${min}" max="${max}" step="${step}" value="${isEmpty(value) ? min : esc(value)}" ${data} ${described}
    aria-valuetext="${isEmpty(value) ? "Not set" : `${esc(value)} out of ${max}`}">
  <output for="${id}">${esc(shown)}</output>${isEmpty(value) ? "" : clear(fieldLabel(key))}</span>
</div>`;
        }
        const typed = this._typing[id];
        return `<label for="${id}"><span class="q">${esc(fieldLabel(key))}</span>${hintHtml}
  <span class="unit"><input id="${id}" type="number" inputmode="decimal" min="${min}" max="${max}" step="${step}"
    value="${esc(typed ?? value ?? "")}" ${data} ${described}>${field.unit ? `<span>${esc(field.unit)}</span>` : ""}</span>
</label>`;
      }
      case "time": {
        const date = parseTime(value);
        return `<label for="${id}"><span class="q">${esc(fieldLabel(key))}</span>${hintHtml}
  <span class="with-clear"><input id="${id}" type="datetime-local" value="${esc(toInput(date, tz))}" max="${esc(toInput(new Date(), tz))}" ${data} ${described}>
  ${date ? clear(fieldLabel(key)) : ""}</span>
</label>`;
      }
      case "text":
      default: {
        const typed = this._typing[id];
        const saveHint = scope === "h" ? "" : "Saved when you leave the box.";
        const hints = [hint, saveHint].filter(Boolean).join(" ");
        return `<label for="${id}"><span class="q">${esc(fieldLabel(key))}</span>${hints ? `<span class="hint" id="${id}-hint">${esc(hints)}</span>` : ""}
  <textarea id="${id}" maxlength="${field.max_length ?? 2000}" ${data} ${hints ? `aria-describedby="${id}-hint"` : ""}>${esc(typed ?? value ?? "")}</textarea>
</label>`;
      }
    }
  }

  /** The person's other fields, grouped, each group folded away. */
  _groupedFields(scope, values, skip, prefix) {
    const groups = new Map();
    for (const field of this._fields) {
      if (skip.has(field.key)) continue;
      if (!groups.has(field.group)) groups.set(field.group, []);
      groups.get(field.group).push(field);
    }
    return [...groups.entries()]
      .map(([group, fields]) => {
        const sectionId = `${prefix}-${group}`;
        const filled = fields.filter((f) => !isEmpty(values[f.key])).length;
        const count = filled ? ` · ${filled} recorded` : "";
        return `<details data-section="${sectionId}" ${this._openSections.has(sectionId) ? "open" : ""}>
  <summary>${esc(GROUP_LABELS[group] || group)}<span class="hint">&nbsp;${esc(count)}</span></summary>
  <div class="stack">${fields.map((f) => this._fieldHtml(scope, f, values[f.key])).join("")}</div>
</details>`;
      })
      .join("");
  }

  /* --- The open attack ------------------------------------------------ */

  /** An attack that's stored as saved, on the attack screen. */
  _renderFinish() {
    const name = esc(this._entities.name);
    const { from, entry, retrying } = this._finish || {};
    const back = `<div class="nav"><button class="quiet" data-action="finish-done" aria-label="Back to ${name}'s ${from === "history" ? "history" : "main screen"}">← Back</button></div>`;
    if (!entry) {
      // A deleted attack goes straight back (see _loadFinish); this only waits.
      return retrying
        ? `${back}<p role="status">Couldn't load the attack yet. Trying again…</p>`
        : `${back}<p role="status">Loading the attack…</p>`;
    }
    // The one in progress has nowhere to go back to: this is its screen.
    return `${from === "history" ? back : ""}${this._renderOpen(this._ctx())}`;
  }

  /**
   * The attack screen: medication, aura, how it's going, then the ending.
   * That's the usual order, not steps: anything can be filled in any time,
   * and everything is saved as it's tapped.
   */
  _renderOpen(ctx = this._ctx()) {
    const hass = this._hass;
    const { onset, ended, scope } = ctx;
    const entry = ctx.entry;
    const older = ctx.finish && this._finish?.from === "history";
    if (ctx.finish && !older && onset) this._renderAt(new Date(onset.getTime() + UNFINISHED_HOURS * 3600 * 1000)); // back to normal then
    const summary = entry ? entrySummary(hass, entry) : localizeSummary(hass, ctx.summary, ctx.summaryOnset);
    const heading = ended
      ? `Headache eased at ${esc(fmtTime(hass, ended))} — conclude the log when you're ready`
      : "Migraine in progress";
    const tz = timeZoneOf(hass);
    const now = new Date();
    const values = entry?.fields || {};
    const name = esc(this._entities.name);
    const busy = this._disabled();

    // Medication
    const meds = this._medications;
    const noMeds =
      this._api === true && !meds.length
        ? `<p class="hint">No medications are set up for ${name}. Add them under Settings > Devices &amp; services > Migraine Barometer > ${name} > Reconfigure. You can still type one: pick "Another medication…".</p>`
        : "";
    const choice = this._med.choice || (meds.length ? "" : OTHER);
    const options = [
      meds.length ? `<option value="" ${choice === "" ? "selected" : ""}>Pick a medication…</option>` : "",
      ...meds.map((m) => `<option value="${esc(m)}" ${choice === m ? "selected" : ""}>${esc(m)}</option>`),
      `<option value="${OTHER}" ${choice === OTHER ? "selected" : ""}>Another medication…</option>`,
    ].join("");
    const medTime = this._med.follow ? now : this._med.time || now;
    const canLog = (choice && choice !== OTHER) || (choice === OTHER && this._med.other.trim());
    // Doses so far, each with how long ago: what a second dose depends on.
    const taken = (entry?.medications || [])
      .map((m) => {
        const time = parseTime(m.time);
        return `<li>${esc(m.name)} · ${esc(fmtTime(hass, time))}${
          time ? ` <span class="ago" data-time="${esc(m.time)}">(${esc(agoText(time, now))})</span>` : ""
        }</li>`;
      })
      .join("");
    const remember =
      choice === OTHER
        ? this._canRemember
          ? `<label class="inline" for="med-remember"><input id="med-remember" data-field="med-remember" type="checkbox" ${this._med.remember ? "checked" : ""}>
    <span>Remember for next time <span class="hint">(adds it to ${name}'s list)</span></span></label>`
          : `<p class="hint">To keep it as an option, add it to ${name}'s list under Reconfigure.</p>`
        : "";

    // How it's going
    const severity = this._field("headache_severity");
    const notes = this._field("notes");
    const more = this._groupedFields(scope, values, QUICK_FIELDS, scope);
    const askNew = !older && (ctx.finish || this._has("conclude"));

    return `
<section>
  <div class="status" role="status">
    <h2 tabindex="-1">${heading}</h2>
    ${onset ? `<p>${esc(this._startedText(onset))}</p>` : ""}
    ${older && !this._isConcluded(entry) ? `<p><span class="badge">In progress</span> ${esc(this._openLogText())}</p>` : ""}
    ${summary ? `<p class="muted">${esc(summary)}</p>` : ""}
    <p>Everything saves as you go. You can close this any time and come back.</p>
  </div>
  ${
    this._api !== true || !ctx.id
      ? ""
      : this._stepEdit === "onset"
        ? `<div class="step" id="onset-box">${this._stepEditor("onset", false)}</div>`
        : `<div id="onset-box"><button class="small quiet" data-action="step-edit" data-step="onset" ${busy}>Change start time</button></div>`
  }
</section>
<section aria-labelledby="med-h">
  <h3 id="med-h">Medication</h3>
  ${noMeds}
  ${taken ? `<ul class="recent" aria-label="Taken so far">${taken}</ul>` : ""}
  <label for="med-choice">Which medication
    <select id="med-choice" data-field="med-choice" ${busy}>${options}</select>
  </label>
  ${
    choice === OTHER
      ? `<label for="med-other">Medication name
    <input id="med-other" data-field="med-other" type="text" maxlength="100" autocomplete="off" value="${esc(this._med.other)}">
  </label>`
      : ""
  }
  ${remember}
  <label for="med-time">Taken at
    <span class="hint" id="med-time-hint">${this._med.follow ? FOLLOW_HINT : "As set"}</span>
    <input id="med-time" data-field="med-time" type="datetime-local" aria-describedby="med-time-hint"
      value="${esc(toInput(medTime, tz))}" max="${esc(toInput(now, tz))}">
  </label>
  <button class="primary" data-action="medication" ${canLog && !this._busy ? "" : "disabled"}>Took medication</button>
</section>
<section aria-labelledby="aura-h">
  <h3 id="aura-h">Aura</h3>
  ${this._renderAura(values, ctx)}
</section>
<section aria-labelledby="more-h">
  <h3 id="more-h">How it's going</h3>
  ${severity ? this._fieldHtml(scope, severity, values.headache_severity) : ""}
  ${notes ? this._fieldHtml(scope, notes, values.notes) : ""}
  ${this._renderCheckIns(entry)}
  ${this._renderCheckInNow(ctx)}
  ${more ? `<h3>More details</h3>${more}` : ""}
  ${this._moreQuestions()}
</section>
<section aria-labelledby="ending-h">
  <h3 id="ending-h">Ending</h3>
  ${this._renderEnding(ended, ctx)}
</section>
<section aria-label="This log">
  ${older ? "" : `<button data-action="history" ${busy}>History</button>`}
  ${askNew ? `<button class="quiet" data-action="ask-start-new" ${busy}>This is a new migraine</button>` : ""}
  <button class="danger" data-action="ask-delete-log" ${busy}>Delete this log</button>
</section>`;
  }

  /** Where more questions can be switched on, when a common group is off for this person. */
  _moreQuestions() {
    const groups = this._person?.groups || {};
    const off = ["common_triggers", "symptom_detail"].filter((group) => groups[group] === false);
    if (!off.length) return "";
    const name = esc(this._entities.name);
    return `<p class="hint" id="more-questions">More questions can be switched on: ${off.map((group) => GROUP_LABELS[group]).join(" and ")}. An administrator does it on the Migraine Barometer page (Settings > Devices &amp; services): the gear next to ${name} > Change settings.</p>`;
  }

  /** The time box for the start, the aura's end or the headache easing. */
  _stepEditor(step, done) {
    const busy = this._disabled();
    const title = { onset: "When did it start?", aura: "When did the aura end?", end: "When did the headache ease?" }[step];
    const hint = step === "onset" ? "The weather recorded at the start stays as it is. It isn't taken again for the new time." : "";
    return `<div class="stack">
  <label for="step-time">${title}
    ${hint ? `<span class="hint" id="step-hint">${hint}</span>` : ""}
    <input id="step-time" data-field="step-time" type="datetime-local" ${hint ? 'aria-describedby="step-hint"' : ""} value="${esc(this._stepValue || "")}" max="${esc(toInput(new Date(), timeZoneOf(this._hass)))}">
  </label>
  <div class="row">
    <button class="primary" data-action="step-save" data-step="${step}" ${busy}>Save time</button>
    ${done ? `<button class="danger" data-action="step-clear" data-step="${step}" ${busy}>Clear</button>` : ""}
    <button class="quiet" data-action="step-cancel" ${busy}>Cancel</button>
  </div>
</div>`;
  }

  /** One thing that happens in an attack: its status and its buttons, or its time box. */
  _stepBox(id, step, { title, done, status, buttons, help = "" }) {
    return `<div class="step ${done ? "done" : ""}" id="${id}">
  <div class="step-head">${done ? `<span class="mark" aria-hidden="true">✓</span>` : ""}
    <span><strong>${title}</strong><br><span class="hint">${esc(status)}</span></span></div>
  ${help ? `<p class="hint">${esc(help)}</p>` : ""}
  ${step && this._stepEdit === step ? this._stepEditor(step, done) : buttons ? `<div class="row">${buttons}</div>` : ""}
</div>`;
  }

  _renderAura(values, ctx) {
    const busy = this._disabled();
    const aura = parseTime(ctx.entry?.aura_end);
    const auraFromSummary = !ctx.finish && !ctx.entry && /Aura ended/.test(ctx.summary || "");
    const noAura = values.aura_side === "none";
    const done = Boolean(aura) || noAura || auraFromSummary;
    return this._stepBox("aura-box", "aura", {
      title: "Aura ended",
      done,
      status: aura ? `At ${fmtTime(this._hass, aura)}` : noAura ? "No aura this time" : done ? "Recorded" : "Not yet",
      help: done ? "" : AURA_HELP,
      buttons:
        noAura && !aura
          ? `<button class="small" data-action="no-aura-undo" ${busy}>Undo "no aura"</button>`
          : done
            ? `<button class="small" data-action="step-edit" data-step="aura" ${busy}>Change</button>`
            : `<button data-action="aura-ended" ${busy}>Aura ended now</button>
    <button class="small" data-action="step-edit" data-step="aura" ${busy}>Earlier…</button>
    ${this._field("aura_side") ? `<button class="small quiet" data-action="no-aura" ${busy}>No aura</button>` : ""}`,
    });
  }

  /** Headache eased (when the person's fields include an end time), and Conclude migraine log. */
  _renderEnding(ended, ctx) {
    const busy = this._disabled();
    const boxes = [];
    if (this._field("end_time")) {
      const source = EASED_SOURCES[easedSource(ctx.entry)] || "";
      boxes.push(
        this._stepBox("eased-box", "end", {
          title: `Headache eased <span class="hint">(optional)</span>`,
          done: Boolean(ended),
          status: ended ? [`At ${fmtTime(this._hass, ended)}`, source].filter(Boolean).join(" · ") : "Not yet",
          help: ended ? "" : EASED_HELP,
          buttons: ended
            ? `<button class="small" data-action="step-edit" data-step="end" ${busy}>Change</button>`
            : `<button data-action="eased-now" ${busy}>Now</button>
    <button class="small" data-action="step-edit" data-step="end" ${busy}>Earlier…</button>
    ${this._has("conclude") ? `<button class="small" data-action="eased-slept" ${busy}>Slept it off</button>` : ""}`,
        }),
      );
    }
    // conclude acts on the person's log in progress, so
    // an older one (picked in History) is left to Headache eased.
    const canConclude = !ctx.finish || (this._has("conclude") && this._isCurrent(ctx.id));
    boxes.push(
      this._stepBox("conclude-box", "", {
        title: "Conclude migraine log",
        done: false,
        status: !canConclude
          ? "This log stays in progress until the headache has eased."
          : `Ends the log, whether or not the headache has eased.${
            this._has("conclude") ? ` If you don't, it's concluded by itself ${UNFINISHED_HOURS} hours after the start.` : ""
          }`,
        buttons: canConclude ? `<button data-action="conclude" ${busy}>Conclude migraine log</button>` : "",
      }),
    );
    return boxes.join("");
  }

  /* --- History -------------------------------------------------------- */

  async _loadHistory() {
    if (this._history.loading) {
      // Fetch again once the current fetch ends, so a change isn't missed.
      this._history.again = true;
      return this._history.loading;
    }
    this._history.loading = this._fetchHistory();
    return this._history.loading;
  }

  async _fetchHistory() {
    const h = this._history;
    h.stale = false;
    try {
      const data = { people: [this._entityId] };
      if (this._api === true) data.limit = PICKER_COUNT;
      const response = await this._call("list_entries", data, { response: true, target: false });
      // The open one too: a wrong dose in it can be fixed here.
      const entries = (response?.entries || []).filter((e) => e.status === "saved" || (e.status === "open" && this._api === true)).reverse();
      h.entries = entries.slice(0, PICKER_COUNT);
      h.loaded = true;
      const stillThere = h.entries.some((e) => e.entry_id === h.picked);
      const dirty = this._isDirty();
      if (dirty && !stillThere) {
        this._say("The attack you were editing isn't in the list any more (deleted somewhere else?), so your changes to it weren't saved.", true, null);
      }
      // Edits count as a pick: a refetch must not move them, or drop them.
      // So does having the list in use.
      if (!(h.userPicked || dirty || this._picking?.id === "pick") || !stillThere) {
        h.picked = h.entries[0]?.entry_id || null;
        if (h.full?.entry_id !== h.picked) h.full = null; // another attack's details
        h.userPicked = false;
        h.draft = { fields: {} };
        this._clearTyping("h-");
      }
      await this._loadPicked();
    } catch (err) {
      this._say(errorText(err), true, null);
    } finally {
      h.loading = null;
      if (h.again) {
        h.again = false;
        await this._loadHistory();
      }
      this._render();
    }
  }

  async _loadPicked() {
    const id = this._history.picked;
    const full = id ? await this._fetchEntry(id) : null;
    this._noteEnd(full);
    const h = this._history;
    if (id !== h.picked) return;
    // Couldn't ask: keep what's shown.
    if (full || h.full?.entry_id !== id) h.full = full;
    if (!this._isDirty()) h.base = h.full;
  }

  _clearTyping(prefix) {
    for (const key of Object.keys(this._typing)) if (key.startsWith(prefix)) delete this._typing[key];
  }

  _pickedSummary() {
    return this._history.entries.find((e) => e.entry_id === this._history.picked) || null;
  }

  /** History's values: the stored entry with the draft on top. */
  _historyValues() {
    const h = this._history;
    const full = h.full || {};
    const fields = { ...(full.fields || {}) };
    for (const [key, value] of Object.entries(h.draft.fields)) fields[key] = value;
    return {
      onset: h.draft.onset !== undefined ? h.draft.onset : full.onset || this._pickedSummary()?.onset,
      aura_end: h.draft.aura_end !== undefined ? h.draft.aura_end : full.aura_end,
      medications: h.draft.medications !== undefined ? h.draft.medications : full.medications || [],
      fields,
    };
  }

  _isDirty() {
    const d = this._history.draft;
    return (
      Object.keys(d.fields).length > 0 ||
      d.onset !== undefined ||
      d.aura_end !== undefined ||
      d.medications !== undefined
    );
  }

  _renderMedRows(values) {
    const tz = timeZoneOf(this._hass);
    const now = new Date();
    const rows = values.medications
      .map(
        (m, i) => `<div class="med-row" role="group" aria-label="Medication ${i + 1}">
  <label for="hm-name-${i}">Medication
    <input id="hm-name-${i}" type="text" list="hm-list" maxlength="100" autocomplete="off" value="${esc(this._typing[`hm-name-${i}`] ?? m.name)}" data-med="name" data-index="${i}">
  </label>
  <label for="hm-time-${i}">Taken at
    <input id="hm-time-${i}" type="datetime-local" value="${esc(toInput(parseTime(m.time), tz))}" max="${esc(toInput(now, tz))}" data-med="time" data-index="${i}">
  </label>
  <button class="small danger" data-action="med-remove" data-index="${i}" ${this._disabled()}>Remove</button>
</div>`,
      )
      .join("");
    const list = `<datalist id="hm-list">${this._medications.map((m) => `<option value="${esc(m)}"></option>`).join("")}</datalist>`;
    return `<fieldset><legend>Medications</legend>
  <span class="hint">Up to 24 hours before the onset.</span>
  ${rows || `<p class="muted">None recorded.</p>`}
  ${list}
  <button data-action="med-add" ${this._disabled()}>Add a medication</button>
</fieldset>`;
  }

  _renderHistory() {
    const hass = this._hass;
    const tz = timeZoneOf(hass);
    const h = this._history;
    const now = new Date();
    const name = esc(this._entities.name);

    const back = `<div class="nav"><button class="quiet" data-action="back" aria-label="Back to ${name}'s main screen">← Back</button><h2 tabindex="-1">${name}: history</h2></div>`;
    if (!h.loaded) return `${back}<p role="status">Loading…</p>`;

    // Edit a past attack
    let edit;
    if (!h.entries.length) {
      edit = `<p>No attacks logged yet.</p>`;
    } else {
      const picked = this._pickedSummary();
      const full = h.full;
      const values = this._historyValues();
      const options = h.entries
        .map((e) => {
          const mark = this._notFinished(e) ? "In progress · " : "";
          const label = `${mark}${fmtDayTime(hass, parseTime(e.onset))} · ${localizeSummary(hass, e.summary, e.onset)}`;
          return `<option value="${esc(e.entry_id)}" ${e.entry_id === h.picked ? "selected" : ""}>${esc(label)}</option>`;
        })
        .join("");
      const onset = parseTime(values.onset);
      const aura = parseTime(values.aura_end);
      const severity = this._field("headache_severity");
      const notes = this._field("notes");
      const endTime = this._field("end_time");
      const dirty = this._isDirty();
      let details;
      if (this._api !== true) {
        details = `<p class="hint">Restart Home Assistant to finish updating Migraine Barometer. Then you can edit every detail of a past attack.</p>`;
      } else if (!full) {
        details = `<p role="status">Loading the attack…</p>`;
      } else {
        details = `
  <label for="h-onset">Onset
    <input id="h-onset" type="datetime-local" data-hist="onset" value="${esc(toInput(onset, tz))}" max="${esc(toInput(now, tz))}">
  </label>
  <label for="h-aura">Aura ended
    <span class="with-clear"><input id="h-aura" type="datetime-local" data-hist="aura_end" value="${esc(toInput(aura, tz))}" max="${esc(toInput(now, tz))}">
    ${aura ? `<button class="small quiet" data-action="clear-aura" aria-label="Clear aura ended" ${this._disabled()}>Clear</button>` : ""}</span>
  </label>
  ${endTime ? this._fieldHtml("h", endTime, values.fields.end_time) : ""}
  ${severity ? this._fieldHtml("h", severity, values.fields.headache_severity) : ""}
  ${this._renderMedRows(values)}
  ${notes ? this._fieldHtml("h", notes, values.fields.notes) : ""}
  ${this._groupedFields("h", values.fields, QUICK_FIELDS, "h")}
  <div class="row">
    <button class="primary" data-action="save-changes" ${dirty && !this._busy ? "" : "disabled"}>Save changes</button>
    ${dirty ? `<button class="quiet" data-action="undo-changes" ${this._disabled()}>Undo changes</button>` : ""}
  </div>
  <button class="danger" data-action="ask-delete" ${this._disabled()}>Delete this attack…</button>`;
      }
      edit = `
  <label for="pick">Pick an attack
    <span class="hint">Newest first.</span>
    <select id="pick" data-field="pick" ${this._disabled()}>${options}</select>
  </label>
  ${
    picked
      ? `<div class="status"><p><strong>${esc(fmtDayTime(hass, parseTime(picked.onset)))}</strong></p>
    <p class="muted">${esc(full ? entrySummary(hass, full) : localizeSummary(hass, picked.summary, picked.onset))}</p>
    <p class="muted">Conditions ${esc(picked.conditions)}</p>
    ${this._renderCheckIns(full)}
    ${
      full && !this._isConcluded(full) && (this._has("conclude") || this._field("end_time"))
        ? `<p><span class="badge">In progress</span> ${esc(this._openLogText())}</p>
    <button class="primary" data-action="finish" data-entry="${esc(picked.entry_id)}" ${this._disabled()}>Continue this log</button>`
        : picked.entry_id === h.entries[0].entry_id && this._canReopen(picked)
          ? this._reopenHtml(picked)
          : ""
    }</div>`
      : ""
  }
  ${details}`;
    }

    // Add a past attack
    const add = `
  <label for="past-onset">Onset of the past attack
    <input id="past-onset" data-field="past-onset" type="datetime-local" value="${esc(h.pastOnset)}" max="${esc(toInput(now, tz))}">
  </label>
  <p class="hint">Conditions are recorded only if the onset is within the last hour. You can add the details above once it's added.</p>
  <button data-action="add-past" ${h.pastOnset && !this._busy ? "" : "disabled"}>Add past attack</button>`;

    // Overview
    const last = parseTime(this._state("last_attack")?.state);
    const count = this._state("attacks_last_30_days")?.state;
    const recent = h.entries
      .slice(0, RECENT_COUNT)
      .map(
        (e) =>
          `<li>${this._notFinished(e) ? `<span class="badge">In progress</span> ` : ""}${esc(fmtDayTime(hass, parseTime(e.onset)))} · ${esc(localizeSummary(hass, e.summary, e.onset))}</li>`,
      )
      .join("");
    const exp = this._exportInfo(now);
    const expires = parseTime(exp?.link_expires);
    let exportBlock;
    if (exp?.url && expires && expires > now) {
      exportBlock = `<a class="button ready" href="${esc(exp.url)}" target="_blank" rel="noopener">Download your file (works until ${esc(fmtTime(hass, expires))})</a>
  <p class="hint">${esc(exp.rows)} ${exp.rows === 1 ? "entry" : "entries"}. The link works only for you, for 5 minutes.</p>`;
    } else {
      exportBlock = `<button data-action="export" ${this._disabled()}>Export to CSV</button>
  ${exp ? `<p class="hint">${exp.url ? "Link expired — press Export to CSV again." : `Saved ${esc(exp.rows)} entries to ${esc(exp.file)} in the media folder.`}</p>` : ""}`;
    }

    return `${back}
<section aria-labelledby="edit-h"><h3 id="edit-h">Edit a past attack</h3>${edit}</section>
<section aria-labelledby="add-h"><h3 id="add-h">Add a past attack</h3>${add}</section>
<section aria-labelledby="ov-h">
  <h3 id="ov-h">Overview</h3>
  <p>Last attack: <strong>${last ? esc(fmtDayTime(hass, last)) : "none yet"}</strong></p>
  <p>Attacks in the last 30 days: <strong>${count != null && count !== "unknown" && count !== "unavailable" ? esc(count) : "0"}</strong></p>
  ${recent ? `<h3>Recent attacks</h3><ul class="recent">${recent}</ul>` : ""}
  <div class="stack" id="export">${exportBlock}</div>
</section>`;
  }

  /**
   * The latest export: the one pressed here, or the person's Last export
   * sensor, whose live link (an attribute the recorder never stores)
   * survives a page reload while it works. A working link wins.
   */
  _exportInfo(now) {
    const works = (e) => Boolean(e?.url && parseTime(e.link_expires) > now);
    const pressed = this._history.export;
    const attrs = this._state("last_export")?.attributes;
    const sensor = attrs?.url ? { url: attrs.url, link_expires: attrs.link_expires, rows: attrs.rows, file: attrs.file } : null;
    const exp = works(pressed) ? pressed : works(sensor) ? sensor : pressed;
    if (works(exp)) this._renderAt(parseTime(exp.link_expires));
    return exp;
  }

  /** Render once more at a time (a link's expiry), once per time. */
  _renderAt(when) {
    const ms = when - new Date() + 1000;
    if (this._renderTimerFor === when.getTime()) return;
    this._renderTimerFor = when.getTime();
    window.setTimeout(() => {
      this._renderTimerFor = null;
      this._render();
    }, Math.max(ms, 1000));
  }

  /* --- Confirmation dialog ------------------------------------------- */

  _renderDialog() {
    if (!this._dialog) return "";
    const { title, text, confirm, cancel = "Keep it", alt = null, confirmClass = "danger" } = this._dialog;
    return `<dialog aria-labelledby="dlg-h" aria-describedby="dlg-t">
  <h2 id="dlg-h">${esc(title)}</h2>
  <p id="dlg-t">${esc(text)}</p>
  <div class="row">
    <button data-action="dialog-cancel" autofocus>${esc(cancel)}</button>
    ${alt ? `<button data-action="dialog-alt">${esc(alt.label)}</button>` : ""}
    <button class="${esc(confirmClass)}" data-action="dialog-confirm">${esc(confirm)}</button>
  </div>
</dialog>`;
  }

  /** Keep it (or Escape): close the dialog, then its onCancel, if any. */
  _cancelDialog() {
    const onCancel = this._dialog?.onCancel;
    this._dialog = null;
    onCancel?.();
    this._render();
  }

  /** If History's draft can't be saved as it is, say why, by Save changes. */
  _recheckDraft() {
    if (!this._isDirty()) return;
    const { error, field } = buildEditRequest(this._history.picked, this._history.draft);
    if (error) this._say(error, true, '[data-action="save-changes"]', field);
  }

  /** Leave History; with unsaved changes, ask first. */
  _leaveHistory(then = null) {
    const go = () => {
      this._history.draft = { fields: {} };
      this._clearTyping("h");
      if (then) {
        then();
        return;
      }
      this._view = "main";
      this._signature = "";
      this._update();
    };
    if (!this._isDirty()) {
      go();
      return;
    }
    this._ask({
      title: "Leave without saving?",
      text: "You have changes to this attack that aren't saved yet. You can keep editing, or leave and discard them.",
      cancel: "Keep editing",
      confirm: "Discard changes",
      run: go,
      onCancel: () => this._recheckDraft(),
    });
  }

  /**
   * A person has one migraine in progress at a time. Start,
   * or if one is in progress, ask first: the same one, or a new one.
   */
  _askStartNew() {
    const { id, onset } = this._isOpen ? this._ctx() : {};
    const old = id ? { entry_id: id, onset: onset?.toISOString() } : this._unfinishedNow;
    const current = this._api === true ? this._person?.current_entry_id : null;
    if (old || (current && this._checkedCurrent !== current)) this._ask(this._startQuestion(old || { entry_id: current }));
    else this._run(() => this._startWork(), STARTED);
  }

  _startQuestion(old) {
    const when = old.onset ? this._startedText(parseTime(old.onset)).replace(/^S/, "s") : "";
    return {
      title: "Is this a new migraine?",
      text: `${when ? `The log that ${when} is still in progress` : "A log is still in progress"}. New migraine concludes it, keeps it in History, and starts a new log.`,
      cancel: "Cancel",
      alt: { label: "Same migraine", run: () => this._live._sameMigraine(old) },
      confirm: "New migraine",
      confirmClass: "primary",
      run: () => {
        const card = this._live;
        card._anchor = null; // the new log's screen has this button too: its message goes at the top
        card._run(() => card._live._startWork(old.entry_id), STARTED);
      },
    };
  }

  /** Same migraine: its attack screen, if it isn't here already. */
  _sameMigraine(old) {
    if (this._isOpen || this._finish?.id === old.entry_id) return;
    this._openFinish(old.entry_id, old.fields ? old : null);
  }

  /**
   * Start a new log. seen: the one in progress the person was asked about,
   * which start concludes in the same step (integration 0.2 on; an open one,
   * 0.3 on, the version with reopen). An older one needs it done first. A log that turns out to be in progress after
   * all is asked about, never concluded unseen.
   */
  async _startWork(seen = "") {
    const ask = async () => {
      await this._live._refreshPerson();
      const card = this._live;
      const id = card._person?.current_entry_id;
      if (id) throw asking(card._startQuestion((await card._fetchEntry(id)) || { entry_id: id }));
    };
    let concluded = false;
    const inOneStep = this._person?.one_at_a_time && (!this._isOpen || this._has("reopen"));
    if (seen && !inOneStep && this._has("conclude")) {
      try {
        await this._call("conclude");
        concluded = true;
      } catch (err) {
        // Concluded elsewhere meanwhile: nothing is in the way.
        if (err.translation_key === "attack_changed") await ask();
        else if (err.translation_key !== "nothing_to_conclude") throw err;
      }
    }
    try {
      await this._live._call("start", {}, { seen });
    } catch (err) {
      if (err.translation_key === "attack_changed") await ask();
      if (err.translation_key === "already_open") throw new Error("A log was already started, maybe on another device. It's open now.");
      if (!concluded) throw err;
      throw new Error(`The earlier log is concluded${REFUSED.has(err.code) ? ", but the new one isn't started:" : "."} ${errorText(err)}`);
    }
  }

  _ask(dialog) {
    this._dialog = dialog;
    this._render();
  }

  /* --- Reading inputs ------------------------------------------------- */

  /** A field's value from its input, as the actions want it (null: empty). */
  _readField(target) {
    const { scope, key, kind } = target.dataset;
    const tz = timeZoneOf(this._hass);
    switch (kind) {
      case "boolean":
        return target.value === "" ? null : target.value === "true";
      case "select":
        return target.value === "" ? null : target.value;
      case "multiselect": {
        const boxes = this.shadowRoot.querySelectorAll(`input[name="${scope}-${key}"]`);
        const picked = [...boxes].filter((b) => b.checked).map((b) => b.value);
        return picked.length ? picked : null;
      }
      case "number":
        return target.value === "" ? null : Number(target.value);
      case "time":
        return target.value ? fromInput(target.value, tz)?.toISOString() || null : null;
      default:
        return target.value === "" ? null : target.value;
    }
  }

  /** Save one field of the attack screen ("o" stored as open, "f" as saved), or put it in History's draft ("h"). */
  _setField(scope, key, value) {
    const plain = (v) => (isEmpty(v) ? null : v);
    if (scope === "h") {
      if (sameValue(plain(this._history.full?.fields?.[key]), value)) delete this._history.draft.fields[key];
      else this._history.draft.fields[key] = value;
      return undefined;
    }
    const finish = scope === "f";
    const shown = (card) => (finish ? card._finish?.entry : card._openEntry);
    const show = (entry, v) => {
      if (!entry?.fields) return;
      if (v === null) delete entry.fields[key];
      else entry.fields[key] = v;
    };
    const entry = shown(this);
    const was = plain(entry?.fields?.[key]);
    if ((finish && !entry) || sameValue(was, value)) return undefined;
    const entryId = finish ? this._finish.id : this._lastOpenId;
    show(entry, value); // straight away; the entry is fetched again after
    const id = `${scope}-${key}`;
    this._anchor = `#${CSS.escape(id)}, #${CSS.escape(id)}-0`; // the question itself: Clear, say, goes away
    const typed = this._typing[id];
    // Typed text goes to the attack it was typed for, by ID.
    const list = this._api === true && this._field(key)?.kind === "multiselect";
    const byId = finish || list || value === null || (typed !== undefined && this._api === true);
    // A list: only what was ticked or unticked here, on the list as stored now.
    const change = ({ entry: now }) => {
      const [old, picked, stored] = [was, value, now.fields?.[key]].map((v) => v || []);
      const next = [...stored.filter((v) => picked.includes(v) || !old.includes(v)), ...picked.filter((v) => !old.includes(v) && !stored.includes(v))];
      return next.length ? { [key]: next } : { clear: [key] };
    };
    // Is that field still as it was when typing began? This card may have been asleep.
    const guard = ({ entry: now }) => {
      const card = this._live;
      const from = card._typedFrom[id];
      const stored = plain(now?.fields?.[key]);
      if (!now || !from || sameValue(from.value, stored) || sameValue(value, stored)) return;
      if (finish) card._finish.entry = now;
      else card._openEntry = now;
      throw asking(this._newerDialog(scope, key, stored));
    };
    return this._run(async () => {
      try {
        if (list) await this._call("edit_entry", { entry_id: entryId }, { guard: change });
        else if (byId) await this._call("edit_entry", { entry_id: entryId, ...(value === null ? { clear: [key] } : { [key]: value }) }, typed === undefined ? {} : { guard });
        else await this._call("update", { [key]: value });
      } catch (err) {
        // Not saved: don't go on showing it as if it were.
        const now = shown(this._live);
        if (now?.entry_id === entryId && sameValue(plain(now.fields?.[key]), value)) show(now, was);
        if (typed !== undefined && this._live._typing[id] === undefined && now?.entry_id === entryId) {
          this._live._typing[id] = typed;
          this._live._typedFrom[id] = { entry: entryId, value: was };
        }
        throw err;
      }
      this._typedSaved(id, typed, value);
    }, SAVED, { inline: true });
  }

  /** A box's text was saved. Anything typed since then stays. */
  _typedSaved(id, typed, value) {
    const card = this._live;
    if (card._typing[id] === typed) {
      delete card._typing[id];
      if (card._typedFrom) delete card._typedFrom[id];
    } else if (card._typedFrom?.[id]) card._typedFrom[id].value = value;
  }

  /** Save changes and Undo changes follow the draft together, without a redraw. */
  _enableSaveChanges() {
    const btn = this.shadowRoot.querySelector('[data-action="save-changes"]');
    if (!btn) return;
    const dirty = this._isDirty();
    btn.disabled = this._busy || !dirty;
    const undo = btn.parentElement?.querySelector?.('[data-action="undo-changes"]');
    if (dirty && !undo) {
      btn.insertAdjacentHTML("afterend", `<button class="quiet" data-action="undo-changes" ${this._disabled()}>Undo changes</button>`);
    } else if (!dirty && undo) undo.remove();
  }

  /* --- Events --------------------------------------------------------- */

  _onTick() {
    // Not connected to the card API yet (or an older integration): ask again
    // if no retry is already waiting. Subscribe again if that failed.
    if ((this._api === "unknown" || this._api === false) && !this._apiTimer) this._detectApi();
    if (this._api === true && !this._unsub && !this._subFor) this._subscribe();
    // "Connecting…" turns into "Can't find" (or the card) without waiting for Home Assistant.
    if (this._entityMissingSince || this._loadFailSince) this._render();
    // How long ago each dose was, kept current without a redraw.
    const now = new Date();
    for (const span of this.shadowRoot.querySelectorAll?.(".ago[data-time]") || []) {
      const time = parseTime(span.dataset.time);
      if (time) span.textContent = `(${agoText(time, now)})`;
    }
    // "Taken at" follows the clock until the user sets a time.
    const attackScreen = (this._isOpen && this._view === "main") || this._view === "finish";
    if (!attackScreen || !this._med.follow) return;
    const input = this.shadowRoot.getElementById("med-time");
    if (!input || this.shadowRoot.activeElement === input) return;
    const tz = timeZoneOf(this._hass);
    input.value = toInput(now, tz);
    input.max = toInput(now, tz);
  }

  _onToggle(ev) {
    const id = ev.target?.dataset?.section;
    if (!id) return;
    if (ev.target.open) this._openSections.add(id);
    else this._openSections.delete(id);
  }

  _onInput(ev) {
    const t = ev.target;
    const tz = timeZoneOf(this._hass);
    this._noteControl(t);
    if (t.dataset?.key && t.type === "range") {
      t.classList.remove("unset");
      const out = t.parentElement.querySelector("output");
      if (out) out.textContent = `${t.value}/${t.max}`;
      t.setAttribute("aria-valuetext", `${t.value} out of ${t.max}`);
      if (t.dataset.scope === "h") {
        this._setField("h", t.dataset.key, Number(t.value)); // in the draft while it moves
        this._enableSaveChanges();
      }
      return;
    }
    if (t.dataset?.key && (t.tagName === "TEXTAREA" || t.type === "number")) {
      if (this._typing[t.id] === undefined && t.dataset.scope !== "h" && this._typedFrom) {
        const { id, entry } = this._typedTarget(t.dataset.scope);
        const stored = entry?.fields?.[t.dataset.key];
        this._typedFrom[t.id] = { entry: id, value: isEmpty(stored) ? null : stored };
      }
      this._typing[t.id] = t.value;
      if (t.dataset.scope === "h") {
        this._setField("h", t.dataset.key, this._readField(t));
        this._enableSaveChanges();
      }
      return;
    }
    if (t.dataset?.med === "name") {
      this._typing[t.id] = t.value;
      this._editMed(Number(t.dataset.index), { name: t.value });
      return;
    }
    switch (t.dataset?.field) {
      case "med-other": {
        this._med.other = t.value;
        const btn = this.shadowRoot.querySelector('[data-action="medication"]');
        if (btn) btn.disabled = !this._med.other.trim() || this._busy;
        break;
      }
      case "step-time":
        this._stepValue = t.value;
        break;
      case "ci-note":
        this._checkIn.note = t.value;
        break;
      case "past-onset": {
        this._history.pastOnset = t.value;
        const btn = this.shadowRoot.querySelector('[data-action="add-past"]');
        if (btn) btn.disabled = !t.value || this._busy;
        break;
      }
      case "med-time":
        if (t.value) {
          this._med.follow = false;
          this._med.time = fromInput(t.value, tz);
          const hint = this.shadowRoot.getElementById("med-time-hint");
          if (hint) hint.textContent = "As set";
        }
        break;
      default:
        break;
    }
  }

  _onChange(ev) {
    const t = ev.target;
    const tz = timeZoneOf(this._hass);
    this._noteControl(t);
    if (this._pickTimer) this._letGo();
    else if (t.tagName === "SELECT") this._picking = t; // its picker may still be closing
    if (t.dataset?.key) {
      if (t.dataset.scope !== "h" && this._typing?.[t.id] !== undefined) {
        this._saveTyped(t.dataset.scope, t.dataset.key);
        return;
      }
      const value = this._readField(t);
      this._setField(t.dataset.scope, t.dataset.key, value);
      if (t.dataset.scope === "h") {
        // Re-render for choices (they change the group's count); not for
        // boxes being typed in.
        if (t.tagName === "TEXTAREA" || t.type === "number") this._enableSaveChanges();
        else this._render();
      }
      return;
    }
    if (t.dataset?.hist) {
      const key = t.dataset.hist;
      const value = t.value ? fromInput(t.value, tz)?.toISOString() : null;
      const stored = this._history.full?.[key] || null;
      const same = value && stored ? parseTime(value).getTime() === parseTime(stored).getTime() : value === stored;
      if (same) delete this._history.draft[key];
      else if (key === "onset" && !value) delete this._history.draft.onset; // the onset can't be empty
      else this._history.draft[key] = value;
      this._enableSaveChanges();
      return;
    }
    if (t.dataset?.med === "time") {
      this._editMed(Number(t.dataset.index), { time: t.value ? fromInput(t.value, tz)?.toISOString() : null });
      return;
    }
    switch (t.dataset?.field) {
      case "ci-pain":
      case "ci-function":
      case "ci-back":
        this._checkIn[t.dataset.field.slice(3)] = t.value;
        this._render();
        break;
      case "med-remember":
        this._med.remember = t.checked;
        break;
      case "step-time":
        this._stepValue = t.value;
        break;
      case "med-choice":
        this._med.choice = t.value;
        this._render();
        if (t.value === OTHER) this.shadowRoot.getElementById("med-other")?.focus();
        break;
      case "med-time": {
        if (t.value) {
          this._med.follow = false;
          this._med.time = fromInput(t.value, tz);
        } else {
          this._med.follow = true;
          this._med.time = null;
        }
        // No re-render: it would move the caret while a time is typed.
        const hint = this.shadowRoot.getElementById("med-time-hint");
        if (hint) hint.textContent = this._med.follow ? FOLLOW_HINT : "As set";
        break;
      }
      case "pick":
        this._history.picked = t.value;
        this._history.userPicked = true;
        this._history.draft = { fields: {} };
        this._history.full = null;
        this._clearTyping("h");
        this._loadPicked().then(() => this._render());
        this._render();
        break;
      default:
        break;
    }
  }

  /** A field changed: its message goes there, and an old one is done. */
  _noteControl(t) {
    this._anchor = focusSelector(t) || this._anchor;
    this._dropMessage();
  }

  /** Change one medication row in History's draft. */
  _editMed(index, patch) {
    const values = this._historyValues();
    const meds = values.medications.map((m) => ({ ...m }));
    if (!meds[index]) return;
    Object.assign(meds[index], patch);
    this._history.draft.medications = meds;
    this._enableSaveChanges();
  }

  /**
   * A "Not set" slider used where it already sits (the left end) sets that
   * value: no input event comes, so send the change ourselves. True if so.
   */
  _setWhereItSits(range) {
    if (range?.type !== "range" || !range.classList?.contains("unset") || !range.dataset?.key) return false;
    range.classList.remove("unset");
    const out = range.parentElement?.querySelector("output");
    if (out) out.textContent = `${range.value}/${range.max}`;
    range.setAttribute("aria-valuetext", `${range.value} out of ${range.max}`);
    range.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }

  /** The keys that move a slider to its left end, on one that is there. */
  _onKey(ev) {
    if (["Home", "ArrowLeft", "ArrowDown", "PageDown"].includes(ev.key)) this._setWhereItSits(ev.target);
  }

  _onClick(ev) {
    if (this._setWhereItSits(ev.target)) return;
    if (ev.target.tagName === "SELECT") this._picking = ev.target;
    else this._letGo();
    const target = ev.target.closest?.("[data-action]");
    if (!target || target.disabled) return;
    if (this._busy || target.getAttribute("aria-disabled") === "true") return;
    const action = target.dataset.action;
    if (!action.startsWith("dialog-")) {
      // A new tap: the last message (an error from before, say) is done.
      this._dropMessage();
      this._anchor = focusSelector(target);
      if (action === "export") this._anchor = "#export";
      // A box's buttons change once it's done (Headache eased Now becomes
      // Change), so its message goes under the whole box.
      const box = action.startsWith("step-") ? STEP_BOX[target.dataset.step || this._stepEdit] : BOX_OF[action];
      if (box) this._anchor = box;
    }
    switch (action) {
      case "start":
        if (!this._apiKnown || this._waitingForCurrent) break; // a saved log may exist
        this._askStartNew();
        break;
      case "unsure-again":
      case "unsure-dismiss":
        this._unsure.find((save) => save.id === target.dataset.id)?.answer?.(action === "unsure-again");
        break;
      case "history":
        if (this._view === "finish") this._finish = null; // Back shows it again (see _showCurrent)
        this._view = "history";
        this._signature = "";
        this._update();
        this._recheckDraft();
        if (this._message) this._render();
        break;
      case "back":
        this._leaveHistory();
        break;
      case "conclude":
        this._conclude();
        break;
      case "ask-delete-log":
        this._askDeleteLog();
        break;
      case "reopen": {
        const id = target.dataset.entry;
        if (this._view === "history") this._leaveHistory(() => this._reopen(id));
        else this._reopen(id);
        break;
      }
      case "medication":
        this._logMedication();
        break;
      case "aura-ended": {
        const now = new Date().toISOString();
        this._run(
          () => (this._view === "finish" ? this._editFinish({ aura_end: now }) : this._call("aura_ended")),
          `${SAVED}. Aura ended.`,
        );
        break;
      }
      case "eased-now":
        this._run(() => this._setEased(new Date(), "now"), `${SAVED}. Headache eased.`);
        break;
      case "eased-slept":
        this._run(() => this._setEased(new Date(), "slept_off"), `${SAVED}. Slept it off.`);
        break;
      case "no-aura":
        this._run(
          () => (this._view === "finish" ? this._editFinish({ aura_side: "none" }) : this._call("update", { aura_side: "none" })),
          `${SAVED}. No aura this time.`,
        );
        break;
      case "no-aura-undo":
        this._run(
          () => this._call("edit_entry", { entry_id: this._ctx().id, clear: ["aura_side"] }),
          `${SAVED}. "No aura" undone.`,
        );
        break;
      case "finish": {
        const id = target.dataset.entry;
        if (!id) break;
        // The one in progress is the main screen; an older one opens from here.
        const current = this._isOpen ? this._lastOpenId : this._unfinishedNow?.entry_id;
        this._leaveHistory(id === current ? null : () => this._openFinish(id, this._history.full));
        break;
      }
      case "check-in-send":
        this._sendCheckIn();
        break;
      case "check-in-conclude":
        this._sendCheckInAndConclude();
        break;
      case "check-in-manual":
        this._checkInManual = true;
        this._render();
        this.shadowRoot.getElementById("ci-h")?.scrollIntoView?.({ block: "start" });
        break;
      case "check-in-cancel":
        this._checkInManual = false;
        this._checkIn = emptyCheckIn();
        this._render();
        break;
      case "finish-done":
        this._closeFinish();
        break;
      case "ask-start-new":
        this._askStartNew();
        break;
      case "step-edit": {
        const which = target.dataset.step;
        const tz = timeZoneOf(this._hass);
        const ctx = this._ctx();
        const stored = which === "onset" ? ctx.onset : which === "aura" ? parseTime(ctx.entry?.aura_end) : ctx.ended;
        this._stepEdit = which;
        this._stepValue = toInput(stored || new Date(), tz);
        this._render();
        this.shadowRoot.getElementById("step-time")?.focus();
        break;
      }
      case "step-cancel":
        this._stepEdit = null;
        this._render();
        break;
      case "step-save":
        this._saveStep(target.dataset.step);
        break;
      case "step-clear": {
        const which = target.dataset.step;
        const key = which === "aura" ? "aura_end" : "end_time";
        this._run(async () => {
          await this._call("edit_entry", { entry_id: this._ctx().id, clear: [key] });
          this._live._stepEdit = null;
        }, `${SAVED}. ${which === "aura" ? "Aura end" : "Headache eased time"} cleared.`);
        break;
      }
      case "clear-field": {
        const { scope, key } = target.dataset;
        this._setField(scope, key, null);
        if (scope === "h") this._render();
        break;
      }
      case "clear-aura":
        if (this._history.full?.aura_end) this._history.draft.aura_end = null;
        else delete this._history.draft.aura_end;
        this._render();
        break;
      case "med-add": {
        const values = this._historyValues();
        const onset = values.onset || new Date().toISOString();
        this._history.draft.medications = [...values.medications.map((m) => ({ ...m })), { name: "", time: onset }];
        this._render();
        this.shadowRoot.getElementById(`hm-name-${values.medications.length}`)?.focus();
        break;
      }
      case "med-remove": {
        const index = Number(target.dataset.index);
        const meds = this._historyValues().medications.filter((_m, i) => i !== index);
        this._history.draft.medications = meds;
        this._clearTyping("hm-");
        this._render();
        break;
      }
      case "undo-changes":
        this._history.draft = { fields: {} };
        this._history.base = this._history.full;
        this._clearTyping("h");
        this._render();
        break;
      case "save-changes":
        this._saveChanges();
        break;
      case "ask-delete": {
        const picked = this._pickedSummary();
        if (!picked) return;
        const when = fmtDayTime(this._hass, parseTime(picked.onset));
        this._ask({
          title: "Delete this attack?",
          text: `The attack on ${when} (${localizeSummary(this._hass, picked.summary, picked.onset)}) will be deleted for good. This can't be undone.`,
          confirm: "Delete",
          run: () =>
            this._run(async () => {
              await this._call("delete_entry", { entry_id: picked.entry_id });
              const card = this._live;
              card._history.userPicked = false;
              card._history.draft = { fields: {} };
              await card._loadHistory();
            }, `Deleted the attack on ${when}.`),
        });
        break;
      }
      case "add-past":
        this._addPast();
        break;
      case "export":
        this._run(async () => {
          const response = await this._call(
            "export_csv",
            { people: [this._entityId] },
            { response: true, target: false },
          );
          this._live._history.export = response || null;
        }, "Your file is ready. Tap Download.");
        break;
      case "dialog-cancel":
        this._cancelDialog();
        break;
      case "dialog-alt": {
        const run = this._dialog?.alt?.run;
        this._dialog = null;
        this._render();
        run?.();
        break;
      }
      case "dialog-confirm": {
        const run = this._dialog?.run;
        this._dialog = null;
        this._render();
        run?.();
        break;
      }
      default:
        break;
    }
  }

  _saveStep(which) {
    const when = fromInput(this._stepValue, timeZoneOf(this._hass));
    if (!when) {
      this._say("Pick a date and time first.", true, this._anchor, "step-time");
      this._render();
      return;
    }
    this._run(
      async () => {
        const time = when.toISOString();
        if (which === "onset") await this._call("edit_entry", { entry_id: this._ctx().id, onset: time });
        else if (which === "end") await this._setEased(when, "earlier");
        else if (this._view === "finish") await this._editFinish({ aura_end: time });
        else await this._call("aura_ended", { time });
        this._live._stepEdit = null;
      },
      `${SAVED}. ${{ onset: "Start time changed.", aura: "Aura ended.", end: "Headache eased." }[which]}`,
    );
  }

  _logMedication() {
    const meds = this._medications;
    const choice = this._med.choice || (meds.length ? "" : OTHER);
    const name = choice === OTHER ? this._med.other.trim() : choice;
    if (!name) return;
    const data = { name };
    if (!this._med.follow && this._med.time) data.time = this._med.time.toISOString();
    const known = meds.some((m) => m.toLowerCase() === name.toLowerCase());
    const comma = name.includes(",");
    const remember = choice === OTHER && this._med.remember && this._canRemember && !known && !comma;
    // By its ID: a dose held up on the way still lands on this log if it's concluded meanwhile.
    const id = this._view === "finish" ? this._finish.id : this._knowsIds ? this._lastOpenId : null;
    const sent = { ...this._med };
    const clear = () => {
      const card = this._live;
      if (sameValue(card._med, sent)) card._med = emptyMed(); // unless another one was picked meanwhile
    };
    this._run(async () => {
      // One dose is added, never a list from the screen: that can be behind.
      if (!id) await this._call("medication", data, { clear });
      else if (this._knowsIds) await this._call("add_dose", { ...data, entry_id: id }, { clear });
      else if (this._has("add_dose") && this._isCurrent(id)) await this._call("add_dose", data, { clear });
      else {
        // An older integration takes only a whole list for an earlier log: the one stored now, and this dose.
        const dose = { name, time: data.time || new Date().toISOString() };
        const guard = ({ entry }) => ({ medications: [...(entry.medications || []).map((m) => ({ name: m.name, time: m.time })), dose] });
        await this._call("edit_entry", { entry_id: id }, { clear, guard });
      }
      clear();
      if (!remember) return;
      try {
        await this._call("add_medication", { name });
        await this._live._refreshPerson();
      } catch (err) {
        // The dose is logged either way; say only that the list didn't change.
        throw new Error(`${name} logged, but it wasn't added to the list: ${errorText(err)}`);
      }
    }, remember
      ? `${SAVED}. ${name} logged and added to the list.`
      : comma && this._med.remember && choice === OTHER
        ? `${SAVED}. ${name} logged. Names with a comma can't be added to the list.`
        : `${SAVED}. ${name} logged.`);
  }

  _saveChanges() {
    const h = this._history;
    if (this._busy) return undefined;
    const { data, error, field } = buildEditRequest(h.picked, h.draft);
    if (error) {
      this._say(error, true, this._anchor, field);
      this._render();
      return undefined;
    }
    const { base } = h;
    const sent = JSON.parse(JSON.stringify(h.draft));
    const guard = ({ entry }) => {
      const names = entry && base ? draftClashes(base, entry, sent) : [];
      if (!names.length) return;
      throw asking({
        title: "Replace newer changes?",
        text: `This attack was changed somewhere else while you were editing: ${names.join(", ")}. Saving puts yours in their place.`,
        cancel: "Keep editing",
        confirm: "Save mine",
        confirmClass: "primary",
        run: () => {
          this._live._history.base = entry; // what was asked about
          this._live._saveChanges();
        },
      });
    };
    return this._run(async () => {
      await this._call("edit_entry", data, { guard });
      const card = this._live;
      const now = card._history;
      if (now.picked === data.entry_id && sameValue(now.draft, sent)) {
        now.draft = { fields: {} };
        card._clearTyping("h");
        now.userPicked = true;
      }
      await card._loadHistory();
      now.base = now.full; // edits made meanwhile start from what was just saved
    }, `${SAVED}. Your changes are in the log.`);
  }

  _addPast() {
    const { pastOnset } = this._history;
    const onset = fromInput(pastOnset, timeZoneOf(this._hass));
    if (!onset) return;
    this._run(async () => {
      const clear = () => {
        const now = this._live._history;
        if (now.pastOnset === pastOnset) now.pastOnset = "";
      };
      const response = await this._call("add_entry", { onset: onset.toISOString() }, { response: true, clear });
      clear();
      const card = this._live;
      const h = card._history;
      h.picked = response?.entry_id || null;
      h.userPicked = Boolean(h.picked);
      h.draft = { fields: {} };
      await card._loadHistory();
    }, `${SAVED}. Past attack added. It's picked above, so you can add its details.`);
  }
}

/**
 * A "light" attribute on the card when Home Assistant's theme is light:
 * the few colors that need a darker shade there (amber lines, red text)
 * switch on it. Dark mode, or no theme information, keeps the theme's own.
 */
function markLight(el, hass) {
  if (hass?.themes?.darkMode === false) el.setAttribute("light", "");
  else el.removeAttribute("light");
}

/* ------------------------------------------------------------------ */
/* Card editor                                                         */
/* ------------------------------------------------------------------ */

class MigraineBarometerCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._key = "";
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass) return;
    const people = listPeople(this._hass);
    const key = JSON.stringify([people, this._config]);
    if (key === this._key) return;
    this._key = key;
    const current = this._config.person || "";
    const known = people.some((p) => p.entity_id === current);
    const options = [
      `<option value="" ${current ? "" : "selected"}>Pick a person…</option>`,
      ...people.map(
        (p) => `<option value="${esc(p.entity_id)}" ${p.entity_id === current ? "selected" : ""}>${esc(p.name)}</option>`,
      ),
      current && !known ? `<option value="${esc(current)}" selected>${esc(current)} (not found)</option>` : "",
    ].join("");
    this.shadowRoot.innerHTML = `<style>
  :host { display: block; }
  label { display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; font-weight: 500; color: var(--primary-text-color); }
  label.inline { flex-direction: row; align-items: center; gap: 12px; }
  select { font: inherit; min-height: 44px; padding: 8px; border-radius: 8px; border: 1px solid var(--secondary-text-color); background: var(--card-background-color); color: var(--primary-text-color); }
  input[type="checkbox"] { width: 22px; height: 22px; flex: none; }
  .hint { font-weight: 400; color: var(--secondary-text-color); font-size: 14px; }
</style>
<label for="person">Person
  <select id="person">${options}</select>
  ${people.length ? "" : `<span class="hint">No Migraine Barometer people yet. Add one under Settings > Devices &amp; services > Migraine Barometer > Add person.</span>`}
</label>
<label class="inline" for="calm">
  <input id="calm" type="checkbox" ${this._config.calm ? "checked" : ""}>
  <span>Calm colors <span class="hint">(dim navy and amber, inside this card only)</span></span>
</label>`;
    this.shadowRoot.getElementById("person").addEventListener("change", (ev) => {
      this._changed({ person: ev.target.value });
    });
    this.shadowRoot.getElementById("calm").addEventListener("change", (ev) => {
      this._changed({ calm: ev.target.checked });
    });
  }

  _changed(patch) {
    const config = { ...this._config, ...patch };
    if (!config.calm) delete config.calm;
    this._config = config;
    this._key = JSON.stringify([listPeople(this._hass), config]); // it's on the screen already
    this.dispatchEvent(
      new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }),
    );
  }
}

/* ------------------------------------------------------------------ */
/* Forecast card: weather changes ahead that studies link to migraines */
/* ------------------------------------------------------------------ */
/*
 * Read-only. Data comes from the integration's migraine_barometer/forecast
 * command, refreshed when migraine_barometer/subscribe_forecast says
 * something changed. Every word from the server is escaped. Nothing is stored in
 * the browser.
 */

const FORECAST_TAG = "migraine-barometer-forecast-card";
const FORECAST_EDITOR_TAG = "migraine-barometer-forecast-card-editor";
const FORECAST_REFRESH_MS = 15 * 60 * 1000; // also catches midnight
const FORECAST_RETRY_MS = 30 * 1000; // after "not loaded" (Home Assistant starting)
// Only where no label says it already (show_score: false).
const NO_REASONS = "Nothing unusual";
const FOOTER_FALL =
  "Some studies link falls like this to more headaches in some people; others, including larger diary studies, found no clear link. This isn't a prediction. Your own log is the best guide.";
const FOOTER_NO_FALL =
  "Some studies link falls in air pressure to more headaches in some people; others, including larger diary studies, found no clear link. This isn't a prediction. Your own log is the best guide.";

// Groups this card knows. Any other group in a reply is ignored.
// Temperature is split into summer_warmth (which counts in any season) and
// winter_cold, and pressure into four signs. "pressure" stands for all four
// when none could be compared.
const FORECAST_GROUPS = {
  pressure: "air pressure",
  fall_6h: "the 6-hour pressure fall",
  fall_3h: "the 3-hour pressure fall",
  daily_fall: "the change in daily average pressure",
  rise_24h: "the 24-hour pressure rise",
  warmth: "warmth",
  summer_warmth: "summer warmth",
  winter_cold: "winter cold",
  air_quality: "air quality",
};
const PRESSURE_GROUPS = ["pressure", "fall_6h", "fall_3h", "daily_fall", "rise_24h"];
const TEMPERATURE_GROUPS = ["warmth", "summer_warmth", "winter_cold"];
const NOT_COMPARED_WHY = {
  no_forecast: "the forecast doesn't cover the whole day",
  no_next_day: "it needs the next day's forecast",
  no_history: "past weather for this place isn't downloaded yet",
  away: "there's no past weather for travel spots",
  no_air_quality_data: "there's no air-quality data for this day",
};
const UNAVAILABLE_TEXT = {
  online_data_off: "Online data is turned off in Migraine Barometer's settings, so there's no forecast.",
  no_data_yet: "No forecast yet: the first one is still on its way.",
  too_old: "The last forecast is more than 6 hours old, so it isn't shown.",
};
const HISTORY_TEXT = {
  waiting: "Past weather for this place hasn't been downloaded yet, so some comparisons wait until it is.",
  downloading: "Still downloading past weather for this place, so some comparisons wait until it's done.",
  failing: "Past weather for this place couldn't be downloaded yet. It will try again.",
};

/** "kimoto_2011" -> "Kimoto 2011"; anything else, tidied. */
function basisName(key) {
  const match = /^([a-z]+(?:_[a-z]+)*)_(\d{4})$/.exec(String(key || ""));
  if (!match) return String(key || "").replace(/_/g, " ");
  const name = match[1]
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
  return `${name} ${match[2]}`;
}

/** Today's date (YYYY-MM-DD) where the place is. */
function placeToday(hass, now = new Date()) {
  const p = partsIn(now, hass?.config?.time_zone || timeZoneOf(hass));
  return `${p.y}-${pad(p.m)}-${pad(p.d)}`;
}

/** Whole days from one YYYY-MM-DD to another. */
function dayOffset(from, to) {
  const ms = (d) => Date.UTC(Number(d.slice(0, 4)), Number(d.slice(5, 7)) - 1, Number(d.slice(8, 10)));
  return Math.round((ms(to) - ms(from)) / 86400000);
}

/** "today", "tomorrow", or the weekday, for a YYYY-MM-DD date. */
function dayWord(hass, date, today, capital = false) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(date || ""))) return "";
  const offset = dayOffset(today, date);
  let word;
  if (offset === 0) word = "today";
  else if (offset === 1) word = "tomorrow";
  else if (offset === -1) word = "yesterday";
  else {
    word = new Intl.DateTimeFormat(hass?.locale?.language || undefined, { weekday: "long", timeZone: "UTC" }).format(
      new Date(`${date}T12:00:00Z`),
    );
  }
  return capital ? word.charAt(0).toUpperCase() + word.slice(1) : word;
}

/** Decimals that keep a pressure change meaningful in its unit. */
function pressureDecimals(unit) {
  // bar and atm: a 5 hPa change is 0.005 (Home Assistant lets a person
  // pick any pressure unit for an entity, beyond the integration's four).
  if (unit === "bar" || unit === "atm") return 3;
  if (unit === "inHg" || unit === "psi") return 2;
  if (unit === "kPa" || unit === "cbar") return 1;
  return 0;
}

function fmtNumber(hass, value, decimals = 0, fixed = false) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "";
  return new Intl.NumberFormat(hass?.locale?.language || undefined, {
    maximumFractionDigits: decimals,
    minimumFractionDigits: fixed ? decimals : 0,
  }).format(value);
}

/** Decimals for a pressure reading (not a change), always shown. */
function pressureValueDecimals(unit) {
  if (unit === "bar" || unit === "atm") return 3;
  if (unit === "inHg" || unit === "psi") return 2;
  if (unit === "kPa" || unit === "cbar") return 1;
  return 0; // hPa, mbar, mmHg, Pa, inH₂O
}

const withUnit = (number, unit) => (number ? (unit && unit.startsWith("°") ? `${number}${unit}` : `${number} ${unit || ""}`.trim()) : "");

/**
 * One reason as a plain sentence, built from its fields; the server's own
 * `text` when the kind is new or a field is missing. Returns plain text
 * (escape before showing).
 */
function reasonSentence(hass, reason, today) {
  const r = reason || {};
  const unit = r.unit || "";
  const fallback = typeof r.text === "string" ? r.text : "";
  switch (r.kind) {
    case "fall_more_than_5":
    case "fall_10_or_more": {
      const amount = fmtNumber(hass, Math.abs(Number(r.value)), pressureDecimals(unit));
      const from = dayWord(hass, r.from_day, today);
      const to = dayWord(hass, r.to_day, today);
      if (!amount || !from || !to) return fallback;
      return `Air pressure is forecast to fall about ${withUnit(amount, unit)} from ${from} to ${to} (daily average).`;
    }
    case "unusually_cold_winter":
    case "unusually_warm_summer": {
      const cold = r.kind === "unusually_cold_winter";
      const day = dayWord(hass, r.day || r.from_day, today);
      const value = withUnit(fmtNumber(hass, Number(r.value)), unit);
      if (!day || !value) return fallback;
      return `${day.charAt(0).toUpperCase() + day.slice(1)} is forecast to be unusually ${cold ? "cold" : "warm"} for the time of year (daily average ${value}).`;
    }
    case "ozone_high": {
      const day = dayWord(hass, r.day, today);
      if (!day) return fallback;
      return `Ozone has been higher than usual for the time of year in the two days before ${day}.`;
    }
    case "nitrogen_dioxide_high": {
      const day = dayWord(hass, r.day, today);
      if (!day) return fallback;
      return `Nitrogen dioxide was higher than usual for the time of year the day before ${day}.`;
    }
    default:
      return fallback;
  }
}

/** A few words for a day row. Plain text. */
function reasonShort(hass, reason, today) {
  const r = reason || {};
  switch (r.kind) {
    case "fall_more_than_5":
    case "fall_10_or_more": {
      const amount = fmtNumber(hass, Math.abs(Number(r.value)), pressureDecimals(r.unit));
      const to = dayWord(hass, r.to_day, today);
      return amount && to ? `Pressure falling about ${withUnit(amount, r.unit)} by ${to}` : r.text || "";
    }
    case "fall_6h":
    case "rise_24h": {
      // One decimal more than the old daily falls, to match the reason.
      const amount = fmtNumber(hass, Math.abs(Number(r.value)), pressureDecimals(r.unit) + 1);
      const hours = r.kind === "fall_6h" ? 6 : 24;
      const verb = r.kind === "fall_6h" ? "falling" : "rising";
      return amount ? `Pressure ${verb} about ${withUnit(amount, r.unit)} in ${hours} hours` : r.text || "";
    }
    case "fall_3h":
      return "Pressure falling sharply in 3 hours";
    case "daily_fall": {
      const amount = fmtNumber(hass, Math.abs(Number(r.value)), pressureDecimals(r.unit) + 1);
      const to = dayWord(hass, r.to_day, today);
      return amount && to ? `Pressure falling about ${withUnit(amount, r.unit)} by ${to}` : r.text || "";
    }
    case "unusually_cold_winter":
    case "unusually_cold":
      return "Unusually cold for this time of year";
    case "unusually_warm_summer":
    case "unusually_warm":
      return "Unusually warm for this time of year";
    case "ozone_high":
      return "Ozone higher than usual";
    case "nitrogen_dioxide_high":
      return "Nitrogen dioxide higher than usual";
    default:
      return typeof r.text === "string" ? r.text : "";
  }
}

/** How often today's label comes up here: a share of days, or null. */
function frequencyShare(score) {
  const freq = score?.label_frequency;
  // The reply's keys may use the old or the new label names.
  const key = labelKey(score?.label);
  const names = [score?.label, key, ...Object.keys(OLD_LABELS).filter((old) => OLD_LABELS[old] === key)];
  const found = freq ? names.find((name) => name !== null && name !== undefined && freq[name] !== undefined) : undefined;
  const share = found !== undefined ? Number(freq[found]) : NaN;
  return Number.isFinite(share) && share > 0 ? share : null;
}

/**
 * "About 1 day in 4 this time of year", from label_frequency; in the quick
 * view "About 1 day in 4 here". Short status lines, so no final period.
 */
function frequencyText(score, quick = false) {
  const share = frequencyShare(score);
  if (share === null) return "";
  if (share >= 0.5) return "Common for this time of year";
  return `About 1 day in ${Math.round(1 / share)} ${quick ? "here" : "this time of year"}`;
}

/** The stage line, safe for stages this card doesn't know yet. */
/**
 * The stage line, safe for stages this card doesn't know yet and for
 * replies from before pattern finding (no start_after or
 * attacks_compared).
 */
function stageText(stage, scope) {
  if (!stage || typeof stage !== "object") return "";
  const attacks = Number.isFinite(stage.attacks) ? stage.attacks : null;
  const target = Number.isFinite(stage.target) ? stage.target : 24;
  if (scope === "place" || attacks === null) return "General: for this place, not for one person.";
  const patternsReply = "start_after" in stage || "attacks_compared" in stage;
  const compared = Number.isFinite(stage.attacks_compared) ? stage.attacks_compared : attacks;
  const notAll = attacks > compared ? ` (${attacks} logged, ${compared} compared so far)` : "";
  if (stage.learning_enabled === false) return "General starting point. Learning from your log is off.";
  if (stage.stage === "general") {
    if (!patternsReply) return `General: not using anyone's log yet (about ${target} attacks are needed).`;
    const after = Number.isFinite(stage.start_after) ? stage.start_after : 6;
    const so = attacks > compared ? `${compared} compared so far, ${attacks} logged` : `${compared} so far`;
    return `General starting point. Looks for patterns after ${after} attacks (${so}).`;
  }
  if (stage.stage === "learning") {
    if (!patternsReply) return `Learning: ${attacks} of about ${target} attacks.`;
    return `Early patterns from your ${compared} attacks${notAll}. These can easily be luck.`;
  }
  if (stage.stage === "personal") return `Adjusted using your ${compared} attacks${notAll}.`;
  if (stage.stage === "ready_to_learn") return `${attacks} attacks logged. Fitting this to your own log isn't built yet.`;
  return `${attacks} attacks logged so far.`;
}

/**
 * The labels' words, kept here so a rename is one change. The integration
 * renamed the keys (more_unsettled -> notable, most_unsettled ->
 * very_notable); both are accepted, with the new words for either.
 */
const LABEL_WORDS = { typical: "Typical", notable: "Notable", very_notable: "Very notable" };
const OLD_LABELS = { more_unsettled: "notable", most_unsettled: "very_notable" };
const labelKey = (label) => OLD_LABELS[label] || label;
const isTop = (score) => labelKey(score?.label) === "very_notable";

/** A score's label in words: ours for known keys, the server's otherwise. */
function labelWords(score) {
  if (!score) return "";
  if (score.label === null) return score.label_text || "Not enough data to compare";
  return LABEL_WORDS[labelKey(score.label)] || String(score.label_text || "");
}

/** "3.4 / 10"; "" for a reply without the index, or no label. */
function indexText(hass, score, key = "index") {
  const value = Number(score?.[key]);
  if (score?.label === null || score?.[key] === undefined || score?.[key] === null || !Number.isFinite(value)) return "";
  const max = Number.isFinite(Number(score.max)) ? Number(score.max) : 10;
  return `${fmtNumber(hass, value, 1, true)} / ${fmtNumber(hass, max)}`;
}

/**
 * "Score 4.9 of 10", a detail under the label in the full
 * view; "" without a score.
 */
function scoreDetail(hass, score, key = "index") {
  const number = indexText(hass, score, key);
  return number ? `Score ${number.replace(" / ", " of ")}` : "";
}

/**
 * "Adjusted from your log. General label: Typical." when the labels
 * differ; with the 0-10 index, "Adjusted from your log. General: 1.8 / 10
 * · Typical." whenever the numbers differ.
 */
function adjustedText(score, hass = undefined) {
  if (!score || !("default_label" in score)) return "";
  const general =
    score.default_label === null
      ? "Not enough data to compare"
      : LABEL_WORDS[labelKey(score.default_label)] || String(score.default_label || "").replace(/_/g, " ");
  const number = score.default_label === null ? "" : indexText(hass, score, "default_index");
  const own = indexText(hass, score);
  if (number && own) {
    return number === own && score.default_label === score.label
      ? ""
      : `Adjusted from your log. General: ${general} (${scoreDetail(hass, score, "default_index").toLowerCase()}).`;
  }
  if (score.default_label === score.label) return "";
  return general ? `Adjusted from your log. General label: ${general}.` : "";
}

const PATTERN_GROUPS = {
  pressure: "Pressure falls",
  fall_6h: "Unusual 6-hour pressure falls",
  fall_3h: "Sharp 3-hour pressure falls",
  daily_fall: "Unusual falls in daily average pressure",
  rise_24h: "Very large 24-hour pressure rises",
  warmth: "Unusually warm days for the time of year",
  summer_warmth: "Unusually warm summer days",
  winter_cold: "Unusually cold winter days",
  air_quality: "Higher ozone or nitrogen dioxide",
};
// Seasonal groups compare only that season's days.
const PATTERN_SEASON = { summer_warmth: "summer", winter_cold: "winter" };

/** "about 1 in 8 of your other days", from a share between 0 and 1. */
function otherDaysText(share, season = "") {
  if (typeof share !== "number" || !Number.isFinite(share)) return "";
  const days = season ? `other ${season} days` : "other days";
  if (share <= 0) return `none of your ${days}`;
  if (share >= 0.5) return `most of your ${days}`;
  return `about 1 in ${Math.round(1 / share)} of your ${days}`;
}

/** One pattern as a sentence. Plain text; no multipliers shown. */
function patternText(pattern, strength) {
  const p = pattern || {};
  const name = PATTERN_GROUPS[p.group];
  if (!name) return ""; // a group this card doesn't know: ignored
  const season = PATTERN_SEASON[p.group] || "";
  const parts = [];
  if (Number.isFinite(p.attacks_with) && Number.isFinite(p.attacks_compared)) {
    const days = p.attacks_compared === 1 ? "attack day" : "attack days";
    parts.push(`${p.attacks_with} of your ${p.attacks_compared} ${season ? `${season} ` : ""}${days}`);
  }
  const other = otherDaysText(p.usual_share, season);
  if (other) parts.push(other);
  const slightly = strength === "moderate" ? "" : "slightly ";
  let effect = { more: `Counts ${slightly}more.`, less: `Counts ${slightly}less.`, same: "No change." }[p.direction] || "";
  // Winter cold scores nothing by default; it counts only once the
  // person's own log supports it.
  if (p.counts === false) effect = "Not counted.";
  else if (p.group === "winter_cold" && p.counts === true) effect = "Counts a little, from your log.";
  // A plain trend (before the start count): counts only, no effect yet.
  if (!("direction" in p) && !("counts" in p)) effect = "";
  const counts = parts.length ? `${parts.join(", ")}.` : "";
  return `${name.charAt(0).toUpperCase() + name.slice(1)}: ${[counts, effect].filter(Boolean).join(" ")}`.trim();
}

/**
 * The collapsed "What your log shows so far" section, or "". The fitted
 * patterns once they're in use; before that,
 * the plain counts, which don't change the score yet.
 */
function patternsSection(data, open) {
  if (data?.scope === "place") return "";
  const fitted = Array.isArray(data?.patterns);
  const early = !fitted && Array.isArray(data?.trends) && data.trends.length > 0;
  if (!fitted && !early) return "";
  const strength = data.stage?.strength;
  const lines = (fitted ? data.patterns : data.trends).map((p) => patternText(p, strength)).filter(Boolean);
  if (early) lines.push("These don't change the number yet.");
  const body = lines.length ? lines.map((l) => `<li>${esc(l)}</li>`).join("") : `<li>${esc("Nothing to show yet.")}</li>`;
  return `<div class="patterns">
  <button type="button" class="disclosure" data-action="patterns" aria-expanded="${open ? "true" : "false"}" aria-controls="patterns-body">
    <span aria-hidden="true">${open ? "▾" : "▸"}</span> What your log shows so far
  </button>
  <div id="patterns-body" ${open ? "" : "hidden"}>
    <ul>${body}</ul>
    <p class="muted">Change this in the Migraine Barometer integration's settings for this person.</p>
  </div>
</div>`;
}

const groupName = (g) => FORECAST_GROUPS[g?.group] || "";

/** "Air pressure not compared yet", for a day row. Plain text. */
function notComparedShort(list) {
  const names = (Array.isArray(list) ? list : []).map(groupName).filter(Boolean);
  if (!names.length) return "";
  const joined = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  return `${joined.charAt(0).toUpperCase() + joined.slice(1)} not compared yet`;
}

/** Was the day's pressure left out of the comparison? */
const pressureMissing = (score) => (score?.groups_not_compared || []).some((g) => g?.group === "pressure");
/** Did any pressure sign score? */
const pressureScored = (score) => PRESSURE_GROUPS.some((group) => scored(score, group));

function notComparedText(list) {
  const items = (Array.isArray(list) ? list : [])
    .map((g) => {
      const group = FORECAST_GROUPS[g?.group];
      if (!group) return ""; // a group this card doesn't know: ignored
      const why = NOT_COMPARED_WHY[g?.why] || "it isn't available";
      return `${group} (${why})`;
    })
    .filter(Boolean);
  return items.length ? `Not compared today: ${items.join("; ")}.` : "";
}

function unavailableText(hass, reason, now = new Date()) {
  const code = reason?.code;
  if (code === "failing") {
    const since = parseTime(reason.since);
    return since
      ? `Forecast not available right now: Open-Meteo hasn't answered since ${fmtDayTimeShort(hass, since, now)}.`
      : "Forecast not available right now: Open-Meteo isn't answering.";
  }
  return UNAVAILABLE_TEXT[code] || "Forecast not available right now.";
}

/** A time, with the day only when it isn't today. */
function fmtDayTimeShort(hass, date, now = new Date()) {
  const tz = timeZoneOf(hass);
  const a = partsIn(date, tz);
  const b = partsIn(now, tz);
  const sameDay = a.y === b.y && a.m === b.m && a.d === b.d;
  return sameDay ? fmtTime(hass, date) : fmtDayTime(hass, date);
}

/** Places: devices of the integration with no Attack in progress entity. */
function listPlaces(hass) {
  const byDevice = new Map();
  for (const entry of Object.values(hass?.entities || {})) {
    if (entry.platform !== DOMAIN || !entry.device_id) continue;
    if (!byDevice.has(entry.device_id)) byDevice.set(entry.device_id, []);
    byDevice.get(entry.device_id).push(entry);
  }
  const places = [];
  for (const [deviceId, entries] of byDevice) {
    if (entries.some((e) => e.translation_key === "attack_in_progress")) continue;
    const pick =
      entries.find((e) => e.translation_key === "pressure") ||
      entries.find((e) => e.translation_key === "online_data") ||
      entries.find((e) => e.entity_id.startsWith("sensor."));
    if (!pick) continue;
    const device = hass.devices?.[deviceId];
    places.push({ entity_id: pick.entity_id, device_id: deviceId, name: device?.name_by_user || device?.name || pick.entity_id });
  }
  return places.sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * The strip: hourly pressure as a line and gusts as faint bars, with day
 * boundaries, day labels and the lowest and highest pressure. Inline SVG.
 */
/** The end of both charts: the current hour plus `hours`. */
/**
 * Where the charts draw "now": in 5-minute steps (a third of a pixel on a
 * phone), so the card's HTML doesn't change when nothing visible has.
 */
function markerTime(now) {
  return new Date(Math.floor(now.getTime() / 300000) * 300000);
}

function chartEnd(now, hours) {
  const hour = new Date(now.getTime());
  hour.setUTCMinutes(0, 0, 0);
  return hour.getTime() + hours * 3600000;
}

/**
 * A chart's words as HTML over the SVG: SVG text
 * shrinks with the card (about 11 px on a phone); these stay 13 px.
 * x and y are in the SVG's units; y is the text's baseline.
 */
function chartWords(items, W, H) {
  const pct = (n) => Math.round(n * 10000) / 100;
  const shift = { start: "0%", middle: "-50%", end: "-100%" };
  const spans = items
    .filter(Boolean)
    .map(
      ({ x, y, anchor = "middle", cls = "", words }) =>
        `<span class="ct ${cls}" style="left:${pct(x / W)}%;top:${pct(y / H)}%;--ax:${shift[anchor] || "-50%"}">${esc(words)}</span>`,
    )
    .join("");
  return `<div class="chart-words" aria-hidden="true">${spans}</div>`;
}

function forecastStrip(hass, data, hours, now = new Date()) {
  const tz = timeZoneOf(hass);
  const end = chartEnd(now, hours);
  const ahead = (Array.isArray(data?.hourly) ? data.hourly : [])
    .map((h) => ({ t: parseTime(h?.time), p: typeof h?.pressure === "number" ? h.pressure : null, g: typeof h?.gust === "number" ? h.gust : null }))
    .filter((h) => h.t);
  // The 12 hours before, from the running changes, if the reply
  // has them, so this chart lines up with the change chart.
  const firstAhead = ahead[0]?.t?.getTime() ?? Infinity;
  const past = (Array.isArray(data?.pressure_changes?.points) ? data.pressure_changes.points : [])
    .map((h) => ({ t: parseTime(h?.time), p: typeof h?.pressure === "number" ? h.pressure : null, g: null }))
    .filter((h) => h.t && h.p !== null && h.t.getTime() < firstAhead);
  const points = [...past, ...ahead].filter((h) => h.t.getTime() <= end);
  const pressures = points.filter((h) => h.p !== null);
  if (pressures.length < 2) return "";
  const units = data.units || {};
  const W = 360;
  const H = 146;
  const left = 8;
  const right = W - 8;
  const top = 18;
  const lineBottom = 70;
  // Between the line and the bars: a row for the lowest pressure, with
  // room for 13 px text down to a 270 px wide chart.
  const barTop = 94;
  const barBottom = 122;
  const t0 = points[0].t.getTime();
  const span = Math.max(points[points.length - 1].t.getTime() - t0, 1);
  const x = (t) => left + ((t.getTime() - t0) / span) * (right - left);
  const pMin = Math.min(...pressures.map((h) => h.p));
  const pMax = Math.max(...pressures.map((h) => h.p));
  const pSpan = pMax - pMin || 1;
  const y = (p) => lineBottom - ((p - pMin) / pSpan) * (lineBottom - top);
  const gusts = points.filter((h) => h.g !== null);
  const gMax = gusts.length ? Math.max(...gusts.map((h) => h.g)) : 0;
  const barW = Math.max(((right - left) / points.length) * 0.7, 1);
  const decimals = pressureValueDecimals(units.pressure);
  const r = (n) => Math.round(n * 10) / 10;

  const line = pressures.map((h, i) => `${i ? "L" : "M"}${r(x(h.t))} ${r(y(h.p))}`).join(" ");
  const bars = gMax
    ? gusts
        .map((h) => {
          const height = (h.g / gMax) * (barBottom - barTop);
          return `<rect x="${r(x(h.t) - barW / 2)}" y="${r(barBottom - height)}" width="${r(barW)}" height="${r(height)}"></rect>`;
        })
        .join("")
    : "";
  // Day boundaries at local midnight, and a label in each day's middle.
  const dayStarts = [{ x: left, t: points[0].t }];
  for (let i = 1; i < points.length; i += 1) {
    const a = partsIn(points[i - 1].t, tz);
    const b = partsIn(points[i].t, tz);
    if (a.d !== b.d) dayStarts.push({ x: x(points[i].t), t: points[i].t });
  }
  const today = partsIn(now, tz);
  const dayLabel = (t) => {
    const p = partsIn(t, tz);
    if (p.y === today.y && p.m === today.m && p.d === today.d) return "Today";
    return new Intl.DateTimeFormat(hass?.locale?.language || undefined, { weekday: "short", timeZone: tz }).format(t);
  };
  const boundaries = dayStarts
    .slice(1)
    .map((d) => `<line class="day" x1="${r(d.x)}" x2="${r(d.x)}" y1="${top - 6}" y2="${barBottom}"></line>`)
    .join("");
  const dayWords = dayStarts.map((d, i) => {
    const stop = dayStarts[i + 1]?.x ?? right;
    if (stop - d.x < 36) return null;
    return { x: (d.x + stop) / 2, y: H - 4, cls: "ct-day", words: dayLabel(d.t) };
  });
  const lowest = pressures.find((h) => h.p === pMin);
  const highest = pressures.find((h) => h.p === pMax);
  const anchor = (px) => (px < left + 40 ? "start" : px > right - 40 ? "end" : "middle");
  const dot = (h) => `<circle cx="${r(x(h.t))}" cy="${r(y(h.p))}" r="3"></circle>`;
  const value = (h, below) => {
    const px = x(h.t);
    return { x: px, y: below ? y(h.p) + 19 : y(h.p) - 5, anchor: anchor(px), cls: below ? "ct-value ct-low" : "ct-value", words: fmtNumber(hass, h.p, decimals, true) };
  };
  const nowX = x(markerTime(now));
  const showNow = past.length && nowX > left && nowX < right;
  const nowLine = showNow ? `<line class="now" x1="${r(nowX)}" x2="${r(nowX)}" y1="${top - 6}" y2="${barBottom}"></line>` : "";
  const when = (t) => `${dayLabel(t)} ${fmtTime(hass, t)}`;
  const gustTop = gusts.find((h) => h.g === gMax);
  const nowP = pressures.reduce((a, b) => (Math.abs(b.t - now) < Math.abs(a.t - now) ? b : a));
  const alt =
    (past.length
      ? `Air pressure from 12 hours ago to ${hours} hours ahead, in ${units.pressure || "hPa"}: now ${fmtNumber(hass, nowP.p, decimals, true)}, lowest`
      : `Air pressure over the next ${Math.round(span / 3600000)} hours, in ${units.pressure || "hPa"}: ` +
        `starts at ${fmtNumber(hass, pressures[0].p, decimals, true)}, lowest ${fmtNumber(hass, pMin, decimals, true)} (${when(lowest.t)}), ` +
    `highest ${fmtNumber(hass, pMax, decimals, true)} (${when(highest.t)}).`) +
    (gustTop ? ` Strongest gust ${fmtNumber(hass, gMax)} ${units.speed || ""} (${when(gustTop.t)}).` : "");
  const words = chartWords(
    [...dayWords, showNow ? { x: nowX, y: top - 7, words: "now" } : null, value(highest, false), value(lowest, true)],
    W,
    H,
  );
  return `<figure class="strip">
  <div class="plot"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(alt)}">
    <g class="gusts">${bars}</g>
    ${boundaries}
    ${nowLine}
    <path class="pressure" d="${line}"></path>
    ${dot(highest)}${dot(lowest)}
  </svg>${words}</div>
  <figcaption class="muted">Line: air pressure (${esc(units.pressure || "hPa")}), lowest and highest marked. Bars: gusts${gMax ? `, up to ${esc(fmtNumber(hass, gMax))} ${esc(units.speed || "")}` : ""}.</figcaption>
</figure>`;
}

/** Where the forecast is for: "At home", "Away", or (away with no
 * position) "Away · showing home weather". */
function whereText(data) {
  if (data.scope === "place") return "";
  if (data.location === "away") return "Away";
  return data.home_fallback ? "Away · showing home weather" : "At home";
}

/** The title when none is set. */
const DEFAULT_FORECAST_TITLE = "Migraine Barometer";

/**
 * Whether the header row shows: show_header (default on).
 */
function showHeader(config) {
  return config?.show_header !== false;
}

/**
 * The header row, the same in the quick and the full view: the title (or
 * "Migraine Barometer"), then the person's name (unless the title already
 * has it) and where. show_header: false hides the whole row; screen
 * readers still hear it. "Away · showing home weather" stays visible even
 * then, as a line of its own, since the forecast isn't where the person is.
 */
function forecastHead(config, data) {
  const name = typeof data.name === "string" ? data.name : "";
  const heading = config.title || DEFAULT_FORECAST_TITLE;
  const inTitle = Boolean(name && heading.toLowerCase().includes(name.toLowerCase()));
  const where = [inTitle ? "" : name, whereText(data)].filter(Boolean).join(" · ");
  if (!showHeader(config)) {
    const spoken = `<h2 class="visually-hidden">${esc([heading, where].filter(Boolean).join(": "))}</h2>`;
    const fallback = data.home_fallback && data.location !== "away" && data.scope !== "place"
      ? `<p class="muted where-note" aria-hidden="true">Away · showing home weather</p>`
      : "";
    return spoken + fallback;
  }
  return `<div class="q-head"><h2>${esc(heading)}</h2>${where ? `<span class="muted where">${esc(where)}</span>` : ""}</div>`;
}

/** Controls a tap must leave alone: they do their own thing. */
const TAP_CONTROLS = 'a, button, input, select, textarea, label, summary, details, [data-action], [role="button"], [role="link"], [tabindex]';
/** How far (px) a press may move and still count as a tap. */
const TAP_SLOP = 10;

/**
 * True when a click on the full view is a plain tap on its background or
 * text: not on a control, not the end of a drag, not a double click (which
 * selects a word) and not while text is selected.
 */
function backgroundTap(ev, root, down) {
  const target = ev?.target;
  if (!target || target.closest?.(TAP_CONTROLS)) return false;
  if (ev.button > 0 || (ev.detail ?? 1) > 1) return false;
  if (down && Number.isFinite(ev.clientX) && Math.hypot(ev.clientX - down.x, ev.clientY - down.y) > TAP_SLOP) return false;
  const selection = root?.getSelection?.() || globalThis.getSelection?.();
  if (selection && !selection.isCollapsed && String(selection).trim()) return false;
  return true;
}

/** The forecast card's whole inside, as HTML. Pure: easy to test. */
function renderForecast(hass, config, data, now = new Date(), ui = {}) {
  const showScore = config.show_score !== false;
  const showStrip = config.show_strip !== false;
  const hours = Number(config.hours) === 48 ? 48 : 72;
  const units = data.units || {};
  const head = forecastHead(config, data);

  if (data.stale || !Array.isArray(data.days) || !data.days.length) {
    const why = data.stale ? unavailableText(hass, data.unavailable_reason, now) : "No forecast days yet.";
    return `${head}<p class="state" role="status">${esc(why)}</p><p class="footer muted">${esc(FOOTER_NO_FALL)}</p>`;
  }

  const today = placeToday(hass, now);
  let index = data.days.findIndex((d) => d?.date === today);
  if (index < 0) index = 0;
  const day = data.days[index];
  const score = day.score || {};
  const reasons = Array.isArray(score.reasons) ? score.reasons : [];
  const out = [head];

  if (showScore && labelWords(score)) {
    const top = isTop(score);
    out.push(`<p class="label ${top ? "top" : ""}">${esc(labelWords(score))}</p>`);
    const detail = scoreDetail(hass, score);
    if (detail) out.push(`<p class="score-detail muted">${esc(detail)}</p>`);
    const adjusted = adjustedText(score, hass);
    if (adjusted) out.push(`<p class="adjusted muted">${esc(adjusted)}</p>`);
    const freq = frequencyText(score);
    if (freq) out.push(`<p class="freq">${esc(freq)}</p>`);
  }

  const sentences = reasons
    .map((r) => {
      const text = reasonSentence(hass, r, today);
      // No "Based on:" here: the studies are in the docs.
      return text ? `<li><span class="reason">${esc(text)}</span></li>` : "";
    })
    .filter(Boolean);
  // No reasons: the label says enough. Without a label, "Nothing unusual",
  // but only when pressure was compared.
  const labelled = showScore && labelWords(score);
  const none = pressureMissing(score)
    ? `${notComparedShort(score.groups_not_compared)}, so there's less to compare today.`
    : labelled ? "" : NO_REASONS;
  if (sentences.length) out.push(`<ul class="reasons">${sentences.join("")}</ul>`);
  else if (none) out.push(`<p class="reasons none">${esc(none)}</p>`);

  const rows = data.days
    .slice(index + 1, index + 3)
    .map((d) => {
      const s = d.score || {};
      const first = (Array.isArray(s.reasons) ? s.reasons : []).map((r) => reasonShort(hass, r, today)).find(Boolean);
      const temps = [
        d.temperature_max !== null && d.temperature_max !== undefined ? `High ${withUnit(fmtNumber(hass, d.temperature_max), units.temperature)}` : "",
        d.temperature_min !== null && d.temperature_min !== undefined ? `low ${withUnit(fmtNumber(hass, d.temperature_min), units.temperature)}` : "",
      ].filter(Boolean);
      const gust = typeof d.gust_max === "number" ? `gusts up to ${withUnit(fmtNumber(hass, d.gust_max), units.speed)}` : "";
      const facts = [temps.join(", "), gust].filter(Boolean).join(" · ");
      const detail = scoreDetail(hass, s);
      const label = showScore && labelWords(s)
        ? `<span class="row-label ${isTop(s) ? "top" : ""}">${esc(labelWords(s))}${detail ? ` <span class="row-score muted">· ${esc(detail.toLowerCase())}</span>` : ""}</span>`
        : "";
      const missing = notComparedShort(s.groups_not_compared);
      const main = first || (pressureMissing(s) || label ? "" : NO_REASONS);
      return `<li>
  <span class="row-day">${esc(dayWord(hass, d.date, today, true))}</span>
  ${label}
  ${main ? `<span class="row-reason">${esc(main)}</span>` : ""}
  ${missing ? `<span class="row-missing">${esc(missing)}</span>` : ""}
  ${facts ? `<span class="row-facts muted">${esc(facts)}</span>` : ""}
</li>`;
    });
  if (rows.length) out.push(`<ul class="days">${rows.join("")}</ul>`);

  if (showStrip) {
    out.push(forecastStrip(hass, data, hours, now));
    const changes = changesChart(hass, data, hours, now);
    if (changes) out.push(changes);
  }

  // Quietly, under the strip: the stage, then what the log shows so far.
  if (showScore) {
    const stage = stageText(data.stage, data.scope);
    if (stage) out.push(`<p class="note stage muted">${esc(stage)}</p>`);
    const patterns = patternsSection(data, Boolean(ui.patternsOpen));
    if (patterns) out.push(patterns);
  }

  const notes = [];
  if (data.home_fallback && data.location !== "away") notes.push("Where you are isn't known, so this is the forecast for home.");
  notes.push(notComparedText(score.groups_not_compared));
  if (HISTORY_TEXT[data.history_status]) notes.push(HISTORY_TEXT[data.history_status]);
  const fetched = parseTime(data.forecast_time);
  if (fetched) notes.push(`Forecast: ${data.source || "Open-Meteo"}, ${fmtDayTimeShort(hass, fetched, now)}.`);
  const notesHtml = notes.filter(Boolean).map((n) => `<p class="note muted">${esc(n)}</p>`).join("");
  if (notesHtml) out.push(`<div class="notes">${notesHtml}</div>`);

  const shownDays = data.days.slice(index, index + 3);
  const anyFall = shownDays.some((d) => (d.score?.reasons || []).some((r) => /fall/.test(r?.kind || "")));
  out.push(`<p class="footer muted">${esc(anyFall ? FOOTER_FALL : FOOTER_NO_FALL)}</p>`);
  return out.join("\n");
}

/**
 * The running 3 h and 6 h pressure change: from
 * 12 hours ago to `hours` ahead, falls below the middle line, with "now"
 * and the level where a 6 hour fall starts to count here. Inline SVG; ""
 * for a reply without it. compact: shorter, for the quick view. Under it, a
 * legend with a sample of each line (the full description is the
 * chart's text for screen readers).
 */
function changesChart(hass, data, hours, now = new Date(), compact = false) {
  const changes = data?.pressure_changes;
  const tz = timeZoneOf(hass);
  const end = chartEnd(now, hours);
  const points = (Array.isArray(changes?.points) ? changes.points : [])
    .map((h) => ({
      t: parseTime(h?.time),
      c3: typeof h?.change_3h === "number" ? h.change_3h : null,
      c6: typeof h?.change_6h === "number" ? h.change_6h : null,
    }))
    .filter((h) => h.t && h.t.getTime() <= end);
  if (points.filter((h) => h.c6 !== null).length < 2) return "";
  const unit = data.units?.pressure || "hPa";
  const from6 = typeof changes.fall_6h_from === "number" ? changes.fall_6h_from : null;
  const W = 360;
  const H = compact ? 84 : 120;
  const left = 8;
  const right = W - 8;
  const top = 12;
  const bottom = compact ? 62 : 96;
  const mid = (top + bottom) / 2;
  const t0 = points[0].t.getTime();
  const span = Math.max(points[points.length - 1].t.getTime() - t0, 1);
  const x = (t) => left + ((t.getTime() - t0) / span) * (right - left);
  const all = points.flatMap((h) => [h.c3, h.c6]).filter((v) => v !== null);
  const reach = Math.max(...all.map(Math.abs), from6 !== null ? Math.abs(from6) * 1.25 : 0) || 1;
  const y = (v) => mid - (v / reach) * (mid - top);
  const r = (n) => Math.round(n * 10) / 10;
  const path = (key) => {
    let out = "";
    let pen = false;
    for (const h of points) {
      if (h[key] === null) {
        pen = false;
        continue;
      }
      out += `${pen ? "L" : "M"}${r(x(h.t))} ${r(y(h[key]))}`;
      pen = true;
    }
    return out;
  };
  const nowX = x(markerTime(now));
  const showNow = nowX > left && nowX < right;
  const nowLine = showNow ? `<line class="now" x1="${r(nowX)}" x2="${r(nowX)}" y1="${top - 4}" y2="${bottom}"></line>` : "";
  const unusual = from6 !== null && Math.abs(from6) <= reach
    ? `<line class="from" x1="${left}" x2="${right}" y1="${r(y(from6))}" y2="${r(y(from6))}"></line>`
    : "";
  // Day labels, as in the pressure strip.
  const dayStarts = [{ x: left, t: points[0].t }];
  for (let i = 1; i < points.length; i += 1) {
    if (partsIn(points[i - 1].t, tz).d !== partsIn(points[i].t, tz).d) dayStarts.push({ x: x(points[i].t), t: points[i].t });
  }
  const today = partsIn(now, tz);
  const dayLabel = (t) => {
    const p = partsIn(t, tz);
    if (p.y === today.y && p.m === today.m && p.d === today.d) return "Today";
    return new Intl.DateTimeFormat(hass?.locale?.language || undefined, { weekday: "short", timeZone: tz }).format(t);
  };
  const boundaries = dayStarts
    .slice(1)
    .map((d) => `<line class="day" x1="${r(d.x)}" x2="${r(d.x)}" y1="${top}" y2="${bottom}"></line>`)
    .join("");
  // Words over the chart, 13 px at any width, and which way is
  // which beside the zero line.
  const words = chartWords(
    [
      ...dayStarts.map((d, i) => {
        const stop = dayStarts[i + 1]?.x ?? right;
        if (stop - d.x < 36) return null;
        return { x: (d.x + stop) / 2, y: H - 4, cls: "ct-day", words: dayLabel(d.t) };
      }),
      showNow ? { x: nowX, y: top - 5, words: "now" } : null,
      { x: left, y: top + 9, anchor: "start", cls: "ct-dir", words: "↑ rising" },
      { x: left, y: bottom, anchor: "start", cls: "ct-dir", words: "↓ falling" },
    ],
    W,
    H,
  );
  const decimals = pressureDecimals(unit) + 1;
  const amount = (v) => withUnit(fmtNumber(hass, Math.abs(v), decimals), unit);
  const biggest = (key) => {
    const found = points.filter((h) => h[key] !== null).reduce((a, b) => (b[key] < a[key] ? b : a));
    return found[key] < 0 ? `${amount(found[key])} (${dayLabel(found.t)} ${fmtTime(hass, found.t)})` : "none";
  };
  const alt =
    `Pressure change over 3 and 6 hours, from 12 hours ago to ${hours} hours ahead, in ${unit}; above the middle line is rising, below is falling. ` +
    `Biggest 6-hour fall: ${biggest("c6")}. Biggest 3-hour fall: ${biggest("c3")}.` +
    (from6 !== null ? ` A 6-hour fall of ${amount(from6)} or more is ${changes.relative ? "unusual here at this time of year" : "large"}.` : "");
  const key = (cls, words) =>
    `<li><svg class="key" viewBox="0 0 24 8" aria-hidden="true"><line class="${cls}" x1="2" x2="22" y1="4" y2="4"></line></svg>${esc(words)}</li>`;
  const legend = [
    key("c6", "6-hour change"),
    key("c3", "3-hour change"),
    from6 !== null ? key("from", changes.relative ? "Unusual fall here" : "Large fall") : "",
  ].join("");
  return `<figure class="strip changes${compact ? " compact" : ""}">
  <div class="plot"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(alt)}">
    ${boundaries}
    <line class="zero" x1="${left}" x2="${right}" y1="${r(mid)}" y2="${r(mid)}"></line>
    ${unusual}
    ${nowLine}
    <path class="c3" d="${path("c3")}"></path>
    <path class="c6" d="${path("c6")}"></path>
  </svg>${words}</div>
  <figcaption><ul class="legend muted">${legend}</ul></figcaption>
</figure>`;
}

/* --- Quick view ------------------------------------------------------ */

const LEVELS = { typical: 1, notable: 2, very_notable: 3 };
/** Below this change (in the unit shown), pressure counts as steady. */
// About 1 hPa in each unit Home Assistant offers; unknown units get 1.
const STEADY = {
  hPa: 1, mbar: 1, kPa: 0.1, cbar: 0.1, bar: 0.001, atm: 0.001, inHg: 0.03,
  mmHg: 0.75, psi: 0.015, "inH₂O": 0.4, Pa: 100, mPa: 100000,
};

/** The gauge's words, on one or two lines so they clear the arc. */
function gaugeLines(words) {
  const fixed = { "Very notable": ["Very", "notable"], "Not enough data": ["Not enough", "data"] };
  if (fixed[words]) return fixed[words];
  const parts = String(words || "").split(" ");
  if (words.length <= 10 || parts.length < 2) return [words];
  const half = Math.ceil(parts.length / 2);
  return [parts.slice(0, half).join(" "), parts.slice(half).join(" ")];
}

const shortLabel = (score) =>
  score?.label === null ? "Not enough data" : labelWords(score);

/** The semicircle gauge: three equal segments, filled up to the level. */
function quickGauge(score, hass = undefined) {
  const level = LEVELS[labelKey(score?.label)] || 0;
  const words = shortLabel(score);
  const full = labelWords(score) || words;
  const number = indexText(hass, score);
  const alt = level ? `${number ? `${number}, ` : ""}Level ${level} of 3: ${full}` : full ? `No level: ${full}` : "No level";
  const cx = 100;
  const cy = 100;
  const radius = 78;
  const gap = 4; // degrees between segments
  const point = (deg) => {
    const rad = (deg * Math.PI) / 180;
    return `${(cx + radius * Math.cos(rad)).toFixed(1)} ${(cy - radius * Math.sin(rad)).toFixed(1)}`;
  };
  const segments = [0, 1, 2]
    .map((i) => {
      const start = 180 - i * 60 - (i ? gap / 2 : 0);
      const end = 180 - (i + 1) * 60 + (i < 2 ? gap / 2 : 0);
      const on = i < level;
      const cls = on ? (level === 3 ? "on top" : "on") : "off";
      return `<path class="seg ${cls}" d="M ${point(start)} A ${radius} ${radius} 0 0 1 ${point(end)}"></path>`;
    })
    .join("");
  // No number on screen: "4.9 / 10" read as "medium" next
  // to "Very notable". The label is the headline; screen readers still hear
  // the score, in the text alternative above.
  const layout = gaugeLayout(gaugeLines(words));
  const words_ = `<text class="gauge-text${layout.small ? " small" : ""}" text-anchor="middle">${layout.lines
    .map((line) => `<tspan x="100" y="${line.y}">${esc(line.text)}</tspan>`)
    .join("")}</text>`;
  return `<svg class="gauge" viewBox="0 0 200 ${GAUGE.height}" role="img" aria-label="${esc(alt)}">
  ${segments}
  ${words_}
</svg>`;
}

/**
 * The gauge's sizes, in its own units (it scales as a whole, so this holds
 * at every card width). The arc is centered at (100, 100), radius 78,
 * 20 wide: its inside edge is 68 from the center.
 */
const GAUGE = { cx: 100, cy: 100, inner: 68, height: 104 };

/**
 * Where the label lines go (baselines), centered on the arc's optical
 * center: the middle of the half-disc inside the arc, about
 * 29 above its ends (y 71), rather than down by the ends. Short labels
 * ("Typical", "Very / notable") are 18 px; a longer line ("Not enough /
 * data") steps down to 15 px so it keeps the same clear space from the arc
 * (a test checks it).
 */
function gaugeLayout(lines) {
  const list = lines.length ? lines : [""];
  const small = list.some((line) => line.length > 8);
  const step = small ? 17 : 20;
  // Baseline of the first line: one line at 80; two lines centered on the
  // same point, so the block's middle stays at about y 74.
  const first = list.length > 1 ? (small ? 70 : 72) : 80;
  return { small, lines: list.map((text, i) => ({ text, y: first + i * step })) };
}

const scored = (score, group) =>
  (score?.groups || []).some((g) => g?.group === group && Number(g.points) > 0) ||
  (score?.reasons || []).some((r) => r?.group === group);
const notCompared = (score, group) => (score?.groups_not_compared || []).some((g) => g?.group === group);

/**
 * [value, caption] for the Pressure tile when today's pressure reason is a
 * 6 h or 3 h fall or a 24 h rise and the day-to-day fall didn't count:
 * the biggest by points, as "↓ 0.19 inHg" / "in 6 hours today". Else null.
 */
const SHORT_MOVES = { fall_6h: ["↓", "in 6 hours today"], fall_3h: ["↓", "in 3 hours today"], rise_24h: ["↑", "in 24 hours"] };
function pressureShort(hass, score) {
  const reasons = Array.isArray(score?.reasons) ? score.reasons : [];
  if (reasons.some((r) => r?.group === "daily_fall" || /^fall_(more_than_5|10_or_more)$/.test(r?.kind || ""))) return null;
  const moves = reasons.filter((r) => SHORT_MOVES[r?.group] && Number.isFinite(Number(r.value)));
  if (!moves.length) return null;
  const best = moves.reduce((a, b) => (Number(b.points) || 0) > (Number(a.points) || 0) ? b : a);
  const amount = fmtNumber(hass, Math.abs(Number(best.value)), pressureDecimals(best.unit) + 1);
  if (!amount) return null;
  const [arrow, when] = SHORT_MOVES[best.group];
  return [`${arrow} ${withUnit(amount, best.unit)}`, when];
}

function tile(icon, name, value, sub, { hit = false, top = false, showScore = true } = {}) {
  const mark = hit && showScore ? `<span class="mark" role="img" aria-label="Counted today">●</span>` : "";
  return `<li class="tile ${hit && showScore ? `scored ${top ? "top" : ""}` : ""}">
  <span class="tile-name"><ha-icon icon="${icon}" aria-hidden="true"></ha-icon>${esc(name)}${mark}</span>
  <span class="tile-value">${esc(value)}</span>
  ${sub ? `<span class="tile-sub">${esc(sub)}</span>` : ""}
</li>`;
}

/** The four tiles for one day. */
function quickTiles(hass, data, day, showScore) {
  const s = day.score || {};
  const top = isTop(s);
  const units = data.units || {};
  const opts = (group) => ({ hit: scored(s, group), top, showScore });

  // Pressure: the change to tomorrow, with words as well as an arrow.
  let pValue;
  let pSub = "by tomorrow";
  const change = day.pressure_change_to_next;
  if (typeof change === "number" && Number.isFinite(change)) {
    const unit = units.pressure || "hPa";
    const amount = withUnit(fmtNumber(hass, Math.abs(change), pressureValueDecimals(unit) || 0), unit);
    if (Math.abs(change) < (STEADY[unit] ?? 1)) {
      pValue = "→ Steady";
      pSub = "steady by tomorrow";
    } else if (change < 0) {
      pValue = `↓ ${amount}`;
      pSub = "falling by tomorrow";
    } else {
      pValue = `↑ ${amount}`;
      pSub = "rising by tomorrow";
    }
  } else {
    pValue = notCompared(s, "pressure") ? "Not compared" : "No data";
    pSub = "";
  }
  // When the pressure points came from a short fall (or a big rise)
  // within the day, not from the day-to-day change, show that instead, so
  // the tile matches the reason.
  const short = pressureShort(hass, s);
  if (short) [pValue, pSub] = short;

  // Temperature: today's high and low; "unusually …" only when it scored.
  const t = (v) => withUnit(fmtNumber(hass, v), units.temperature);
  const hasT = typeof day.temperature_max === "number" && typeof day.temperature_min === "number";
  // Only a temperature group with points above 0 counts (winter cold
  // scores 0 until the person's log supports it). Replies without groups
  // fall back to the reasons, as before.
  const tGroups = (s.groups || []).filter((g) => TEMPERATURE_GROUPS.includes(g?.group));
  const tScoring = Array.isArray(s.groups)
    ? tGroups.find((g) => Number(g.points) > 0)?.group
    : (s.reasons || []).find((r) => TEMPERATURE_GROUPS.includes(r?.group))?.group;
  const kind = tScoring ? (s.reasons || []).find((r) => r?.group === tScoring)?.kind : undefined;
  const cold = tScoring === "winter_cold" || kind === "unusually_cold_winter";
  const warm = tScoring === "summer_warmth" || tScoring === "warmth" || kind === "unusually_warm_summer" || kind === "unusually_warm";
  const tSub = tScoring && cold ? "unusually cold" : tScoring && warm ? "unusually warm" : "high / low";
  const tValue = hasT ? `${t(day.temperature_max)} / ${t(day.temperature_min)}` : "No data";

  // Air quality: which pollutant was high, over which days.
  const kinds = new Set((s.reasons || []).filter((r) => r?.group === "air_quality").map((r) => r.kind));
  const ozone = kinds.has("ozone_high");
  const no2 = kinds.has("nitrogen_dioxide_high");
  let aValue = ozone && no2 ? "Ozone and NO₂ high" : ozone ? "Ozone high" : no2 ? "NO₂ high" : "Not high";
  let aSub = no2 && !ozone ? "yesterday" : "last two days";
  if (notCompared(s, "air_quality")) {
    aValue = "Not compared";
    aSub = "";
  }

  const gust = typeof day.gust_max === "number" ? withUnit(fmtNumber(hass, day.gust_max), units.speed) : "No data";

  return `<ul class="tiles">
${tile("mdi:gauge", "Pressure", pValue, pSub, { hit: pressureScored(s), top, showScore })}
${tile("mdi:thermometer", "Temperature", tValue, tSub, { hit: Boolean(tScoring), top, showScore })}
${tile("mdi:molecule", "Air quality", aValue, aSub, opts("air_quality"))}
${tile("mdi:weather-windy", "Gusts", gust, "not scored", { showScore })}
</ul>`;
}

/** The quick view: about half the full view's height. Pure, like renderForecast. */
function renderQuick(hass, config, data, now = new Date()) {
  const showScore = config.show_score !== false;
  const units = data.units || {};
  const head = forecastHead(config, data);

  if (data.stale || !Array.isArray(data.days) || !data.days.length) {
    const why = data.stale ? unavailableText(hass, data.unavailable_reason, now) : "No forecast days yet.";
    return `${head}<p class="state" role="status">${esc(why)}</p>`;
  }
  const today = placeToday(hass, now);
  let index = data.days.findIndex((d) => d?.date === today);
  if (index < 0) index = 0;
  const day = data.days[index];
  const score = day.score || {};
  const out = [head];

  if (showScore) {
    out.push(quickGauge(score, hass));
    // One line on a phone; the full view says when it's adjusted to the log.
    const line = frequencyText(score, true);
    if (line) out.push(`<p class="q-freq">${esc(line)}</p>`);
  }
  out.push(quickTiles(hass, data, day, showScore));
  // The running 3 h and 6 h change, compact (show_strip: false hides it).
  if (config.show_strip !== false) {
    const changes = changesChart(hass, data, Number(config.hours) === 48 ? 48 : 72, now, true);
    if (changes) out.push(changes);
  }

  // The next two days: high / low on one line; a second line names the
  // label only when it's worth noticing (or there wasn't enough data).
  // A typical day's label is still in the spoken text.
  const next = data.days.slice(index + 1, index + 3).map((d) => {
    const s = d.score || {};
    const t = (v) => withUnit(fmtNumber(hass, v), units.temperature);
    const temps =
      typeof d.temperature_max === "number" && typeof d.temperature_min === "number"
        ? `${t(d.temperature_max)} / ${t(d.temperature_min)}`
        : "";
    let label = "";
    if (showScore) {
      const notable = ["notable", "very_notable"].includes(labelKey(s.label)) || s.label === null;
      const words = shortLabel(s);
      if (notable && words) {
        label = `<span class="q-label ${isTop(s) ? "top" : ""}">${esc(words)}</span>`;
      } else if (words) {
        label = `<span class="visually-hidden">${esc(words)}</span>`;
      }
    }
    return `<li><span class="q-temps"><span class="q-day">${esc(dayWord(hass, d.date, today, true))}</span>${temps ? ` ${esc(temps)}` : ""}</span>${label}</li>`;
  });
  if (next.length) out.push(`<ul class="q-next">${next.join("")}</ul>`);
  if (HISTORY_TEXT[data.history_status]) out.push(`<p class="q-note muted">${esc(HISTORY_TEXT[data.history_status])}</p>`);
  return out.join("\n");
}

const QUICK_STYLES = `
ha-card { container-type: inline-size; }
/* The theme's primary color, with Home Assistant's default blue when a
   theme (or a page outside Home Assistant) doesn't set one. */
:host { --mb-blue: var(--primary-color, #03a9f4); }
:host([calm]) { --mb-blue: var(--mb-accent); }
/* The card's own background, for words that sit on top of a chart. */
:host { --mb-surface: var(--ha-card-background, var(--card-background-color, #fff)); }
:host([calm]) { --mb-surface: #1F3A5F; }
.quick { position: relative; display: flex; flex-direction: column; gap: 8px; border-radius: var(--mb-radius); }
.expand-overlay { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; padding: 0; border: 0; background: transparent; cursor: pointer; border-radius: var(--mb-radius); -webkit-tap-highlight-color: transparent; }
/* Home Assistant's top bar (and the phone's status bar) cover the top of
   the page: room to leave when the card is scrolled into view. */
:host { scroll-margin-top: calc(var(--header-height, 56px) + var(--safe-area-inset-top, env(safe-area-inset-top, 0px)) + 8px); }
.full-tap { cursor: pointer; }
.full-tap a, .full-tap button { cursor: pointer; }
.expand-overlay:focus-visible { outline: 3px solid var(--mb-accent); outline-offset: 4px; }
.q-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; font-size: 15px; }
.q-head h2 { font-size: 16px; }
.where-note { margin: 0; font-size: 15px; }
.gauge { width: 100%; max-width: 190px; height: auto; display: block; margin: 0 auto; }
.gauge .seg { fill: none; stroke-width: 20; }
.gauge .seg.off { stroke: var(--mb-line); opacity: 0.6; }
.gauge .seg.on { stroke: var(--mb-blue); }
.gauge .seg.top { stroke: var(--mb-mark); }
.gauge-text { fill: currentColor; font-size: 18px; font-weight: 700; }
.gauge-text.small { font-size: 15px; }
.q-freq { text-align: center; font-size: 15px; }
ul.tiles { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
@container (min-width: 560px) { ul.tiles { grid-template-columns: repeat(4, minmax(0, 1fr)); } }
.tile { position: relative; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 2px; padding: 8px 14px; border: 1px solid var(--mb-line); border-radius: var(--mb-radius); min-width: 0; }
/* A tile that counted today: a thicker outline (inner shadow, so no size
   change) and a dot, so it never rests on color alone. */
.tile.scored { border-color: var(--mb-blue); box-shadow: inset 0 0 0 1px var(--mb-blue); }
.tile.scored.top { border-color: var(--mb-mark); box-shadow: inset 0 0 0 1px var(--mb-mark); }
.tile-name { display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 14px; color: var(--mb-muted); }
.tile-name ha-icon { --mdc-icon-size: 18px; flex: 0 0 auto; }
.mark { position: absolute; top: 6px; right: 8px; color: var(--mb-text); font-size: 12px; }
.tile-value { font-size: 20px; font-weight: 700; line-height: 1.2; }
.tile-sub { font-size: 14px; color: var(--mb-muted); }
/* Both days as one centered group; tops aligned, so a second line under
   one day doesn't move the other's temperatures. */
ul.q-next { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; justify-content: center; align-items: flex-start; gap: 4px 24px; font-size: 15px; }
ul.q-next li { display: flex; flex-direction: column; align-items: center; text-align: center; min-width: 0; }
.q-label { font-size: 15px; color: var(--mb-muted); padding: 0 6px; border-left: 3px solid transparent; }
.q-label.top { color: var(--mb-text); border-left-color: var(--mb-mark); }
.q-day { font-weight: 700; }
.q-note { font-size: 14px; }
/* Ways back from the full view. At the top: only for
   keyboards and screen readers, shown (over the corner, so nothing moves)
   while it has keyboard focus. */
.full-tap { position: relative; display: flex; flex-direction: column; gap: 12px; }
.to-quick { position: absolute; top: 0; left: 0; z-index: 1; font: inherit; font-size: 15px; min-height: 44px; padding: 8px 14px; background: var(--mb-surface); color: var(--mb-text); border: 1px solid var(--mb-line); border-radius: var(--mb-radius); }
.to-quick:not(:focus-visible) { width: 1px; height: 1px; min-height: 0; padding: 0; border: 0; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.to-quick:focus-visible, .show-less:focus-visible { outline: 3px solid var(--mb-accent); outline-offset: 2px; }
/* At the bottom: a quiet cue that the full view closes. */
.show-less { display: flex; align-items: center; justify-content: center; gap: 6px; min-width: 44px; min-height: 44px; margin: -4px auto -8px; padding: 8px 16px; font: inherit; font-size: 15px; background: none; border: 0; border-radius: var(--mb-radius); color: var(--mb-muted); -webkit-tap-highlight-color: transparent; }
.show-less svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
.visually-hidden { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
`;

const FORECAST_STYLES = () => `
${STYLES.slice(0, STYLES.indexOf("ha-card {"))}
ha-card { padding: 16px; color: var(--mb-text); font-size: 17px; line-height: 1.45; overflow-wrap: anywhere; }
:host([calm]) ha-card { background: #1F3A5F; color-scheme: dark; }
* { box-sizing: border-box; }
h2 { margin: 0; font-size: 18px; font-weight: 600; line-height: 1.25; }
p { margin: 0; }
.muted { color: var(--mb-muted); }
.stack { display: flex; flex-direction: column; gap: 12px; }
.label { font-size: 28px; font-weight: 700; line-height: 1.2; padding-left: 12px; border-left: 6px solid var(--mb-line); }
/* Amber only for the top label, beside the words (never color alone). */
.label.top { border-left-color: var(--mb-mark); }
.freq { font-size: 17px; }
ul.reasons { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.reasons, .reasons li { font-size: 17px; }
.basis { color: var(--mb-muted); font-size: 15px; }
ul.days { list-style: none; margin: 0; padding: 0; border-top: 1px solid var(--mb-line); }
ul.days li { display: flex; flex-direction: column; gap: 2px; padding: 10px 0; border-bottom: 1px solid var(--mb-line); }
.row-day { font-weight: 700; }
.row-label { font-weight: 600; padding-left: 8px; border-left: 4px solid var(--mb-line); }
.row-label.top { border-left-color: var(--mb-mark); }
.row-score { font-weight: 400; font-size: 15px; }
.score-detail { font-size: 15px; margin-top: -4px; }
.row-facts { font-size: 15px; }
.row-missing { font-size: 15px; font-style: italic; }
figure.strip { margin: 0; }
.strip svg { width: 100%; height: auto; display: block; color: var(--mb-text); }
.strip .pressure { fill: none; stroke: currentColor; stroke-width: 2.5; vector-effect: non-scaling-stroke; }
.strip circle { fill: currentColor; }
.strip .gusts rect { fill: var(--mb-muted); opacity: 0.7; }
.strip .day { stroke: var(--mb-line); stroke-dasharray: 3 3; vector-effect: non-scaling-stroke; }
.strip .now { stroke: var(--mb-muted); stroke-width: 1; vector-effect: non-scaling-stroke; }
/* Chart words as HTML over the SVG, so they stay 13 px on a phone. */
.plot { position: relative; }
.chart-words { position: absolute; inset: 0; pointer-events: none; }
.chart-words .ct { position: absolute; transform: translate(var(--ax, -50%), -82%); font-size: 13px; line-height: 1; white-space: nowrap; color: var(--mb-text); }
.chart-words .ct-day, .chart-words .ct-dir { color: var(--mb-muted); }
.chart-words .ct-dir { font-size: 12px; padding: 1px 3px; border-radius: 3px; background: color-mix(in srgb, var(--mb-surface) 85%, transparent); }
/* The lowest pressure: a day or now line behind it doesn't cross it. */
.chart-words .ct-low { padding: 1px 2px; border-radius: 3px; background: var(--mb-surface); }
.strip figcaption { font-size: 14px; margin-top: 4px; }
.changes .legend { list-style: none; margin: 4px 0 0; padding: 0; display: flex; flex-wrap: wrap; justify-content: center; gap: 2px 14px; font-size: 14px; }
.changes .legend li { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.changes .key { width: 24px; height: 8px; flex: none; overflow: visible; }
.changes .zero { stroke: var(--mb-muted); stroke-width: 1; vector-effect: non-scaling-stroke; }
.changes .now { stroke: var(--mb-muted); stroke-width: 1; vector-effect: non-scaling-stroke; }
.changes .from { stroke: var(--mb-mark); stroke-width: 2; stroke-dasharray: 1 3; stroke-linecap: round; vector-effect: non-scaling-stroke; }
.changes .c6 { fill: none; stroke: currentColor; stroke-width: 2.5; vector-effect: non-scaling-stroke; }
.changes .c3 { fill: none; stroke: var(--mb-blue); stroke-width: 1.75; stroke-dasharray: 5 3; vector-effect: non-scaling-stroke; }
.notes { display: flex; flex-direction: column; gap: 4px; font-size: 15px; }
.adjusted, .stage { font-size: 15px; }
.patterns { font-size: 15px; }
.patterns .disclosure {
  font: inherit; font-size: 15px; min-height: 44px; padding: 8px 12px; width: 100%; text-align: start;
  background: transparent; color: var(--mb-text); border: 1px solid var(--mb-line); border-radius: var(--mb-radius); cursor: pointer;
}
.patterns .disclosure:focus-visible { outline: 3px solid var(--mb-accent); outline-offset: 2px; }
.patterns ul { margin: 8px 0; padding-left: 20px; display: flex; flex-direction: column; gap: 4px; }
.footer { font-size: 14px; border-top: 1px solid var(--mb-line); padding-top: 10px; }
.state { font-size: 17px; }
${QUICK_STYLES}`;

// The full view's ways back to the quick view. The first one gets the focus.
const TO_QUICK = '<button type="button" class="to-quick" data-action="collapse">Back to the quick view</button>';
const SHOW_LESS = '<button type="button" class="show-less" data-action="collapse"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 10.5 8 6l4.5 4.5"/></svg>Show less</button>';

/** Can this element become that one, by changing its attributes and inside? */
function sameKind(a, b) {
  if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName) return false;
  if (a.nodeType !== 1) return true;
  const first = (el) => (el.getAttribute("class") || "").trim().split(/\s+/)[0];
  return first(a) === first(b) && a.id === b.id && a.getAttribute("data-action") === b.getAttribute("data-action");
}

/**
 * Make `old`'s children match `next`'s, keeping every element that is still
 * there. Replacing them all (innerHTML) left the card empty for a moment,
 * which could send the page to the top, and lost the keyboard focus and any
 * selected text.
 */
function patchChildren(old, next) {
  let at = old.firstChild;
  for (const want of [...next.childNodes]) {
    let hit = at;
    while (hit && !sameKind(hit, want)) hit = hit.nextSibling;
    if (!hit) {
      old.insertBefore(want, at);
      continue;
    }
    while (at !== hit) {
      const gone = at;
      at = at.nextSibling;
      old.removeChild(gone);
    }
    at = hit.nextSibling;
    if (hit.nodeType !== 1) {
      if (hit.nodeValue !== want.nodeValue) hit.nodeValue = want.nodeValue;
      continue;
    }
    for (const { name } of [...hit.attributes]) if (!want.hasAttribute(name)) hit.removeAttribute(name);
    for (const { name, value } of [...want.attributes]) if (hit.getAttribute(name) !== value) hit.setAttribute(name, value);
    patchChildren(hit, want);
  }
  while (at) {
    const gone = at;
    at = at.nextSibling;
    old.removeChild(gone);
  }
}

/**
 * What a card showed when Home Assistant took it off the page. When the
 * connection comes back (the phone app wakes up, or a restart), Home
 * Assistant builds every card on the dashboard again; the new one carries on
 * from here, so an open full view doesn't close by itself. In memory only,
 * and only for a moment.
 */
const HANDOVER = new Map();
const HANDOVER_MS = 10 * 1000;
/** How long "not found" is doubted while there is a forecast to show. */
const DOUBT_MS = 2 * 60 * 1000;

class MigraineBarometerForecastCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = null;
    this._hass = null;
    this._data = null; // the last forecast reply
    this._status = "loading"; // loading | ready | old | missing | error | retry
    this._errorText = "";
    this._for = null; // the entity the data and subscription are for
    this._unsub = null;
    this._timer = null;
    this._retry = null;
    this._html = "";
    this._onReady = () => this._reload(true);
    this._patternsOpen = false; // "What your log shows so far" (memory only)
    this._expanded = false; // the quick view opened to the full view (memory only)
    this._onForecastClick = (ev) => {
      const target = ev.target?.closest?.("[data-action]");
      const action = target?.dataset?.action;
      if (action === "patterns") {
        this._patternsOpen = !this._patternsOpen;
        this._render();
        // The button was redrawn: keep keyboard focus on it.
        this.shadowRoot.querySelector('[data-action="patterns"]')?.focus?.({ preventScroll: true });
      } else if (action === "expand" || action === "collapse") {
        this._setExpanded(action === "expand");
      } else if (this._canCollapse() && backgroundTap(ev, this.shadowRoot, this._down)) {
        // A tap on any plain part of the full view goes back, as a tap on
        // the quick view opens it. Show less does the same,
        // and keyboards and screen readers also get a button at the top.
        this._setExpanded(false);
      }
    };
    // Where a press started, so a drag (or a text selection) doesn't count.
    this._onForecastDown = (ev) => {
      this._down = { x: ev.clientX, y: ev.clientY };
    };
    this._onForecastKey = (ev) => {
      // Enter or Space on the quick view opens the full view, like a button.
      if ((ev.key === "Enter" || ev.key === " ") && ev.target?.closest?.('[data-action="expand"]')) {
        ev.preventDefault();
        this._onForecastClick(ev);
      } else if (ev.key === "Escape" && this._canCollapse()) {
        // Escape goes back to the quick view too.
        ev.preventDefault();
        this._setExpanded(false);
      }
    };
  }

  /** Only a quick-view card that is showing its full view can go back. */
  _canCollapse() {
    return Boolean(this._expanded && this._config && this._config.view !== "full");
  }

  _setExpanded(on) {
    const before = this.getBoundingClientRect?.().top;
    this._expanded = on;
    this._render();
    // Keep keyboard focus on the control that brings the other view back.
    // preventScroll: a plain focus() lets the browser scroll the page to
    // that control, which made the dashboard jump.
    this.shadowRoot.querySelector(on ? '[data-action="collapse"]' : '[data-action="expand"]')?.focus?.({ preventScroll: true });
    this._keepPlace(before);
  }

  /**
   * After a view switch: the top of the card stays where it was on screen,
   * or, if it was above the screen (or under Home Assistant's top bar),
   * comes into view just below the bar. Always at once, never animated.
   */
  _keepPlace(before) {
    if (!Number.isFinite(before)) return;
    // The room to leave above the card: scroll-margin-top, set in the styles.
    const room = parseFloat(window.getComputedStyle?.(this)?.scrollMarginTop) || 0;
    if (before < room) {
      this.scrollIntoView?.({ block: "start", behavior: "instant" });
      return;
    }
    const moved = this.getBoundingClientRect().top - before;
    if (Math.abs(moved) >= 1) window.scrollBy?.({ top: moved, behavior: "instant" });
  }

  setConfig(config) {
    if (!config || typeof config !== "object") throw new Error("Invalid configuration");
    const hours = config.hours === undefined ? 72 : Number(config.hours);
    if (hours !== 48 && hours !== 72) throw new Error("hours must be 48 or 72");
    if (config.view !== undefined && config.view !== "quick" && config.view !== "full") throw new Error("view must be quick or full");
    const changed = this._entity !== (config.entity || config.person || "");
    this._config = { ...config };
    if (config.calm) this.setAttribute("calm", "");
    else this.removeAttribute("calm");
    if (changed) this._reload(true);
    this._render();
  }

  get _entity() {
    return this._config ? this._config.entity || this._config.person || "" : "";
  }

  set hass(hass) {
    const first = !this._hass;
    const oldConnection = this._hass?.connection;
    this._hass = hass;
    markLight(this, hass);
    if (oldConnection !== hass?.connection) {
      oldConnection?.removeEventListener?.("ready", this._onReady);
      if (this.isConnected) hass?.connection?.addEventListener?.("ready", this._onReady);
    }
    // Home Assistant sets hass on every state change in the house, and
    // building the page takes a while: only when something it shows from
    // hass, or the minute, has changed. Everything else that changes the
    // card calls _render() itself.
    if (first || this._for !== this._entity) this._reload(true);
    else if (this._seen !== this._inputs()) this._render();
  }

  /**
   * Everything the page is built from that doesn't come with its own
   * _render(). Keep in step with renderForecast, renderQuick and their
   * helpers (a test checks): a missing item would leave old text on screen.
   * The theme isn't here: markLight sets it on every set hass.
   */
  _inputs() {
    const locale = this._hass?.locale;
    return JSON.stringify([
      locale?.language,
      locale?.time_zone,
      locale?.time_format,
      this._hass?.config?.time_zone,
      Boolean(this._hass?.entities?.[this._entity]),
      Math.floor(Date.now() / 60000), // the page tells the time of day
    ]);
  }

  getCardSize() {
    return this._config?.view === "full" ? 7 : 4;
  }

  getGridOptions() {
    return { columns: 12, rows: "auto", min_columns: 6 };
  }

  static getConfigElement() {
    return document.createElement(FORECAST_EDITOR_TAG);
  }

  /** A new card: the first person in the integration's own order. */
  static async getStubConfig(hass) {
    try {
      const result = await hass.callWS({ type: `${DOMAIN}/people` });
      const first = (result?.people || []).find((p) => p.attack_entity);
      if (first) return { entity: first.attack_entity };
    } catch (_err) {
      /* an older integration */
    }
    const first = listPeople(hass)[0] || listPlaces(hass)[0];
    return { entity: first ? first.entity_id : "" };
  }

  connectedCallback() {
    this.shadowRoot.addEventListener("click", this._onForecastClick);
    this.shadowRoot.addEventListener("keydown", this._onForecastKey);
    this.shadowRoot.addEventListener("pointerdown", this._onForecastDown);
    this._hass?.connection?.addEventListener?.("ready", this._onReady);
    this._timer = window.setInterval(() => this._reload(false), FORECAST_REFRESH_MS);
    this._takeOver();
    this._reload(true);
  }

  /** Carry on from the card this one replaces, if there was one just now. */
  _takeOver() {
    const key = JSON.stringify(this._config);
    const was = HANDOVER.get(key);
    if (!was || this._data) return;
    HANDOVER.delete(key);
    if (Date.now() - was.at > HANDOVER_MS) return;
    this._data = was.data;
    this._status = "ready";
    this._for = this._entity;
    this._expanded = was.expanded;
    this._patternsOpen = was.patternsOpen;
    this._render(); // at once, so the page keeps its height
  }

  /** Leave what this card shows for the one that may replace it. */
  _handOver() {
    const now = Date.now();
    for (const [key, was] of HANDOVER) if (now - was.at > HANDOVER_MS) HANDOVER.delete(key);
    if (this._status !== "ready" || !this._data) return;
    HANDOVER.set(JSON.stringify(this._config), {
      at: now,
      data: this._data,
      expanded: this._expanded,
      patternsOpen: this._patternsOpen,
    });
  }

  disconnectedCallback() {
    this._handOver();
    this.shadowRoot.removeEventListener("click", this._onForecastClick);
    this.shadowRoot.removeEventListener("keydown", this._onForecastKey);
    this.shadowRoot.removeEventListener("pointerdown", this._onForecastDown);
    this._hass?.connection?.removeEventListener?.("ready", this._onReady);
    window.clearInterval(this._timer);
    window.clearTimeout(this._retry);
    window.clearTimeout(this._subRetry);
    this._timer = null;
    this._retry = null;
    this._subRetry = null;
    this._unsubscribe();
  }

  /** Is the entity gone from Home Assistant (the person was removed)? */
  _missing() {
    const entities = this._hass?.entities;
    return Boolean(entities && this._entity && !entities[this._entity]);
  }

  /**
   * Fetch the forecast (and subscribe, when fresh is true or the entity
   * changed). Also after Home Assistant reconnects ("ready").
   */
  async _reload(fresh) {
    if (!this._hass || !this._config || !this.isConnected) return;
    const entity = this._entity;
    if (!entity) {
      this._status = "setup";
      this._render();
      return;
    }
    if (this._missing()) {
      this._unsubscribe();
      this._for = entity;
      this._data = null;
      this._status = "missing";
      this._render();
      return;
    }
    if (fresh || this._for !== entity) {
      this._unsubscribe();
      if (this._for !== entity) {
        this._data = null;
        this._status = "loading";
        this._render();
      }
    }
    this._for = entity;
    window.clearTimeout(this._retry);
    try {
      const data = await this._hass.callWS({ type: `${DOMAIN}/forecast`, entity_id: entity });
      if (this._for !== entity) return;
      const fresh = data && typeof data === "object" ? data : null;
      if (fresh) this._data = fresh;
      this._doubtSince = 0;
      this._status = this._data ? "ready" : "error";
      this._errorText = "";
      this._subscribe(entity);
      // An empty reply isn't final: ask again soon.
      if (!fresh) this._retry = window.setTimeout(() => this._reload(true), FORECAST_RETRY_MS);
    } catch (err) {
      if (this._for !== entity) return;
      const code = err?.code;
      // While Home Assistant is starting, "unknown command" or "not a
      // person" may only mean the integration isn't loaded yet. Final only
      // once it's running, and even then asked again now and then.
      const running = this._hass?.config?.state === "RUNNING";
      let wait = FORECAST_RETRY_MS;
      // With a forecast on screen, "not found" may still be the end of a
      // restart: keep showing it, and believe it only after two minutes.
      const notFound = running && (code === "unknown_command" || code === "not_a_person");
      if (notFound && this._data && !this._doubtSince) this._doubtSince = Date.now();
      if (notFound && this._data && Date.now() - this._doubtSince < DOUBT_MS) {
        this._status = "ready";
      } else if (running && code === "unknown_command") {
        this._status = "old";
        wait = FORECAST_REFRESH_MS;
      } else if (running && code === "not_a_person") {
        this._status = "missing";
        wait = FORECAST_REFRESH_MS;
      } else {
        // Not loaded yet, or the connection dropped: keep what's shown.
        this._status = this._data ? "ready" : "retry";
      }
      this._retry = window.setTimeout(() => this._reload(true), wait);
    }
    this._render();
  }

  async _subscribe(entity) {
    if (this._unsub || this._subscribing === entity) return;
    this._subscribing = entity;
    try {
      const unsub = await this._hass.connection.subscribeMessage(() => this._reload(false), {
        type: `${DOMAIN}/subscribe_forecast`,
        entity_id: entity,
      });
      if (this._for === entity && this.isConnected && !this._unsub) this._unsub = unsub;
      else Promise.resolve(unsub()).catch(() => {});
    } catch (_err) {
      // Try again soon (the 15-minute refresh and a reconnect would too).
      window.clearTimeout(this._subRetry);
      this._subRetry = window.setTimeout(() => {
        this._subRetry = null;
        if (this.isConnected && this._for === entity) this._subscribe(entity);
      }, FORECAST_RETRY_MS);
    } finally {
      this._subscribing = null;
    }
  }

  _unsubscribe() {
    const unsub = this._unsub;
    this._unsub = null;
    if (unsub) {
      try {
        Promise.resolve(unsub()).catch(() => {});
      } catch (_err) {
        /* the connection is already gone */
      }
    }
  }

  _body() {
    const heading = esc(this._config?.title || DEFAULT_FORECAST_TITLE);
    const title = showHeader(this._config) ? `<h2>${heading}</h2>` : `<h2 class="visually-hidden">${heading}</h2>`;
    switch (this._status) {
      case "setup":
        return `${title}<p class="state">Pick a person or place in the card's settings.</p>`;
      case "loading":
        return `${title}<p class="state" role="status">Loading the forecast…</p>`;
      case "retry":
        return `${title}<p class="state" role="status">The forecast isn't available yet (Home Assistant may be starting). Trying again…</p>`;
      case "old":
        return `${title}<p class="state">Restart Home Assistant to finish updating Migraine Barometer. Then the forecast shows here.</p>`;
      case "missing":
        return `${title}<p class="state">Can't find this person or place in Migraine Barometer (<code>${esc(this._entity)}</code>). It may have been removed: pick another in the card's settings.</p>`;
      case "error":
        return `${title}<p class="state">The forecast couldn't be read. It will try again.</p>`;
      default: {
        const quick = this._config.view !== "full";
        if (quick && !this._expanded) {
          // A real button over the whole quick view:
          // a tap anywhere still opens the full view, and screen readers
          // read the forecast itself and then hear one clear button.
          return `<div class="quick">${renderQuick(this._hass, this._config, this._data)}<button type="button" class="expand-overlay" data-action="expand" aria-label="Show the full forecast"></button></div>`;
        }
        const full = renderForecast(this._hass, this._config, this._data, new Date(), { patternsOpen: this._patternsOpen });
        return quick ? `<div class="full-tap">${TO_QUICK}${full}${SHOW_LESS}</div>` : full;
      }
    }
  }

  _render() {
    if (!this._config || !this.shadowRoot) return;
    // Taken first, saved after: a failed build is tried again.
    const seen = this._inputs();
    const html = this._hass ? this._body() : "";
    this._seen = seen;
    if (html === this._html) return;
    this._html = html;
    if (!this._frame) {
      this.shadowRoot.innerHTML = `<style>${FORECAST_STYLES()}</style><ha-card><div class="stack"></div></ha-card>`;
      this._frame = this.shadowRoot.querySelector(".stack");
    }
    const next = document.createElement("template");
    next.innerHTML = html;
    patchChildren(this._frame, next.content);
  }
}

class MigraineBarometerForecastCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._key = "";
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass) return;
    const people = listPeople(this._hass);
    const places = listPlaces(this._hass);
    const key = JSON.stringify([people, places, this._config]);
    if (key === this._key) return;
    this._key = key;
    const c = this._config;
    const current = c.entity || c.person || "";
    const known = [...people, ...places].some((p) => p.entity_id === current);
    const option = (p, suffix = "") =>
      `<option value="${esc(p.entity_id)}" ${p.entity_id === current ? "selected" : ""}>${esc(p.name)}${suffix}</option>`;
    const options = [
      `<option value="" ${current ? "" : "selected"}>Pick a person or place…</option>`,
      people.length ? `<optgroup label="People">${people.map((p) => option(p)).join("")}</optgroup>` : "",
      places.length ? `<optgroup label="Places">${places.map((p) => option(p)).join("")}</optgroup>` : "",
      current && !known ? `<option value="${esc(current)}" selected>${esc(current)} (not found)</option>` : "",
    ].join("");
    const hours = Number(c.hours) === 48 ? 48 : 72;
    const check = (id, on, text, hint) => `<label class="inline" for="${id}">
  <input id="${id}" type="checkbox" ${on ? "checked" : ""}>
  <span>${text}${hint ? ` <span class="hint">${hint}</span>` : ""}</span>
</label>`;
    this.shadowRoot.innerHTML = `<style>
  :host { display: block; }
  label { display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; font-weight: 500; color: var(--primary-text-color); }
  label.inline { flex-direction: row; align-items: center; gap: 12px; }
  select, input[type="text"] { font: inherit; min-height: 44px; padding: 8px; border-radius: 8px; border: 1px solid var(--secondary-text-color); background: var(--card-background-color); color: var(--primary-text-color); }
  input[type="checkbox"] { width: 22px; height: 22px; flex: none; }
  .hint { font-weight: 400; color: var(--secondary-text-color); font-size: 14px; }
</style>
<label for="entity">Person or place
  <select id="entity">${options}</select>
  <span class="hint">A person's forecast follows them when they're away.</span>
</label>
<label for="title">Title
  <input id="title" type="text" value="${esc(c.title || "")}" placeholder="${esc(DEFAULT_FORECAST_TITLE)}">
</label>
<label for="view">View
  <select id="view">
    <option value="quick" ${c.view !== "full" ? "selected" : ""}>Quick view</option>
    <option value="full" ${c.view === "full" ? "selected" : ""}>Full view</option>
  </select>
  <span class="hint">Quick view opens the full view when tapped.</span>
</label>
<label for="hours">Chart length
  <select id="hours">
    <option value="72" ${hours === 72 ? "selected" : ""}>72 hours</option>
    <option value="48" ${hours === 48 ? "selected" : ""}>48 hours</option>
  </select>
</label>
${check("show_strip", c.show_strip !== false, "Show the charts", "(air pressure and gusts, and the 3-hour / 6-hour pressure change; the quick view has only the change chart)")}
${check("show_score", c.show_score !== false, "Show labels", "(Typical, Notable or Very notable, how often each comes up, and the stage)")}
${check("show_header", showHeader(c), "Show the header", "(the title, the person and at home or away; screen readers still hear it when off)")}
${check("calm", Boolean(c.calm), "Calm colors", "(dim navy and amber, inside this card only)")}`;
    const root = this.shadowRoot;
    root.getElementById("entity").addEventListener("change", (ev) => this._changed({ entity: ev.target.value }));
    root.getElementById("title").addEventListener("change", (ev) => this._changed({ title: (ev.target.value = ev.target.value.trim()) }));
    root.getElementById("hours").addEventListener("change", (ev) => this._changed({ hours: Number(ev.target.value) }));
    root.getElementById("view").addEventListener("change", (ev) => this._changed({ view: ev.target.value }));
    for (const id of ["show_strip", "show_score", "show_header", "calm"]) {
      root.getElementById(id).addEventListener("change", (ev) => this._changed({ [id]: ev.target.checked }));
    }
  }

  _changed(patch) {
    const config = { ...this._config, ...patch };
    delete config.person;
    if (!config.title) delete config.title;
    if (config.hours === 72) delete config.hours;
    if (config.view !== "full") delete config.view;
    if (config.show_strip !== false) delete config.show_strip;
    if (config.show_score !== false) delete config.show_score;
    if (config.show_header !== false) delete config.show_header;
    if (!config.calm) delete config.calm;
    this._config = config;
    this._key = JSON.stringify([listPeople(this._hass), listPlaces(this._hass), config]); // it's on the screen already
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

if (!customElements.get(TAG)) customElements.define(TAG, MigraineBarometerCard);
if (!customElements.get(EDITOR_TAG)) customElements.define(EDITOR_TAG, MigraineBarometerCardEditor);
if (!customElements.get(FORECAST_TAG)) customElements.define(FORECAST_TAG, MigraineBarometerForecastCard);
if (!customElements.get(FORECAST_EDITOR_TAG)) customElements.define(FORECAST_EDITOR_TAG, MigraineBarometerForecastCardEditor);

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === TAG)) {
  window.customCards.push({
    type: TAG,
    name: "Migraine Barometer Log",
    description: "Log a migraine and look back at past attacks, for one person.",
    preview: false,
    documentationURL: "https://github.com/ZinTheDog/migraine-barometer",
  });
}
if (!window.customCards.some((card) => card.type === FORECAST_TAG)) {
  window.customCards.push({
    type: FORECAST_TAG,
    name: "Migraine Barometer Forecast",
    description: "Weather changes ahead that studies link to migraines.",
    preview: true,
    documentationURL: "https://github.com/ZinTheDog/migraine-barometer",
  });
}

// Exported for the unit tests (tests/); Home Assistant ignores exports.
export {
  CARD_VERSION,
  MigraineBarometerCard,
  MigraineBarometerCardEditor,
  MigraineBarometerForecastCard,
  MigraineBarometerForecastCardEditor,
  backgroundTap,
  basisName,
  showHeader,
  changesChart,
  dayWord,
  forecastHead,
  forecastStrip,
  markLight,
  pressureShort,
  frequencyText,
  indexText,
  listPlaces,
  adjustedText,
  scoreDetail,
  quickGauge,
  renderQuick,
  notComparedShort,
  notComparedText,
  patternText,
  patternsSection,
  reasonSentence,
  reasonShort,
  renderForecast,
  stageText,
  unavailableText,
  agoText,
  buildEditRequest,
  checkInKind,
  checkInLine,
  cleanSummary,
  entrySummary,
  esc,
  fmtTime,
  fromInput,
  isEmpty,
  listPeople,
  localizeSummary,
  personEntities,
  toInput,
};

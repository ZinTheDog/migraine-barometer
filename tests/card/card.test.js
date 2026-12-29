// Unit tests for the card. Run with: node --test
// No npm packages: Node's built-in test runner and assert only.
// All data is synthetic (made-up people "Alex" and "Jordan").

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// The card file defines custom elements when it loads. Node has no
// browser, so give it just enough to load: these stubs are never rendered.
globalThis.HTMLElement = class {
  attachShadow() {
    this.shadowRoot = { addEventListener() {}, removeEventListener() {} };
    return this.shadowRoot;
  }
  setAttribute() {}
  removeAttribute() {}
};
globalThis.customElements = { get: () => undefined, define: () => {} };
globalThis.window = globalThis;
globalThis.CSS = { escape: (value) => String(value).replace(/[^\w-]/g, "\\$&") };

const card = await import("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js");
const { buildEditRequest, cleanSummary, esc, fromInput, listPeople, personEntities, toInput } = card;
const proto = card.MigraineBarometerCard.prototype;
const SOURCE = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");

/* --- Names ----------------------------------------------------------- */

test("the Log card registers its new type and picker entry", () => {
  const entry = window.customCards.find((c) => c.type === "migraine-barometer-log-card");
  assert.ok(entry);
  assert.equal(entry.name, "Migraine Barometer Log");
  assert.ok(SOURCE.includes('EDITOR_TAG = "migraine-barometer-log-card-editor"'));
  assert.ok(!/["']migraine-barometer-card["'-]/.test(SOURCE), "old type is gone");
});

/* --- Times ----------------------------------------------------------- */

test("toInput shows a time as wall-clock time in the given zone", () => {
  const instant = new Date("2026-12-10T14:15:00Z");
  assert.equal(toInput(instant, "America/New_York"), "2026-12-10T09:15");
  assert.equal(toInput(instant, "Asia/Kolkata"), "2026-12-10T19:45");
  assert.equal(toInput(instant, "UTC"), "2026-12-10T14:15");
  assert.equal(toInput(null, "UTC"), "");
});

test("fromInput reads wall-clock time in the given zone", () => {
  assert.equal(fromInput("2026-12-10T09:15", "America/New_York").toISOString(), "2026-12-10T14:15:00.000Z");
  assert.equal(fromInput("2026-07-01T10:00", "Europe/London").toISOString(), "2026-07-01T09:00:00.000Z");
  assert.equal(fromInput("2026-12-10T10:00", "Asia/Kolkata").toISOString(), "2026-12-10T04:30:00.000Z");
  assert.equal(fromInput("", "UTC"), null);
  assert.equal(fromInput("not a time", "UTC"), null);
});

test("fromInput handles the spring-forward day", () => {
  // 2026-03-08: New York clocks jump from 02:00 to 03:00 (EST to EDT).
  assert.equal(fromInput("2026-03-08T01:30", "America/New_York").toISOString(), "2026-03-08T06:30:00.000Z");
  assert.equal(fromInput("2026-03-08T03:30", "America/New_York").toISOString(), "2026-03-08T07:30:00.000Z");
});

test("toInput and fromInput round-trip every hour across a year", () => {
  for (const zone of ["America/New_York", "Europe/London", "Australia/Sydney", "Asia/Kolkata"]) {
    for (let h = 0; h < 365 * 24; h += 7) {
      const instant = new Date(Date.UTC(2026, 0, 1) + h * 3600 * 1000);
      const back = fromInput(toInput(instant, zone), zone);
      // Inside the repeated hour when clocks go back, either reading is fine.
      const diff = Math.abs(back - instant);
      assert.ok(diff === 0 || diff === 3600 * 1000, `${zone} ${instant.toISOString()}`);
    }
  }
});

/* --- Finding the person ---------------------------------------------- */

const HASS = {
  entities: {
    // Renamed entity IDs: found by device and translation key, not by name.
    "binary_sensor.renamed_a": { entity_id: "binary_sensor.renamed_a", platform: "migraine_barometer", device_id: "dev-alex", translation_key: "attack_in_progress" },
    "sensor.alex_days": { entity_id: "sensor.alex_days", platform: "migraine_barometer", device_id: "dev-alex", translation_key: "days_since_last_attack" },
    "sensor.other_integration": { entity_id: "sensor.other_integration", platform: "something_else", device_id: "dev-alex", translation_key: "last_attack" },
    "binary_sensor.jordan_attack": { entity_id: "binary_sensor.jordan_attack", platform: "migraine_barometer", device_id: "dev-jordan", translation_key: "attack_in_progress" },
    "sensor.jordan_last": { entity_id: "sensor.jordan_last", platform: "migraine_barometer", device_id: "dev-jordan", translation_key: "last_attack" },
    "light.kitchen": { entity_id: "light.kitchen", platform: "hue", device_id: "dev-light" },
  },
  devices: {
    "dev-alex": { name: "Alex" },
    "dev-jordan": { name: "Jordan", name_by_user: "Jo" },
  },
};

test("personEntities finds the person's own entities by translation key", () => {
  const found = personEntities(HASS, "binary_sensor.renamed_a");
  assert.equal(found.name, "Alex");
  assert.equal(found.deviceId, "dev-alex");
  assert.deepEqual(found.byKey, {
    attack_in_progress: "binary_sensor.renamed_a",
    days_since_last_attack: "sensor.alex_days",
  });
});

test("personEntities refuses entities that aren't this integration's", () => {
  assert.equal(personEntities(HASS, "light.kitchen"), null);
  assert.equal(personEntities(HASS, "binary_sensor.missing"), null);
  assert.equal(personEntities({}, "binary_sensor.renamed_a"), null);
});

test("listPeople lists each person once, by their device's name", () => {
  assert.deepEqual(
    listPeople(HASS).map((p) => [p.name, p.entity_id]),
    [
      ["Alex", "binary_sensor.renamed_a"],
      ["Jo", "binary_sensor.jordan_attack"],
    ],
  );
});

/* --- Saving History's changes ---------------------------------------- */

test("buildEditRequest sends only what changed", () => {
  const { data } = buildEditRequest("e1", {
    onset: "2026-12-01T09:00:00.000Z",
    fields: { headache_severity: 6, nausea: false, aura_type: ["visual"] },
  });
  assert.deepEqual(data, {
    entry_id: "e1",
    onset: "2026-12-01T09:00:00.000Z",
    headache_severity: 6,
    nausea: false,
    aura_type: ["visual"],
  });
});

test("buildEditRequest clears emptied values", () => {
  const { data } = buildEditRequest("e1", {
    aura_end: null,
    medications: [],
    fields: { notes: null, stress: null },
  });
  assert.deepEqual(data, { entry_id: "e1", clear: ["aura_end", "medications", "notes", "stress"] });
});

test("buildEditRequest sends the medication list, trimmed", () => {
  const { data } = buildEditRequest("e1", {
    medications: [
      { name: " Fakeprofen ", time: "2026-12-01T09:30:00.000Z" },
      { name: "Examplitriptan", time: null },
    ],
    fields: {},
  });
  assert.deepEqual(data.medications, [
    { name: "Fakeprofen", time: "2026-12-01T09:30:00.000Z" },
    { name: "Examplitriptan" },
  ]);
});

test("buildEditRequest refuses a medication without a name", () => {
  const result = buildEditRequest("e1", { medications: [{ name: "  " }], fields: {} });
  assert.equal(result.data, undefined);
  assert.match(result.error, /name/);
});

/* --- Saving the open attack ------------------------------------------ */

function fakeCard(fields = {}) {
  const calls = [];
  return Object.assign(Object.create(proto), {
    calls,
    _openEntry: { entry_id: "open1", fields: { ...fields } },
    _lastOpenId: "open1",
    _typing: {},
    _history: { full: { fields: {} }, draft: { fields: {} } },
    _call: async (service, data) => calls.push([service, data]),
    _run: async (fn) => fn(),
  });
}

test("an open attack's field is saved with update", async () => {
  const fake = fakeCard();
  proto._setField.call(fake, "o", "nausea", true);
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(fake.calls, [["update", { nausea: true }]]);
});

test("an open attack's field is emptied with edit_entry's clear", async () => {
  const fake = fakeCard({ notes: "Example note" });
  proto._setField.call(fake, "o", "notes", null);
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(fake.calls, [["edit_entry", { entry_id: "open1", clear: ["notes"] }]]);
});

test("an unchanged value isn't sent", async () => {
  const fake = fakeCard({ headache_severity: 4 });
  proto._setField.call(fake, "o", "headache_severity", 4);
  proto._setField.call(fake, "o", "stress", null); // empty and still empty
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(fake.calls, []);
});

test("History keeps changes as a draft and drops ones put back", () => {
  const fake = fakeCard();
  fake._history.full.fields = { stress: 3 };
  proto._setField.call(fake, "h", "stress", 5);
  assert.deepEqual(fake._history.draft.fields, { stress: 5 });
  proto._setField.call(fake, "h", "stress", 3);
  assert.deepEqual(fake._history.draft.fields, {});
  assert.deepEqual(fake.calls, []);
});

/* --- Rendering a field ----------------------------------------------- */

function renderField(field, value) {
  const fake = { _hass: { locale: {}, config: {} }, _typing: {}, _busy: false, _disabled: () => "" };
  return proto._fieldHtml.call(fake, "h", field, value);
}

test("text is escaped, so notes can't inject markup", () => {
  const html = renderField({ key: "notes", kind: "text", max_length: 2000 }, '</textarea><img src=x onerror="alert(1)">');
  assert.ok(!html.includes("<img"));
  assert.ok(html.includes("&lt;img"));
});

test("a yes/no field offers Not recorded, Yes and No, with the value picked", () => {
  const html = renderField({ key: "nausea", kind: "boolean" }, false);
  for (const label of ["Not recorded", "Yes", "No"]) assert.ok(html.includes(`<span>${label}</span>`));
  assert.match(html, /value="false"[^>]*\n?\s*checked/);
});

test("a multiple-choice field ticks each picked option", () => {
  const html = renderField(
    { key: "aura_type", kind: "multiselect", options: ["visual", "sensory", "speech"] },
    ["visual", "speech"],
  );
  assert.equal((html.match(/checked/g) || []).length, 2);
  assert.ok(html.includes("Visual (zigzags, flashes, blind spots)"));
});

test("a 0–10 number is a slider; a wider one is a number box with its unit", () => {
  assert.ok(renderField({ key: "stress", kind: "number", min: 0, max: 10, step: 1 }, null).includes('type="range"'));
  const sleep = renderField({ key: "sleep_hours", kind: "number", min: 0, max: 24, step: 0.5, unit: "h" }, 7.5);
  assert.ok(sleep.includes('type="number"'));
  assert.ok(sleep.includes('value="7.5"'));
  assert.ok(sleep.includes("<span>h</span>"));
});

/* --- Small helpers ---------------------------------------------------- */

test("cleanSummary drops the integration's trailing In progress", () => {
  assert.equal(cleanSummary("Severity 5/10; In progress"), "Severity 5/10");
  assert.equal(cleanSummary("In progress"), "");
  assert.equal(cleanSummary(null), "");
});

test("esc escapes the five HTML characters", () => {
  assert.equal(esc(`<a href="x">'&'</a>`), "&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
});

/* --- Privacy rules ---------------------------------------------------- */

test("the card makes no outside network calls", () => {
  const urls = SOURCE.match(/https?:\/\/[^\s"'`)]+/g) || [];
  // The only web address is the documentation link shown in the card picker.
  assert.deepEqual([...new Set(urls)], ["https://github.com/ZinTheDog/migraine-barometer"]);
  for (const call of ["fetch(", "XMLHttpRequest", "new WebSocket", "import(", "sendBeacon"]) {
    assert.ok(!SOURCE.includes(call), call);
  }
});

test("the card stores nothing in the browser and logs nothing", () => {
  for (const word of ["localStorage", "sessionStorage", "indexedDB", "document.cookie", "console."]) {
    assert.ok(!SOURCE.includes(word), word);
  }
});

test("the card never mentions coordinates", () => {
  assert.ok(!/latitude|longitude/i.test(SOURCE));
});

/* --- Medication: remember for next time ------------------------------- */

function medCard({ choice, other = "", known = ["Fakeprofen"], canRemember = true, remember = true }) {
  const calls = [];
  return {
    calls,
    _medications: known,
    _canRemember: canRemember,
    _med: { choice, other, time: null, follow: true, remember },
    _call: async (service, data) => calls.push([service, data]),
    _run: async (fn) => fn(),
    _refreshPerson: async () => {},
    get _live() { return this; },
  };
}

test("a new medication is logged, then added to the person's list", async () => {
  const fake = medCard({ choice: "__other__", other: " Examplitriptan " });
  await proto._logMedication.call(fake);
  assert.deepEqual(fake.calls, [
    ["medication", { name: "Examplitriptan" }],
    ["add_medication", { name: "Examplitriptan" }],
  ]);
});

test("a medication already on the list (any case) isn't added again", async () => {
  const fake = medCard({ choice: "__other__", other: "fakeprofen" });
  await proto._logMedication.call(fake);
  assert.deepEqual(fake.calls, [["medication", { name: "fakeprofen" }]]);
});

test("nothing is added when Remember is unticked or the integration can't", async () => {
  for (const options of [{ remember: false }, { canRemember: false }]) {
    const fake = medCard({ choice: "__other__", other: "Examplitriptan", ...options });
    await proto._logMedication.call(fake);
    assert.deepEqual(fake.calls, [["medication", { name: "Examplitriptan" }]]);
  }
});

test("picking from the list logs it without adding anything", async () => {
  const fake = medCard({ choice: "Fakeprofen" });
  await proto._logMedication.call(fake);
  assert.deepEqual(fake.calls, [["medication", { name: "Fakeprofen" }]]);
});

/* --- Next steps: an earlier time -------------------------------------- */

test("an earlier aura end and headache-eased time go to the right actions", async () => {
  for (const [which, service, key] of [["aura", "aura_ended", "time"], ["end", "update", "end_time"]]) {
    const calls = [];
    const fake = Object.assign(Object.create(proto), {
      _hass: { locale: { time_zone: "server" }, config: { time_zone: "UTC" } },
      _stepValue: "2026-12-10T09:40",
      _stepEdit: which,
      _call: async (s, d) => calls.push([s, d]),
      _run: async (fn) => fn(),
    });
    await proto._saveStep.call(fake, which);
    assert.deepEqual(calls, [[service, { [key]: "2026-12-10T09:40:00.000Z" }]]);
    assert.equal(fake._stepEdit, null);
  }
});

/* --- Calm colours: contrast (WCAG 2.2 AA) ----------------------------- */

function luminance(hex) {
  const [r, g, b] = hex.match(/[0-9a-f]{2}/gi).map((h) => {
    const c = parseInt(h, 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
const CALM = Object.fromEntries(
  [...SOURCE.match(/:host\(\[calm\]\) \{([^}]*)\}/)[1].matchAll(/--mb-([a-z-]+):\s*(#[0-9A-Fa-f]{6})/g)].map(
    (m) => [m[1], m[2]],
  ),
);
const NAVY = "#1F3A5F";

test("Calm text is readable (at least 4.5:1) on every Calm background", () => {
  const pairs = [
    ["text", NAVY], ["text", CALM.surface], ["text", CALM.field],
    ["muted", NAVY], ["muted", CALM.surface], ["muted", CALM.field],
    ["error", NAVY], ["error", CALM.field],
    ["on-accent", CALM.accent], ["on-start", CALM.start], ["on-ready", CALM.ready],
  ];
  for (const [name, background] of pairs) {
    const ratio = contrast(CALM[name], background);
    assert.ok(ratio >= 4.5, `${name} on ${background}: ${ratio.toFixed(2)}`);
  }
});

test("Calm borders, focus rings and highlights stand out (at least 3:1)", () => {
  for (const name of ["line", "accent", "ready"]) {
    const ratio = contrast(CALM[name], NAVY);
    assert.ok(ratio >= 3, `${name} on navy: ${ratio.toFixed(2)}`);
  }
});

/* --- End time for everyone ------------------------ */

// people.fields for someone with only Basics on, as the integration sends it:
// end_time is in the always-on "core" group.
const FIELDS_026 = [
  { key: "end_time", group: "core", kind: "time" },
  { key: "aura_side", group: "basics", kind: "select", options: ["left", "right", "both", "none"] },
  { key: "headache_severity", group: "basics", kind: "number", min: 0, max: 10, step: 1 },
  { key: "notes", group: "basics", kind: "text", max_length: 2000 },
];

const QUICK = new Set(["headache_severity", "notes", "end_time"]);

function stepsCard(fields, openEntry, attrs = {}) {
  return Object.assign(Object.create(proto), {
    _config: { person: "binary_sensor.alex_attack" },
    _hass: { locale: {}, config: {}, states: { "binary_sensor.alex_attack": { state: "on", attributes: attrs } } },
    _person: { fields, medications: [] },
    _openEntry: openEntry,
    _stepEdit: null,
    _busy: false,
    _typing: {},
    _openSections: new Set(),
  });
}

test("Headache eased shows for everyone when end_time is in core, and Aura ended until it's done", () => {
  const steps = stepsCard(FIELDS_026, { fields: {} });
  const ending = steps._renderEnding(null, steps._ctx());
  assert.ok(ending.includes('data-action="eased-now"'));
  assert.ok(ending.includes("Headache eased"));
  assert.ok(ending.includes("(optional)"));
  const aura = steps._renderAura({}, steps._ctx());
  assert.ok(aura.includes("Aura ended now"));
  assert.ok(aura.includes("No aura"));
  const done = stepsCard(FIELDS_026, { fields: {}, aura_end: "2026-12-10T09:40:00+00:00" });
  const html = done._renderAura({}, done._ctx());
  assert.match(html, /class="step done"/);
  assert.ok(!html.includes("Aura ended now"));
});

test("nothing on the attack screen is numbered or marked as the current step", () => {
  for (const word of ["current step", 'aria-current', "step.current", "isCurrent)", "<ol", "Next steps"]) assert.ok(!SOURCE.includes(word), word);
});

test("the end time isn't folded into a section called core", () => {
  const html = stepsCard(FIELDS_026, { fields: {} })._groupedFields("h", {}, QUICK, "h");
  assert.ok(!/core/i.test(html.replace(/data-[a-z]+="[^"]*"/g, "")));
  assert.ok(!html.includes("end_time"));
});

test("a name with a comma is logged but not added to the list", async () => {
  const fake = medCard({ choice: "__other__", other: "Fakeprofen, extra strength" });
  await proto._logMedication.call(fake);
  assert.deepEqual(fake.calls, [["medication", { name: "Fakeprofen, extra strength" }]]);
});

/* --- One time format, inline messages, export link ----------- */

const { entrySummary, fmtTime, localizeSummary } = card;
const H12 = { locale: { language: "en-US", time_format: "12", time_zone: "server" }, config: { time_zone: "America/New_York" } };
const H24 = { locale: { language: "en-US", time_format: "24", time_zone: "server" }, config: { time_zone: "America/New_York" } };
const at = new Date("2026-12-09T02:11:00Z"); // 21:11 on Dec 8 in New York

test("times follow the profile's 12- or 24-hour choice", () => {
  assert.match(fmtTime(H12, at), /^9:11\s?PM$/);
  assert.equal(fmtTime(H24, at), "21:11");
});

test("a full entry's summary uses the same clock as the rest of the card", () => {
  const entry = {
    fields: { headache_severity: 6 },
    medications: [{ name: "Fakeprofen", time: "2026-12-08T21:11:00-05:00" }],
    aura_end: "2026-12-08T20:40:00-05:00",
  };
  const text = entrySummary(H12, entry);
  assert.match(text, /^Severity 6\/10; Medication: Fakeprofen 9:11\sPM; Aura ended 8:40\sPM$/);
  assert.ok(!/21:11/.test(text));
  assert.equal(entrySummary(H24, entry), "Severity 6/10; Medication: Fakeprofen 21:11; Aura ended 20:40");
  assert.equal(entrySummary(H12, { fields: {}, medications: [] }), "No severity or medication recorded");
});

test("a listed entry's 24-hour summary times are shown in the user's clock", () => {
  const text = localizeSummary(H12, "Medication: Fakeprofen 21:11, Testprofen 08:05; In progress", "2026-12-08T20:04:00-05:00");
  assert.match(text, /^Medication: Fakeprofen 9:11\sPM, Testprofen 8:05\sAM$/);
  assert.equal(localizeSummary(H24, "Aura ended 21:11", "2026-12-08T20:04:00-05:00"), "Aura ended 21:11");
  // The open attack's onset attribute is UTC: still read in HA's zone.
  assert.match(localizeSummary(H12, "Aura ended 21:11", "2026-12-09T01:04:00+00:00"), /^Aura ended 9:11\sPM$/);
});

function messageCard() {
  const removed = [];
  const fake = Object.assign(Object.create(proto), {
    _message: null,
    _anchor: null,
    shadowRoot: { querySelector: (sel) => (sel === ".message" ? { remove: () => removed.push(sel), classList: { add() {} } } : null) },
  });
  return { fake, removed };
}

test("a message remembers the control it belongs to", () => {
  const { fake } = messageCard();
  fake._anchor = '[data-action="medication"]';
  proto._say.call(fake, "✓ Saved. Fakeprofen logged.");
  assert.deepEqual(
    { text: fake._message.text, error: fake._message.error, anchor: fake._message.anchor },
    { text: "✓ Saved. Fakeprofen logged.", error: false, anchor: '[data-action="medication"]' },
  );
  proto._say.call(fake, null);
  assert.equal(fake._message, null);
});

test("changing a field clears an old error at once", () => {
  const { fake, removed } = messageCard();
  proto._say.call(fake, "Give each medication a name, or remove it.", true);
  proto._noteControl.call(fake, { id: "hm-name-0", dataset: {} });
  assert.equal(fake._message, null);
  assert.deepEqual(removed, [".message"]);
  assert.equal(fake._anchor, "#hm-name-0");
});

test("the card no longer pins its message over the controls", () => {
  const css = SOURCE.slice(SOURCE.indexOf(".message {"), SOURCE.indexOf(".message {") + 200);
  assert.ok(!/position:\s*(sticky|fixed|absolute)/.test(css));
});

test("the Download link comes only from the card's own export, never from a sensor", () => {
  const now = new Date("2026-12-10T10:02:00Z");
  const live = { url: "/api/migraine_barometer/export/x?authSig=y", link_expires: "2026-12-10T10:05:00+00:00", rows: 3, file: "a.csv" };
  const renders = [];
  const exportCard = (pressed) => Object.assign(Object.create(proto), {
    _history: { export: pressed },
    _entities: { byKey: { last_export: "sensor.alex_last_export" } },
    _hass: { states: { "sensor.alex_last_export": { state: "2026-12-10T10:00:00+00:00", attributes: live } } },
    _renderAt(when) { renders.push(when.toISOString()); },
  });
  assert.equal(proto._exportInfo.call(exportCard(null), now), null, "a sensor's link is ignored");
  assert.equal(proto._exportInfo.call(exportCard(live), now).url, live.url);
  assert.deepEqual(renders, ["2026-12-10T10:05:00.000Z"], "drawn again when it expires");
  // Expired: still known, so the card says "Link expired", with no new redraw.
  assert.equal(proto._exportInfo.call(exportCard(live), new Date("2026-12-10T10:06:00Z")), live);
  assert.equal(renders.length, 1);
  assert.ok(!SOURCE.includes("last_export"), "the card doesn't read Last export");
  assert.ok(SOURCE.includes("Anyone with this link can download the file until it expires"));
  assert.ok(!/works only for you/i.test(SOURCE));
});

test("a new card picks the first person in the integration's own order", async () => {
  const hass = {
    callWS: async () => ({ people: [{ attack_entity: "binary_sensor.jordan_attack" }, { attack_entity: "binary_sensor.alex_attack" }] }),
    entities: {},
  };
  assert.deepEqual(await card.MigraineBarometerCard.getStubConfig(hass), { person: "binary_sensor.jordan_attack" });
  const old = { callWS: async () => Promise.reject(new Error("unknown command")), entities: {}, devices: {} };
  assert.deepEqual(await card.MigraineBarometerCard.getStubConfig(old), { person: "" });
});

/* --- Unsaved History changes ---------------------------------- */

function historyCard(draft) {
  return Object.assign(Object.create(proto), {
    _history: { picked: "e1", draft, full: { fields: {} } },
    _typing: { "h-notes": "x" },
    _view: "history",
    _message: null,
    _anchor: null,
    _dialog: null,
    _render() {},
    _update() {},
  });
}

test("leaving History with no changes goes straight back", () => {
  const fake = historyCard({ fields: {} });
  proto._leaveHistory.call(fake);
  assert.equal(fake._view, "main");
  assert.equal(fake._dialog, null);
});

test("leaving History with unsaved changes asks first, calmly", () => {
  const fake = historyCard({ fields: { headache_severity: 4 } });
  proto._leaveHistory.call(fake);
  assert.equal(fake._view, "history");
  assert.equal(fake._dialog.cancel, "Keep editing");
  assert.equal(fake._dialog.confirm, "Discard changes");
  fake._dialog.run();
  assert.equal(fake._view, "main");
  assert.deepEqual(fake._history.draft, { fields: {} });
  assert.deepEqual(fake._typing, {});
});

test("Keep editing re-shows why an invalid draft can't be saved", () => {
  const fake = historyCard({ fields: {}, medications: [{ name: " ", time: "2026-12-08T20:00:00Z" }] });
  proto._leaveHistory.call(fake);
  proto._cancelDialog.call(fake);
  assert.equal(fake._view, "history");
  assert.equal(fake._message.text, "Give each medication a name, or remove it.");
  assert.equal(fake._message.error, true);
  assert.equal(fake._message.anchor, '[data-action="save-changes"]');
});

/* --- Errors are brought into view ------------------------------ */

test("an invalid draft names its first invalid field", () => {
  const result = buildEditRequest("e1", { medications: [{ name: "Fakeprofen" }, { name: " " }, { name: "" }], fields: {} });
  assert.equal(result.field, "hm-name-1");
});

function revealRoot({ field = true, top = 900 } = {}) {
  const log = [];
  const el = (name, rect) => ({
    focus: () => log.push(`focus ${name}`),
    scrollIntoView: (opts) => log.push(`scroll ${name} ${opts.block}`),
    getBoundingClientRect: () => rect,
  });
  const box = el("message", { top, bottom: top + 50 });
  return {
    log,
    root: {
      getElementById: (id) => (field && id === "hm-name-1" ? el(id) : null),
      querySelector: (sel) => (sel === ".message" ? box : null),
    },
  };
}

test("Keep editing on an invalid draft focuses the empty name and scrolls to it, once", () => {
  globalThis.innerHeight = 812;
  const fake = historyCard({ fields: {}, medications: [{ name: "Fakeprofen" }, { name: "" }] });
  proto._leaveHistory.call(fake);
  proto._cancelDialog.call(fake);
  const { root, log } = revealRoot();
  proto._revealError.call(fake, root);
  proto._revealError.call(fake, root); // a later re-render doesn't scroll again
  assert.deepEqual(log, ["focus hm-name-1", "scroll hm-name-1 center"]);
});

test("an error outside the window is scrolled into view; one on screen isn't", () => {
  globalThis.innerHeight = 812;
  const off = { _message: { text: "Nope", error: true, reveal: true } };
  const a = revealRoot({ field: false, top: 1500 });
  proto._revealError.call(off, a.root);
  assert.deepEqual(a.log, ["scroll message center"]);
  const on = { _message: { text: "Nope", error: true, reveal: true } };
  const b = revealRoot({ field: false, top: 300 });
  proto._revealError.call(on, b.root);
  assert.deepEqual(b.log, []);
});

/* --- Redraws keep the page still --------------------------------- */

// A tiny stand-in for the card's shadow root: enough for _render to run.
function fakeRoot() {
  const node = (name) => ({
    name,
    innerHTML: "",
    textContent: "",
    style: {},
    offsetHeight: 3700,
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    insertAdjacentHTML(_where, html) { this.innerHTML = html + this.innerHTML; },
  });
  const root = {
    builds: 0,
    parts: null,
    activeElement: null,
    set innerHTML(_html) {
      this.builds += 1;
      this.parts = {
        card: node("ha-card"), stack: node("stack"), live: node("live"), dialogs: node("dialogs"),
        say: node("say"), alert: node("alert"),
      };
    },
    contains(el) { return Object.values(this.parts || {}).includes(el); },
    querySelector(sel) {
      const p = this.parts || {};
      return {
        "ha-card": p.card, "ha-card > .stack": p.stack, '[data-live="busy"]': p.live, '[data-live="unsure"]': p.unsure, ".dialogs": p.dialogs,
        '[data-live="say"]': p.say, '[data-live="alert"]': p.alert,
      }[sel] || null;
    },
  };
  return root;
}

function renderCard() {
  const frames = [];
  globalThis.requestAnimationFrame = (cb) => frames.push(cb);
  globalThis.document = { scrollingElement: { scrollTop: 1800 } };
  const root = fakeRoot();
  const fake = Object.assign(Object.create(proto), {
    shadowRoot: root,
    _config: { person: "" },
    _hass: { states: {}, locale: {} },
    _busy: false,
    _api: true,
    _dialog: null,
    _message: null,
    _frame: null,
  });
  const runFrames = () => {
    while (frames.length) frames.splice(0).forEach((cb) => cb());
  };
  return { fake, root, frames, runFrames };
}

test("a redraw keeps the same ha-card and only replaces what's inside it", () => {
  const { fake, root } = renderCard();
  proto._render.call(fake);
  const card = root.parts.card;
  proto._render.call(fake);
  proto._render.call(fake);
  assert.equal(root.builds, 1);
  assert.equal(root.parts.card, card);
  assert.match(root.parts.stack.innerHTML, /Pick a person/);
});

test("a redraw holds the card's height until it's laid out, and keeps the scroll", () => {
  const { fake, root, runFrames } = renderCard();
  proto._render.call(fake); // the first build has no height yet
  proto._render.call(fake);
  assert.equal(root.parts.stack.style.minHeight, "3700px");
  assert.equal(document.scrollingElement.scrollTop, 1800);
  runFrames();
  assert.equal(root.parts.stack.style.minHeight, "");
});

test("an error's focus and scroll wait two frames, until the redraw is laid out", () => {
  const { fake, runFrames, frames } = renderCard();
  const calls = [];
  fake._revealError = () => calls.push("reveal");
  fake._message = { text: "Give each medication a name, or remove it.", error: true, reveal: true, focus: "hm-name-0" };
  proto._render.call(fake);
  assert.deepEqual(calls, []);
  frames.splice(0).forEach((cb) => cb()); // first frame: not yet
  assert.deepEqual(calls, []);
  runFrames();
  assert.deepEqual(calls, ["reveal"]);
});

/* --- Step messages where the person is looking ------------------- */

function clickCard() {
  const runs = [];
  const fake = Object.assign(Object.create(proto), {
    _busy: false,
    _message: { text: "old", error: false },
    _anchor: null,
    _lastOpenId: "e1",
    _run(_fn, success) { runs.push({ success, anchor: this._anchor }); },
    _call() {},
  });
  const click = (action) =>
    proto._onClick.call(fake, {
      target: { closest: () => ({ disabled: false, getAttribute: () => null, dataset: { action }, id: "" }) },
    });
  return { fake, runs, click };
}

const BOXES = { "aura-ended": "#aura-box", "no-aura": "#aura-box", "no-aura-undo": "#aura-box", "eased-now": "#eased-box", "eased-slept": "#eased-box", conclude: "#conclude-box" };

test("Aura ended, Headache eased, No aura and Conclude put their message under their own box", () => {
  for (const action of ["aura-ended", "eased-now", "eased-slept", "no-aura", "no-aura-undo", "conclude"]) {
    const { runs, click } = clickCard();
    click(action);
    assert.equal(runs[0].anchor, BOXES[action], action);
    assert.ok(SOURCE.includes(`"${BOXES[action].slice(1)}"`), "there is such a box");
  }
});

test("a success message off screen is brought into view too, after layout", () => {
  const { fake } = messageCard();
  proto._say.call(fake, "✓ Saved. Headache eased.", false, "#eased-box");
  assert.equal(fake._message.reveal, true);
  assert.equal(fake._message.focus, null);
  globalThis.innerHeight = 812;
  const a = revealRoot({ field: false, top: -200 });
  proto._revealError.call(fake, a.root);
  assert.deepEqual(a.log, ["scroll message center"]);
});

/* --- Every action on the attack confirms ------------------------------ */

test("every action that changes the attack says it's saved", () => {
  const expected = {
    "aura-ended": "✓ Saved. Aura ended.",
    "eased-now": "✓ Saved. Headache eased.",
    "eased-slept": "✓ Saved. Slept it off.",
    conclude: "✓ Saved. Migraine log concluded.",
    "no-aura": "✓ Saved. No aura this time.",
    "no-aura-undo": '✓ Saved. "No aura" undone.',
  };
  for (const [action, text] of Object.entries(expected)) {
    const { runs, click } = clickCard();
    click(action);
    assert.equal(runs[0].success, text, action);
    assert.equal(runs[0].anchor, BOXES[action], action);
  }
  for (const [step, text] of [["aura", "✓ Saved. Aura end cleared."], ["end", "✓ Saved. Headache eased time cleared."]]) {
    const runs = [];
    const fake = Object.assign(Object.create(proto), {
      _busy: false,
      _message: null,
      _anchor: null,
      _lastOpenId: "e1",
      _run(_fn, success) { runs.push({ success, anchor: this._anchor }); },
    });
    proto._onClick.call(fake, {
      target: { closest: () => ({ disabled: false, getAttribute: () => null, dataset: { action: "step-clear", step }, id: "" }) },
    });
    assert.deepEqual(runs, [{ success: text, anchor: step === "aura" ? "#aura-box" : "#eased-box" }]);
  }
});

/* --- Attacks saved before they were closed out --------------------- */

const HOUR = 3600 * 1000;
const FIELDS_END = [
  { key: "end_time", group: "core", kind: "time" },
  { key: "headache_severity", group: "basics", kind: "number", min: 0, max: 10, step: 1 },
  { key: "notes", group: "basics", kind: "text", max_length: 2000 },
  { key: "aura_side", group: "aura", kind: "select", options: ["left", "right", "both", "none"] },
];

function savedEntry(hoursAgo, fields = {}) {
  return {
    entry_id: "s1",
    status: "saved",
    onset: new Date(Date.now() - hoursAgo * HOUR).toISOString(),
    aura_end: null,
    medications: [{ name: "Fakeprofen", time: new Date(Date.now() - (hoursAgo - 1) * HOUR).toISOString() }],
    fields,
    summary: "Medication: Fakeprofen 07:10",
  };
}

function idleCard(unfinished, { open = false } = {}) {
  return Object.assign(Object.create(proto), {
    _config: { person: "binary_sensor.alex_attack" },
    _hass: {
      locale: { language: "en-US", time_format: "12" },
      config: {},
      states: { "binary_sensor.alex_attack": { state: open ? "on" : "off", attributes: {} } },
    },
    _entities: { name: "Alex", byKey: {} },
    _person: { fields: FIELDS_END, medications: ["Fakeprofen"] },
    _unfinished: unfinished,
    _busy: false,
    _api: true,
    _renderAt() {},
  });
}

/** Whether the main view goes to this saved attack's screen by itself. */
function showsAttack(fake) {
  Object.assign(fake, { _view: "main", _typing: {}, _typedFrom: {}, _loadFinish() {} });
  proto._showCurrent.call(fake);
  return fake._view === "finish" && fake._finish.id === "s1";
}

test("a saved attack in progress goes straight to its attack screen, with no screen in between", () => {
  assert.equal(showsAttack(idleCard(savedEntry(5))), true);
  assert.ok(!SOURCE.includes("Tap to add more information"));
  assert.ok(!SOURCE.includes("start progress"));
});

test("after 72 hours, or once it has an end time, the main screen is back to normal", () => {
  for (const entry of [savedEntry(73), savedEntry(5, { end_time: new Date().toISOString() })]) {
    assert.equal(showsAttack(idleCard(entry)), false);
    assert.ok(proto._renderIdle.call(idleCard(entry)).includes("I'm having a migraine"));
  }
});

test("an open attack still takes over: the saved one doesn't count while one is open", () => {
  assert.equal(Object.getOwnPropertyDescriptor(proto, "_unfinishedNow").get.call(idleCard(savedEntry(5), { open: true })), null);
});

test("the in-progress amber is readable (at least 4.5:1)", () => {
  const progress = /--mb-progress:\s*(#[0-9A-Fa-f]{6})/.exec(SOURCE)[1];
  const onProgress = /--mb-on-progress:\s*(#[0-9A-Fa-f]{6})/.exec(SOURCE)[1];
  assert.ok(contrast(progress, onProgress) >= 4.5, `${contrast(progress, onProgress)}`);
});

function finishCard(entry = savedEntry(5)) {
  const calls = [];
  const fake = Object.assign(idleCard(entry), {
    _view: "finish",
    _finish: { id: entry.entry_id, entry, from: "main" },
    _history: emptyHistoryLike(),
    _med: { choice: "Fakeprofen", other: "", time: null, follow: true, remember: true },
    _stepValue: "",
    _stepEdit: null,
    _typing: {},
    _openSections: new Set(),
    _api: true,
    _anchor: null,
    _message: null,
    async _call(service, data) {
      calls.push([service, data]);
      return {};
    },
    async _run(fn) {
      await fn();
    },
    _render() {},
  });
  return { fake, calls };
}

function emptyHistoryLike() {
  return { full: null, draft: { fields: {} } };
}

async function clickOn(fake, dataset) {
  proto._onClick.call(fake, {
    target: { closest: () => ({ disabled: false, getAttribute: () => null, dataset, id: "" }) },
  });
  await new Promise((r) => setTimeout(r, 0));
}

test("a saved attack in progress has the whole attack screen, and nowhere to go back to", () => {
  const { fake } = finishCard();
  const html = proto._renderFinish.call(fake);
  assert.ok(html.includes('data-action="eased-now"'));
  assert.ok(html.includes("Aura ended now"));
  assert.ok(html.includes("Took medication"));
  assert.ok(html.includes('id="f-notes"'));
  assert.ok(html.includes("Everything saves as you go. You can close this any time"));
  assert.ok(!html.includes('data-action="finish-done"'));
  // An older one, opened from History, goes back there.
  fake._finish.from = "history";
  const older = proto._renderFinish.call(fake);
  assert.ok(older.includes('data-action="finish-done"'));
  assert.ok(older.includes(">In progress</span>"));
  assert.ok(!older.includes('data-action="ask-start-new"'));
});

test("Next steps on a saved attack change it with edit_entry", async () => {
  for (const [dataset, key] of [
    [{ action: "eased-now" }, "end_time"],
    [{ action: "aura-ended" }, "aura_end"],
  ]) {
    const { fake, calls } = finishCard();
    await clickOn(fake, dataset);
    assert.equal(calls.length, 1);
    assert.equal(calls[0][0], "edit_entry");
    assert.equal(calls[0][1].entry_id, "s1");
    assert.ok(parseTimeOk(calls[0][1][key]), key);
  }
  const { fake, calls } = finishCard();
  await clickOn(fake, { action: "no-aura" });
  assert.deepEqual(calls, [["edit_entry", { entry_id: "s1", aura_side: "none" }]]);
});

function parseTimeOk(value) {
  return typeof value === "string" && !Number.isNaN(new Date(value).getTime());
}

test("an earlier time on the Finish screen goes to edit_entry too", async () => {
  const { fake, calls } = finishCard();
  fake._stepValue = toInput(new Date(Date.now() - HOUR), undefined);
  proto._saveStep.call(fake, "end");
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(calls[0][0], "edit_entry");
  assert.ok(parseTimeOk(calls[0][1].end_time));
});

test("a dose on the Finish screen is added to the attack's medication list", async () => {
  const { fake, calls } = finishCard();
  const { entry } = fake._finish;
  fake._call = async (service, data, { guard }) => calls.push([service, { ...data, ...guard({ entry }) }]);
  proto._logMedication.call(fake);
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(calls[0][0], "edit_entry");
  const meds = calls[0][1].medications;
  assert.equal(meds.length, 2);
  assert.equal(meds[0].name, "Fakeprofen");
  assert.equal(meds[1].name, "Fakeprofen");
  assert.ok(parseTimeOk(meds[1].time));
});

test("a field on the Finish screen is saved with edit_entry, and cleared with clear", async () => {
  const { fake, calls } = finishCard();
  proto._setField.call(fake, "f", "headache_severity", 6);
  await new Promise((r) => setTimeout(r, 0));
  proto._setField.call(fake, "f", "headache_severity", null);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(calls, [
    ["edit_entry", { entry_id: "s1", headache_severity: 6 }],
    ["edit_entry", { entry_id: "s1", clear: ["headache_severity"] }],
  ]);
});

test("without the conclude action (an older integration, or right after a restart), New migraine only starts", async () => {
  const { fake, calls } = finishCard();
  fake._view = "main";
  fake._ask = (dialog) => { fake._dialog = dialog; };
  proto._askStartNew.call(fake);
  assert.equal(fake._dialog.title, "Is this a new migraine?");
  await fake._dialog.run();
  assert.deepEqual(calls.map((c) => c[0]), ["start"], "no end time is made up");
});

test("History marks an attack whose log is still open as In progress", () => {
  const fake = Object.assign(Object.create(proto), { _hass: {}, _endKnown: new Map([["a", false], ["b", true]]) });
  assert.equal(proto._notFinished.call(fake, { entry_id: "a" }), true);
  assert.equal(proto._notFinished.call(fake, { entry_id: "b" }), false);
  assert.equal(proto._notFinished.call(fake, { entry_id: "c" }), false); // not known yet
  // If the integration ever lists end_time, that's used directly.
  assert.equal(proto._notFinished.call(fake, { entry_id: "c", end_time: null }), true);
});

/* --- Second doses and the renamed last step ------------------------- */

const { agoText } = card;

test("how long ago a dose was is short and plain", () => {
  const now = new Date("2026-12-11T09:10:00Z");
  const at = (min) => new Date(now - min * 60000);
  assert.equal(agoText(at(0), now), "just now");
  assert.equal(agoText(at(25), now), "25 min ago");
  assert.equal(agoText(at(60), now), "1 h ago");
  assert.equal(agoText(at(125), now), "2 h 5 min ago");
});

test("the doses so far show their time and how long ago, on both attack screens", () => {
  const { fake } = finishCard(savedEntry(3));
  const html = proto._renderFinish.call(fake);
  assert.match(html, /aria-label="Taken so far"/);
  assert.match(html, /Fakeprofen · [^<]*<span class="ago" data-time="[^"]+">\(2 h ago\)<\/span>/);
});

test("the time-ago text keeps up without a redraw", () => {
  const span = { dataset: { time: new Date(Date.now() - 65 * 60000).toISOString() }, textContent: "(1 h ago)" };
  const fake = Object.assign(Object.create(proto), {
    shadowRoot: { querySelectorAll: () => [span], getElementById: () => null },
    _view: "main",
    _config: { person: "x" },
    _hass: { states: {} },
    _med: { follow: true },
  });
  proto._onTick.call(fake);
  assert.equal(span.textContent, "(1 h 5 min ago)");
});

test("Taken at keeps following the clock on the Finish screen too", () => {
  const input = { value: "", max: "" };
  const fake = Object.assign(Object.create(proto), {
    shadowRoot: { querySelectorAll: () => [], getElementById: () => input, activeElement: null },
    _view: "finish",
    _config: { person: "x" },
    _hass: { states: {}, locale: {} },
    _med: { follow: true },
  });
  proto._onTick.call(fake);
  assert.match(input.value, /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/);
});

test("after a dose, the picker and Taken at are ready for the next one", async () => {
  const { fake } = finishCard();
  fake._med = { choice: "Fakeprofen", other: "", time: new Date(Date.now() - 600000), follow: false, remember: true };
  proto._logMedication.call(fake);
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(fake._med, { choice: "", other: "", time: null, follow: true, remember: true });
});

test("the ending is Conclude migraine log; no Done for now and no bare Save", () => {
  const steps = stepsCard(FIELDS_026, { fields: {} });
  const open = steps._renderEnding(null, steps._ctx());
  assert.ok(open.includes('data-action="conclude"'));
  assert.ok(open.includes(">Conclude migraine log</button>"));
  assert.ok(!/>Save<\/button>/.test(open));
  assert.ok(!/Finish attack|Attack over/.test(open));
  for (const gone of ["Done for now", "save-later", "--mb-later"]) assert.ok(!SOURCE.includes(gone), gone);
  // Without the conclude action a saved attack can't be concluded.
  const { fake } = finishCard();
  assert.ok(!proto._renderFinish.call(fake).includes('data-action="conclude"'));
});

test("once the headache has eased, the heading says to conclude the log when ready", () => {
  const entry = savedEntry(3, { end_time: new Date(Date.now() - HOUR).toISOString() });
  const { fake } = finishCard(entry);
  assert.match(proto._renderFinish.call(fake), /Headache eased at [^<]+ — conclude the log when you're ready/);
});

/* --- Headache eased, Conclude, check-ins, add_dose --- */

const { checkInKind, checkInLine } = card;
const SERVICES_030 = { migraine_barometer: { conclude: {}, check_in: {}, add_dose: {}, edit_entry: {} } };
function with030(fake) {
  fake._hass = { ...fake._hass, services: SERVICES_030 };
  return fake;
}
const tick = () => new Promise((r) => setTimeout(r, 0));

test("with Conclude, the attack screen stays until the log is concluded, not until the headache eases", () => {
  const eased = savedEntry(5, { end_time: new Date().toISOString() });
  assert.equal(showsAttack(with030(idleCard(eased))), true);
  assert.equal(showsAttack(with030(idleCard({ ...eased, concluded_at: new Date().toISOString() }))), false);
});

test("Conclude migraine log on a saved attack calls conclude, then goes back", async () => {
  const { fake, calls } = finishCard();
  with030(fake);
  let closed = false;
  fake._closeFinish = () => {
    closed = true;
  };
  await clickOn(fake, { action: "conclude" });
  assert.deepEqual(calls, [["conclude", undefined]]); // the current log: no entry ID
  assert.ok(closed);
});

test("Conclude migraine log on the open attack calls conclude for it", async () => {
  const calls = [];
  const fake = with030(
    Object.assign(Object.create(proto), {
      _hass: { states: {} },
      _view: "main",
      _lastOpenId: "e1",
      _busy: false,
      async _call(service, data) {
        calls.push([service, data]);
      },
      async _run(fn) {
        await fn();
      },
    }),
  );
  await clickOn(fake, { action: "conclude" });
  assert.deepEqual(calls, [["conclude", undefined]]);
});

test("Headache eased records how: now, slept it off, or an earlier time", async () => {
  for (const [action, source] of [["eased-now", "user"], ["eased-slept", "slept_it_off"]]) {
    const { fake, calls } = finishCard();
    with030(fake);
    await clickOn(fake, { action });
    assert.equal(calls[0][0], "edit_entry");
    assert.equal(calls[0][1].end_time_source, source);
    assert.ok(parseTimeOk(calls[0][1].end_time));
  }
  const { fake, calls } = finishCard();
  with030(fake);
  fake._stepValue = toInput(new Date(Date.now() - HOUR), undefined);
  proto._saveStep.call(fake, "end");
  await tick();
  assert.equal(calls[0][1].end_time_source, "user");
  // Without the conclude action no source is sent (the integration wouldn't know it).
  const old = finishCard();
  await clickOn(old.fake, { action: "eased-now" });
  assert.ok(!("end_time_source" in old.calls[0][1]));
});

test("Slept it off is offered only once the integration knows it", () => {
  const html = (fake) => proto._renderFinish.call(fake);
  assert.ok(!html(finishCard().fake).includes("Slept it off"));
  assert.ok(html(with030(finishCard().fake)).includes("Slept it off"));
});

test("a headache eased from a check-in or by sleeping says so", () => {
  const entry = { ...savedEntry(3, { end_time: new Date(Date.now() - HOUR).toISOString() }), end_time_source: "slept_it_off" };
  const html = proto._renderFinish.call(with030(finishCard(entry).fake));
  assert.match(html, /At [^<]+ · Slept it off/);
});

test("a dose on a saved attack uses add_dose when the integration has it", async () => {
  const { fake, calls } = finishCard();
  with030(fake);
  proto._logMedication.call(fake);
  await tick();
  assert.deepEqual(calls, [["add_dose", { name: "Fakeprofen" }]]);
});

function checkInCard(due, extra = {}) {
  const { fake, calls } = finishCard();
  with030(fake);
  Object.assign(fake, {
    _person: { fields: FIELDS_END, medications: ["Fakeprofen"], check_in_due: due },
    _checkIn: { pain: "", function: "", back: "", note: "" },
    _checkInManual: false,
    ...extra,
  });
  return { fake, calls };
}

test("a due check-in shows its prompt with one-tap answers; Send waits for both", () => {
  const due = { kind: "two_hour", due_at: new Date(Date.now() - 60000).toISOString(), entry_id: "s1" };
  const { fake } = checkInCard(due);
  let html = proto._renderCheckInArea.call(fake);
  assert.ok(html.includes("2-hour check-in"));
  for (const label of ["None", "Mild", "Moderate", "Severe", "Normal", "Slowed down", "Need to lie down"]) {
    assert.ok(html.includes(`<span>${label}</span>`), label);
  }
  assert.ok(!html.includes("Back to normal?"));
  assert.match(html, /data-action="check-in-send" disabled/);
  fake._checkIn = { pain: "mild", function: "slowed", back: "", note: "" };
  html = proto._renderCheckInArea.call(fake);
  assert.doesNotMatch(html, /data-action="check-in-send" disabled/);
});

test("the next-day check-in also asks Back to normal?, with an optional note", () => {
  const due = { kind: "next_day", due_at: new Date(Date.now() - 60000).toISOString() };
  const { fake } = checkInCard(due);
  const html = proto._renderCheckInArea.call(fake);
  assert.ok(html.includes("Next-day check-in"));
  assert.ok(html.includes("Back to normal?"));
  assert.ok(html.includes('id="ci-note"'));
  assert.ok(html.includes("<span>Mostly</span>"));
});

test("check-in titles cover the after-dose kind", () => {
  assert.equal(checkInKind("after_dose"), "after_dose");
  assert.equal(checkInKind("2-hour"), "two_hour");
  assert.equal(checkInKind("something else"), "manual");
  const due = { kind: "after_dose", due_at: new Date(Date.now() - 60000).toISOString() };
  assert.ok(proto._renderCheckInArea.call(checkInCard(due).fake).includes("Check-in after your last dose"));
});

test("a check-in moved to the end of quiet hours says when it's coming", () => {
  const at = new Date(Date.now() + 24 * HOUR);
  at.setHours(7, 0, 0, 0);
  const { fake } = checkInCard(null);
  Object.assign(fake._person, { quiet_end: "07:00", next_check_in: { kind: "after_dose", due_at: at.toISOString() } });
  const ctx = proto._ctx.call(fake);
  const html = proto._renderCheckInNow.call(fake, ctx);
  assert.equal(proto._renderCheckInArea.call(fake), "", "nothing at the top until it's due");
  assert.match(html, /Next check-in [^<]+ \(after quiet hours\)/);
  assert.ok(!html.includes("check-in-send"));
  // Any other time: just when.
  at.setHours(9, 30);
  fake._person.next_check_in.due_at = at.toISOString();
  assert.doesNotMatch(proto._renderCheckInNow.call(fake, ctx), /quiet hours/);
});

test("conclude and add_dose are only offered for the person's current log", async () => {
  const { fake, calls } = finishCard();
  with030(fake);
  fake._person.current_entry_id = "newer";
  assert.ok(!proto._renderFinish.call(fake).includes('data-action="conclude"'));
  proto._logMedication.call(fake);
  await tick();
  assert.equal(calls[0][0], "edit_entry"); // not add_dose, which would go to the newer log
});

test("without the integration's check-ins, nothing about them shows", () => {
  const { fake } = finishCard();
  fake._person.check_in_due = { kind: "two_hour", due_at: new Date().toISOString() };
  assert.equal(proto._renderCheckInArea.call(fake), "");
  assert.ok(!proto._renderFinish.call(fake).includes("Check in now"));
});

test("Send calls check_in with the answers and the entry", async () => {
  const due = { kind: "next_day", due_at: new Date(Date.now() - 60000).toISOString(), entry_id: "s1" };
  const { fake, calls } = checkInCard(due);
  fake._refreshPerson = async () => {};
  fake._checkIn = { pain: "none", function: "normal", back: "mostly", note: "  Tired  " };
  proto._sendCheckIn.call(fake);
  await tick();
  assert.deepEqual(calls, [
    ["check_in", { pain: "none", function: "normal", kind: "next_day", back_to_normal: "mostly", note: "Tired" }],
  ]);
  assert.deepEqual(fake._checkIn, { pain: "", function: "", back: "", note: "" });
});

test("Check in now shows on the in-progress screen and opens a manual check-in", () => {
  const { fake } = checkInCard(null);
  assert.ok(proto._renderFinish.call(fake).includes('data-action="check-in-manual"'));
  fake._checkInManual = true;
  const html = proto._renderFinish.call(fake);
  assert.ok(html.indexOf('data-action="check-in-cancel"') > html.indexOf("How it's going"), "right where it was asked for");
  assert.equal(proto._renderCheckInArea.call(fake), "");
});

test("past check-ins read as a short timeline, including the next-day answer", () => {
  const onset = new Date("2026-12-10T07:00:00Z");
  assert.equal(
    checkInLine({ kind: "two_hour", time: "2026-12-10T09:00:00Z", pain: "mild", function: "slowed" }, onset),
    "2 h · Mild · Slowed down",
  );
  assert.equal(
    checkInLine({ kind: "next_day", time: "2026-12-11T08:00:00Z", pain: "none", function: "normal", back_to_normal: "mostly" }, onset),
    "Next day · None · Normal · Back to normal: Mostly",
  );
  const entry = { onset: onset.toISOString(), checkins: [{ kind: "two_hour", time: "2026-12-10T09:30:00Z", pain: "moderate", function: "lie_down", note: "Dark room" }] };
  const html = proto._renderCheckIns.call({}, entry);
  assert.ok(html.includes("2 h 30 min · Moderate · Need to lie down"));
  assert.ok(html.includes("Dark room"));
});

/* --- Message placement ------------------------------------------- */

function placeRoot({ history = true, anchor = null } = {}) {
  const log = [];
  const at = (name) => ({ name, closest: () => null, insertAdjacentHTML: (where, html) => log.push([name, where, html]) });
  const historyButton = history ? at("history") : null;
  const anchorEl = anchor ? at("anchor") : null;
  const stack = {
    querySelector: (sel) => (sel === '[data-action="history"]' ? historyButton : null),
    insertAdjacentHTML: (where, html) => log.push(["stack", where, html]),
  };
  const root = { querySelector: (sel) => (sel === "ha-card > .stack" ? stack : sel === anchor ? anchorEl : null) };
  return { root, log };
}

function placeCard(props) {
  return Object.assign(Object.create(proto), { _view: "main", _config: { person: "x" }, _hass: { states: {} }, _entities: null }, props);
}

test("on the main screen a message goes right under History, in the flow", () => {
  for (const error of [false, true]) {
    const fake = placeCard({ _message: { text: "Saved — add more any time.", error, anchor: "#steps" } });
    Object.defineProperty(fake, "_isOpen", { get: () => false });
    const { root, log } = placeRoot({ anchor: "#steps" });
    proto._placeMessage.call(fake, root);
    assert.equal(log.length, 1);
    assert.equal(log[0][0], "history");
    assert.equal(log[0][1], "afterend");
    assert.equal(fake._message.main, true);
    assert.ok(!/role=/.test(log[0][2]), "the live regions announce it, not the box");
  }
});

test("on a long screen a message goes by the control that was tapped", () => {
  const fake = placeCard({ _message: { text: "Aura end recorded.", error: false, anchor: "#steps" } });
  Object.defineProperty(fake, "_isOpen", { get: () => true });
  const { root, log } = placeRoot({ anchor: "#steps" });
  proto._placeMessage.call(fake, root);
  assert.deepEqual(log.map((l) => l.slice(0, 2)), [["anchor", "afterend"]]);
  assert.equal(fake._message.main, false);
});

test("no message, no space: nothing is placed and nothing is hidden-but-kept", () => {
  const fake = placeCard({ _message: null });
  const { root, log } = placeRoot();
  proto._placeMessage.call(fake, root);
  assert.deepEqual(log, []);
  assert.ok(!SOURCE.includes("faded"));
  assert.ok(!/\.message[^{]*\{[^}]*visibility:\s*hidden/.test(SOURCE));
});

function timedCard(message) {
  const removed = [];
  const box = {
    offsetHeight: 48, style: {}, parentElement: null,
    getBoundingClientRect: () => ({ top: 300, bottom: 348, height: 48 }),
    remove: () => removed.push("box"),
  };
  const fake = Object.assign(Object.create(proto), {
    _message: message,
    _touch: { down: false, at: 0 },
    shadowRoot: { querySelector: (sel) => (sel === ".message" ? box : null) },
  });
  return { fake, box, removed };
}

test("a success on a long screen closes after 10 seconds; on the main screen it stays", () => {
  const timers = [];
  const realSet = globalThis.setTimeout;
  globalThis.setTimeout = (fn, ms) => timers.push(ms);
  try {
    const fake = Object.assign(Object.create(proto), { _message: null });
    proto._say.call(fake, "Aura end recorded.", false, "#steps");
    assert.deepEqual(timers, [10000]);
    proto._say.call(fake, "Can't save.", true, "#steps");
    assert.deepEqual(timers, [10000], "errors have no timer");
  } finally {
    globalThis.setTimeout = realSet;
  }
  const main = { text: "Saved.", error: false, main: true };
  const a = timedCard(main);
  proto._closeMessage.call(a.fake, main);
  assert.equal(a.fake._message, main);
  assert.deepEqual(a.removed, []);
});

test("closing waits while a finger is on the card, and honours reduced motion", () => {
  const realSet = globalThis.setTimeout;
  const timers = [];
  globalThis.setTimeout = (fn, ms) => timers.push(ms);
  globalThis.matchMedia = (q) => ({ matches: q.includes("reduce") });
  try {
    const m = { text: "Aura end recorded.", error: false, main: false };
    const a = timedCard(m);
    a.fake._touch = { down: true, at: Date.now() };
    proto._closeMessage.call(a.fake, m);
    assert.equal(a.fake._message, m, "still there while touched");
    assert.deepEqual(timers, [1500]);
    a.fake._touch = { down: false, at: 0 };
    proto._closeMessage.call(a.fake, m);
    assert.equal(a.fake._message, null);
    assert.deepEqual(a.removed, ["box"], "reduced motion: removed without animating");
  } finally {
    globalThis.setTimeout = realSet;
    delete globalThis.matchMedia;
  }
});

test("a closing message above the window keeps the page still", () => {
  globalThis.document = { scrollingElement: { scrollTop: 900 } };
  const m = { text: "Aura end recorded.", error: false, main: false };
  const a = timedCard(m);
  a.box.getBoundingClientRect = () => ({ top: -100, bottom: -52, height: 48 });
  proto._closeMessage.call(a.fake, m);
  assert.deepEqual(a.removed, ["box"]);
  assert.equal(document.scrollingElement.scrollTop, 852);
});

test("a message is announced through live regions that already exist", () => {
  const { fake, root, runFrames } = renderCard();
  proto._render.call(fake);
  assert.equal(root.parts.say.textContent, "");
  fake._message = { text: "Saved.", error: false, announce: true };
  proto._render.call(fake);
  assert.equal(root.parts.say.textContent, "", "text is set a frame later");
  runFrames();
  assert.equal(root.parts.say.textContent, "Saved.");
  fake._message = { text: "Can't save.", error: true, announce: true };
  proto._render.call(fake);
  runFrames();
  assert.equal(root.parts.alert.textContent, "Can't save.");
  assert.equal(root.parts.say.textContent, "");
  assert.ok(SOURCE.includes('role="alert" data-live="alert"'));
});

test("History's end-time label says Headache eased", () => {
  assert.ok(SOURCE.includes('end_time: ["Headache eased"'));
  assert.ok(!SOURCE.includes("Attack ended"));
});

/* --- Success outline ------------------------------------------------ */

function rule(selector) {
  const start = SOURCE.indexOf(`\n${selector} {`);
  assert.ok(start >= 0, selector);
  return SOURCE.slice(start, SOURCE.indexOf("}", start));
}

test("a success has an amber outline, the boxes' round corners, and none beside a question's name", () => {
  const message = rule(".message");
  assert.match(message, /border: 2px solid var\(--mb-mark\)/);
  assert.match(SOURCE, /\.step \{[^}]*border-radius: var\(--mb-radius\)/);
  assert.match(message, /border-radius: var\(--mb-radius\)/);
  assert.match(rule(".message.saved"), /border: 0;/);
});

test("an error differs from a success by more than colour", () => {
  const error = rule(".message.error");
  assert.match(error, /border-color: var\(--mb-error\)/);
  assert.match(error, /border-left-width: 8px/);
  assert.match(error, /font-weight: 600/);
  assert.match(SOURCE, /\.message\.error::before \{ content: "⚠/);
});

test("the focus ring is the accent colour, outside the control, with a gap", () => {
  assert.match(SOURCE, /:focus-visible \{ outline: 3px solid var\(--mb-accent\); outline-offset: 2px; \}/);
});

/* --- Send and conclude from a check-in ---------------------------- */

function offerCard({ pain = "none", fn = "normal", back = "", has = ["check_in", "conclude"], due = null, current = "e1", calls = [], fail = {} } = {}) {
  const fake = Object.create(proto);
  Object.defineProperty(fake, "_isOpen", { get: () => false });
  Object.assign(fake, {
    _config: { person: "binary_sensor.alex" },
    _busy: false,
    _message: null,
    _anchor: null,
    _view: "main",
    _api: true,
    _checkIn: { pain, function: fn, back, note: back ? "Synthetic note" : "" },
    _checkInManual: !due,
    _person: { current_entry_id: current, check_in_due: due },
    _finish: null,
    _has: (service) => has.includes(service),
    _ctx: () => ({ finish: false, id: current }),
    _render() {},
    _update() {},
    _refreshPerson: async () => calls.push("refresh"),
    _call: async (service, data) => {
      calls.push(service === "check_in" ? `check_in:${JSON.stringify(data)}` : service);
      if (fail[service]) throw new Error(fail[service]);
    },
  });
  return { fake, calls };
}

async function settleAll() {
  for (let i = 0; i < 5; i += 1) await new Promise((r) => setImmediate(r));
}

function withQuietTimers(fn) {
  const real = globalThis.setTimeout;
  globalThis.setTimeout = () => 0;
  return Promise.resolve(fn()).finally(() => {
    globalThis.setTimeout = real;
  });
}

test("the conclude offer shows only for pain None and function Normal", () => {
  const offerFor = (opts) => {
    const { fake } = offerCard(opts);
    return proto._renderCheckIn.call(fake, opts.kind || "manual").includes('data-action="check-in-conclude"');
  };
  assert.equal(offerFor({}), true);
  assert.equal(offerFor({ pain: "mild" }), false);
  assert.equal(offerFor({ fn: "slowed" }), false);
  assert.equal(offerFor({ pain: "" }), false);
  for (const kind of ["two_hour", "after_dose", "manual"]) {
    assert.equal(offerFor({ kind, due: { kind, entry_id: "e1", due_at: "2026-03-01T10:00:00Z" } }), true, kind);
  }
  assert.equal(offerFor({ has: ["check_in"] }), false, "no conclude action");
  assert.equal(offerFor({ current: null }), false, "no log to conclude");
  assert.equal(offerFor({ kind: "two_hour", due: { kind: "two_hour", entry_id: "e0", due_at: "2026-03-01T10:00:00Z" } }), false, "different logs");
});

test("the offer sits below Send and Cancel, full width, and takes the green outline from Send", () => {
  const { fake } = offerCard();
  const html = proto._renderCheckIn.call(fake, "manual");
  assert.ok(html.indexOf('data-action="check-in-cancel"') < html.indexOf('id="ci-offer"'));
  assert.match(html, /<p>Would you like to conclude this migraine log\?<\/p>\s*<button class="block go" data-action="check-in-conclude" >Send and conclude<\/button>/);
  assert.match(html, /<button class="" data-action="check-in-send" >Send<\/button>/);
  assert.match(SOURCE, /button\.block \{ width: 100%; \}/);
});

test("next-day: the offer waits for 'back to normal', and goes for 'Not yet'", () => {
  const due = { kind: "next_day", entry_id: "e1", due_at: "2026-03-02T09:00:00Z" };
  const render = (back) => {
    const { fake } = offerCard({ back, due });
    fake._checkInState = () => ({ due: true, next: due });
    return proto._renderCheckIn.call(fake, "next_day");
  };
  assert.match(render(""), /data-action="check-in-conclude" disabled>/);
  assert.match(render("yes"), /data-action="check-in-conclude" >/);
  assert.match(render("mostly"), /data-action="check-in-conclude" >/);
  assert.ok(!render("not_yet").includes("check-in-conclude"));
  // The green outline is on Send until Send and conclude can be used.
  for (const [back, green] of [["", "send"], ["yes", "conclude"], ["mostly", "conclude"], ["not_yet", "send"]]) {
    const go = [...render(back).matchAll(/class="(?:block )?go" data-action="check-in-(\w+)"/g)].map((m) => m[1]);
    assert.deepEqual(go, [green], `back: ${back || "not picked"}`);
  }
});

test("a check-in with no offer to conclude keeps the green outline on Send", () => {
  const { fake } = offerCard({ pain: "mild" });
  const html = proto._renderCheckIn.call(fake, "manual");
  assert.match(html, /<button class="go" data-action="check-in-send" >Send</);
  assert.ok(!html.includes("check-in-conclude"));
});

test("Send and conclude: check-in first (with note and back to normal), then conclude", () =>
  withQuietTimers(async () => {
    const due = { kind: "next_day", entry_id: "e1", due_at: "2026-03-02T09:00:00Z" };
    const { fake, calls } = offerCard({ back: "yes", due });
    fake._checkInState = () => ({ due: true, next: due });
    proto._sendCheckInAndConclude.call(fake);
    await settleAll();
    assert.deepEqual(calls, [
      'check_in:{"pain":"none","function":"normal","kind":"next_day","back_to_normal":"yes","note":"Synthetic note"}',
      "refresh",
      "conclude",
    ]);
    assert.equal(fake._message.text, "✓ Saved. Check-in sent and migraine log concluded.");
    assert.equal(fake._message.error, false);
    assert.equal(fake._checkIn.pain, "");
  }));

test("Send and conclude: a failed check-in concludes nothing and keeps the answers", () =>
  withQuietTimers(async () => {
    const { fake, calls } = offerCard({ fail: { check_in: "Offline." } });
    proto._sendCheckInAndConclude.call(fake);
    await settleAll();
    assert.ok(!calls.includes("conclude"));
    assert.equal(fake._message.text, "Offline.");
    assert.equal(fake._message.error, true);
    assert.equal(fake._checkIn.pain, "none");
    assert.equal(fake._checkIn.function, "normal");
  }));

test("Send and conclude: check-in sent but conclude fails: answers cleared, said plainly", () =>
  withQuietTimers(async () => {
    const { fake, calls } = offerCard({ fail: { conclude: "Not loaded." } });
    proto._sendCheckInAndConclude.call(fake);
    await settleAll();
    assert.deepEqual(calls.map((c) => c.split(":")[0]), ["check_in", "refresh", "conclude"]);
    assert.equal(fake._message.text, "Check-in sent, but the migraine log isn't concluded: Not loaded.");
    assert.equal(fake._message.error, true);
    assert.equal(fake._checkIn.pain, "", "can't be sent twice");
  }));

test("Send and conclude: a double tap sends once", () =>
  withQuietTimers(async () => {
    const { fake, calls } = offerCard();
    proto._sendCheckInAndConclude.call(fake);
    proto._sendCheckInAndConclude.call(fake);
    await settleAll();
    assert.equal(calls.filter((c) => c.startsWith("check_in")).length, 1);
    assert.equal(calls.filter((c) => c === "conclude").length, 1);
  }));

test("Conclude and Send and conclude share the same conclude work", () => {
  assert.match(SOURCE, /this\._run\(\(\) => this\._concludeWork\(\), `\$\{SAVED\}\. Migraine log concluded\.`\);/);
  assert.match(SOURCE, /await this\._checkInWork\(\);\s*try \{\s*await this\._concludeWork\(\);/);
  assert.match(SOURCE, /this\._run\(\(\) => this\._checkInWork\(\), `\$\{SAVED\}\. Check-in sent, thank you\.`\);/);
});

test("the offer is announced once, politely, when it appears", () => {
  assert.match(SOURCE, /if \(offerShown && !this\._offerWas && !this\._busy\)/);
  assert.match(SOURCE, /shell\.live\.textContent = "You can also conclude this migraine log: Send and conclude is below Send\.";/);
});

/* --- Recovering after a restart, and other fixes ----------- */

const ALEX = { attack_entity: "binary_sensor.alex_attack", device_id: "dA", current_entry_id: null, fields: [] };
const emptyHistoryFake = () => ({ stale: false, loaded: false, entries: [], draft: null });

function apiCard({ answers, state = "RUNNING" }) {
  const calls = [];
  const timers = [];
  const listeners = {};
  const fake = Object.create(proto);
  Object.defineProperty(fake, "_isOpen", { get: () => false });
  Object.defineProperty(fake, "isConnected", { get: () => true, configurable: true });
  Object.assign(fake, {
    _config: { person: "binary_sensor.alex_attack" },
    _api: null,
    _apiTry: 0,
    _apiTimer: null,
    _subRetryAt: 0,
    _subTry: 0,
    _view: "main",
    _update() {},
    _render() {},
    _loadUnfinished() { calls.push("unfinished"); },
    _loadFinish() { calls.push("finish"); },
    _loadHistory() { calls.push("history"); },
    _history: emptyHistoryFake(),
    _hass: {
      config: { state },
      entities: {},
      callWS: async (msg) => {
        calls.push(msg.type);
        const next = answers.shift();
        if (next instanceof Error || (next && next.code)) throw next;
        return next ?? { people: [] };
      },
      connection: {
        addEventListener: (type, fn) => (listeners[type] = fn),
        removeEventListener: (type) => delete listeners[type],
      },
    },
  });
  fake._onReady = () => fake._onReconnect();
  return { fake, calls, timers, listeners };
}

function fakeTimers() {
  const realSet = globalThis.setTimeout;
  const realClear = globalThis.clearTimeout;
  const pending = [];
  globalThis.setTimeout = (fn, ms) => (pending.push({ fn, ms }), pending.length);
  globalThis.clearTimeout = () => {};
  return {
    pending,
    restore() {
      globalThis.setTimeout = realSet;
      globalThis.clearTimeout = realClear;
    },
  };
}

test("a first call that fails (Home Assistant starting) is 'not known yet', then works", async () => {
  const t = fakeTimers();
  try {
    const { fake, calls } = apiCard({ answers: [{ code: "not_loaded" }, { people: [ALEX] }], state: "STARTING" });
    await proto._detectApi.call(fake);
    assert.equal(fake._api, "unknown");
    assert.equal(t.pending.at(-1).ms, 2000, "asked again soon");
    await t.pending.at(-1).fn();
    assert.equal(fake._api, true);
    assert.ok(calls.includes("unfinished"));
  } finally {
    t.restore();
  }
});

test("unknown command while Home Assistant is starting isn't an old integration", async () => {
  const t = fakeTimers();
  try {
    const { fake } = apiCard({ answers: [{ code: "unknown_command" }], state: "STARTING" });
    await proto._detectApi.call(fake);
    assert.equal(fake._api, "unknown");
  } finally {
    t.restore();
  }
});

test("a truly old integration: unknown command once running; it can still log, and is asked again quietly", async () => {
  const t = fakeTimers();
  try {
    const { fake } = apiCard({ answers: [{ code: "unknown_command" }, { code: "unknown_command" }] });
    await proto._detectApi.call(fake);
    assert.equal(fake._api, false);
    assert.equal(proto.__lookupGetter__("_apiKnown").call(fake), true, "start is allowed");
    await t.pending.at(-1).fn();
    assert.equal(fake._api, false, "stays old, quietly");
    assert.ok(t.pending.at(-1).ms >= 4000, "backing off");
  } finally {
    t.restore();
  }
});

test("while connecting, the start button can't begin a second log", () => {
  const fake = idleCard(null);
  fake._api = "unknown";
  const html = proto._renderIdle.call(fake);
  assert.match(html, /<button class="start" data-action="start" disabled/);
  assert.match(html, /Connecting to Migraine Barometer…/);
  const runs = [];
  Object.assign(fake, { _run: () => runs.push("start"), _message: null, _anchor: null });
  proto._onClick.call(fake, { target: { closest: () => ({ disabled: false, getAttribute: () => null, dataset: { action: "start" }, id: "" }) } });
  assert.deepEqual(runs, []);
});

test("a failed subscribe is tried again later, then works", async () => {
  const realNow = Date.now;
  let now = 1_000_000;
  Date.now = () => now;
  try {
    let fail = true;
    const fake = Object.create(proto);
    Object.defineProperty(fake, "isConnected", { get: () => true });
    let subscribed = 0;
    Object.assign(fake, {
      _api: true,
      _config: { person: "binary_sensor.alex_attack" },
      _subFor: null,
      _unsub: null,
      _subRetryAt: 0,
      _subTry: 0,
      _hass: {
        connection: {
          subscribeMessage: async () => {
            if (fail) throw new Error("not ready");
            subscribed += 1;
            return () => {};
          },
        },
      },
    });
    await proto._subscribe.call(fake);
    assert.equal(fake._subFor, null, "not stuck after a failure");
    await proto._subscribe.call(fake);
    assert.equal(subscribed, 0, "waits before trying again");
    now += 3000;
    fail = false;
    await proto._subscribe.call(fake);
    assert.equal(subscribed, 1);
    assert.equal(fake._subFor, "binary_sensor.alex_attack");
  } finally {
    Date.now = realNow;
  }
});

test("reconnect refreshes everything; disconnect removes the listener and timers", async () => {
  const { fake, listeners } = apiCard({ answers: [] });
  const done = [];
  Object.assign(fake, {
    _api: true,
    _lastOpenId: "e1",
    _view: "finish",
    _unsubscribe() { done.push("unsub"); },
    _refreshPerson: async () => (done.push("people"), true),
    _loadUnfinished() { done.push("unfinished"); },
    _loadOpenEntry() { done.push("open"); },
    _loadFinish() { done.push("finish"); },
    _loadHistory() { done.push("history"); },
    _history: emptyHistoryFake(),
    _update() { done.push("update"); },
    _checkIn: { pain: "mild", function: "", back: "", note: "" },
    _typing: { "h-notes": "half-typed" },
  });
  proto._onReconnect.call(fake);
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(done.sort(), ["finish", "people", "unfinished", "unsub", "update"].sort());
  assert.equal(fake._lastOpenId, undefined, "the update fetches the open entry again");
  assert.equal(fake._history.stale, true, "History reloads when next shown");
  assert.equal(fake._checkIn.pain, "mild", "half-answered check-in kept");
  assert.equal(fake._typing["h-notes"], "half-typed", "typed text kept");
  // connected / disconnected
  const added = [];
  const removed = [];
  Object.assign(fake, {
    shadowRoot: { addEventListener() {}, removeEventListener() {} },
    _hass: { ...fake._hass, connection: { addEventListener: (t) => added.push(t), removeEventListener: (t) => removed.push(t) } },
    _apiTimer: 7,
  });
  proto.connectedCallback.call(fake);
  proto.disconnectedCallback.call(fake);
  assert.deepEqual(added, ["ready"]);
  assert.deepEqual(removed, ["ready"]);
  assert.equal(fake._apiTimer, null);
  assert.equal(fake._tick, null);
  void listeners;
});

test("Finish screen: a deleted log goes back with a message; a lost connection keeps it", async () => {
  const make = (error) => {
    const fake = Object.create(proto);
    const said = [];
    Object.assign(fake, {
      _api: true,
      _entityId_: "x",
      _config: { person: "binary_sensor.alex_attack" },
      _finish: { id: "s1", entry: { entry_id: "s1" }, from: "main" },
      _unfinished: { entry_id: "s1" },
      _view: "finish",
      _hass: { callWS: async () => Promise.reject(error) },
      _closeFinish() { this._view = "main"; this._finish = null; },
      _say: (text) => said.push(text),
      _render() {},
    });
    return { fake, said };
  };
  const gone = make({ code: "not_found" });
  await proto._loadFinish.call(gone.fake);
  assert.equal(gone.fake._view, "main");
  assert.equal(gone.fake._unfinished, null);
  assert.deepEqual(gone.said, ["That attack was deleted in another window."]);
  const lost = make({ code: 3, message: "Connection lost" });
  await proto._loadFinish.call(lost.fake);
  assert.equal(lost.fake._view, "finish");
  assert.equal(lost.fake._finish.entry.entry_id, "s1");
});

test("the warning sign's CSS escape survives the template literal", () => {
  const css = card.MigraineBarometerCard ? SOURCE : "";
  assert.match(css, /content: "⚠\\\\FE0E  "/);
  assert.ok(!/content: "[^"]*[^\\]\\[0-9A-F]{4}/.test(SOURCE.replace(/\\\\[0-9A-F]{4}/g, "")), "every CSS escape is doubled");
});

test("Undo changes appears and goes with Save changes, without a redraw", () => {
  const row = { children: [] };
  let undo = null;
  const save = {
    disabled: true,
    parentElement: { querySelector: () => undo },
    insertAdjacentHTML: (_where, html) => {
      undo = { html, remove: () => (undo = null) };
    },
  };
  let dirty = true;
  const fake = Object.assign(Object.create(proto), {
    _busy: false,
    _isDirty: () => dirty,
    shadowRoot: { querySelector: () => save },
  });
  proto._enableSaveChanges.call(fake);
  assert.equal(save.disabled, false);
  assert.match(undo.html, /data-action="undo-changes"[^>]*>Undo changes</);
  dirty = false;
  proto._enableSaveChanges.call(fake);
  assert.equal(save.disabled, true);
  assert.equal(undo, null);
  void row;
});

test("answers have no tick, so their words are centered; a picked one has a fill and an outline", () => {
  assert.ok(!/\.chip input[^{]*::before/.test(SOURCE));
  const checked = SOURCE.match(/\.chip input:checked \+ span \{([^}]*)\}/)[1];
  assert.match(checked, /background: var\(--mb-accent-fill\)/);
  assert.match(checked, /border-color: var\(--mb-text\)/);
  assert.ok(!/border-width|padding/.test(checked), "picking one moves nothing");
  assert.match(SOURCE, /@media \(forced-colors: active\) \{\s*\.chip input:checked \+ span/);
});

test("check-in: one even row for each question, and Send is a green outline, not an answer's fill", () => {
  const fake = Object.assign(Object.create(proto), {
    _busy: false,
    _checkIn: { pain: "", function: "", back: "", note: "" },
    _concludeOffer: () => false,
    _disabled: () => "",
  });
  const html = proto._renderCheckIn.call(fake, "next_day");
  assert.deepEqual([...html.matchAll(/class="even (\w*)" style="--n: (\d)"/g)].map((m) => [m[1], m[2]]), [["", "4"], ["three", "3"], ["three", "3"]]);
  assert.match(html, /<button class="go" data-action="check-in-send" disabled>Send</);
  const go = SOURCE.match(/button\.go \{([^}]*)\}/)[1];
  assert.match(go, /background: transparent; border-color: var\(--mb-go\)/);
  assert.ok(!/border-width|padding|min-height/.test(go), "the button keeps its size");
});

test("US spelling in everything visible", () => {
  assert.ok(!/colour|behaviour|favourite|centre|organis|recognis/i.test(SOURCE));
  assert.match(SOURCE, /Calm colors/);
});

/* --- The real restart sequence: empty answers while loading -------- */

test("new card element: people [] while the place loads, then the person: known only then, and reloaded", async () => {
  const t = fakeTimers();
  try {
    const { fake, calls } = apiCard({ answers: [{ people: [] }, { people: [ALEX] }], state: "RUNNING" });
    await proto._detectApi.call(fake);
    assert.equal(fake._api, "unknown", "an empty list isn't final");
    assert.equal(fake._person, undefined);
    assert.ok(fake._missingSince > 0);
    await t.pending.at(-1).fn();
    await new Promise((r) => setImmediate(r));
    assert.equal(fake._api, true);
    assert.equal(fake._person.attack_entity, "binary_sensor.alex_attack");
    assert.equal(fake._missingSince, 0);
    assert.ok(calls.includes("unfinished"));
    assert.equal(fake._history.stale, true);
  } finally {
    t.restore();
  }
});

test("kept card element: after a reconnect, people [] puts it back to 'not known' and asks again", async () => {
  const t = fakeTimers();
  try {
    const { fake, calls } = apiCard({ answers: [{ people: [] }, { people: [ALEX] }] });
    Object.assign(fake, { _api: true, _person: { ...ALEX }, _unsubscribe() {} });
    proto._onReconnect.call(fake);
    await new Promise((r) => setImmediate(r));
    assert.equal(fake._api, "unknown");
    assert.equal(fake._person.attack_entity, "binary_sensor.alex_attack", "the old person is kept meanwhile");
    await t.pending.at(-1).fn();
    await new Promise((r) => setImmediate(r));
    assert.equal(fake._api, true);
    assert.ok(calls.includes("unfinished"));
  } finally {
    t.restore();
  }
});

test("an older integration without current_entry_id still uses the newest saved entry", async () => {
  const fake = idleCard(null);
  Object.defineProperty(fake, "isConnected", { get: () => true });
  const asked = [];
  Object.assign(fake, {
    _loadTry: 0,
    _loadTimer: null,
    _unfinishedLoading: false,
    _endKnown: new Map(),
    _render() {},
    _call: async (svc) => (asked.push(svc), { entries: [savedEntry(5)] }),
    _fetchEntry: async (id) => ({ ...savedEntry(5), entry_id: id }),
    _noteEnd() {},
    _has: () => false,
  });
  await proto._loadUnfinished.call(fake);
  assert.deepEqual(asked, ["list_entries"]);
  assert.equal(fake._unfinished.entry_id, "s1");
  assert.equal(proto.__lookupGetter__("_waitingForCurrent").call(fake), false);
});

test("a failed list_entries is asked again too", async () => {
  const t = fakeTimers();
  try {
    const fake = idleCard(null);
    Object.defineProperty(fake, "isConnected", { get: () => true });
    Object.assign(fake, {
      _loadTry: 0,
      _loadTimer: null,
      _unfinishedLoading: false,
      _render() {},
      _call: async () => Promise.reject(new Error("not loaded")),
    });
    await proto._loadUnfinished.call(fake);
    assert.equal(t.pending.length, 1);
  } finally {
    t.restore();
  }
});

test("NOT_RUNNING says Connecting, not 'Can't find'; a person missing a minute while RUNNING says can't find", () => {
  const { fake, root } = renderCard();
  fake._config = { person: "binary_sensor.alex_attack" };
  fake._api = "unknown";
  fake._hass = { states: {}, locale: {}, config: { state: "NOT_RUNNING" } };
  proto._render.call(fake);
  assert.match(root.parts.stack.innerHTML, /Connecting to Migraine Barometer…/);
  assert.ok(!root.parts.stack.innerHTML.includes("Can't find"));
  fake._hass = { states: { "binary_sensor.alex_attack": { state: "off", attributes: {} } }, locale: {}, config: { state: "RUNNING" } };
  fake._entities = { name: "Alex", byKey: {} };
  fake._missingSince = Date.now() - 61_000;
  proto._render.call(fake);
  assert.match(root.parts.stack.innerHTML, /Can't find the Migraine Barometer person/);
  fake._missingSince = Date.now() - 5_000;
  proto._render.call(fake);
  assert.match(root.parts.stack.innerHTML, /Connecting to Migraine Barometer…/);
});

test("an older log opened from History says why it's in progress", () => {
  const text = (has) => proto._openLogText.call({ _has: has });
  assert.equal(text(() => true), "The log isn't concluded yet.");
  assert.equal(text(() => false), "It has no end time yet.");
});

test("a picked chip keeps its font weight, so its width doesn't change", () => {
  const checked = SOURCE.match(/\.chip input:checked \+ span \{([^}]*)\}/)[1];
  assert.ok(!/font-weight/.test(checked));
});

test("Finish screen: an entry that couldn't be loaded is asked for again", async () => {
  const t = fakeTimers();
  try {
    let answer = Promise.reject({ code: 3 });
    const fake = Object.create(proto);
    Object.defineProperty(fake, "isConnected", { get: () => true });
    Object.assign(fake, {
      _api: true,
      _config: { person: "binary_sensor.alex_attack" },
      _finish: { id: "s1", entry: null, from: "main" },
      _view: "finish",
      _loadTry: 0,
      _loadTimer: null,
      _hass: { callWS: () => answer },
      _refreshPerson: async () => true,
      _loadUnfinished() {},
      _noteEnd() {},
      _render() {},
    });
    Object.defineProperty(fake, "_isOpen", { get: () => false });
    answer.catch(() => {});
    await proto._loadFinish.call(fake);
    assert.equal(fake._finish.retrying, true);
    assert.equal(t.pending.length, 1);
    answer = Promise.resolve({ entry_id: "s1", onset: new Date().toISOString() });
    await t.pending.at(-1).fn();
    await new Promise((r) => setImmediate(r));
    assert.equal(fake._finish.entry.entry_id, "s1");
  } finally {
    t.restore();
  }
});

/* --- The current log needn't be the newest saved one --------------- */

/** A card whose person names current log A; /entry answers from `entries` (or an error). */
function currentCard({ current = "A", entries = {}, people = null, error = null } = {}) {
  const fake = idleCard(null);
  Object.defineProperty(fake, "isConnected", { get: () => true });
  const asked = [];
  Object.assign(fake, {
    _entityId_: null,
    _person: { ...fake._person, current_entry_id: current },
    _loadTry: 0,
    _loadTimer: null,
    _loadFailSince: 0,
    _unfinishedLoading: false,
    _endKnown: new Map(),
    _history: emptyHistoryFake(),
    _render() {},
    _has: (svc) => svc === "conclude",
    _call: async (svc) => {
      asked.push(svc);
      return { entries: [{ ...savedEntry(1), entry_id: "B", concluded_at: "2026-12-13T10:00:00Z" }] };
    },
  });
  fake._hass = {
    ...fake._hass,
    callWS: async (msg) => {
      asked.push(msg.type + (msg.entry_id ? `:${msg.entry_id}` : ""));
      if (msg.type.endsWith("/people")) {
        return { people: [{ ...(people ? people() : fake._person), attack_entity: "binary_sensor.alex_attack" }] };
      }
      if (error) throw error();
      const entry = entries[msg.entry_id];
      if (!entry) throw { code: "not_found" };
      return entry;
    },
  };
  return { fake, asked };
}

const LOG_A = { ...savedEntry(30), entry_id: "A", concluded_at: null };

test("A still open behind a concluded B: on load, A is the log in progress and start isn't held", async () => {
  const t = fakeTimers();
  try {
    const { fake, asked } = currentCard({ entries: { A: LOG_A } });
    await proto._loadUnfinished.call(fake);
    assert.ok(asked.includes("migraine_barometer/entry:A"));
    assert.ok(!asked.includes("list_entries"), "no newest-saved lookup");
    assert.equal(fake._unfinished.entry_id, "A");
    assert.equal(proto.__lookupGetter__("_waitingForCurrent").call(fake), false);
    assert.equal(fake._unfinishedNow.entry_id, "A");
    assert.equal(t.pending.length, 0, "nothing to retry");
  } finally {
    t.restore();
  }
});

test("A behind B on a live update: the event's current log is loaded, not the old one", async () => {
  const t = fakeTimers();
  try {
    const { fake, asked } = currentCard({ current: null, entries: { A: LOG_A } });
    fake._lastOpenId = null;
    fake._finish = null;
    fake._view = "main";
    proto._onLogChanged.call(fake, { changed: ["B"], check_in_due: false, next_check_in: null, current_entry_id: "A" });
    await new Promise((r) => setImmediate(r));
    assert.ok(asked.includes("migraine_barometer/entry:A"));
    assert.equal(fake._unfinished.entry_id, "A");
  } finally {
    t.restore();
  }
});

test("A behind B after a reconnect: reloaded through the current log", async () => {
  const t = fakeTimers();
  try {
    const { fake, asked } = currentCard({ entries: { A: LOG_A } });
    Object.assign(fake, { _api: true, _view: "main", _unsubscribe() {}, _update() {}, _loadFinish() {}, _loadHistory() {} });
    proto._onReconnect.call(fake);
    for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r));
    assert.ok(asked.includes("migraine_barometer/people"), asked.join());
    assert.ok(asked.includes("migraine_barometer/entry:A"), asked.join());
    assert.equal(fake._unfinished.entry_id, "A");
  } finally {
    t.restore();
  }
});

test("current log deleted: ask for the person again and go by the new answer", async () => {
  const t = fakeTimers();
  try {
    const { fake } = currentCard({ entries: {}, people: () => ({ ...ALEX, fields: FIELDS_END, current_entry_id: null }) });
    fake._unfinished = { ...LOG_A };
    await proto._loadUnfinished.call(fake);
    assert.equal(fake._person.current_entry_id, null);
    assert.equal(fake._unfinished, null);
    assert.equal(proto.__lookupGetter__("_waitingForCurrent").call(fake), false);
    assert.match(proto._renderIdle.call(fake), /data-action="start" (?!disabled)/);
  } finally {
    t.restore();
  }
});

test("loads failing for over a minute: the person can start anyway", async () => {
  const t = fakeTimers();
  const realNow = Date.now;
  let now = 5_000_000;
  Date.now = () => now;
  try {
    const { fake } = currentCard({ error: () => ({ code: 3, message: "Connection lost" }) });
    await proto._loadUnfinished.call(fake);
    assert.equal(proto.__lookupGetter__("_waitingForCurrent").call(fake), true, "held while it's failing");
    assert.match(proto._renderIdle.call(fake), /data-action="start" disabled/);
    assert.ok(t.pending.length >= 1, "asked again");
    now += 61_000;
    assert.equal(proto.__lookupGetter__("_waitingForCurrent").call(fake), false);
    assert.ok(!/data-action="start" disabled/.test(proto._renderIdle.call(fake)));
  } finally {
    Date.now = realNow;
    t.restore();
  }
});

test("a current log that's concluded or over 72 hours old never holds the start button", async () => {
  const t = fakeTimers();
  try {
    const old = { ...savedEntry(100), entry_id: "A", concluded_at: null };
    const { fake } = currentCard({ entries: { A: old } });
    await proto._loadUnfinished.call(fake);
    assert.equal(proto.__lookupGetter__("_waitingForCurrent").call(fake), false);
    assert.equal(t.pending.length, 0);
  } finally {
    t.restore();
  }
});

test("a missing entity just after a reconnect says Connecting, then Can't find after the grace", () => {
  const { fake, root } = renderCard();
  fake._config = { person: "binary_sensor.alex_attack" };
  fake._api = true;
  fake._hass = { states: {}, locale: {}, config: { state: "RUNNING" } };
  proto._render.call(fake);
  assert.match(root.parts.stack.innerHTML, /Connecting to Migraine Barometer…/);
  fake._entityMissingSince = Date.now() - 21_000;
  proto._render.call(fake);
  assert.match(root.parts.stack.innerHTML, /Can't find the Migraine Barometer person/);
});

/* --- Redraw when the integration's actions arrive ------------------ */

test("the card redraws when the integration's actions arrive after a restart", () => {
  let renders = 0;
  const fake = Object.create(proto);
  Object.assign(fake, {
    _config: { person: "binary_sensor.alex_attack" },
    _api: true,
    _view: "main",
    _history: { stale: false, loaded: true },
    _signature: "",
    _subscribe() {},
    _loadOpenEntry() {},
    _loadUnfinished() {},
    _render() { renders += 1; },
    _hass: { states: {}, entities: {}, services: {}, locale: {} },
  });
  proto._update.call(fake);
  assert.equal(renders, 1);
  proto._update.call(fake);
  assert.equal(renders, 1, "nothing changed");
  fake._hass = { ...fake._hass, services: { migraine_barometer: { conclude: {}, check_in: {} } } };
  proto._update.call(fake);
  assert.equal(renders, 2, "the actions arrived");
});

/* --- Design review fixes ------------------------------------ */

test("fix 11: More details sections have an arrow that turns when open", () => {
  assert.match(SOURCE, /summary::before \{ content: "";/);
  assert.match(SOURCE, /details\[open\] > summary::before \{ transform: rotate\(45deg\); \}/);
  assert.match(SOURCE, /@media \(prefers-reduced-motion: reduce\) \{ summary::before \{ transition: none; \} \}/);
});

test("fix 12: a Not set slider has no handle, and the first tap sets it", () => {
  assert.match(SOURCE, /type="range" aria-labelledby="\$\{id\}-name"\$\{isEmpty\(value\) \? ' class="unset"' : ""\}/);
  assert.match(SOURCE, /input\[type="range"\]\.unset::-webkit-slider-thumb \{[^}]*width: 0;/);
  assert.match(SOURCE, /t\.classList\.remove\("unset"\)/);
  assert.match(SOURCE, /range\.classList\?\.contains\("unset"\)[\s\S]{0,400}dispatchEvent\(new Event\("change", \{ bubbles: true \}\)\)/);
  assert.match(SOURCE, /_onClick\(ev\) \{\n    if \(this\._setWhereItSits\(ev\.target\)\) return;/);
});

test("fixes 3, 5, 10 in the log card: button fill, field edges, red text", () => {
  assert.match(SOURCE, /\.step\.done \.mark \{ background: var\(--mb-accent-fill\)/);
  assert.match(SOURCE, /border: 1px solid var\(--mb-edge\);\n  background: var\(--mb-field\);/);
  assert.match(SOURCE, /\.message\.error \{[^}]*color: var\(--mb-error-text\)/);
  // The editors' fields too.
  assert.ok(!/select[^{]*\{[^}]*border: 1px solid var\(--divider-color\)/.test(SOURCE));
});

/* --- A tap on a slider's name sets nothing ------------------ */

test("a slider isn't inside a label, so a tap on its name or on Not set can't set it", () => {
  for (const key of ["headache_severity", "stress"]) {
    for (const value of [null, 0, 6]) {
      const html = renderField({ key, kind: "number", min: 0, max: 10, step: 1 }, value);
      assert.match(html, /type="range"/);
      assert.ok(!/<label/.test(html), `${key} ${value}: no label to pass the tap on`);
      // Screen readers still get the name, from the words on screen.
      const name = html.match(/type="range" aria-labelledby="([^"]+)"/)[1];
      assert.match(html, new RegExp(`<span class="q" id="${name}">[^<]+</span>`));
      assert.match(html, value === null ? /aria-valuetext="Not set"/ : new RegExp(`aria-valuetext="${value} out of 10"`));
    }
  }
});

test("a Not set slider: a tap at its left end sets 0, and so do Home and the left arrow", () => {
  const slider = (unset = true) => {
    const seen = [];
    const classes = new Set(unset ? ["unset"] : []);
    return {
      seen, type: "range", value: "0", max: "10", dataset: { key: "headache_severity" },
      classList: { contains: (c) => classes.has(c), remove: (c) => classes.delete(c) },
      parentElement: { querySelector: () => null }, setAttribute() {}, closest: () => null,
      dispatchEvent: (ev) => seen.push(ev.type),
    };
  };
  const fake = Object.create(proto);
  let el = slider();
  proto._onClick.call(fake, { target: el });
  proto._onClick.call(fake, { target: el });
  assert.deepEqual(el.seen, ["change"], "once");
  for (const key of ["Home", "ArrowLeft", "ArrowDown", "PageDown"]) {
    el = slider();
    proto._onKey.call(fake, { key, target: el });
    assert.deepEqual(el.seen, ["change"], key);
  }
  for (const key of ["Tab", "Enter", " ", "ArrowRight", "a"]) {
    el = slider();
    proto._onKey.call(fake, { key, target: el });
    assert.deepEqual(el.seen, [], `${key} sets nothing here (the browser sends its own change when it moves)`);
  }
  el = slider(false);
  proto._onKey.call(fake, { key: "Home", target: el });
  assert.deepEqual(el.seen, [], "already set: the browser's own events do it");
});

/* --- Nothing typed is lost over a reconnect ----------------- */

/** A real card object with a small fake page and server. */
function liveCard(server, { person = "binary_sensor.alex_attack_in_progress", user = "u1" } = {}) {
  const c = new proto.constructor();
  c.shadowRoot = { activeElement: null, addEventListener() {}, removeEventListener() {}, querySelector: () => null, querySelectorAll: () => [], getElementById: () => null };
  c._config = { person };
  c._hass = {
    locale: {}, user: { id: user }, services: {},
    config: { state: "RUNNING", time_zone: "UTC" },
    states: { [person]: { state: server.open ? "on" : "off", attributes: { entry_id: server.open } } },
    entities: {}, devices: {},
    connection: { addEventListener() {}, removeEventListener() {}, subscribeMessage: async () => () => {} },
    callWS: async (msg) => {
      if (server.down) throw new Error("down");
      if (msg.type.endsWith("/people")) return { people: [{ name: "Alex", attack_entity: person, current_entry_id: server.current ?? server.open, fields: FIELDS31 }] };
      if (msg.type.endsWith("/entry")) {
        const e = server.entries[msg.entry_id];
        if (!e) throw Object.assign(new Error("gone"), { code: "not_found" });
        return structuredClone(e);
      }
      return null;
    },
    callService: async (_d, service, data) => {
      if (service === "list_entries") return { response: { entries: Object.values(server.entries).filter((e) => e.status === "saved").map((e) => structuredClone(e)) } };
      server.calls.push([service, data]);
      if (server.refuse) throw Object.assign(new Error("refused"), { code: "service_validation_error" });
      if (service === "edit_entry") {
        const { entry_id: id, clear = [], ...fields } = data;
        Object.assign(server.entries[id].fields, fields);
        for (const key of clear) delete server.entries[id].fields[key];
      }
      return {};
    },
  };
  c.renders = 0;
  c._render = () => { c.renders += 1; };
  const hass = c._hass;
  c._hass = null;
  c.hass = hass; // as Home Assistant does: set first, then put on the page
  return c;
}
const FIELDS31 = [
  { key: "headache_severity", kind: "number", min: 0, max: 10, step: 1 },
  { key: "notes", kind: "text", max_length: 2000 },
];
const entry31 = (id, status, fields = {}) => ({ entry_id: id, status, onset: "2026-12-20T10:00:00Z", aura_end: null, medications: [], fields, concluded_at: null });
const attach = async (c) => { c.isConnected = true; c.connectedCallback(); await settle31(); };
const detach = (c) => { c.isConnected = false; c.disconnectedCallback(); };
const settle31 = async () => { for (let i = 0; i < 12; i += 1) await new Promise((r) => setImmediate(r)); };
const type = (c, scope, key, value) => c._onInput({ target: { id: `${scope}-${key}`, value, tagName: "TEXTAREA", type: "textarea", dataset: { scope, key, kind: "text" } } });

/** Run fn with timers and document stubbed. */
async function live(fn) {
  const saved = Object.fromEntries(["setInterval", "clearInterval", "setTimeout", "clearTimeout", "requestAnimationFrame", "document"].map((k) => [k, globalThis[k]]));
  globalThis.setInterval = () => 1;
  globalThis.clearInterval = globalThis.clearTimeout = () => {};
  globalThis.setTimeout = (cb, ms) => { if (!ms) cb(); return 1; };
  globalThis.requestAnimationFrame = (cb) => cb();
  globalThis.document = { activeElement: null, body: null };
  try {
    await fn();
  } finally {
    Object.assign(globalThis, saved);
  }
}

test("a note being typed survives the card being built again, and is saved to its own attack", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "half a note");
  a._openSections.add("sec-basics");
  detach(a);
  const b = liveCard(server);
  await attach(b);
  assert.deepEqual([...b._openSections], ["sec-basics"]);
  assert.deepEqual(server.calls, [["edit_entry", { entry_id: "o1", notes: "half a note" }]]);
  assert.deepEqual(b._typing, {}, "saved, so nothing is left over");
  assert.equal(b._message.text, "✓ Saved");
  assert.equal(b._message.anchor, "#o-notes, #o-notes-0", "by the box, not at the top");
  assert.equal(b._message.inline, true);
  assert.equal(b._message.reveal, false, "and the page doesn't move to it");
  // The old card has nothing to bring back.
  assert.deepEqual(a._typing, {});
}));

test("while the box still has the focus the text stays unsaved until it's left", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "half");
  a._onFocusIn({ target: { id: "o-notes", dataset: {}, selectionStart: 2, selectionEnd: 4 } });
  a.shadowRoot.querySelector = () => ({ selectionStart: 0, selectionEnd: 0 }); // drawn again since
  detach(a);
  const b = liveCard(server);
  const seen = [];
  const box = { id: "o-notes", focus: (o) => { seen.push(o); b.shadowRoot.activeElement = box; }, setSelectionRange: (...r) => seen.push(r) };
  b.shadowRoot.querySelector = (s) => (s === "#o-notes" ? box : null);
  await attach(b);
  assert.deepEqual(seen, [{ preventScroll: true }, [2, 4]], "focus and caret back, without scrolling");
  assert.deepEqual(server.calls, []);
  assert.equal(b._typing["o-notes"], "half");
  b.shadowRoot.activeElement = null;
  b._onFocusOut({ target: { id: "o-notes", dataset: { scope: "o", key: "notes" } } });
  await settle31();
  assert.deepEqual(server.calls, [["edit_entry", { entry_id: "o1", notes: "half" }]]);
}));

test("a note changed elsewhere meanwhile is never replaced without asking", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open", { notes: "first" }) }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "mine");
  detach(a);
  server.entries.o1.fields.notes = "from the computer";
  const b = liveCard(server);
  await attach(b);
  assert.deepEqual(server.calls, []);
  assert.match(b._dialog.text, /It now says: from the computer/);
  b._cancelDialog();
  assert.equal(b._typing["o-notes"], "mine", "Keep editing (or Escape) keeps the text");
  await b._saveTyped("o", "notes");
  b._dialog.run();
  await settle31();
  assert.equal(server.entries.o1.fields.notes, "mine", "only after Save mine");
}));

test("text never goes to another attack or another person, and the card says it wasn't saved", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open"), o2: entry31("o2", "open") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "about o1");
  detach(a);
  server.open = "o2";
  const other = liveCard(server, { person: "binary_sensor.sam_attack_in_progress" });
  await attach(other);
  assert.deepEqual(other._typing, {});
  const guest = liveCard(server, { user: "u2" });
  await attach(guest);
  assert.deepEqual(guest._typing, {});
  const b = liveCard(server);
  await attach(b);
  assert.deepEqual(server.calls, []);
  assert.deepEqual(b._typing, {});
  assert.match(b._message.text, /wasn't saved/);
}));

test("unavailable while Home Assistant restarts isn't closed: the text stays", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "half");
  const id = a._config.person;
  for (const state of [{ state: "unavailable", attributes: {} }, undefined, a._hass.states[id]]) {
    a.hass = { ...a._hass, states: { [id]: state } };
    await settle31();
    assert.equal(a._typing["o-notes"], "half");
  }
}));

test("a save that's refused after a reconnect is tried once, not over and over", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [], refuse: true };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "half");
  detach(a);
  const b = liveCard(server);
  await attach(b);
  assert.equal(server.calls.length, 1);
  assert.equal(b._message.error, true);
  assert.equal(b._typing["o-notes"], "half", "still in the box");
}));

test("History's edits survive a reconnect and a refetch, on the same attack", () => live(async () => {
  const server = { open: null, entries: { p1: entry31("p1", "saved"), p2: entry31("p2", "saved") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  a._view = "history";
  await a._loadHistory();
  assert.equal(a._history.picked, "p2");
  a._onInput({ target: { type: "range", value: "4", max: "10", classList: { remove() {} }, parentElement: { querySelector: () => null }, setAttribute() {}, dataset: { scope: "h", key: "headache_severity" } } });
  assert.deepEqual(a._history.draft.fields, { headache_severity: 4 }, "a slider's value counts while it moves");
  detach(a);
  server.entries.p3 = entry31("p3", "saved"); // a newer one arrives meanwhile
  const b = liveCard(server);
  await attach(b);
  assert.equal(b._view, "history");
  assert.equal(b._history.picked, "p2");
  assert.deepEqual(b._history.draft.fields, { headache_severity: 4 });
  await b._saveChanges();
  assert.deepEqual(server.calls, [["edit_entry", { entry_id: "p2", headache_severity: 4 }]]);
}));

test("History asks before replacing a value changed elsewhere, and says so when the attack is gone", () => live(async () => {
  const server = { open: null, entries: { p1: entry31("p1", "saved"), p2: entry31("p2", "saved", { headache_severity: 2 }) }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  a._view = "history";
  await a._loadHistory();
  a._setField("h", "headache_severity", 4);
  server.entries.p2.fields.headache_severity = 7;
  await a._saveChanges();
  assert.deepEqual(server.calls, []);
  assert.match(a._dialog.text, /changed somewhere else while you were editing: Severity/);
  a._dialog.run();
  await settle31();
  assert.equal(server.entries.p2.fields.headache_severity, 4);
  // Another field changed elsewhere: no question, and it isn't touched.
  a._dialog = null;
  a._setField("h", "headache_severity", 5);
  server.entries.p2.fields.notes = "from the computer";
  await a._saveChanges();
  assert.equal(a._dialog, null);
  assert.deepEqual(server.entries.p2.fields, { headache_severity: 5, notes: "from the computer" });
  // Not reachable: nothing sent, nothing lost.
  a._setField("h", "headache_severity", 6);
  const sent = server.calls.length;
  server.down = true;
  await a._saveChanges();
  assert.equal(server.calls.length, sent);
  assert.deepEqual(a._history.draft.fields, { headache_severity: 6 });
  server.down = false;
  // Deleted elsewhere: the edits go nowhere else.
  delete server.entries.p2;
  await a._loadHistory();
  assert.deepEqual(a._history.draft.fields, {});
  assert.match(a._message.text, /weren't saved/);
  assert.equal(server.calls.length, sent);
}));

test("a handover is used once, by a card with the same settings, within 10 seconds, and never stored", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [], refuse: true };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "half");
  detach(a);
  const real = Date.now;
  Date.now = () => real() + 11000;
  try {
    const late = liveCard(server);
    await attach(late);
    assert.deepEqual(late._typing, {});
  } finally {
    Date.now = real;
  }
  // The same card put back carries on by itself.
  await attach(a);
  assert.equal(a._typing["o-notes"], "half");
  assert.ok(!/localStorage|sessionStorage|indexedDB/.test(SOURCE));
}));

test("saving a note as the card is replaced doesn't clear a dose being chosen", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  a._med.choice = "Fakeprofen";
  type(a, "o", "notes", "half");
  let finish;
  const call = a._hass.callService;
  a._hass.callService = (...args) => new Promise((ok) => { finish = () => ok(call(...args)); });
  a._saveTyped("o", "notes"); // the box's own change event, as it leaves the page
  await settle31(); // being sent now
  assert.equal(a._busy, true);
  detach(a);
  const b = liveCard(server);
  await attach(b);
  assert.equal(b._busy, true, "the new card knows it's being sent");
  finish();
  await settle31();
  assert.equal(b._med.choice, "Fakeprofen");
  assert.equal(server.entries.o1.fields.notes, "half");
  assert.equal(server.calls.length, 1, "sent once");
  assert.deepEqual(b._typing, {});
  assert.equal(b._busy, false);
}));

test("a card taking over doesn't measure the page, which would send it to the top", () => {
  const { fake, root } = renderCard();
  proto._render.call(fake); // a short "loading" version, before it's on the page
  let asked = 0;
  document = { scrollingElement: { get scrollTop() { asked += 1; return 0; } } };
  Object.defineProperty(root.parts.stack, "offsetHeight", { get() { asked += 1; return 0; } });
  fake._settling = true;
  proto._render.call(fake);
  fake._settling = false;
  fake.isConnected = false;
  proto._render.call(fake);
  assert.equal(asked, 0);
});

test("a card that hasn't heard of a newer note finds it before saving, and asks", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open", { notes: "first" }) }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "mine");
  server.entries.o1.fields.notes = "from the computer"; // this card was asleep
  await a._saveTyped("o", "notes");
  assert.deepEqual(server.calls, []);
  assert.match(a._dialog.text, /It now says: from the computer/);
  a._dialog.alt.run();
  assert.deepEqual(a._typing, {});
  assert.equal(a._openEntry.fields.notes, "from the computer");
  a._dialog = null;
  // The same as it leaves the page: nothing is sent, and the next card asks.
  type(a, "o", "notes", "mine again");
  server.entries.o1.fields.notes = "newer still";
  a._saveTyped("o", "notes");
  detach(a);
  const b = liveCard(server);
  await attach(b);
  assert.deepEqual(server.calls, []);
  assert.match(b._dialog.text, /newer still/);
  assert.equal(b._typing["o-notes"], "mine again");
  // Not reachable: said so, and the text stays.
  b._dialog.run();
  await settle31();
  type(b, "o", "notes", "offline text");
  server.down = true;
  const sent = server.calls.length;
  await b._saveTyped("o", "notes");
  assert.equal(server.calls.length, sent);
  assert.match(b._message.text, /this isn't saved/);
  assert.equal(b._typing["o-notes"], "offline text");
}));

test("a restart replaces the card more than once before the integration answers: the text stays", () => live(async () => {
  const server = { open: "o1", entries: { o1: entry31("o1", "open") }, calls: [] };
  const a = liveCard(server);
  await attach(a);
  type(a, "o", "notes", "half");
  server.down = true;
  detach(a);
  let last = null;
  for (let i = 0; i < 2; i += 1) {
    last = liveCard(server);
    last._hass.states = {}; // not there yet
    await attach(last);
    assert.equal(last._api, "unknown");
    assert.equal(last._typing["o-notes"], "half");
    detach(last);
  }
  server.down = false;
  const b = liveCard(server);
  await attach(b);
  assert.equal(server.entries.o1.fields.notes, "half");
}));

test("a card that's off the page doesn't try to open its dialog", () => {
  const { fake, root } = renderCard();
  let opened = 0;
  const find = root.querySelector;
  root.querySelector = (sel) => (sel === "dialog" ? { addEventListener() {}, showModal() { opened += 1; } } : find.call(root, sel));
  fake.isConnected = false;
  proto._render.call(fake);
  assert.equal(opened, 0);
  fake.isConnected = true;
  proto._render.call(fake);
  assert.equal(opened, 1);
});

/* --- Saves with an ID: sent again until answered, applied once --- */

const LOST = { type: "result", success: false, error: { code: 3, message: "Connection lost" } }; // as Home Assistant's own code rejects
const ALEX32 = "binary_sensor.alex_attack_in_progress";

/** Run fn with a clock that only moves when told to. */
async function clocked(fn) {
  const names = ["Date", "setTimeout", "clearTimeout", "setInterval", "clearInterval", "requestAnimationFrame", "document"];
  const saved = Object.fromEntries(names.map((k) => [k, globalThis[k]]));
  const RealDate = Date;
  let now = RealDate.parse("2026-12-20T12:00:00Z");
  let timers = [];
  globalThis.Date = class extends RealDate {
    constructor(...args) { if (args.length) super(...args); else super(now); }
    static now() { return now; }
  };
  globalThis.setTimeout = (cb, ms = 0) => { const t = { cb, at: now + ms }; timers.push(t); return t; };
  globalThis.clearTimeout = (t) => { timers = timers.filter((x) => x !== t); };
  globalThis.setInterval = () => 1;
  globalThis.clearInterval = () => {};
  globalThis.requestAnimationFrame = (cb) => cb();
  globalThis.document = { activeElement: null, body: null };
  const advance = async (ms) => {
    const end = now + ms;
    await settle31();
    for (;;) {
      const next = timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at)[0];
      if (!next) break;
      timers = timers.filter((t) => t !== next);
      now = Math.max(now, next.at);
      next.cb();
      await settle31();
    }
    now = end;
    await settle31();
  };
  try {
    await fn(advance);
  } finally {
    Object.assign(globalThis, saved);
  }
}

/** A pretend integration that keeps a log the way the real one does. */
// ids 2: as b18; true: as b17; false: as b16 and before. one: one migraine in progress per person, as b19.
function logServer({ ids = 2, one = ids === 2, person = ALEX32 } = {}) {
  const s = { person, entries: [], meds: ["Fakeprofen"], applied: [], sent: [], down: false, stalled: false, cut: null, cards: [], next: 1, rev: 1, ids, known: new Map(), reopens: true };
  const open = () => s.entries.find((e) => e.status === "open");
  const current = () => s.entries.filter((e) => !e.concluded_at).sort((a, b) => a.onset.localeCompare(b.onset)).pop();
  const no = (message, key) => Object.assign(new Error(message), { code: "service_validation_error", translation_key: key });
  const need = (e) => { if (!e) throw no("This person has no entry with the ID 0123456789abcdef", "entry_not_found"); return e; };
  s.add = (status, extra = {}) => {
    const e = { entry_id: `e${s.next++}`, status, onset: new Date(Date.now() - 3600e3).toISOString(), aura_end: null, medications: [], fields: {}, checkins: [], concluded_at: null, end_time_source: null, updated: "0", ...extra };
    s.entries.push(e);
    return e;
  };
  const edit = (e, { entry_id: _id, clear = [], onset, aura_end: aura, medications, end_time_source: source, ...fields }) => {
    if (onset) e.onset = onset;
    if (aura) e.aura_end = aura;
    if (medications) e.medications = medications;
    Object.assign(e.fields, fields);
    if (source) e.end_time_source = source;
    for (const k of clear) if (k === "aura_end") e.aura_end = null; else if (k === "medications") e.medications = []; else delete e.fields[k];
  };
  const actions = {
    start: () => {
      if (open() && !(one && open().entry_id === named)) throw no("Validation error: already open", "already_open");
      if (one) for (const e of s.entries) if (!e.concluded_at) Object.assign(e, { status: "saved", concluded_at: iso(), concluded_by: "new_attack" });
      s.add("open", { onset: iso() });
    },
    medication: (d) => need(open()).medications.push({ name: d.name, time: d.time || iso() }),
    add_dose: (d) => need(d.entry_id ? s.entries.find((e) => e.entry_id === d.entry_id) : current()).medications.push({ name: d.name, time: d.time || iso() }),
    update: (d) => edit(need(open()), d),
    aura_ended: (d) => { need(open()).aura_end = d.time || iso(); },
    save: () => { need(open()).status = "saved"; },
    conclude: () => { if (!current()) throw no("Validation error: nothing to conclude", "nothing_to_conclude"); Object.assign(current(), { status: "saved", concluded_at: iso() }); },
    reopen: (d) => {
      if (current()) throw no("Validation error: another migraine in progress", "reopen_in_progress");
      Object.assign(need(s.entries.find((e) => e.entry_id === d.entry_id)), { status: "open", concluded_at: null });
    },
    discard: () => s.entries.splice(s.entries.indexOf(need(open())), 1),
    check_in: (d) => need(current()).checkins.push({ time: iso(), ...d }),
    edit_entry: (d) => edit(need(s.entries.find((e) => e.entry_id === d.entry_id)), d),
    add_entry: (d) => ({ entry_id: s.add("saved", { onset: d.onset, concluded_at: iso() }).entry_id }),
    delete_entry: (d) => s.entries.splice(s.entries.indexOf(need(s.entries.find((e) => e.entry_id === d.entry_id))), 1),
    add_medication: (d) => { if (!s.meds.includes(d.name)) s.meds.push(d.name); },
  };
  let age = 0;
  let named; // start: the log the request names
  const iso = () => new Date(Date.now() - age * 1000).toISOString(); // "now" is the tap
  s.apply = (service, sent) => {
    const before = new Map(s.entries.map((e) => [e, JSON.stringify(e)]));
    try {
      return apply(service, sent);
    } finally {
      for (const e of s.entries) if (before.get(e) !== JSON.stringify(e)) e.updated = String(s.rev++);
    }
  };
  const apply = (service, sent) => {
    const { request_id: id, request_age: seconds = 0, request_entry: entry, request_updated: updated, ...data } = structuredClone(sent);
    const extra = s.ids === 2 ? null : updated ? "request_updated" : service === "add_dose" && data.entry_id ? "entry_id" : null;
    if (extra) throw Object.assign(new Error(`extra keys not allowed @ data['${extra}']`), { code: "invalid_format" });
    if (!s.ids && id) throw Object.assign(new Error("extra keys not allowed @ data['request_id']"), { code: "invalid_format" });
    if (id) {
      const known = s.known.get(id);
      const content = JSON.stringify([service, data]);
      if (known) {
        if (known.content !== content) throw no("Validation error: This request ID was already used for something else.");
        return known.reply;
      }
      const target = ["conclude", "check_in", "add_dose"].includes(service) ? current() : open();
      if (updated && s.entries.find((e) => e.entry_id === data.entry_id)?.updated !== updated) throw Object.assign(no("Validation error: That log was changed in the meantime."), { translation_key: "entry_changed" });
      if (service === "start") {
        if (one && entry !== undefined && current() && current().entry_id !== entry) throw open() ? no("Validation error: already open", "already_open") : no("Validation error: That log was closed", "attack_changed");
      } else if (entry && !data.entry_id && target?.entry_id !== entry) throw Object.assign(no("Validation error: That log was closed or deleted in the meantime, so this wasn't saved."), { translation_key: "attack_changed" });
      age = seconds;
      named = entry;
      try {
        s.known.set(id, { content, reply: { response: actions[service](data) } });
      } finally {
        age = 0;
        named = undefined;
      }
      s.applied.push(service);
      return s.known.get(id).reply;
    }
    const reply = { response: actions[service](data) };
    s.applied.push(service);
    return reply;
  };
  s.states = () => ({ [person]: { state: open() ? "on" : "off", attributes: open() ? { entry_id: open().entry_id, onset: open().onset } : {} } });
  s.sync = () => { if (!s.down) for (const c of s.cards) if (c.isConnected) c.hass = { ...c._hass, states: s.states() }; };
  s.hass = () => ({
    locale: {}, user: { id: "u1" }, config: { state: "RUNNING", time_zone: "UTC" }, states: s.states(), entities: {}, devices: {},
    services: { migraine_barometer: { conclude: {}, add_dose: {}, check_in: {}, add_medication: {}, ...(one && s.reopens ? { reopen: {} } : {}) } },
    connection: { get connected() { return !s.down; }, addEventListener() {}, removeEventListener() {}, subscribeMessage: async () => () => {} },
    callWS: async (msg) => {
      if (s.down) throw LOST;
      if (s.stalled) return new Promise(() => {});
      if (msg.type.endsWith("/people")) {
        return { people: [{ name: "Alex", attack_entity: person, ...(one ? { one_at_a_time: true } : {}), ...(s.ids ? { request_ids: s.ids } : {}), current_entry_id: current()?.entry_id ?? null, check_in_due: null, medications: [...s.meds], fields: [...FIELDS31, { key: "symptoms", kind: "multiselect", options: ["nausea", "light", "sound"] }, { key: "end_time", kind: "time" }] }] };
      }
      const e = s.entries.find((x) => x.entry_id === msg.entry_id);
      if (!e) throw { code: "not_found", message: "This person has no entry with that ID." };
      const answer = structuredClone(e);
      s.looked?.();
      if (s.slow) await new Promise((ok) => setTimeout(ok, s.slow));
      return answer;
    },
    callService: async (_d, service, data) => {
      if (s.down) throw LOST;
      if (service === "list_entries") {
        const list = s.entries.filter((e) => (!data.status || e.status === data.status) && (!data.start || (e.onset >= data.start && e.onset <= data.end)));
        return { response: { entries: structuredClone(data.limit ? list.slice(-data.limit) : list) } };
      }
      s.sent.push([service, data]);
      if (s.stalled) return new Promise(() => {});
      const cut = s.cut && (!s.cut.only || [s.cut.only].flat().includes(service)) ? s.cut : null;
      if (cut) s.cut = null;
      const drop = (ms) => { s.down = true; setTimeout(() => { s.down = false; s.sync(); }, ms); };
      switch (cut?.how) {
        case "before": drop(3000); throw LOST; // never arrived
        case "after": s.apply(service, data); drop(3000); throw LOST; // saved, no reply
        case "during": s.apply(service, data); drop(3000); throw 3; // as a half-read reply
        case "arrives late": drop(500); setTimeout(() => { s.apply(service, data); s.sync(); }, cut.ms); throw LOST;
        case "late reply": s.apply(service, data); s.sync(); return new Promise((ok) => setTimeout(() => ok({ response: null }), 60_000));
        case "refused": throw no("Validation error: that time is in the future");
        case "server error": s.apply(service, data); s.sync(); throw { code: "home_assistant_error", message: "disk full" };
        default: { const r = s.apply(service, data); s.sync(); return r; }
      }
    },
  });
  return s;
}

async function put32(server) {
  const c = new proto.constructor();
  c.shadowRoot = { activeElement: null, addEventListener() {}, removeEventListener() {}, querySelector: () => null, querySelectorAll: () => [], getElementById: () => null };
  c._config = { person: server.person };
  c._render = () => {};
  c.said = [];
  c._say = (...args) => { c.said.push(args[0]); return proto._say.apply(c, args); };
  c.hass = server.hass();
  server.cards.push(c);
  c.isConnected = true;
  c.connectedCallback();
  await settle31();
  return c;
}
const tap = (c, action, extra = {}) => proto._onClick.call(c, { target: { closest: () => ({ disabled: false, getAttribute: () => null, dataset: { action, ...extra }, id: "" }) } });
const pickMed = (c) => { c._med.choice = "Fakeprofen"; };
const answerCheckIn = (c) => { c._checkInManual = true; c._checkIn.pain = "mild"; c._checkIn.function = "slowed"; };
const openHistory = async (c) => { tap(c, "history"); await settle31(); };
const doses = (s, name = "Fakeprofen") => s.entries.flatMap((e) => e.medications).filter((m) => m.name === name).length;

/**
 * Every kind of save. begin: before it. act: the tap. offered: whether the
 * same tap is still offered afterwards. count: how many times it's stored.
 */
const SAVES32 = {
  start: { seed: () => {}, act: (c) => tap(c, "start"), offered: (c) => !c._isOpen, count: (s) => s.entries.length },
  "new migraine": {
    seed: (s) => s.add("saved"), only: "start", act: (c) => { tap(c, "ask-start-new"); tap(c, "dialog-confirm"); },
    offered: (c) => !c._isOpen, count: (s) => s.entries.length - 1, extra: (s) => assert.deepEqual(s.entries.map((e) => Boolean(e.concluded_at)), [true, false]),
  },
  dose: { begin: pickMed, act: (c) => tap(c, "medication"), offered: (c) => c._med.choice !== "", count: (s) => doses(s) },
  "dose with a set time": {
    begin: (c) => { pickMed(c); c._med.follow = false; c._med.time = new Date("2026-12-20T11:30:00Z"); },
    act: (c) => tap(c, "medication"), offered: (c) => c._med.choice !== "", count: (s) => doses(s),
  },
  "new medication": {
    begin: (c) => { c._med.choice = "__other__"; c._med.other = "Madeupan"; }, only: ["medication", "add_dose"],
    act: (c) => tap(c, "medication"), offered: (c) => c._med.other !== "", count: (s) => doses(s, "Madeupan"), extra: (s) => assert.deepEqual(s.meds, ["Fakeprofen", "Madeupan"]),
  },
  "dose on a saved log": {
    seed: (s) => s.add("saved"), begin: async (c, s) => { c._openFinish(s.entries[0].entry_id); await settle31(); pickMed(c); },
    act: (c) => tap(c, "medication"), offered: (c) => c._med.choice !== "", count: (s) => doses(s),
  },
  "aura ended": { act: (c) => tap(c, "aura-ended"), offered: (c) => !c._openEntry?.aura_end, count: (s) => Number(Boolean(s.entries[0].aura_end)) },
  "headache eased": { act: (c) => tap(c, "eased-now"), offered: (c) => !c._openEntry?.fields.end_time, count: (s) => Number(Boolean(s.entries[0].fields.end_time)) },
  "a step's time": {
    begin: (c) => { c._stepEdit = "aura"; c._stepValue = "2026-12-20T11:40"; },
    act: (c) => tap(c, "step-save", { step: "aura" }), offered: (c) => c._stepEdit !== null, count: (s) => Number(s.entries[0].aura_end === "2026-12-20T11:40:00.000Z"),
  },
  severity: { act: (c) => c._setField("o", "headache_severity", 7), offered: (c) => c._openEntry?.fields.headache_severity !== 7, count: (s) => Number(s.entries[0].fields.headache_severity === 7), quiet: true },
  note: { begin: (c) => type(c, "o", "notes", "a note"), act: (c) => c._saveTyped("o", "notes"), offered: (c) => c._typing["o-notes"] !== undefined, count: (s) => Number(s.entries[0].fields.notes === "a note") },
  "check-in": { begin: answerCheckIn, act: (c) => tap(c, "check-in-send"), offered: (c) => c._checkIn.pain !== "", count: (s) => s.entries[0].checkins.length },
  "check-in and conclude": {
    begin: answerCheckIn, only: "check_in", act: (c) => tap(c, "check-in-conclude"), offered: (c) => c._checkIn.pain !== "",
    count: (s) => s.entries[0].checkins.length, extra: (s) => assert.ok(s.entries[0].concluded_at),
  },
  conclude: { seed: (s) => { s.add("saved", { onset: "2026-12-19T12:00:00.000Z" }); s.add("open"); }, act: (c) => tap(c, "conclude"), offered: (c) => c._isOpen, count: (s) => s.entries.filter((e) => e.concluded_at).length },
  "new migraine while a log is open": {
    only: "start", act: (c) => { tap(c, "ask-start-new"); tap(c, "dialog-confirm"); },
    offered: (c) => !c._isOpen || c._lastOpenId === "e1", count: (s) => s.entries.length - 1,
    extra: (s) => assert.deepEqual(s.entries.map((e) => [e.status, Boolean(e.concluded_at)]), [["saved", true], ["open", false]]),
  },
  "start time": {
    begin: (c) => { c._stepEdit = "onset"; c._stepValue = "2026-12-20T09:30"; },
    act: (c) => tap(c, "step-save", { step: "onset" }), offered: (c) => c._stepEdit !== null, count: (s) => Number(s.entries[0].onset === "2026-12-20T09:30:00.000Z"),
  },
  "delete this log": { act: (c) => { tap(c, "ask-delete-log"); tap(c, "dialog-confirm"); }, offered: (c) => c._isOpen, count: (s) => Number(s.entries.length === 0) },
  "delete this log, stored as saved": {
    seed: (s) => s.add("saved"), begin: async (c, s) => { c._openFinish(s.entries[0].entry_id); await settle31(); },
    act: (c) => { tap(c, "ask-delete-log"); tap(c, "dialog-confirm"); }, offered: (c) => c._view === "finish", count: (s) => Number(s.entries.length === 0),
  },
  reopen: {
    seed: (s) => s.add("saved", { concluded_at: "x", fields: { end_time: "2026-12-20T11:30:00.000Z" } }), act: (c) => tap(c, "reopen", { entry: "e1" }),
    offered: (c) => !c._isOpen, count: (s) => s.entries.filter((e) => e.status === "open").length,
    extra: (s) => assert.deepEqual([s.entries[0].concluded_at, s.entries[0].fields.end_time], [null, "2026-12-20T11:30:00.000Z"]),
  },
  "past attack": {
    seed: (s) => s.add("saved", { concluded_at: "x" }), begin: async (c) => { await openHistory(c); c._history.pastOnset = "2026-12-10T08:00"; },
    act: (c) => tap(c, "add-past"), offered: (c) => c._history.pastOnset !== "", count: (s) => s.entries.length - 1,
    extra: (s, c) => assert.equal(c._history.picked, s.entries[1].entry_id, "and it's the one picked"),
  },
  "History, Save changes": {
    seed: (s) => s.add("saved", { concluded_at: "x" }), begin: async (c) => { await openHistory(c); c._setField("h", "headache_severity", 4); c._setField("h", "notes", "later"); },
    act: (c) => tap(c, "save-changes"), offered: (c) => c._isDirty(), count: (s) => Number(s.entries[0].fields.headache_severity === 4 && s.entries[0].fields.notes === "later"),
  },
  "History, Delete": {
    seed: (s) => { s.add("saved", { concluded_at: "x" }); s.add("saved", { concluded_at: "x" }); }, begin: openHistory,
    act: (c) => { tap(c, "ask-delete"); tap(c, "dialog-confirm"); }, offered: (c) => c._history.entries.length === 2, count: (s) => 2 - s.entries.length,
  },
};

/** Set up, tap with the connection cut in some way, maybe replace the card, and wait. */
async function cutSave(kind, how, { replaced = false, wait = 20_000, ms = 2000, ids = 2 } = {}, then) {
  await clocked(async (advance) => {
    const k = SAVES32[kind];
    const s = logServer({ ids });
    (k.seed || ((x) => x.add("open")))(s);
    let c = await put32(s);
    await k.begin?.(c, s);
    await settle31();
    s.cut = { how, ms, only: k.only };
    k.act(c);
    await advance(how === "late reply" ? 21_000 : 0);
    if (replaced) {
      await advance(3200); // the connection is back, and Home Assistant builds the cards again
      const old = c;
      detach(old);
      c = await put32(s);
    }
    await advance(wait);
    await then({ k, s, c, advance });
    assert.deepEqual(c._unsure, [], "nothing left in doubt");
    c._person = null;
    detach(c); // leaves nothing for the next one
  });
}

for (const kind of Object.keys(SAVES32)) {
  for (const replaced of [false, true]) {
    const card33 = replaced ? "the card built again" : "the card staying";
    for (const how of ["before", "after", "during", "arrives late", "late reply"]) {
      test(`${kind}: no answer (${how}), with ${card33}: saved once, and shown as saved`, () =>
        cutSave(kind, how, { replaced }, async ({ k, s, c, advance }) => {
          assert.equal(k.count(s), 1, "stored once");
          const offered = k.offered(c);
          if (offered) k.act(c);
          await advance(20_000);
          assert.equal(k.count(s), 1, "still once after tapping what's offered");
          assert.equal(offered, false, "not offered again");
          assert.ok(!c._message?.error, `no error for something that was saved: ${c._message?.text}`);
          assert.equal(c._busy, false);
          k.extra?.(s, c);
        }));
    }
    test(`${kind}: an integration without IDs, no answer (after), with ${card33}: never sent an ID, never called saved, saved once`, () =>
      cutSave(kind, "after", { replaced, ids: false }, async ({ k, s, c }) => {
        const said = c._message?.text;
        if (!replaced) c._onReconnect(); // Home Assistant's "ready"
        await settle31();
        assert.equal(k.count(s), 1);
        assert.ok(s.sent.every(([, data]) => !Object.keys(data).some((key) => key.startsWith("request"))));
        if (!replaced || !["note", "delete this log, stored as saved"].includes(kind)) assert.match(said, /Not sure that was saved\. Check the log/);
        // Text, a time or an edit still open can be saved again: it sets the same thing.
        if (!["note", "a step's time", "start time", "History, Save changes"].includes(kind)) assert.equal(k.offered(c), false, "the form is empty, or shows what's stored");
        assert.equal(c._busy, false);
      }));
  }
  test(`${kind}: turned down by Home Assistant: says why at once, keeps it, and can be tried again`, () =>
    cutSave(kind, "refused", { wait: 0 }, async ({ k, s, c, advance }) => {
      assert.equal(k.count(s), 0);
      assert.match(c._message.text, /in the future/);
      assert.equal(c._busy, false, "no waiting");
      assert.equal(k.offered(c), true);
      k.act(c);
      await advance(1000);
      assert.equal(k.count(s), 1);
      k.extra?.(s, c);
    }));
  test(`${kind}: an error after it was stored isn't taken for "not saved"`, () =>
    cutSave(kind, "server error", { wait: 3000 }, async ({ k, s, c }) => {
      assert.equal(k.count(s), 1);
      assert.equal(k.offered(c), false);
      assert.ok(!c._message?.error);
    }));
}

/** A card with one open attack, and a dose picked. */
async function doseCard(fn, server = {}) {
  await clocked(async (advance) => {
    const s = logServer(server);
    s.add("open");
    const c = await put32(s);
    pickMed(c);
    await fn({ s, c, advance });
    assert.deepEqual(c._unsure, [], "nothing left in doubt");
    c._person = null;
    detach(c);
  });
}
const HOURS = 3600e3;
const doseTimes = (s) => s.entries[0].medications.map((m) => m.time);

test("each tap has a new ID, and only a resend uses it again", () => doseCard(async ({ s, c, advance }) => {
  s.cut = { how: "before" };
  tap(c, "medication");
  await advance(10_000);
  pickMed(c);
  tap(c, "medication");
  await advance(10_000);
  const ids = s.sent.map(([, data]) => data.request_id);
  assert.equal(ids.length, 3);
  assert.equal(ids[0], ids[1]);
  assert.notEqual(ids[1], ids[2]);
  assert.match(ids[0], /^[0-9a-f]{32}$/);
  assert.equal(doses(s), 2);
}));

test("the answer came just before the card was replaced: the new card says logged too, for as long as usual", () => doseCard(async ({ s, c, advance }) => {
  tap(c, "medication");
  await advance(500);
  assert.equal(c._message.text, "✓ Saved. Fakeprofen logged.");
  detach(c);
  const next = await put32(s);
  assert.equal(next._message.text, "✓ Saved. Fakeprofen logged.");
  assert.equal(next._message.reveal, false);
  await advance(120_000);
  assert.ok(!next._message || next._message.main, "closed like any other");
  next._person = null;
  detach(next);
}));

test("a dose sent again keeps the time of the tap", () => doseCard(async ({ s, c, advance }) => {
  const tapped = Date.now();
  s.down = true;
  tap(c, "medication");
  await advance(90_000);
  assert.equal(doses(s), 0);
  s.down = false;
  await advance(10_000);
  assert.ok(Math.abs(Date.parse(doseTimes(s)[0]) - tapped) <= 1000, doseTimes(s)[0]);
  assert.equal(c._message.text, "✓ Saved. Fakeprofen logged.");
}));

test("until it's known, it's never called logged, and the buttons are back within 15 seconds", () => doseCard(async ({ s, c, advance }) => {
  s.stalled = true; // open, but nothing is answered
  tap(c, "medication");
  for (let t = 0; t < 14; t += 1) {
    await advance(1000);
    assert.ok(!/logged/.test(c._message?.text || ""));
  }
  assert.equal(c._busy, false);
  assert.match(c._renderUnsure(), /Not sure yet whether Fakeprofen \(.*\) was saved\. Checking/);
  assert.match(c._message.text, /Not sure yet whether that was saved\. See the top/);
  assert.equal(c._message.anchor, '[data-action="medication"]', "next to the button that was tapped");
  assert.equal(c._message.reveal, false, "the page doesn't move by itself");
  // Something else can be done meanwhile; it goes after the first.
  tap(c, "aura-ended");
  await advance(14_000);
  assert.equal(c._busy, false);
  s.stalled = false;
  await advance(20_000);
  assert.equal(doses(s), 1);
  assert.ok(s.entries[0].aura_end);
  assert.deepEqual(s.applied, ["add_dose", "aura_ended"]);
  assert.equal(c._med.choice, "");
  assert.equal(c._renderUnsure(), "");
}));

test("an unconfirmed dose, then the same medication 4 hours later: the new one is asked about, and both are right", () => doseCard(async ({ s, c, advance }) => {
  s.cut = { how: "before" };
  tap(c, "medication");
  await settle31();
  const down = Object.getOwnPropertyDescriptor(s, "down");
  Object.defineProperty(s, "down", { configurable: true, get: () => true, set() {} });
  await advance(4 * HOURS);
  Object.defineProperty(s, "down", { ...down, value: false });
  assert.match(c._renderUnsure(), /Couldn't confirm that Fakeprofen .* won't be added twice.*Try again.*Dismiss/s);
  assert.equal(doses(s), 0, "not sent blindly after a long time");
  tap(c, "medication");
  await advance(1000);
  assert.equal(c._dialog.title, "Save another one?");
  assert.equal(doses(s), 0);
  tap(c, "dialog-confirm");
  await advance(1000);
  assert.equal(doses(s), 1, "the new dose is stored");
  assert.equal(c._message.text, "✓ Saved. Fakeprofen logged.");
  const id = c._unsure[0].id;
  tap(c, "unsure-again", { id });
  await advance(2000);
  assert.equal(doses(s), 2, "and the old one, when asked for");
  const [later, first] = doseTimes(s).map(Date.parse);
  assert.ok(Math.abs(later - first - 4 * HOURS) < 5000, "each at its own time");
}));

test("Try again for one that had arrived doesn't add another; Dismiss sends nothing", () => clocked(async (advance) => {
  for (const [how, action] of [["after", "unsure-again"], ["after", "unsure-dismiss"], ["before", "unsure-dismiss"]]) {
    const s = logServer();
    s.add("open");
    const c = await put32(s);
    pickMed(c);
    s.cut = { how };
    tap(c, "medication");
    await settle31();
    s.stalled = true;
    await advance(240_000);
    s.stalled = false;
    const sent = s.sent.length;
    tap(c, action, { id: c._unsure[0].id });
    await advance(10_000);
    assert.equal(doses(s), how === "after" ? 1 : 0);
    if (action === "unsure-dismiss") {
      assert.equal(s.sent.length, sent);
      assert.ok(!c._message, "nothing claimed");
    }
    // The next dose is a new one, stored without a question.
    pickMed(c);
    tap(c, "medication");
    await advance(1000);
    assert.equal(c._dialog, null);
    assert.equal(doses(s), how === "after" ? 2 : 1);
    assert.deepEqual(c._unsure, []);
    c._person = null;
    detach(c);
  }
}));

test("an identical dose from another device isn't taken for this one", () => doseCard(async ({ s, c, advance }) => {
  s.cut = { how: "before" };
  tap(c, "medication");
  setTimeout(() => s.apply("medication", { name: "Fakeprofen" }), 1000);
  await advance(20_000);
  assert.equal(doses(s), 2, "theirs and mine");
  assert.ok(c.said.includes("✓ Saved. Fakeprofen logged."));
}));

test("the first try arriving after the second changes nothing", () => doseCard(async ({ s, c, advance }) => {
  s.cut = { how: "arrives late", ms: 40_000 };
  tap(c, "medication");
  await advance(20_000);
  assert.equal(doses(s), 1);
  assert.ok(c.said.includes("✓ Saved. Fakeprofen logged."));
  await advance(60_000);
  assert.equal(doses(s), 1);
}));

test("the attack was deleted and another started meanwhile: nothing goes to the new one, and it says so", () => clocked(async (advance) => {
  for (const [kind, count] of [["delete this log", (s) => s.entries.length], ["dose", (s) => 1 + doses(s)], ["check-in", (s) => 1 + s.entries[0].checkins.length]]) {
    const s = logServer();
    s.add("open");
    const c = await put32(s);
    await SAVES32[kind].begin?.(c, s);
    s.cut = { how: "before" };
    SAVES32[kind].act(c);
    await settle31();
    s.entries = [];
    const other = s.add("open");
    await advance(30_000);
    assert.equal(count(s), 1, kind);
    assert.equal(s.entries[0], other);
    assert.match(c._message.text, /(closed or )?deleted .*so this wasn't saved/);
    assert.equal(c._message.error, true);
    assert.deepEqual(c._unsure, []);
    c._person = null;
    detach(c);
  }
}));

test("across a full restart: cards built again, the integration not there yet, and it's still saved once", () => clocked(async (advance) => {
  for (const how of ["before", "after"]) {
    const s = logServer();
    s.add("open");
    let c = await put32(s);
    pickMed(c);
    s.cut = { how };
    tap(c, "medication");
    await settle31();
    s.down = true;
    for (let i = 0; i < 3; i += 1) {
      detach(c);
      c = await put32(s);
      assert.equal(c._busy, true);
      await advance(1000);
    }
    s.down = false;
    const { apply } = s;
    for (const error of [{ code: "not_found", message: "Action not found." }, { code: "service_validation_error", translation_key: "not_loaded", message: "not loaded" }]) {
      s.apply = () => { throw error; };
      await advance(2500);
      assert.ok(!c._message?.error, "not taken for a refusal");
    }
    s.apply = apply;
    await advance(20_000);
    assert.equal(doses(s), 1);
    assert.equal(c._med.choice, "");
    assert.equal(c._busy, false);
    assert.deepEqual(c.said.filter(Boolean), ["✓ Saved. Fakeprofen logged."]);
    c._person = null;
    detach(c);
  }
}));

test("an unconfirmed dose is still shown after leaving the dashboard and coming back", () => doseCard(async ({ s, c, advance }) => {
  s.stalled = true;
  tap(c, "medication");
  await advance(14_000);
  detach(c);
  await advance(60_000);
  s.stalled = false;
  s.down = true;
  const later = await put32(s);
  assert.match(later._renderUnsure(), /Fakeprofen/);
  s.down = false;
  await advance(20_000);
  assert.equal(doses(s), 1);
  later._person = null;
  detach(later);
}));

test("a change that can't be sent for minutes: says it isn't saved, and doesn't show it as if it were", () => clocked(async (advance) => {
  const s = logServer();
  s.add("open", { fields: { headache_severity: 3 } });
  const c = await put32(s);
  s.down = true;
  c._setField("o", "headache_severity", 8);
  await advance(200_000);
  assert.equal(c._openEntry.fields.headache_severity, 3);
  assert.match(c._message.text, /that change isn't saved/);
  s.down = false;
  await advance(60_000);
  assert.equal(s.entries[0].fields.headache_severity, 3, "not sent later by itself");
  assert.deepEqual(c._unsure, []);
  c._person = null;
  detach(c);
}));

test("typed text that couldn't be saved is back in its box", () => clocked(async (advance) => {
  const s = logServer();
  s.add("open");
  const c = await put32(s);
  type(c, "o", "notes", "half a note");
  s.stalled = true;
  c._saveTyped("o", "notes");
  await advance(14_000);
  c._saveTyped("o", "notes"); // leaving the box again: shown as saved, so nothing to do
  await advance(200_000);
  assert.equal(c._typing["o-notes"], "half a note");
  s.stalled = false;
  c._saveTyped("o", "notes");
  await advance(5000);
  assert.equal(s.entries[0].fields.notes, "half a note");
  assert.deepEqual(c._typing, {});
  assert.deepEqual(c._unsure, []);
  c._person = null;
  detach(c);
}));

test("a newer change is never overtaken by an older one that's sent again", () => clocked(async (advance) => {
  const s = logServer();
  s.add("open");
  const c = await put32(s);
  s.stalled = true;
  c._setField("o", "headache_severity", 4);
  await advance(14_000);
  c._setField("o", "headache_severity", 7);
  await advance(3000);
  s.stalled = false;
  await advance(30_000);
  assert.equal(s.entries[0].fields.headache_severity, 7);
  assert.deepEqual(s.applied, ["update", "update"]);
  c._person = null;
  detach(c);
}));

test("something picked while the last dose is being checked isn't cleared", () =>
  cutSave("dose", "after", { wait: 0 }, async ({ s, c, advance }) => {
    c._med.choice = "Otherol";
    await advance(20_000);
    assert.equal(doses(s), 1);
    assert.equal(c._med.choice, "Otherol");
  }));

test("a second dose taken on purpose needs no question", () => doseCard(async ({ s, c, advance }) => {
  for (const n of [1, 2]) {
    pickMed(c);
    tap(c, "medication");
    await advance(1000);
    assert.equal(doses(s), n);
    assert.equal(c._dialog, null);
  }
}));

test("an integration without IDs: not reachable when tapped is certain, so the pick stays", () => doseCard(async ({ s, c, advance }) => {
  s.down = true;
  tap(c, "medication");
  await advance(1000);
  assert.match(c._message.text, /this isn't saved/);
  assert.equal(c._med.choice, "Fakeprofen");
  assert.deepEqual(s.sent, []);
}, { ids: false }));

test("an integration without IDs, a stalled connection: the buttons are back within 15 seconds, nothing is called logged", () => doseCard(async ({ s, c, advance }) => {
  s.stalled = true;
  tap(c, "medication");
  await advance(15_000);
  assert.equal(c._busy, false);
  assert.match(c._message.text, /Not sure that was saved/);
  assert.equal(c._med.choice, "");
  await advance(60_000);
  assert.equal(s.sent.length, 1, "sent once");
}, { ids: false }));

test("the integration is updated or rolled back while the card is open", () => doseCard(async ({ s, c, advance }) => {
  s.ids = false; // the card still thinks it takes IDs
  tap(c, "medication");
  await advance(1000);
  assert.equal(doses(s), 0);
  assert.equal(c._message.error, true);
  assert.equal(c._med.choice, "Fakeprofen");
  await c._refreshPerson(); // as after a reconnect
  tap(c, "medication");
  await advance(1000);
  assert.equal(doses(s), 1);
}));

test("IDs aren't stored or shown", () => {
  assert.ok(!/localStorage|sessionStorage|indexedDB|console\.log/.test(SOURCE));
  assert.ok(!/randomUUID\(/.test(SOURCE), "needs https, which many homes don't have");
});

/* --- Lists built from the copy on the screen --- */

const names34 = (e) => e.medications.map((m) => m.name);
/** Two attacks not concluded, with the older one's Finish screen open. */
async function olderCard(ids, fn) {
  await clocked(async (advance) => {
    const s = logServer({ ids });
    s.meds.push("Madeupan");
    const older = s.add("saved", { onset: "2026-12-19T20:00:00.000Z", medications: [{ name: "Oldopan", time: "2026-12-19T21:00:00.000Z" }] });
    const newer = s.add("saved");
    const c = await put32(s);
    c._openFinish(older.entry_id);
    await settle31();
    const take = (name) => { c._med.choice = name; tap(c, "medication"); };
    await fn({ s, c, advance, older, newer, take });
    assert.deepEqual(names34(newer), [], "nothing on the newer one");
    assert.deepEqual(c._unsure, []);
    c._person = null;
    detach(c);
  });
}

for (const [ids, what] of [[2, "b18"], [true, "b17"], [false, "b16 or before"]]) {
  test(`older attack, integration ${what}: two doses, the second before the screen has loaded again: both stored`, () => olderCard(ids, async ({ s, c, advance, older, take }) => {
    s.slow = 2500;
    const stale = structuredClone(older);
    for (const name of ["Fakeprofen", "Madeupan"]) {
      take(name);
      for (let i = 0; i < 100 && c._busy; i += 1) await advance(100);
      assert.equal(c._message.text, `✓ Saved. ${name} logged.`);
      c._finish.entry = structuredClone(stale); // not loaded again yet
    }
    assert.deepEqual(names34(older), ["Oldopan", "Fakeprofen", "Madeupan"]);
    await advance(10_000);
  }));

  test(`older attack, integration ${what}: a dose from another device that this one hasn't seen is kept`, () => olderCard(ids, async ({ s, c, advance, older, take }) => {
    s.apply("edit_entry", { entry_id: older.entry_id, medications: [...older.medications, { name: "Theirs", time: "2026-12-20T09:00:00.000Z" }] });
    take("Fakeprofen");
    await advance(1000);
    assert.equal(c._message.text, "✓ Saved. Fakeprofen logged.");
    assert.deepEqual(names34(older), ["Oldopan", "Theirs", "Fakeprofen"]);
  }));

  test(`older attack, integration ${what}: a dose with no answer, then another`, () => olderCard(ids, async ({ s, c, advance, older, take }) => {
    for (const [how, all] of [["after", ["Oldopan", "Fakeprofen", "Madeupan"]], ["before", ids === 2 ? ["Oldopan", "Fakeprofen", "Madeupan"] : ["Oldopan", "Madeupan"]]]) {
      older.medications = older.medications.slice(0, 1);
      c.said = [];
      s.cut = { how, only: ids === 2 ? "add_dose" : "edit_entry" };
      take("Fakeprofen");
      await advance(5000);
      if (ids !== 2) assert.ok(!c.said.includes("✓ Saved. Fakeprofen logged.") && c.said.some((text) => /^Not sure that was saved/.test(text)));
      take("Madeupan");
      await advance(20_000);
      assert.deepEqual(names34(older), all, how);
    }
  }));

  test(`symptoms, integration ${what}: ticking one keeps what another device ticked`, () => clocked(async (advance) => {
    const s = logServer({ ids });
    const e = s.add("open", { fields: { symptoms: ["nausea"] } });
    const c = await put32(s);
    s.apply("update", { symptoms: ["nausea", "sound"] });
    c._setField("o", "symptoms", ["nausea", "light"]);
    await advance(1000);
    assert.deepEqual([...e.fields.symptoms].sort(), ["light", "nausea", "sound"]);
    s.apply("update", { symptoms: ["nausea", "light"] });
    c._openEntry.fields.symptoms = ["nausea"]; // the screen is behind
    c._setField("o", "symptoms", null); // unticked the last one it shows
    await advance(1000);
    assert.deepEqual(e.fields.symptoms, ["light"]);
    c._setField("o", "symptoms", null);
    await advance(1000);
    assert.equal(e.fields.symptoms, undefined);
    c._person = null;
    detach(c);
  }));
}

test("symptoms: one with no answer yet, then another: both", () => doseCard(async ({ s, c, advance }) => {
  s.cut = { how: "before" };
  c._setField("o", "symptoms", ["nausea"]);
  await settle31();
  c._busy = false; // the buttons are back
  c._openEntry.fields = {}; // and the screen was loaded again without it
  c._setField("o", "symptoms", ["light"]);
  await advance(20_000);
  assert.deepEqual(s.entries[0].fields.symptoms, ["nausea", "light"]);
}));

test("symptoms: sent again after another device's change, it's applied once and both stay", () => clocked(async (advance) => {
  for (const how of ["before", "after"]) {
    const s = logServer();
    s.add("open");
    const c = await put32(s);
    s.cut = { how };
    c._setField("o", "symptoms", ["nausea"]);
    await settle31();
    const now = s.entries[0].fields.symptoms || [];
    s.apply("update", { symptoms: [...now, "sound"] });
    await advance(20_000);
    assert.deepEqual([...s.entries[0].fields.symptoms].sort(), ["nausea", "sound"], how);
    assert.ok(!c._message?.error);
    assert.deepEqual(c._unsure, []);
    c._person = null;
    detach(c);
  }
}));

test("History: a dose from another device just as Save changes is sent is asked about, not dropped; and again if it changes again", () => clocked(async (advance) => {
  const s = logServer();
  const e = s.add("saved", { concluded_at: "x" });
  const c = await put32(s);
  await openHistory(c);
  const other = (name) => s.apply("add_dose", { entry_id: e.entry_id, name });
  c._history.draft.medications = [{ name: "Mine", time: "2026-12-20T11:30:00.000Z" }];
  s.looked = () => { s.looked = null; other("Theirs"); }; // after the check, before the save
  tap(c, "save-changes");
  await advance(1000);
  assert.deepEqual(names34(e), ["Theirs"]);
  assert.equal(c._dialog.title, "Replace newer changes?");
  other("Another"); // while the question is open
  tap(c, "dialog-confirm");
  await advance(1000);
  assert.deepEqual(names34(e), ["Theirs", "Another"]);
  assert.equal(c._dialog.title, "Replace newer changes?");
  tap(c, "dialog-confirm");
  await advance(1000);
  assert.deepEqual(names34(e), ["Mine"]);
  assert.equal(c._message.text, "✓ Saved. Your changes are in the log.");
  c._person = null;
  detach(c);
}));

test("a phone whose clock is behind still shows the attack in progress", () => doseCard(async ({ s, c }) => {
  s.entries[0].status = "saved";
  c.hass = { ...c._hass, states: s.states() };
  for (const [ahead, shown] of [[30, true], [240, true], [900, false]]) {
    c._unfinished = { ...s.entries[0], onset: new Date(Date.now() + ahead * 1000).toISOString() };
    assert.equal(Boolean(c._unfinishedNow), shown, `${ahead} s`);
  }
}));

/* --- A list in use is never replaced --- */

// A small page: enough to parse the card's own HTML and follow one element.
const VOID35 = new Set(["INPUT", "BR", "HR", "IMG"]);
const text35 = (s) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, "&");
class El35 {
  constructor(tag, attrs = {}) { Object.assign(this, { tagName: tag.toUpperCase(), attrs, childNodes: [], parentNode: null, style: {}, offsetHeight: 0 }); }
  get id() { return this.attrs.id || ""; }
  get dataset() { return Object.fromEntries(Object.entries(this.attrs).filter(([k]) => k.startsWith("data-")).map(([k, v]) => [k.slice(5), v])); }
  get parentElement() { return this.parentNode; }
  get root() { return this.parentNode ? this.parentNode.root : this; }
  get content() { return (this.inside ||= new El35("#fragment")); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  hasAttribute(k) { return k in this.attrs; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  get disabled() { return "disabled" in this.attrs; }
  set disabled(on) { if (on) this.attrs.disabled = ""; else delete this.attrs.disabled; }
  get textContent() { return this.childNodes.map((n) => (typeof n.text === "string" ? n.text : n.textContent)).join(""); }
  set textContent(t) { this.childNodes = [{ text: String(t), parentNode: this, remove: El35.prototype.remove }]; }
  get options() { return this.all().filter((n) => n.tagName === "OPTION"); }
  get value() { return this.val ?? (this.tagName === "SELECT" ? (this.options.find((o) => o.hasAttribute("selected")) || this.options[0])?.attrs.value : this.attrs.value) ?? ""; }
  set value(v) { this.val = v; }
  all() { return this.childNodes.flatMap((n) => (n.tagName ? [n, ...n.all()] : [])); }
  contains(n) { for (let at = n; at; at = at.parentNode) if (at === this) return true; return false; }
  is(sel) {
    return sel.split(",").some((one) => {
      const [last, up] = one.trim().split(/\s*>\s*/).reverse();
      return [...last.matchAll(/^[\w-]+|#[\w-]+|\.[\w-]+|\[[^\]]+\]/g)].every(([p]) => {
        if (p[0] === "#") return this.id === p.slice(1);
        if (p[0] === ".") return (this.attrs.class || "").split(/\s+/).includes(p.slice(1));
        if (p[0] === "[") { const [, k, v] = p.match(/^\[([\w-]+)(?:="(.*)")?\]$/); return v === undefined ? k in this.attrs : this.attrs[k] === v; }
        return this.tagName === p.toUpperCase();
      }) && (!up || this.parentNode?.is(up));
    });
  }
  closest(sel) { for (let at = this; at?.is; at = at.parentNode) if (at.is(sel)) return at; return null; }
  querySelectorAll(sel) { return this.all().filter((n) => n.is(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  getElementById(id) { return this.all().find((n) => n.id === id) || null; }
  put(nodes, at) { for (const n of nodes) { if (n.parentNode) n.remove(); n.parentNode = this; } this.childNodes.splice(at(), 0, ...nodes); }
  remove() { const kids = this.parentNode?.childNodes; if (kids) kids.splice(kids.indexOf(this), 1); this.parentNode = null; }
  before(...nodes) { const p = this.parentNode; p.put(nodes, () => p.childNodes.indexOf(this)); }
  after(...nodes) { const p = this.parentNode; p.put(nodes, () => p.childNodes.indexOf(this) + 1); }
  set innerHTML(html) {
    if (this.tagName === "TEMPLATE") { this.content.innerHTML = html; return; }
    for (const n of this.childNodes) n.parentNode = null;
    this.childNodes = [];
    let at = this;
    for (const [all, end, tag, attrs] of html.matchAll(/<\/([\w-]+)>|<([\w-]+)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*>|[^<]+/g)) {
      if (end) { assert.equal(at.tagName, end.toUpperCase(), "tags match"); at = at.parentNode; continue; }
      if (!tag) { at.childNodes.push({ text: text35(all), parentNode: at, remove: El35.prototype.remove }); continue; }
      const el = new El35(tag, Object.fromEntries([...attrs.matchAll(/([\w-]+)(?:="([^"]*)")?/g)].map(([, k, v = ""]) => [k, text35(v)])));
      el.parentNode = at;
      at.childNodes.push(el);
      if (!VOID35.has(el.tagName)) at = el;
    }
    assert.equal(at, this, "every tag is closed");
  }
  insertAdjacentHTML(where, html) {
    const t = new El35("div"); t.innerHTML = html;
    const kids = [...t.childNodes];
    if (where === "afterend") this.after(...kids);
    else this.put(kids, () => (where === "afterbegin" ? 0 : this.childNodes.length));
  }
  replaceChildren(...nodes) { for (const n of [...this.childNodes]) n.remove(); this.put(nodes, () => 0); }
  get activeElement() { return this.active && this.contains(this.active) ? this.active : null; }
  focus() { this.root.focused.push(this.id || this.tagName); this.root.active = this; }
  addEventListener() {}
  removeEventListener() {}
}

/** A card with an open attack that really draws, on a phone or a computer. */
async function drawn35(fn, { touch = true, seed = (s) => s.add("open") } = {}) {
  const { matchMedia } = globalThis;
  globalThis.matchMedia = (q) => ({ matches: touch && q === "(pointer: coarse)" });
  try {
    await clocked(async (advance) => {
      document.createElement = (tag) => new El35(tag);
      const s = logServer();
      s.meds.push("Madeupan");
      seed(s);
      const { hass } = s;
      s.hass = () => ({
        ...hass(), devices: { alex: { name: "Alex" } },
        entities: { [ALEX32]: { entity_id: ALEX32, platform: "migraine_barometer", device_id: "alex", translation_key: "attack_in_progress" } },
      });
      const c = await put32(s);
      const root = Object.assign(new El35("#root"), { focused: [] });
      c.shadowRoot = root;
      delete c._render;
      c._render();
      const $ = (id) => root.getElementById(id);
      const button = (action) => root.querySelector(`[data-action="${action}"]`);
      /** Tap a list: its picker opens. */
      const open = (id) => {
        const el = $(id);
        c._onPointer({ type: "pointerdown", target: el });
        c._onPointer({ type: "pointerup", target: el });
        root.active = el;
        c._onFocusIn({ target: el });
        c._onClick({ target: el });
        return el;
      };
      const choose = (el, value) => { el.value = value; c._onChange({ target: el }); };
      const press = (action) => { const el = button(action); c._onPointer({ type: "pointerdown", target: el }); c._onClick({ target: el }); };
      const leave = (el) => { if (root.active === el) root.active = null; c._onFocusOut({ target: el }); };
      await fn({ s, c, root, $, button, open, choose, press, leave, advance });
      c._person = null;
      detach(c);
    });
  } finally {
    globalThis.matchMedia = matchMedia;
  }
}

for (const touch of [true, false]) {
  const on = touch ? "phone" : "computer";
  test(`choosing a medication keeps the same list, and Took medication is on at once (${on})`, () => drawn35(async ({ s, root, $, button, open, choose, press, advance }) => {
    const el = open("med-choice");
    assert.equal(button("medication").disabled, true);
    choose(el, "Madeupan");
    assert.equal($("med-choice"), el, "the same list");
    assert.equal(button("medication").disabled, false);
    assert.deepEqual(root.focused, [], "and nothing was given the focus");
    choose(el, "");
    assert.equal(button("medication").disabled, true);
    choose(el, "Madeupan");
    press("medication");
    await advance(1000);
    assert.deepEqual(s.entries[0].medications.map((m) => m.name), ["Madeupan"]);
    assert.equal($("med-choice").value, "", "ready for the next one");
    assert.match(root.textContent, /Madeupan logged\./);
    if (touch) assert.ok(!root.focused.includes("med-choice"), "a list given the focus on a phone opens again");
  }, { touch }));

  test(`Another medication… shows its name box, ready to type, and it goes again (${on})`, () => drawn35(async ({ root, $, open, choose }) => {
    const el = open("med-choice");
    choose(el, "__other__");
    assert.equal($("med-choice"), el);
    assert.equal(root.activeElement, $("med-other"));
    assert.ok($("med-remember"));
    assert.deepEqual(root.focused, ["med-other"]);
    choose(open("med-choice"), "Fakeprofen");
    assert.equal($("med-other"), null);
    assert.equal($("med-remember"), null);
    assert.equal($("med-choice"), el);
  }, { touch }));
}

test("picking another attack in History keeps the same list, and shows that attack", () => drawn35(async ({ s, root, $, open, choose, press, advance }) => {
  press("history");
  await advance(500);
  const el = open("pick");
  const other = s.entries.find((e) => e.entry_id !== el.value && e.status === "saved");
  root.focused.length = 0;
  choose(el, other.entry_id);
  assert.equal($("pick"), el);
  await advance(500);
  assert.equal($("pick"), el, "also once it has loaded");
  assert.equal($("h-notes").textContent, other.fields.notes);
  assert.deepEqual(root.focused, []);
}, { seed: (s) => { for (const n of ["one", "two"]) s.add("saved", { concluded_at: "x", onset: `2026-12-1${n.length}T0${n === "one" ? 1 : 2}:00:00.000Z`, fields: { notes: `note ${n}` } }); } }));

test("while a list is open, redraws go around it: a new state, a finished save, an error, a question", () => drawn35(async ({ s, c, root, $, button, open, advance }) => {
  const el = open("med-choice");
  s.apply("medication", { name: "Theirs" }); // from another device
  c._openEntry = structuredClone(s.entries[0]);
  c._render();
  assert.match(root.textContent, /Theirs/);
  assert.equal($("med-choice"), el);
  // A save from before it was opened.
  c._run(async () => {}, "Notes saved.");
  assert.equal($("med-choice"), el);
  await advance(100);
  assert.match(root.textContent, /Notes saved\./, "its result shows at once");
  assert.equal($("med-choice").getAttribute("aria-disabled"), null);
  c._run(async () => { throw new Error("nope"); }, "x");
  await advance(100);
  assert.equal(root.querySelectorAll(".message").length, 1);
  assert.ok(root.querySelector(".message.error"));
  c._ask({ title: "Really?", text: "Sure?", confirm: "Yes", run() {} });
  assert.ok(root.querySelector("dialog"));
  c._cancelDialog();
  c._onTick();
  assert.equal($("med-choice"), el, "still the same one after all of that");
  assert.deepEqual(root.focused.filter((id) => id === "med-choice"), []);
  assert.ok(button("medication"));
}));

test("new options wait until the list is left", () => drawn35(async ({ c, $, open, leave, advance }) => {
  const el = open("med-choice");
  c._person = { ...c._person, medications: ["Fakeprofen", "Madeupan", "Newopan"] };
  c._render();
  assert.equal($("med-choice"), el);
  assert.ok(!el.options.some((o) => o.attrs.value === "Newopan"));
  leave(el);
  await advance(10);
  assert.ok($("med-choice").options.some((o) => o.attrs.value === "Newopan"));
}));

/* History's list and the attack under it always match. */
const three = { seed: (s) => { for (const n of [1, 2, 3]) s.add("saved", { concluded_at: "x", onset: `2026-12-1${n}T01:00:00.000Z`, fields: { notes: `note ${n}` } }); } };
const inList = (el) => el.options.map((o) => o.attrs.value);

for (const [what, at] of [["the newest", 2], ["an older one", 0]]) {
  test(`the picked attack (${what}) is deleted elsewhere while its list has focus: both move to the newest`, () => drawn35(async ({ s, c, root, $, open, choose, press, leave, advance }) => {
    press("history");
    await advance(500);
    const el = open("pick");
    const gone = s.entries[at];
    choose(el, gone.entry_id);
    await advance(500);
    assert.equal($("h-notes").textContent, gone.fields.notes);
    s.entries.splice(at, 1); // on another device
    c._loadHistory();
    let checks = 0;
    for (let i = 0; i < 20; i += 1) {
      await advance(i ? 50 : 0);
      c._render();
      const shown = s.entries.concat(gone).find((e) => e.fields.notes === $("h-notes")?.textContent);
      if (shown) { assert.equal(el.value, shown.entry_id, "never another attack's details"); checks += 1; }
    }
    assert.ok(checks);
    const newest = s.entries.at(-1);
    assert.equal($("pick"), el, "the same list");
    assert.equal(el.value, newest.entry_id);
    assert.equal($("h-notes").textContent, newest.fields.notes);
    assert.deepEqual(inList(el), s.entries.map((e) => e.entry_id).reverse(), "the deleted one can't be picked");
    leave(el);
    await advance(10);
    assert.equal($("pick").value, newest.entry_id);
  }, three));
}

test("the only attack is deleted elsewhere while its list has focus: nothing can be saved to another one", () => drawn35(async ({ s, c, root, $, open, press, leave, advance }) => {
  press("history");
  await advance(500);
  const el = open("pick");
  s.entries.length = 0;
  await c._loadHistory();
  await advance(100);
  leave(el);
  await advance(10);
  assert.equal($("pick"), null);
  assert.match(root.textContent, /No attacks logged yet/);
}, { seed: (s) => s.add("saved", { concluded_at: "x" }) }));

test("an attack added elsewhere doesn't move History while its list has focus", () => drawn35(async ({ s, c, $, open, press, leave, advance }) => {
  press("history");
  await advance(500);
  const el = open("pick");
  const was = s.entries.at(-1);
  assert.equal(el.value, was.entry_id);
  const added = s.add("saved", { concluded_at: "x", onset: "2026-12-14T01:00:00.000Z", fields: { notes: "added" } });
  await c._loadHistory();
  await advance(100);
  assert.deepEqual([el.value, $("h-notes").textContent], [was.entry_id, was.fields.notes]);
  assert.ok(!inList(el).includes(added.entry_id), "new options still wait");
  leave(el);
  await advance(10);
  assert.ok(inList($("pick")).includes(added.entry_id));
  assert.deepEqual([$("pick").value, $("h-notes").textContent], [was.entry_id, was.fields.notes]);
}, three));

for (const how of ["leaving it", "a tap elsewhere", "10 seconds"]) {
  test(`a screen without the open list waits for ${how}, but a message doesn't`, () => drawn35(async ({ s, c, root, $, open, press, leave, advance }) => {
    const el = open("med-choice");
    s.apply("conclude", {}); // on another device
    c._hass = s.hass();
    c._say("Not saved.", true);
    c._render();
    c._render();
    assert.equal($("med-choice"), el);
    assert.equal(root.querySelectorAll(".message").length, 1);
    assert.match(root.textContent, /Not saved\./);
    if (how === "leaving it") leave(el);
    else if (how === "a tap elsewhere") press("check-in-manual");
    else { await advance(9000); assert.equal($("med-choice"), el); }
    await advance(how === "10 seconds" ? 1100 : 10);
    assert.equal($("med-choice"), null);
  }));
}

test("a list keeps the keyboard's focus as before; on a phone a redrawn one isn't given it", async () => {
  for (const touch of [true, false]) {
    await drawn35(async ({ c, root, $ }) => {
      const el = $("med-choice");
      root.active = el; // focused, but not in use (a redraw after a tap elsewhere)
      c._picking = null;
      c._render();
      assert.notEqual($("med-choice"), el);
      assert.deepEqual(root.focused, touch ? [] : ["med-choice"]);
      // After a reconnect, too.
      root.active = null;
      root.focused.length = 0;
      c._refocus({ focus: "#med-choice", caret: null });
      assert.deepEqual(root.focused, touch ? [] : ["med-choice"]);
    }, { touch });
  }
});

test("the card's settings keep the same person list after a choice", () => {
  const editor = Object.create(card.MigraineBarometerCardEditor?.prototype || null);
  assert.ok(editor._changed, "exported for the tests");
  let builds = 0;
  const shadowRoot = { set innerHTML(_h) { builds += 1; }, getElementById: () => ({ addEventListener() {} }) };
  Object.assign(editor, { shadowRoot, _config: {}, _key: "", dispatchEvent(ev) { this.setConfig(ev.detail.config); } });
  globalThis.CustomEvent ||= class { constructor(type, o) { Object.assign(this, { type }, o); } };
  editor.hass = HASS;
  assert.equal(builds, 1);
  editor._changed({ person: "binary_sensor.jordan_attack" });
  assert.equal(builds, 1);
  editor.setConfig({ person: "binary_sensor.renamed_a" }); // changed in the YAML view
  assert.equal(builds, 2);
});

/* --- One migraine in progress per person --- */

const going36 = (s) => s.entries.filter((e) => !e.concluded_at).map((e) => e.entry_id);
/** A card on the main screen with a saved log that isn't concluded. */
async function saved36(fn, server = {}) {
  await clocked(async (advance) => {
    const s = logServer(server);
    const old = s.add("saved");
    const c = await put32(s);
    await fn({ s, c, old, advance, ask: () => tap(c, "ask-start-new"), yes: () => tap(c, "dialog-confirm") });
    assert.deepEqual(c._unsure, []);
    c._person = null;
    detach(c);
  });
}
/** What was sent, without the request's own fields. */
const sent36 = (s) => s.sent.map(([service, { request_id: _i, request_age: _a, request_updated: _u, ...data }]) => [service, data]);

test("starting while a migraine is in progress asks: the same one, a new one, or Cancel", () => saved36(async ({ s, c, old, advance, ask }) => {
  ask();
  const { title, text, cancel, alt, confirm } = c._dialog;
  assert.equal(title, "Is this a new migraine?");
  assert.match(text, /^The log that started .+ is still in progress\. New migraine concludes it, keeps it in History, and starts a new log\.$/);
  assert.deepEqual([cancel, alt.label, confirm], ["Cancel", "Same migraine", "New migraine"]);
  assert.ok(!SOURCE.includes("Start anyway"));
  tap(c, "dialog-cancel");
  await advance(100);
  assert.deepEqual([s.sent, c._view], [[], "main"]);
  ask();
  tap(c, "dialog-alt");
  await advance(100);
  assert.deepEqual(s.sent, []);
  assert.deepEqual([c._view, c._finish.id], ["finish", old.entry_id], "the log in progress");
}));

test("New migraine is one save, naming the log that was shown", () => saved36(async ({ s, c, old, advance, ask, yes }) => {
  ask();
  yes();
  await advance(500);
  assert.deepEqual(sent36(s), [["start", { request_entry: old.entry_id }]]);
  assert.equal(going36(s).length, 1);
  assert.equal(old.fields.end_time, undefined);
  assert.equal(c._isOpen, true);
}));

for (const [what, server] of [["b18", { one: false }], ["b17", { ids: true }], ["b16 or 0.1", { ids: false }]]) {
  test(`New migraine with integration ${what}: concludes, then starts`, () => saved36(async ({ s, advance, ask, yes }) => {
    ask();
    yes();
    await advance(500);
    assert.deepEqual(sent36(s).map(([service]) => service), ["conclude", "start"]);
    assert.equal(going36(s).length, 1);
    assert.equal(s.entries.length, 2);
  }, server));

  test(`New migraine with integration ${what}: says which step failed`, () => saved36(async ({ s, c, old, advance, ask, yes }) => {
    s.cut = { how: "refused", only: "conclude" };
    ask();
    yes();
    await advance(500);
    assert.deepEqual([s.entries.length, going36(s)], [1, [old.entry_id]]);
    assert.ok(!/earlier log is concluded/.test(c._message.text));
    assert.ok(c._message.error);
    s.cut = { how: "refused", only: "start" };
    ask();
    yes();
    await advance(500);
    assert.deepEqual([s.entries.length, going36(s)], [1, []]);
    assert.match(c._message.text, /^The earlier log is concluded, but the new one isn't started: .*in the future/);
    // And nobody is locked out: one more tap starts it.
    await c._refreshPerson();
    await c._loadUnfinished();
    tap(c, "start");
    await advance(500);
    assert.equal(c._isOpen, true);
  }, server));

  test(`New migraine with integration ${what}: the old one was concluded elsewhere meanwhile: starts`, () => saved36(async ({ s, c, advance, ask, yes }) => {
    ask();
    s.apply("conclude", {});
    yes();
    await advance(1000);
    assert.equal(c._isOpen, true);
    assert.equal(going36(s).length, 1);
  }, server));
}

test("no answer to the start, with an older integration: never says it isn't started", () => saved36(async ({ s, c, advance, ask, yes }) => {
  s.cut = { how: "after", only: "start" };
  ask();
  yes();
  await advance(200);
  assert.match(c._message.text, /^The earlier log is concluded\. Not sure/);
  await advance(20_000);
}, { ids: false }));

test("a migraine another device started and saved is asked about, not concluded unseen", () => clocked(async (advance) => {
  const s = logServer();
  const c = await put32(s);
  const theirs = s.add("saved"); // this card hasn't heard
  tap(c, "start");
  await advance(500);
  assert.deepEqual(going36(s), [theirs.entry_id]);
  assert.equal(s.entries.length, 1);
  assert.equal(c._dialog?.title, "Is this a new migraine?");
  assert.equal(c._message, null, "a question, not an error");
  tap(c, "dialog-confirm");
  await advance(500);
  assert.equal(s.entries.length, 2);
  assert.equal(c._isOpen, true);
  c._person = null;
  detach(c);
}));

test("the start arrives late, after another device's: still asked, never a second one", () => clocked(async (advance) => {
  const s = logServer();
  const c = await put32(s);
  s.cut = { how: "before" };
  tap(c, "start");
  s.add("saved");
  await advance(20_000);
  assert.equal(s.entries.length, 1);
  assert.equal(c._dialog?.title, "Is this a new migraine?");
  c._person = null;
  detach(c);
}));

test("two devices tap New migraine at the same moment: one new log, and the other is told", () => saved36(async ({ s, c, advance, ask, yes }) => {
  const other = await put32(s);
  ask();
  tap(other, "ask-start-new");
  yes();
  tap(other, "dialog-confirm");
  await advance(1000);
  assert.equal(s.entries.length, 2);
  assert.equal(going36(s).length, 1);
  const told = [c, other].map((x) => x._message?.text).filter(Boolean);
  assert.deepEqual(told.filter((text) => !text.startsWith("✓ Saved")), ["A log was already started, maybe on another device. It's open now."]);
  assert.ok(c._isOpen && other._isOpen);
  other._person = null;
  detach(other);
}));

test("a log that's in progress but can't be loaded: the question comes without its time, and a start is possible", () => clocked(async (advance) => {
  const s = logServer();
  const old = s.add("saved");
  const c = await put32(s);
  c._unfinished = null;
  c._checkedCurrent = null;
  c._loadFailSince = Date.now() - 61_000;
  tap(c, "start");
  assert.match(c._dialog.text, /^A log is still in progress\. /);
  assert.deepEqual(s.sent, []);
  tap(c, "dialog-confirm");
  await advance(500);
  assert.deepEqual(sent36(s), [["start", { request_entry: old.entry_id }]]);
  assert.equal(c._isOpen, true);
  c._person = null;
  detach(c);
}));

test("a dose held up while a new migraine is started lands on the old one", () => clocked(async (advance) => {
  const s = logServer();
  const old = s.add("open");
  const c = await put32(s);
  pickMed(c);
  s.cut = { how: "before" };
  tap(c, "medication");
  s.apply("save", {}); // on another device
  s.apply("start", {});
  await advance(20_000);
  assert.deepEqual(old.medications.map((m) => m.name), ["Fakeprofen"]);
  assert.deepEqual(s.entries[1].medications, []);
  assert.deepEqual(going36(s), [s.entries[1].entry_id]);
  assert.ok(c.said.includes("✓ Saved. Fakeprofen logged."));
  c._person = null;
  detach(c);
}));

test("the screen of a log that was concluded elsewhere offers no check-in: that would go to the new one", () => drawn35(async ({ s, c, $, button, press, advance }) => {
  await advance(100);
  assert.ok(button("check-in-manual"));
  s.apply("start", {});
  await c._refreshPerson();
  c._person.check_in_due = { entry_id: "e2", kind: "two_hour", due_at: new Date(Date.now() - 1000).toISOString() };
  c._render();
  assert.equal(c._view, "finish");
  assert.equal(button("check-in-manual"), null);
  assert.equal($("checkin"), null);
}, { seed: (s) => s.add("saved") }));

test("two people, each with a migraine in progress, on one dashboard: nothing crosses over", () => clocked(async (advance) => {
  const alex = logServer();
  const jordan = logServer({ person: "binary_sensor.jordan_attack_in_progress" });
  const [a, j] = [await put32(alex), await put32(jordan)];
  tap(a, "start");
  tap(j, "start");
  await advance(100);
  assert.ok(a._isOpen && j._isOpen);
  // The same dose on both, Alex's with the connection dropping.
  for (const x of [a, j]) pickMed(x);
  alex.cut = { how: "after" };
  tap(a, "medication");
  tap(j, "medication");
  await advance(200);
  assert.equal(j._message.text, "✓ Saved. Fakeprofen logged.");
  assert.deepEqual([a._unsure.length, j._unsure.length], [1, 0], "Jordan's card has nothing in doubt");
  await advance(20_000);
  answerCheckIn(j);
  tap(j, "check-in-send");
  await advance(100);
  const before = structuredClone(jordan.entries);
  const told = async () => { await a._refreshPerson(); await a._loadUnfinished(); }; // the integration tells the card
  tap(a, "conclude");
  await advance(100);
  await told();
  tap(a, "start");
  await advance(100);
  await a._call("save"); // by an automation
  await advance(100);
  await told();
  tap(a, "ask-start-new");
  assert.equal(j._dialog, null);
  tap(a, "dialog-confirm");
  await advance(100);
  assert.deepEqual(jordan.entries, before);
  assert.deepEqual(alex.entries.map((e) => [e.medications.length, e.checkins.length]), [[1, 0], [0, 0], [0, 0]]);
  assert.deepEqual([going36(alex).length, going36(jordan).length], [1, 1]);
  assert.ok(a._isOpen && j._isOpen);
  // Built again after a reconnect, each carries on from its own.
  type(a, "o", "notes", "alex's");
  a._onFocusIn({ target: { id: "o-notes", dataset: {} } });
  detach(a);
  detach(j);
  const [j2, a2] = [await put32(jordan), await put32(alex)];
  assert.deepEqual(j2._typing, {});
  await advance(5000);
  assert.deepEqual(jordan.entries, before);
  for (const x of [a2, j2]) { x._person = null; detach(x); }
}));

/* --- One attack screen, open or saved, and fixing mistakes --- */

const TWO_HOURS = 2 * HOURS;
/** A log with a dose and a severity, stored as open or as saved. */
const going37 = (status, extra = {}) => (s) =>
  s.add(status, { medications: [{ name: "Fakeprofen", time: new Date(Date.now() - 1800e3).toISOString() }], fields: { headache_severity: 6 }, ...extra });
const over37 = (extra = {}) => going37("saved", { concluded_at: "2026-12-20T11:50:00.000Z", ...extra });

test("the attack screen is the same whether the log is stored as open or saved", async () => {
  const seen = [];
  for (const status of ["open", "saved"]) {
    await drawn35(async ({ c, root, button, advance }) => {
      await advance(100);
      const text = root.querySelector("ha-card").textContent.replace(/\s+/g, " ");
      seen.push(text);
      assert.match(text, /Migraine in progress/);
      assert.match(text, /Everything saves as you go\. You can close this any time and come back\./);
      for (const action of ["medication", "aura-ended", "eased-now", "conclude", "history", "ask-start-new", "ask-delete-log"]) assert.ok(button(action), `${status}: ${action}`);
      assert.equal(button("start"), null);
      assert.equal(button("finish-done"), null, "nowhere to go back to");
      assert.equal(c._dialog, null);
    }, { seed: going37(status) });
  }
  assert.equal(seen[0], seen[1]);
});

test("medication comes first, then aura, how it's going, and the ending; a due check-in is above them all", () => drawn35(async ({ c, root, advance }) => {
  await advance(100);
  const order = () => root.querySelectorAll("h3").map((h) => h.textContent).filter((h) => ["Medication", "Aura", "How it's going", "More details", "Ending", "2-hour check-in"].includes(h));
  assert.deepEqual(order(), ["Medication", "Aura", "How it's going", "More details", "Ending"]);
  c._person.check_in_due = { kind: "two_hour", entry_id: "e1", due_at: new Date(Date.now() - 1000).toISOString() };
  c._render();
  assert.deepEqual(order(), ["2-hour check-in", "Medication", "Aura", "How it's going", "More details", "Ending"]);
  assert.equal(root.querySelector("ol"), null);
}, { seed: going37("open") }));

test("an answered question says Saved beside its name, and only once it's confirmed", () => drawn35(async ({ s, c, root, $, advance }) => {
  await advance(100);
  s.cut = { how: "before" };
  c._setField("o", "headache_severity", 8);
  await advance(1000);
  assert.equal(root.querySelector(".message.saved"), null, "no answer yet");
  await advance(10_000);
  assert.equal(s.entries[0].fields.headache_severity, 8);
  const mark = root.querySelector(".message.saved");
  assert.equal(mark.textContent, "✓ Saved");
  assert.equal(mark.parentNode, $("o-headache_severity-name"));
  assert.equal(c._message.reveal, false, "never scrolls the page back to an answered question");
  await advance(15_000);
  assert.equal(root.querySelector(".message"), null, "gone again");
  // Turned down: an error, never Saved.
  s.cut = { how: "refused" };
  c._setField("o", "headache_severity", 3);
  await advance(500);
  assert.equal(root.querySelector(".message.saved"), null);
  assert.ok(root.querySelector(".message.error"));
  assert.equal(c._openEntry.fields.headache_severity, 8);
}, { seed: going37("open") }));

test("clearing a severity says Saved too, though its Clear button is gone", () => drawn35(async ({ s, root, $, press, advance }) => {
  await advance(100);
  press("clear-field");
  await advance(500);
  assert.equal(s.entries[0].fields.headache_severity, undefined);
  assert.equal(root.querySelector(".message.saved").parentNode, $("f-headache_severity-name"));
}, { seed: going37("saved") }));

for (const status of ["open", "saved"]) {
  test(`History and back again: the ${status} log's screen, with the half-chosen medication`, () => drawn35(async ({ c, $, button, press, choose, open, leave, advance }) => {
    await advance(100);
    const list = open("med-choice");
    choose(list, "Madeupan");
    leave(list);
    press("history");
    await advance(500);
    assert.equal(c._view, "history");
    assert.match($("pick").textContent, /In progress · /, "listed too, so a wrong dose can be fixed");
    assert.match($("hm-name-0").value, /Fakeprofen/);
    press("back");
    await advance(100);
    assert.equal($("med-choice").value, "Madeupan");
    press("history");
    await advance(500);
    press("finish"); // Continue this log
    await advance(100);
    assert.ok(button("medication"));
    assert.equal(button("finish-done"), null);
  }, { seed: going37(status) }));

  test(`the ${status} log is concluded on another device: back to the main screen, and Conclude here too`, () => drawn35(async ({ s, c, root, button, press, advance }) => {
    await advance(100);
    s.apply("conclude", {});
    s.sync();
    c._onLogChanged({ changed: ["e1"], current_entry_id: null, check_in_due: null, next_check_in: null });
    await advance(500);
    assert.ok(button("start"));
    press("reopen");
    await advance(500);
    assert.ok(button("medication"));
    press("conclude");
    await advance(500);
    assert.ok(button("start"));
    assert.match(root.querySelector(".message").textContent, /^✓ Saved\. Migraine log concluded\.$/);
  }, { seed: going37(status) }));
}

test("after 72 hours a saved log's screen gives way by itself", () => drawn35(async ({ c, button, advance }) => {
  await advance(100);
  assert.ok(button("medication"));
  await advance(TWO_HOURS);
  assert.ok(button("start"));
  assert.equal(c._view, "main");
}, { seed: going37("saved", { onset: "2026-12-17T13:00:00.000Z" }) }));

test("an automation saves the log while a note is being typed: the note is kept and saved to it", () => drawn35(async ({ s, c, advance }) => {
  await advance(100);
  type(c, "o", "notes", "half a note");
  s.apply("save", {});
  s.sync();
  await advance(500);
  assert.equal(s.entries[0].fields.notes, "half a note");
  assert.deepEqual(c._typing, {});
  assert.equal(c._message.text, "✓ Saved");
}, { seed: going37("open") }));

test("the log is concluded elsewhere while a note is being typed: not saved, and it says so", () => drawn35(async ({ s, c, button, advance }) => {
  await advance(100);
  type(c, "o", "notes", "half a note");
  s.apply("conclude", {});
  s.sync();
  await advance(500);
  assert.equal(s.entries[0].fields.notes, undefined);
  assert.match(c._message.text, /the text you were typing wasn't saved/);
  assert.ok(button("start"));
}, { seed: going37("open") }));

test("the start time can be changed, and it says the weather isn't taken again", () => drawn35(async ({ s, c, root, $, press, advance }) => {
  await advance(100);
  root.querySelector('[data-step="onset"]').attrs.id = "change-start";
  c._onClick({ target: $("change-start") });
  assert.equal($("step-time").value, "2026-12-20T11:00");
  assert.match(root.textContent, /The weather recorded at the start stays as it is\. It isn't taken again for the new time\./);
  c._stepValue = "2026-12-20T10:15";
  press("step-save");
  await advance(500);
  assert.equal(s.entries[0].onset, "2026-12-20T10:15:00.000Z");
  assert.match(root.querySelector(".message").textContent, /^✓ Saved\. Start time changed\.$/);
  assert.equal($("step-time"), null);
}, { seed: going37("open") }));

for (const [status, action] of [["open", "discard"], ["saved", "delete_entry"]]) {
  test(`Delete this log asks first, then deletes the ${status} one`, () => drawn35(async ({ s, c, root, button, press, advance }) => {
    await advance(100);
    press("ask-delete-log");
    assert.equal(c._dialog.title, "Delete this log?");
    assert.match(c._dialog.text, /This can't be undone/);
    press("dialog-cancel");
    await advance(100);
    assert.equal(s.sent.length, 0);
    press("ask-delete-log");
    press("dialog-confirm");
    await advance(500);
    assert.deepEqual([s.entries.length, s.sent[0][0]], [0, action]);
    assert.ok(button("start"));
    assert.equal(root.querySelector(".message").textContent, "Log deleted.");
  }, { seed: going37(status) }));
}

test("This is a new migraine on an open log asks, concludes it and starts one, in a single save", () => drawn35(async ({ s, c, root, press, advance }) => {
  await advance(100);
  press("ask-start-new");
  assert.equal(c._dialog.title, "Is this a new migraine?");
  press("dialog-alt"); // Same migraine: it's here already
  await advance(100);
  assert.deepEqual([s.sent.length, c._view], [0, "main"]);
  press("ask-start-new");
  press("dialog-confirm");
  await advance(500);
  assert.deepEqual(sent36(s), [["start", { request_entry: "e1" }]]);
  assert.deepEqual(s.entries.map((e) => [e.status, Boolean(e.concluded_at)]), [["saved", true], ["open", false]]);
  assert.equal(root.querySelector(".message").textContent, "✓ Saved. The log has started.");
}, { seed: going37("open") }));

test("the same with an integration from before 0.3: concludes the open log first", () => drawn35(async ({ s, press, advance }) => {
  await advance(100);
  press("ask-start-new");
  press("dialog-confirm");
  await advance(500);
  assert.deepEqual(sent36(s).map(([service]) => service), ["conclude", "start"]);
  assert.deepEqual(s.entries.map((e) => e.status), ["saved", "open"]);
}, { seed: (s) => { s.reopens = false; going37("open")(s); } }));

/* --- Reopen --- */

test("Reopen is offered for the newest concluded log on the main screen and in History, and opens it", async () => {
  for (const from of ["main", "history"]) {
    await drawn35(async ({ s, c, root, $, button, press, choose, open, leave, advance }) => {
      await advance(500);
      if (from === "history") {
        press("history");
        await advance(500);
        const list = open("pick");
        choose(list, "e1"); // an older one: never
        leave(list);
        await advance(100);
        assert.equal(button("reopen"), null);
        choose(open("pick"), "e2");
        leave($("pick"));
        await advance(100);
      }
      assert.equal(button("reopen").dataset.entry, "e2");
      press("reopen");
      await advance(500);
      assert.deepEqual(sent36(s), [["reopen", { entry_id: "e2" , request_entry: "e2" }]]);
      assert.equal(s.entries[1].fields.headache_severity, 6);
      assert.equal(c._isOpen, true);
      assert.ok(button("medication"));
      assert.match(root.querySelector(".message").textContent, /^✓ Saved\. The log is open again/);
    }, { seed: (s) => { over37({ onset: "2026-12-19T10:00:00.000Z" })(s); over37()(s); } });
  }
});

test("Reopen isn't offered after 72 hours, with one in progress, or by an integration without it", async () => {
  for (const seed of [
    over37({ onset: "2026-12-17T11:00:00.000Z" }),
    (s) => { s.reopens = false; over37()(s); },
    (s) => { over37({ onset: "2026-12-19T10:00:00.000Z" })(s); going37("saved")(s); },
  ]) {
    await drawn35(async ({ s, button, press, advance }) => {
      await advance(500);
      assert.equal(button("reopen"), null);
      press("history");
      await advance(500);
      assert.equal(button("reopen"), null);
      assert.equal(s.sent.length, 0);
    }, { seed });
  }
});

test("Reopen goes away by itself 72 hours after the start", () => drawn35(async ({ button, advance }) => {
  await advance(500);
  assert.ok(button("reopen"));
  await advance(TWO_HOURS);
  assert.equal(button("reopen"), null);
}, { seed: over37({ onset: "2026-12-17T13:00:00.000Z" }) }));

/* --- Where more questions are switched on --- */

test("More details says where more questions are, only when a common group is off", () => {
  const line = (groups) => proto._moreQuestions.call({ _entities: { name: "Alex" }, _person: { groups } });
  const both = line({ common_triggers: false, symptom_detail: false, track_menstrual_cycle: false });
  assert.match(both, /Common triggers and Symptom detail/);
  assert.match(both, /An administrator does it .*the gear next to Alex > Change settings/);
  assert.ok(!/menstrual|cycle/i.test(both));
  assert.match(line({ common_triggers: true, symptom_detail: false }), /switched on: Symptom detail\./);
  assert.equal(line({ common_triggers: true, symptom_detail: true, track_menstrual_cycle: false }), "");
  assert.equal(line(undefined), "", "an integration that doesn't say");
});

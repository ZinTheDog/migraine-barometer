// Unit tests for the Forecast card. Run with: node --test
// No npm packages. All data is synthetic (made-up person "Alex", place "Home").

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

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
globalThis.CSS = { escape: (value) => String(value) };

const card = await import("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js");
const {
  MigraineBarometerForecastCard,
  MigraineBarometerForecastCardEditor,
  basisName,
  dayWord,
  forecastStrip,
  frequencyText,
  listPlaces,
  adjustedText,
  quickGauge,
  renderQuick,
  notComparedShort,
  notComparedText,
  patternText,
  patternsSection,
  reasonSentence,
  renderForecast,
  stageText,
  unavailableText,
} = card;

const NOW = new Date("2026-03-01T12:30:00Z");
const HASS = { locale: { language: "en", time_format: "24", time_zone: "server" }, config: { time_zone: "UTC" } };
const BANNED = /\b(risk|risks|likely|likelihood|chance|chances)\b|%/i;

function fall(from, to, value = -6, unit = "hPa", kind = "fall_more_than_5") {
  return {
    group: "pressure",
    kind,
    value,
    unit,
    from_day: from,
    to_day: to,
    basis: ["kimoto_2011", "katsuki_2023", "portt_2026"],
    text: "Server text about pressure.",
  };
}

function day(date, { label = "typical", reasons = [], notCompared = [], freq = undefined } = {}) {
  const text = { typical: "Typical", more_unsettled: "Notable", most_unsettled: "Very notable" };
  return {
    date,
    pressure_mean: 1010,
    pressure_change: -2,
    pressure_change_to_next: -6,
    gust_max: 42.4,
    temperature_min: 3.6,
    temperature_max: 11.2,
    temperature_mean: 7,
    score: {
      points: 1,
      label,
      label_text: text[label] || label,
      groups: [],
      groups_not_compared: notCompared,
      reasons,
      label_frequency:
        freq === undefined ? { typical: 0.62, more_unsettled: 0.23, most_unsettled: 0.05, days: 306, years: 10, groups: ["pressure"] } : freq,
    },
  };
}

function hourly(hours = 72) {
  const out = [];
  for (let i = 0; i <= hours; i += 1) {
    out.push({
      time: new Date(Date.UTC(2026, 2, 1, 12 + i)).toISOString(),
      pressure: 1012 - i * 0.2 + (i === 30 ? -3 : 0),
      gust: 10 + (i % 24),
    });
  }
  return out;
}

function reply(patch = {}) {
  return {
    scope: "person",
    name: "Alex",
    forecast_time: "2026-03-01T12:00:00+00:00",
    stale: false,
    location: "home",
    history_status: "ready",
    source: "Open-Meteo",
    units: { pressure: "hPa", speed: "km/h", temperature: "°C", air_quality: "µg/m³" },
    days: [
      day("2026-03-01", { label: "more_unsettled", reasons: [fall("2026-03-01", "2026-03-02")] }),
      day("2026-03-02", { label: "most_unsettled", reasons: [fall("2026-03-02", "2026-03-03", -11, "hPa", "fall_10_or_more")] }),
      day("2026-03-03", { notCompared: [{ group: "air_quality", why: "no_air_quality_data" }] }),
    ],
    hourly: hourly(),
    stage: { stage: "learning", attacks: 6, target: 24 },
    history: { status: "ready", years: 10, air_quality_years: 3 },
    unavailable_reason: null,
    ...patch,
  };
}

const ENTITIES = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'" };
const text = (html) =>
  html
    .replace(/<style[\s\S]*?<\/style>/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&(amp|lt|gt|quot|#39);/g, (m) => ENTITIES[m])
    .replace(/\s+/g, " ");
const render = (data, config = {}) => renderForecast(HASS, { entity: "binary_sensor.alex", ...config }, data, NOW);

/* --- What it shows -------------------------------------------------------- */

test("today's label, how often it comes up, then the reasons with their basis", () => {
  const html = render(reply());
  const t = text(html);
  const label = t.indexOf("Notable");
  const freq = t.indexOf("About 1 day in 4 this time of year ");
  const reason = t.indexOf("Air pressure is forecast to fall about 6 hPa from today to tomorrow (daily average).");
  assert.ok(label >= 0 && freq > label && reason > freq, t);
  assert.ok(!t.includes("Based on"), "no citations on the card");
  assert.match(html, /<p class="label ">Notable<\/p>/);
  assert.ok(!/points/i.test(t), "no bare points total");
  // Nothing before the reasons is a number except the frequency's.
  assert.ok(!/\d/.test(t.slice(0, freq)), "no number before the reasons");
});

test("only the top label gets the amber edge", () => {
  const top = reply();
  top.days[0].score.label = "most_unsettled";
  top.days[0].score.label_text = "Very notable";
  assert.match(render(top), /<p class="label top">Very notable<\/p>/);
  assert.match(render(reply()), /<p class="label ">/);
});

test("the header says whose forecast and where, and Away when away", () => {
  assert.match(text(render(reply())), /^ ?Migraine Barometer Alex · At home/);
  assert.match(text(render(reply({ location: "away" }))), /^ ?Migraine Barometer Alex · Away/);
  assert.match(text(render(reply({ scope: "place", name: "Home" }), { title: "Outside" })), /Outside Home /);
});

test("no reasons: the label is enough, and a footer that doesn't mention 'falls like this'", () => {
  const data = reply();
  for (const d of data.days) d.score.reasons = [];
  const t = text(render(data));
  assert.ok(!/Nothing (out|unusual)/.test(t), t);
  assert.ok(!render(data).includes('class="reasons'), "no empty line left behind");
  // With no label on the card, it's said in words, today and in each day row
  // (but not where pressure is missing).
  const off = text(render(data, { show_score: false }));
  assert.match(off, /At home Nothing unusual Tomorrow Nothing unusual .*Tuesday Nothing unusual /);
  assert.match(t, /Some studies link falls in air pressure to more headaches/);
  assert.ok(!t.includes("falls like this"));
  assert.match(text(render(reply())), /Some studies link falls like this to more headaches in some people; others, including larger diary studies, found no clear link\. This isn't a prediction\. Your own log is the best guide\./);
});

test("tomorrow and the day after: label, main reason, high and low, strongest gust", () => {
  const t = text(render(reply()));
  assert.match(t, /Tomorrow Very notable Pressure falling about 11 hPa by Tuesday High 11°C, low 4°C · gusts up to 42 km\/h/);
  assert.match(t, /Tuesday Typical Air quality not compared yet High 11°C/);
});

test("show_score: false hides labels, frequency and stage, but keeps the forecast and reasons", () => {
  const t = text(render(reply(), { show_score: false }));
  assert.ok(!t.includes("Notable"));
  assert.ok(!t.includes("Very notable"));
  assert.ok(!t.includes("About 1 day in"));
  assert.ok(!t.includes("Learning"));
  assert.match(t, /Air pressure is forecast to fall about 6 hPa/);
  assert.match(t, /Tomorrow Pressure falling about 11 hPa/);
  assert.match(t, /Forecast: Open-Meteo, 12:00\./);
});

test("reasons are built from their fields, with the server's text as a fallback", () => {
  const today = "2026-03-01";
  assert.equal(
    reasonSentence(HASS, fall("2026-03-02", "2026-03-03", -0.177, "inHg"), today),
    "Air pressure is forecast to fall about 0.18 inHg from tomorrow to Tuesday (daily average).",
  );
  assert.equal(
    reasonSentence(HASS, { kind: "unusually_cold_winter", value: -9.4, unit: "°C", day: "2026-03-01", threshold: -6 }, today),
    "Today is forecast to be unusually cold for the time of year (daily average -9°C).",
  );
  assert.equal(
    reasonSentence(HASS, { kind: "ozone_high", day: "2026-03-02", value: 60, rank: 0.95, unit: "µg/m³" }, today),
    "Ozone has been higher than usual for the time of year in the two days before tomorrow.",
  );
  assert.equal(
    reasonSentence(HASS, { kind: "nitrogen_dioxide_high", day: "2026-03-01" }, today),
    "Nitrogen dioxide was higher than usual for the time of year the day before today.",
  );
  assert.equal(reasonSentence(HASS, { kind: "something_new", text: "A new kind." }, today), "A new kind.");
  assert.equal(reasonSentence(HASS, { kind: "fall_more_than_5", text: "Fallback." }, today), "Fallback.");
  assert.equal(basisName("li_2025"), "Li 2025");
  assert.equal(basisName("de_vries_2019"), "De Vries 2019");
});

test("label frequency: one day in N, 'common' for a common label, nothing without data", () => {
  // The quick view's shorter form.
  assert.equal(frequencyText({ label: "notable", label_frequency: { notable: 0.2 } }, true), "About 1 day in 5 here");
  assert.equal(frequencyText({ label: "typical", label_frequency: { typical: 0.62 } }, true), "Common for this time of year");
  assert.equal(frequencyText({ label: "typical", label_frequency: null }, true), "");
  assert.equal(frequencyText({ label: "most_unsettled", label_frequency: { most_unsettled: 0.05 } }), "About 1 day in 20 this time of year");
  assert.equal(frequencyText({ label: "typical", label_frequency: { typical: 0.62 } }), "Common for this time of year");
  assert.equal(frequencyText({ label: "typical", label_frequency: null }), "");
  assert.equal(frequencyText({ label: "new_label", label_frequency: { typical: 0.6 } }), "");
});

test("stage line, including a stage this card doesn't know yet", () => {
  assert.equal(stageText({ stage: "learning", attacks: 6, target: 24 }, "person"), "Learning: 6 of about 24 attacks.");
  assert.match(stageText({ stage: "general", attacks: 0, target: 24 }, "person"), /^General: /);
  assert.equal(stageText({ stage: "something_else", attacks: 25, target: 24 }, "person"), "25 attacks logged so far.");
  assert.equal(stageText({ stage: "general", attacks: null, target: 24 }, "place"), "General: for this place, not for one person.");
  assert.equal(stageText(null, "person"), "");
  assert.match(text(render(reply({ stage: { stage: "brand_new", attacks: 30, target: 24 } }))), /30 attacks logged so far\./);
});

test("groups not compared say why, in words", () => {
  assert.equal(
    notComparedText([{ group: "air_quality", why: "no_air_quality_data" }, { group: "warmth", why: "away" }]),
    "Not compared today: air quality (there's no air-quality data for this day); warmth (there's no past weather for travel spots).",
  );
  assert.equal(notComparedText([{ group: "humidity", why: "mystery" }]), "", "unknown groups are ignored");
  assert.equal(notComparedText([{ group: "air_quality", why: "mystery" }]), "Not compared today: air quality (it isn't available).");
  assert.equal(notComparedText([]), "");
});

test("stale or unavailable: the reason in words, and no forecast shown", () => {
  const hass = { ...HASS, locale: { ...HASS.locale, time_zone: "server" } };
  assert.match(unavailableText(hass, { code: "online_data_off" }), /Online data is turned off/);
  assert.match(unavailableText(hass, { code: "no_data_yet" }), /No forecast yet/);
  assert.match(unavailableText(hass, { code: "too_old" }), /more than 6 hours old/);
  assert.match(unavailableText(hass, { code: "failing", since: "2026-03-01T09:05:00+00:00" }), /hasn't answered since/);
  assert.equal(unavailableText(hass, { code: "new_code" }), "Forecast not available right now.");
  const t = text(render(reply({ stale: true, days: [], hourly: [], unavailable_reason: { code: "too_old" } })));
  assert.match(t, /more than 6 hours old/);
  assert.ok(!t.includes("Tomorrow"));
});

test("history still downloading is said plainly", () => {
  assert.match(text(render(reply({ history_status: "downloading" }))), /Still downloading past weather for this place/);
  assert.ok(!text(render(reply())).includes("downloading"));
});

test("times use the user's clock and the place's days", () => {
  const twelve = { ...HASS, locale: { ...HASS.locale, time_format: "12" } };
  assert.match(text(renderForecast(twelve, {}, reply({ forecast_time: "2026-03-01T14:00:00+00:00" }), NOW)), /Forecast: Open-Meteo, 2:00\sPM\./);
  assert.equal(dayWord(HASS, "2026-03-04", "2026-03-01", true), "Wednesday");
  const tokyo = { ...HASS, config: { time_zone: "Asia/Tokyo" } };
  // 23:30 UTC on 1 March is already 2 March in Tokyo: that's "today" there.
  const late = renderForecast(tokyo, {}, reply(), new Date("2026-03-01T23:30:00Z"));
  assert.match(text(late), /^ ?Migraine Barometer Alex · At home Very notable/);
});

test("everything from the server is escaped", () => {
  const data = reply({ name: "<img src=x onerror=alert(1)>", source: "<b>x</b>" });
  data.days[0].score.label = "brand_new_label";
  data.days[0].score.label_text = "<script>bad()</script>";
  data.days[0].score.reasons = [{ kind: "new_kind", text: "<i>new</i>", basis: ["<u>x</u>"] }];
  const html = render(data);
  assert.ok(!/<img|<script|<b>|<i>|<u>/.test(html), html);
  assert.match(html, /&lt;script&gt;/);
});

test("never the words risk, likely or chance, and no percentages", () => {
  const variants = [
    reply(),
    reply({ location: "away", history_status: "downloading" }),
    reply({ stale: true, days: [], hourly: [], unavailable_reason: { code: "failing", since: "2026-03-01T09:00:00Z" } }),
    reply({ scope: "place", name: "Home", stage: { stage: "general", attacks: null, target: 24 } }),
  ];
  for (const data of variants) {
    for (const config of [{}, { show_score: false }, { hours: 48 }]) {
      const t = text(render(data, config));
      assert.ok(!BANNED.test(t), t.match(BANNED)?.[0]);
    }
  }
  const source = String(renderForecast) + String(reasonSentence) + MigraineBarometerForecastCard.toString();
  assert.ok(!/\b(risk|likely|chance)\b/i.test(source));
});

/* --- The strip ------------------------------------------------------------ */

test("the strip: pressure line, gust bars, day boundaries, min and max, and a text alternative", () => {
  const html = forecastStrip(HASS, reply(), 72, NOW);
  assert.match(html, /<svg [^>]*role="img" aria-label="Air pressure over the next 72 hours, in hPa: starts at 1,012, lowest/);
  assert.match(html, /Strongest gust 33 km\/h/);
  assert.equal((html.match(/<line class="day"/g) || []).length, 3); // midnights of 2, 3 and 4 March
  assert.equal((html.match(/<rect /g) || []).length, 73);
  assert.match(html, /<path class="pressure" d="M/);
  assert.equal((html.match(/class="ct ct-value/g) || []).length, 2);
  assert.match(html, />Today</);
  assert.ok(!/https?:/.test(html.replace('xmlns="http://www.w3.org/2000/svg"', "")));
});

test("the strip follows hours (48) and show_strip", () => {
  assert.equal((forecastStrip(HASS, reply(), 48, NOW).match(/<rect /g) || []).length, 49);
  assert.match(forecastStrip(HASS, reply(), 48, NOW), /next 48 hours/);
  assert.ok(!render(reply(), { show_strip: false }).includes("<svg"));
  assert.equal(forecastStrip(HASS, reply({ hourly: [] }), 72), "");
});

/* --- The card: states and setup --------------------------------------------- */

function fakeCard({ callWS, entities, config = { entity: "binary_sensor.alex" } }) {
  const html = [];
  const fake = Object.create(MigraineBarometerForecastCard.prototype);
  Object.assign(fake, {
    isConnected: true,
    _config: config,
    _data: null,
    _status: "loading",
    _for: null,
    _unsub: null,
    _html: "",
    _hass: {
      ...HASS,
      entities: entities ?? { "binary_sensor.alex": { platform: "migraine_barometer" } },
      callWS,
      connection: { subscribeMessage: async () => () => {} },
    },
    _render() {
      html.push(this._hass ? this._body() : "");
    },
  });
  return { fake, html };
}

test("states: loading, too old, removed, not loaded yet (retry), then the forecast", async () => {
  const realSet = globalThis.setTimeout;
  const retries = [];
  globalThis.setTimeout = (fn, ms) => retries.push(ms);
  globalThis.clearTimeout = () => {};
  try {
    const old = fakeCard({ callWS: async () => Promise.reject({ code: "unknown_command" }) });
    old.fake._hass.config = { state: "RUNNING" };
    await old.fake._reload(true);
    assert.match(text(old.html.at(-1)), /Restart Home Assistant to finish updating/);

    const removed = fakeCard({ callWS: async () => reply(), entities: {} });
    await removed.fake._reload(true);
    assert.match(text(removed.html.at(-1)), /Can't find this person or place/);

    const gone = fakeCard({ callWS: async () => Promise.reject({ code: "not_a_person" }) });
    gone.fake._hass.config = { state: "RUNNING" };
    await gone.fake._reload(true);
    assert.match(text(gone.html.at(-1)), /Can't find this person or place/);

    const starting = fakeCard({ callWS: async () => Promise.reject({ code: "not_loaded" }) });
    await starting.fake._reload(true);
    assert.match(text(starting.html[0]), /Loading the forecast/);
    assert.match(text(starting.html.at(-1)), /Trying again/);
    // old and gone are asked again quietly after 15 minutes; not loaded after 30 s.
    assert.deepEqual(retries, [900000, 900000, 30000]);

    const ok = fakeCard({ callWS: async (msg) => (msg.type === "migraine_barometer/forecast" ? reply() : null) });
    await ok.fake._reload(true);
    assert.match(text(ok.html.at(-1)), /Notable/); // quick view by default
  } finally {
    globalThis.setTimeout = realSet;
  }
});

test("after Home Assistant restarts, the card fetches and subscribes again", async () => {
  const calls = [];
  const { fake } = fakeCard({ callWS: async (msg) => (calls.push(msg.type), reply()) });
  let subs = 0;
  fake._hass.connection = { subscribeMessage: async () => (subs++, () => {}) };
  await fake._reload(true);
  await new Promise((r) => setImmediate(r));
  // What the constructor wires to the connection's "ready" event.
  assert.match(MigraineBarometerForecastCard.toString(), /this\._onReady = \(\) => this\._reload\(true\)/);
  await fake._reload(true);
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(calls, ["migraine_barometer/forecast", "migraine_barometer/forecast"]);
  assert.equal(subs, 2);
  const source = MigraineBarometerForecastCard.toString();
  assert.match(source, /addEventListener\?\.\("ready", this\._onReady\)/);
  assert.match(source, /subscribe_forecast/);
});

test("setConfig accepts 48 or 72 hours only", () => {
  const c = Object.create(MigraineBarometerForecastCard.prototype);
  Object.assign(c, { _render() {}, _reload() {} });
  c.setConfig({ entity: "binary_sensor.alex", hours: 48 });
  assert.throws(() => c.setConfig({ entity: "binary_sensor.alex", hours: 24 }), /48 or 72/);
});

test("the card picker entry and the stub config", async () => {
  const entry = window.customCards.find((x) => x.type === "migraine-barometer-forecast-card");
  assert.equal(entry.name, "Migraine Barometer Forecast");
  assert.equal(entry.description, "Weather changes ahead that studies link to migraines.");
  assert.ok(window.customCards.find((x) => x.type === "migraine-barometer-log-card"), "the Log card is still there");
  const hass = {
    callWS: async () => ({ people: [{ attack_entity: "binary_sensor.jordan_attack_in_progress" }, { attack_entity: "binary_sensor.alex_attack_in_progress" }] }),
  };
  assert.deepEqual(await MigraineBarometerForecastCard.getStubConfig(hass), { entity: "binary_sensor.jordan_attack_in_progress" });
});

const REGISTRY = {
  entities: {
    "binary_sensor.alex_attack_in_progress": { entity_id: "binary_sensor.alex_attack_in_progress", platform: "migraine_barometer", device_id: "dA", translation_key: "attack_in_progress" },
    "sensor.alex_pressure_change": { entity_id: "sensor.alex_pressure_change", platform: "migraine_barometer", device_id: "dA", translation_key: "pressure_change" },
    "sensor.home_pressure": { entity_id: "sensor.home_pressure", platform: "migraine_barometer", device_id: "dH", translation_key: "pressure" },
    "sensor.home_online_data": { entity_id: "sensor.home_online_data", platform: "migraine_barometer", device_id: "dH", translation_key: "online_data" },
    "sensor.other": { entity_id: "sensor.other", platform: "met", device_id: "dX", translation_key: "pressure" },
  },
  devices: { dA: { name: "Alex" }, dH: { name: "Home" }, dX: { name: "Weather" } },
};

test("places are the integration's devices without an Attack in progress entity", () => {
  assert.deepEqual(listPlaces(REGISTRY), [{ entity_id: "sensor.home_pressure", device_id: "dH", name: "Home" }]);
});

test("the editor offers people and places, and saves only what isn't the default", () => {
  const ed = Object.create(MigraineBarometerForecastCardEditor.prototype);
  const sent = [];
  let markup = "";
  Object.assign(ed, {
    _config: { entity: "sensor.home_pressure" },
    _hass: REGISTRY,
    _key: "",
    shadowRoot: {
      set innerHTML(v) {
        markup = v;
      },
      getElementById: () => ({ addEventListener() {} }),
    },
    dispatchEvent: (ev) => sent.push(ev.detail.config),
  });
  globalThis.CustomEvent = class {
    constructor(type, init) {
      this.type = type;
      this.detail = init.detail;
    }
  };
  ed._render();
  assert.match(markup, /<optgroup label="People"><option value="binary_sensor\.alex_attack_in_progress" >Alex<\/option><\/optgroup>/);
  assert.match(markup, /<optgroup label="Places"><option value="sensor\.home_pressure" selected>Home<\/option><\/optgroup>/);
  for (const id of ["title", "hours", "show_strip", "show_score", "show_header", "calm"]) assert.match(markup, new RegExp(`id="${id}"`));
  assert.match(markup, /placeholder="Migraine Barometer"/);
  ed._changed({ hours: 72, show_strip: true, show_score: false, calm: false, title: "" });
  assert.deepEqual(sent.at(-1), { entity: "sensor.home_pressure", show_score: false });
  // show_header: left out at its default (on), kept when off.
  ed._changed({ show_header: true });
  assert.ok(!("show_header" in sent.at(-1)));
  ed._changed({ show_header: false });
  assert.equal(sent.at(-1).show_header, false);
});

test("nothing is stored in the browser, and no outside calls", () => {
  const source = String(renderForecast) + MigraineBarometerForecastCard.toString() + MigraineBarometerForecastCardEditor.toString();
  for (const word of ["localStorage", "sessionStorage", "indexedDB", "document.cookie", "fetch(", "console.log"]) {
    assert.ok(!source.includes(word), word);
  }
});

/* --- Missing data, and the learning stage's words ------------------------------------------------------------ */

function noPressure(label = null, labelText = "Not enough data to compare") {
  const data = reply();
  for (const d of data.days) {
    d.score.reasons = [];
    d.score.label = label;
    d.score.label_text = labelText;
    d.score.groups_not_compared = [{ group: "pressure", why: "no_next_day" }];
  }
  return data;
}

test("a day without pressure never says 'Nothing unusual', with or without labels", () => {
  for (const config of [{}, { show_score: false }]) {
    const t = text(render(noPressure(), config));
    assert.ok(!t.includes("Nothing unusual"), t);
    assert.match(t, /Tomorrow (Not enough data to compare )?Air pressure not compared yet/);
    assert.match(t, /Air pressure not compared yet, so there's less to compare today\./);
    assert.match(t, /Not compared today: air pressure \(it needs the next day's forecast\)\./);
  }
});

test("'Not enough data to compare' shows as the label, with no frequency and no amber", () => {
  const html = render(noPressure());
  assert.match(html, /<p class="label ">Not enough data to compare<\/p>/);
  assert.ok(!text(html).includes("this time of year"));
  assert.ok(!/class="(row-)?label top"/.test(html));
});

test("several groups not compared are listed in a day row", () => {
  assert.equal(
    notComparedShort([{ group: "pressure" }, { group: "warmth" }, { group: "air_quality" }]),
    "Air pressure, warmth and air quality not compared yet",
  );
  assert.equal(notComparedShort([]), "");
});

test("inHg readings on the strip keep 2 decimals; hPa none", () => {
  const data = reply({ units: { pressure: "inHg", speed: "mph", temperature: "°F" } });
  data.hourly = data.hourly.map((h, i) => ({ ...h, pressure: i === 5 ? 30.0 : i === 9 ? 30.4 : 30.2 }));
  const html = forecastStrip(HASS, data, 72, NOW);
  assert.match(html, />30\.40<\/span>/);
  assert.match(html, />30\.00<\/span>/);
  assert.match(html, /lowest 30\.00 .*highest 30\.40/);
  assert.match(forecastStrip(HASS, reply(), 72, NOW), />1,012<\/span>/);
});

test("stage ready_to_learn is worded explicitly", () => {
  assert.equal(
    stageText({ stage: "ready_to_learn", attacks: 25, target: 24 }, "person"),
    "25 attacks logged. Fitting this to your own log isn't built yet.",
  );
});

/* --- Patterns from the person's log ---------------------------- */

const STAGE = (patch) => ({ stage: "general", attacks: 3, attacks_compared: 3, start_after: 6, target: 24, progress: 0.1, learning_enabled: true, strength: "subtle", ...patch });
const PATTERNS = [
  { group: "pressure", attacks_with: 2, attacks_compared: 8, usual_share: 0.125, multiplier: 1.2, direction: "more" },
  { group: "warmth", attacks_with: 0, attacks_compared: 8, usual_share: 0.06, multiplier: 0.9, direction: "less" },
  { group: "air_quality", attacks_with: 1, attacks_compared: 8, usual_share: 0.12, multiplier: 1, direction: "same" },
];

test("stage lines with pattern finding", () => {
  assert.equal(stageText(STAGE(), "person"), "General starting point. Looks for patterns after 6 attacks (3 so far).");
  assert.equal(stageText(STAGE({ attacks: 5 }), "person"), "General starting point. Looks for patterns after 6 attacks (3 compared so far, 5 logged).");
  assert.equal(stageText(STAGE({ stage: "learning", attacks: 8, attacks_compared: 8 }), "person"), "Early patterns from your 8 attacks. These can easily be luck.");
  assert.equal(stageText(STAGE({ stage: "personal", attacks: 25, attacks_compared: 25 }), "person"), "Adjusted using your 25 attacks.");
  assert.equal(stageText(STAGE({ stage: "learning", attacks: 9, attacks_compared: 8, learning_enabled: false }), "person"), "General starting point. Learning from your log is off.");
  assert.equal(stageText(STAGE({ attacks: null }), "place"), "General: for this place, not for one person.");
  assert.equal(stageText(STAGE({ stage: "ready_to_learn", attacks: 25 }), "person"), "25 attacks logged. Fitting this to your own log isn't built yet.");
  assert.equal(stageText(STAGE({ stage: "future", attacks: 30 }), "person"), "30 attacks logged so far.");
});

test("pattern lines: counts, other days and the effect, without multipliers", () => {
  assert.equal(patternText(PATTERNS[0], "subtle"), "Pressure falls: 2 of your 8 attack days, about 1 in 8 of your other days. Counts slightly more.");
  assert.equal(patternText(PATTERNS[1], "subtle"), "Unusually warm days for the time of year: 0 of your 8 attack days, about 1 in 17 of your other days. Counts slightly less.");
  assert.equal(patternText(PATTERNS[2], "subtle"), "Higher ozone or nitrogen dioxide: 1 of your 8 attack days, about 1 in 8 of your other days. No change.");
  assert.equal(patternText(PATTERNS[0], "moderate"), "Pressure falls: 2 of your 8 attack days, about 1 in 8 of your other days. Counts more.");
  assert.equal(patternText({ group: "humidity", attacks_with: 1, attacks_compared: 8, usual_share: 0, direction: "odd" }), "", "unknown groups are ignored");
  assert.match(patternText({ group: "pressure", attacks_with: 1, attacks_compared: 8, usual_share: 0, direction: "odd" }), /^Pressure falls: 1 of your 8 attack days, none of your other days\.$/);
});

test("the patterns section is collapsed, keyboard reachable, and names where to change it", () => {
  const data = reply({ stage: STAGE({ stage: "learning", attacks: 8, attacks_compared: 8 }), patterns: PATTERNS });
  const closed = patternsSection(data, false);
  assert.match(closed, /<button type="button" class="disclosure" data-action="patterns" aria-expanded="false" aria-controls="patterns-body">/);
  assert.match(closed, /<div id="patterns-body" hidden>/);
  assert.match(closed, /Change this in the Migraine Barometer integration's settings for this person\./);
  assert.match(patternsSection(data, true), /aria-expanded="true"[\s\S]*<div id="patterns-body" >/);
  assert.equal(patternsSection(reply({ patterns: null }), false), "");
  assert.equal(patternsSection(reply({ scope: "place", patterns: PATTERNS }), false), "");
  assert.match(patternsSection(reply({ patterns: [] }), false), /Nothing to show yet\./);
  assert.ok(!/1\.2|0\.9|multiplier/.test(text(closed)));
});

test("stage and patterns sit under the strip; labels off hides them", () => {
  const data = reply({ stage: STAGE({ stage: "learning", attacks: 8, attacks_compared: 8 }), patterns: PATTERNS });
  const html = renderForecast(HASS, {}, data, NOW, { patternsOpen: true });
  const t = text(html);
  assert.ok(t.indexOf("Early patterns") > t.indexOf("Bars: gusts"), "below the graph");
  assert.ok(t.indexOf("What your log shows so far") > t.indexOf("Early patterns"));
  const off = text(renderForecast(HASS, { show_score: false }, data, NOW, { patternsOpen: true }));
  assert.ok(!off.includes("Early patterns"));
  assert.ok(!off.includes("What your log shows"));
  for (const variant of [t, off]) assert.ok(!BANNED.test(variant), variant.match(BANNED)?.[0]);
});

test("an adjusted label says so, with the general label; decimals never shown", () => {
  const data = reply({ stage: STAGE({ stage: "personal", attacks: 25, attacks_compared: 25 }) });
  Object.assign(data.days[0].score, { points: 1.4, default_points: 0, default_label: "typical" });
  const t = text(render(data));
  assert.match(t, /Notable Adjusted from your log\. General label: Typical\. About 1 day in 4/);
  assert.ok(!t.includes("1.4"));
  assert.equal(adjustedText({ label: "typical", default_label: "typical" }), "");
  assert.equal(adjustedText({ label: "typical" }), "", "older replies have no default_label");
  assert.equal(adjustedText({ label: "typical", default_label: null }), "Adjusted from your log. General label: Not enough data to compare.");
  assert.ok(!text(render(data, { show_score: false })).includes("Adjusted"));
});

test("an older reply without stage details or patterns still renders", () => {
  const t = text(render(reply({ stage: { stage: "learning", attacks: 6, target: 24 } })));
  assert.match(t, /Learning: 6 of about 24 attacks\./);
  assert.ok(!t.includes("What your log shows"));
});

test("toggling the section keeps focus on its button", () => {
  const source = MigraineBarometerForecastCard.toString();
  assert.match(source, /this\._patternsOpen = !this\._patternsOpen;/);
  assert.match(source, /querySelector\('\[data-action="patterns"\]'\)\?\.focus/);
});

/* --- Quick view ------------------------------------------------- */

const quick = (data, config = {}) => renderQuick(HASS, { entity: "binary_sensor.alex", ...config }, data, NOW);
// The "counted today" dot is checked on its own; drop it from running text.
const qtext = (html) => text(html).replace(/● /g, "");

test("gauge: three segments filled to the level, short words inside, a text alternative", () => {
  const cases = [
    ["typical", "Typical", 1, "Level 1 of 3: Typical"],
    ["more_unsettled", "Notable", 2, "Level 2 of 3: Notable"],
    ["most_unsettled", "Very notable", 3, "Level 3 of 3: Very notable"],
  ];
  for (const [label, label_text, on, alt] of cases) {
    const svg = quickGauge({ label, label_text });
    assert.equal((svg.match(/class="seg on/g) || []).length, on, label);
    assert.equal((svg.match(/class="seg off"/g) || []).length, 3 - on, label);
    assert.equal((svg.match(/class="seg on top"/g) || []).length, on === 3 ? 3 : 0, "amber only at level 3");
    assert.match(svg, new RegExp(`aria-label="${alt}"`));
  }
  assert.match(quickGauge({ label: "more_unsettled", label_text: "x" }), /<tspan x="100" y="80">Notable<\/tspan><\/text>/);
  assert.match(quickGauge({ label: "most_unsettled", label_text: "x" }), /<tspan x="100" y="72">Very<\/tspan><tspan x="100" y="92">notable<\/tspan>/);
  assert.match(quickGauge({ label: "typical", label_text: "Typical" }), /<tspan x="100" y="80">Typical<\/tspan><\/text>/);
  const empty = quickGauge({ label: null, label_text: "Not enough data to compare" });
  assert.equal((empty.match(/class="seg off"/g) || []).length, 3);
  assert.match(empty, />Not enough<\/tspan><tspan [^>]*>data</);
  assert.match(empty, /aria-label="No level: Not enough data to compare"/);
  assert.ok(!/\d+ points|>\d</.test(empty));
});

test("quick view: header, gauge, short frequency, four tiles, next two days", () => {
  const t = qtext(quick(reply()));
  assert.match(t, /^ Migraine Barometer Alex · At home /);
  assert.match(t, /About 1 day in 4 here(?! at)/);
  assert.match(t, /Pressure ↓ 6 hPa falling by tomorrow/);
  assert.match(t, /Temperature 11°C \/ 4°C high \/ low/);
  assert.match(t, /Air quality Not high last two days/);
  assert.match(t, /Gusts 42 km\/h not scored/);
  assert.match(t, /Tomorrow 11°C \/ 4°C Very notable Tuesday 11°C \/ 4°C Typical/);
  for (const hidden of ["Based on", "Some studies", "Learning", "Bars: gusts"]) assert.ok(!t.includes(hidden), hidden);
  assert.match(qtext(quick(reply({ location: "away" }))), /Alex · Away/);
  assert.match(qtext(quick(reply({ scope: "place", name: "Home" }), { title: "Outside" })), /^ Outside (?!At home)/);
});

test("a tile that counted gets an outline and a dot with a text alternative; amber at level 3", () => {
  const html = quick(reply());
  assert.match(html, /<li class="tile scored ">\s*<span class="tile-name"><ha-icon icon="mdi:gauge" aria-hidden="true"><\/ha-icon>Pressure<span class="mark" role="img" aria-label="Counted today">●<\/span>/);
  assert.equal((html.match(/class="tile scored/g) || []).length, 1);
  const top = reply();
  top.days[0].score.label = "most_unsettled";
  assert.match(quick(top), /class="tile scored top"/);
});

test("pressure tile: rising, steady, inHg decimals, not compared", () => {
  const tile = (change, unit = "hPa", notCompared = []) => {
    const data = reply({ units: { pressure: unit, speed: "km/h", temperature: "°C" } });
    data.days[0].pressure_change_to_next = change;
    data.days[0].score.groups_not_compared = notCompared;
    return qtext(quick(data));
  };
  assert.match(tile(3.2), /Pressure ↑ 3 hPa rising by tomorrow/);
  assert.match(tile(0.4), /Pressure → Steady steady by tomorrow/);
  assert.match(tile(-0.18, "inHg"), /Pressure ↓ 0\.18 inHg falling by tomorrow/);
  assert.match(tile(null, "hPa", [{ group: "pressure", why: "no_next_day" }]), /Pressure Not compared Temperature/);
});

test("temperature and air-quality tiles say unusual or high only when they scored", () => {
  const data = reply();
  data.days[0].score.reasons = [
    { group: "winter_cold", kind: "unusually_cold_winter", value: -9, unit: "°C", day: "2026-03-01" },
    { group: "air_quality", kind: "nitrogen_dioxide_high", day: "2026-03-01" },
  ];
  data.days[0].score.groups = [{ group: "winter_cold", points: 1 }, { group: "air_quality", points: 1 }];
  const t = qtext(quick(data));
  assert.match(t, /Temperature 11°C \/ 4°C unusually cold/);
  assert.match(t, /Air quality NO₂ high yesterday/);
  data.days[0].score.reasons.push({ group: "air_quality", kind: "ozone_high", day: "2026-03-01" });
  assert.match(qtext(quick(data)), /Air quality Ozone and NO₂ high last two days/);
  assert.ok(!qtext(quick(reply())).includes("usual"), "never 'usual' when nothing scored");
  const missing = reply();
  missing.days[0].score.groups_not_compared = [{ group: "air_quality", why: "no_air_quality_data" }];
  assert.match(qtext(quick(missing)), /Air quality Not compared Gusts/);
});

test("quick view with labels off: no gauge, frequency, outlines or day labels; highs and lows instead", () => {
  const html = quick(reply(), { show_score: false });
  const t = text(html);
  assert.ok(!html.includes("<svg"));
  assert.ok(!t.includes("About 1 day"));
  assert.ok(!html.includes("tile scored") && !html.includes("Counted today"));
  assert.match(t, /Tomorrow 11°C \/ 4°C Tuesday 11°C \/ 4°C/);
});

test("quick view: adjusted label, stale, downloading; never banned words", () => {
  const adjusted = reply();
  Object.assign(adjusted.days[0].score, { default_label: "typical" });
  // One line at phone width; "Adjusted from your log" is in the full view.
  assert.match(qtext(quick(adjusted)), /About 1 day in 4 here/);
  assert.ok(!qtext(quick(adjusted)).includes("Adjusted"));
  assert.match(text(render(adjusted)), /Adjusted from your log/);
  assert.match(qtext(quick(reply({ stale: true, days: [], hourly: [], unavailable_reason: { code: "too_old" } }))), /more than 6 hours old/);
  assert.match(qtext(quick(reply({ history_status: "downloading" }))), /Still downloading past weather/);
  for (const data of [reply(), adjusted, reply({ location: "away" })]) {
    for (const config of [{}, { show_score: false }]) assert.ok(!BANNED.test(qtext(quick(data, config))));
  }
});

test("quick view escapes server text", () => {
  const data = reply({ name: "<img src=x onerror=1>" });
  data.days[0].score.label = "odd";
  data.days[0].score.label_text = "<b>x</b>";
  const html = quick(data);
  assert.ok(!/<img|<b>/.test(html));
});

test("the card: quick by default, opens to full in place, Quick view goes back; view: full has no toggle", () => {
  const c = Object.create(MigraineBarometerForecastCard.prototype);
  const focused = [];
  Object.assign(c, {
    _config: { entity: "binary_sensor.alex" },
    _hass: HASS,
    _data: reply(),
    _status: "ready",
    _expanded: false,
    _patternsOpen: false,
    _render() {},
    shadowRoot: { querySelector: (sel) => ({ focus: () => focused.push(sel) }) },
  });
  assert.match(c._body(), /^<div class="quick">/);
  assert.match(c._body(), /<button type="button" class="expand-overlay" data-action="expand" aria-label="Show the full forecast"><\/button><\/div>$/);
  c._expanded = true;
  const full = c._body();
  assert.match(full, /^<div class="full-tap"><button type="button" class="to-quick" data-action="collapse">Back to the quick view<\/button>/);
  assert.match(full, /Some studies link/);
  c._data = reply({ forecast_time: "2026-03-01T13:00:00+00:00" }); // a refresh
  assert.match(c._body(), /data-action="collapse"/, "a refresh doesn't close it");
  c._config = { entity: "binary_sensor.alex", view: "full" };
  c._expanded = false;
  assert.ok(!/data-action="(expand|collapse)"/.test(c._body()));
  const source = MigraineBarometerForecastCard.toString();
  assert.match(source, /ev\.key === "Enter" \|\| ev\.key === " "/);
  assert.match(source, /addEventListener\("keydown", this\._onForecastKey\)/);
});

test("view option: validated, sizes, editor", () => {
  const c = Object.create(MigraineBarometerForecastCard.prototype);
  Object.assign(c, { _render() {}, _reload() {} });
  c.setConfig({ entity: "x" });
  assert.equal(c.getCardSize(), 4);
  c.setConfig({ entity: "x", view: "full" });
  assert.equal(c.getCardSize(), 7);
  assert.throws(() => c.setConfig({ entity: "x", view: "tiny" }), /quick or full/);
  const editor = MigraineBarometerForecastCardEditor.toString();
  assert.match(editor, /<option value="quick" [^>]*>Quick view<\/option>/);
  assert.match(editor, /<option value="full" [^>]*>Full view<\/option>/);
  assert.match(editor, /if \(config\.view !== "full"\) delete config\.view;/);
});

/* --- The gauge's colors, and its words inside the arc ---------------------------------------------------------- */

test("the gauge and tile outlines have a blue fallback without a theme colour; calm keeps its accent", () => {
  const source = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.match(source, /:host \{ --mb-blue: var\(--primary-color, #03a9f4\); \}/);
  assert.match(source, /:host\(\[calm\]\) \{ --mb-blue: var\(--mb-accent\); \}/);
  assert.match(source, /\.gauge \.seg\.on \{ stroke: var\(--mb-blue\); \}/);
  assert.match(source, /\.tile\.scored \{ border-color: var\(--mb-blue\); box-shadow: inset 0 0 0 1px var\(--mb-blue\); \}/);
});

test("the gauge words stay inside the arc's inner space", () => {
  // Inner radius 68 around (100, 100); each line's half-width must fit at its height.
  for (const label of ["typical", "more_unsettled", "most_unsettled", null]) {
    const svg = quickGauge({ label, label_text: "x" });
    for (const [, y, line] of svg.matchAll(/<tspan x="100" y="(\d+)">([^<]*)<\/tspan>/g)) {
      const room = Math.sqrt(68 ** 2 - (100 - Number(y) + 12) ** 2); // the line's top edge
      assert.ok(line.length * 9.5 / 2 < room, `${line} at ${y}`);
    }
  }
});

/* --- Next two days show high / low ------------------------------ */

test("next two days: high / low on every card, a second line only for notable days", () => {
  const data = reply({ units: { pressure: "inHg", speed: "mph", temperature: "°F" } });
  data.days[1].temperature_max = 50;
  data.days[1].temperature_min = 42;
  data.days[2].temperature_max = 50;
  data.days[2].temperature_min = 45;
  const html = quick(data);
  const row = html.slice(html.indexOf('<ul class="q-next">'));
  assert.match(row, /<li><span class="q-temps"><span class="q-day">Tomorrow<\/span> 50°F \/ 42°F<\/span><span class="q-label top">Very notable<\/span><\/li>/);
  // A typical day: no visible label, but it's in the spoken text.
  assert.match(row, /<span class="q-day">Tuesday<\/span> 50°F \/ 45°F<\/span><span class="visually-hidden">Typical<\/span><\/li>/);
  data.days[1].score.label = "more_unsettled";
  assert.match(quick(data), /<span class="q-label ">Notable<\/span>/);
  data.days[1].score.label = null;
  assert.match(quick(data), /<span class="q-label ">Not enough data<\/span>/);
  const off = quick(data, { show_score: false });
  assert.ok(!/q-label|visually-hidden">(Typical|More|Most|Not enough)/.test(off.slice(off.indexOf('<ul class="q-next">'))));
  assert.match(qtext(off), /Tomorrow 50°F \/ 42°F Tuesday 50°F \/ 45°F/);
});

test("next two days: missing temperatures still show the day", () => {
  const data = reply();
  data.days[1].temperature_max = null;
  assert.match(quick(data), /<span class="q-temps"><span class="q-day">Tomorrow<\/span><\/span>/);
});

test("next-days row is one centred group with tops aligned", () => {
  const source = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.match(source, /ul\.q-next \{[^}]*justify-content: center;[^}]*align-items: flex-start;/);
  assert.match(source, /ul\.q-next li \{[^}]*align-items: center; text-align: center;/);
});

/* --- Typical, Notable, Very notable ----------------------------- */

test("new and old label keys both get the new words, everywhere", () => {
  for (const [label, words, level] of [["notable", "Notable", 2], ["more_unsettled", "Notable", 2], ["very_notable", "Very notable", 3], ["most_unsettled", "Very notable", 3]]) {
    const data = reply();
    data.days[0].score.label = label;
    data.days[0].score.label_text = "Server words";
    data.days[1].score.label = label;
    data.days[0].score.label_frequency = { typical: 0.6, [label]: 0.1 };
    const full = render(data);
    assert.match(full, new RegExp(`<p class="label ${level === 3 ? "top" : ""}">${words}</p>`), label);
    assert.match(text(full), /About 1 day in 10 this time of year /, label);
    assert.match(full, new RegExp(`<span class="row-label ${level === 3 ? "top" : ""}">${words}</span>`), label);
    const q = quick(data);
    assert.match(q, new RegExp(`aria-label="Level ${level} of 3: ${words}"`), label);
    assert.match(q, new RegExp(`<span class="q-label ${level === 3 ? "top" : ""}">${words}</span>`), label);
    assert.ok(!/unsettled|Server words/i.test(text(full) + text(q)), label);
  }
});

test("frequency is found under either key name, and the General label uses the new words", () => {
  assert.match(frequencyText({ label: "very_notable", label_frequency: { most_unsettled: 0.05 } }), /1 day in 20/);
  assert.match(frequencyText({ label: "most_unsettled", label_frequency: { very_notable: 0.05 } }), /1 day in 20/);
  assert.equal(adjustedText({ label: "very_notable", default_label: "more_unsettled" }), "Adjusted from your log. General label: Notable.");
  assert.equal(adjustedText({ label: "notable", default_label: "very_notable" }), "Adjusted from your log. General label: Very notable.");
});

test("no old label words are left in the card file", () => {
  const source = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.ok(!/More unsettled|Most unsettled|Among the most unsettled|unsettled than usual/.test(source));
});

/* --- Winter cold scores 0 until the log supports it -------------- */

function tempDay(groups, reasons = [], notCompared = []) {
  const data = reply();
  Object.assign(data.days[0].score, { groups, reasons, groups_not_compared: notCompared });
  return data;
}

test("temperature tile: outline, dot and 'unusually …' only with points above 0", () => {
  const warm = quick(tempDay([{ group: "summer_warmth", points: 1 }], [{ group: "summer_warmth", kind: "unusually_warm_summer", value: 31, unit: "°C", day: "2026-03-01" }]));
  assert.match(qtext(warm), /Temperature 11°C \/ 4°C unusually warm/);
  assert.match(warm, /class="tile scored ">\s*<span class="tile-name"><ha-icon icon="mdi:thermometer"/);
  // Winter cold that the log doesn't support yet: 0 points, so plain.
  const cold0 = quick(tempDay([{ group: "winter_cold", points: 0 }], [{ group: "winter_cold", kind: "unusually_cold_winter", value: -9, unit: "°C", day: "2026-03-01" }]));
  assert.match(qtext(cold0), /Temperature 11°C \/ 4°C high \/ low/);
  assert.ok(!/class="tile scored[^"]*">\s*<span class="tile-name"><ha-icon icon="mdi:thermometer"/.test(cold0));
  const cold1 = quick(tempDay([{ group: "winter_cold", points: 0.5 }], []));
  assert.match(qtext(cold1), /Temperature 11°C \/ 4°C unusually cold/);
  // Spring or autumn: neither group, just high / low, never "Not compared".
  const spring = quick(tempDay([{ group: "pressure", points: 1 }], [], [{ group: "warmth", why: "no_history" }]));
  assert.match(qtext(spring), /Temperature 11°C \/ 4°C high \/ low/);
});

test("seasonal pattern lines: summer warmth, and winter cold counted or not", () => {
  assert.equal(
    patternText({ group: "summer_warmth", attacks_with: 1, attacks_compared: 7, usual_share: 0.1, direction: "same", counts: true }, "subtle"),
    "Unusually warm summer days: 1 of your 7 summer attack days, about 1 in 10 of your other summer days. No change.",
  );
  assert.equal(
    patternText({ group: "winter_cold", attacks_with: 1, attacks_compared: 8, usual_share: 0.1, direction: "more", counts: false, default_points: 0 }, "subtle"),
    "Unusually cold winter days: 1 of your 8 winter attack days, about 1 in 10 of your other winter days. Not counted.",
  );
  assert.equal(
    patternText({ group: "winter_cold", attacks_with: 3, attacks_compared: 8, usual_share: 0.1, direction: "more", counts: true, default_points: 0 }, "subtle"),
    "Unusually cold winter days: 3 of your 8 winter attack days, about 1 in 10 of your other winter days. Counts a little, from your log.",
  );
});

test("unknown groups are ignored in patterns, tiles and not-compared lists", () => {
  const data = reply({ patterns: [{ group: "lightning", attacks_with: 1, attacks_compared: 8, usual_share: 0.1, direction: "more" }] });
  data.days[0].score.groups.push({ group: "lightning", points: 1 });
  data.days[0].score.groups_not_compared = [{ group: "lightning", why: "no_history" }];
  const t = text(renderForecast(HASS, {}, data, NOW, { patternsOpen: true })) + qtext(quick(data));
  assert.ok(!/lightning/i.test(t), t);
  assert.match(t, /Nothing to show yet\./);
});

test("reasons don't list their studies", () => {
  const data = reply();
  data.days[0].score.reasons = [{ group: "winter_cold", kind: "unusually_cold_winter", value: -9, unit: "°C", day: "2026-03-01", basis: ["your_log", "portt_2026"] }];
  const t = text(render(data));
  assert.ok(!t.includes("Based on") && !t.includes("Portt"), t);
});

test("during startup (NOT_RUNNING), unknown command and not a person aren't final; an empty reply is retried", async () => {
  const realSet = globalThis.setTimeout;
  const retries = [];
  globalThis.setTimeout = (fn, ms) => retries.push({ fn, ms });
  globalThis.clearTimeout = () => {};
  try {
    for (const code of ["unknown_command", "not_a_person"]) {
      const answers = [Promise.reject({ code }), Promise.resolve(reply())];
      answers[0].catch(() => {});
      const card = fakeCard({ callWS: async () => answers.shift() });
      card.fake._hass.config = { state: "NOT_RUNNING" };
      card.fake._hass.connection = { subscribeMessage: async () => () => {} };
      retries.length = 0;
      await card.fake._reload(true);
      assert.match(text(card.html.at(-1)), /Trying again/, code);
      assert.equal(retries.at(-1).ms, 30000);
      card.fake._hass.config = { state: "RUNNING" };
      await retries.at(-1).fn();
      assert.match(text(card.html.at(-1)), /Notable/, code);
    }
    const answers = [null, reply()];
    const empty = fakeCard({ callWS: async () => answers.shift() });
    empty.fake._hass.connection = { subscribeMessage: async () => () => {} };
    retries.length = 0;
    await empty.fake._reload(true);
    assert.match(text(empty.html.at(-1)), /couldn't be read/);
    assert.equal(retries.at(-1).ms, 30000);
    await retries.at(-1).fn();
    assert.match(text(empty.html.at(-1)), /Notable/);
  } finally {
    globalThis.setTimeout = realSet;
  }
});

test("a failed forecast subscription is tried again", async () => {
  const realSet = globalThis.setTimeout;
  const retries = [];
  globalThis.setTimeout = (fn, ms) => retries.push({ fn, ms });
  globalThis.clearTimeout = () => {};
  try {
    let fail = true;
    let subs = 0;
    const card = fakeCard({ callWS: async () => reply() });
    card.fake._hass.connection = {
      subscribeMessage: async () => {
        if (fail) throw new Error("not ready");
        subs += 1;
        return () => {};
      },
    };
    await card.fake._reload(true);
    await new Promise((r) => setImmediate(r));
    assert.equal(subs, 0);
    const again = retries.find((r) => r.ms === 30000);
    assert.ok(again);
    fail = false;
    await again.fn();
    assert.equal(subs, 1);
  } finally {
    globalThis.setTimeout = realSet;
  }
});

/* --- The 0-10 index ---------------------------------- */

function planTwoReply() {
  const data = reply();
  const fall6 = {
    group: "fall_6h",
    kind: "fall_6h",
    points: 2.1,
    max_points: 3.5,
    value: -6,
    unit: "hPa",
    relative: true,
    source: "forecast",
    day: "2026-03-01",
    basis: ["kimoto_2011", "katsuki_2023", "portt_2026"],
    text: "Air pressure falls about 6.0 hPa in 6 hours today, unusual for March here.",
  };
  const daily = {
    group: "daily_fall",
    kind: "daily_fall",
    points: 1.3,
    max_points: 1.5,
    value: -8,
    unit: "hPa",
    relative: true,
    day: "2026-03-01",
    from_day: "2026-03-01",
    to_day: "2026-03-02",
    basis: ["kimoto_2011", "katsuki_2023", "portt_2026"],
    text: "Air pressure is forecast to fall about 8.0 hPa from today to tomorrow (daily average), rare for March here.",
  };
  Object.assign(data.days[0].score, {
    index: 3.4,
    default_index: 3.4,
    max: 10,
    label: "notable",
    default_label: "notable",
    label_text: "Notable",
    groups: [
      { group: "fall_6h", points: 2.1, default_points: 2.1, weight: 3.5, default_weight: 3.5, multiplier: 1, relative: true },
      { group: "daily_fall", points: 1.3, default_points: 1.3, weight: 1.5, default_weight: 1.5, multiplier: 1, relative: true },
    ],
    reasons: [fall6, daily],
    label_frequency: { typical: 0.7, notable: 0.25, very_notable: 0.05, days: 306, years: 10, groups: ["fall_6h"] },
  });
  Object.assign(data.days[1].score, {
    index: 0.4,
    default_index: 0.4,
    max: 10,
    label: "typical",
    default_label: "typical",
    reasons: [{ ...fall6, points: 0.4, day: "2026-03-02", value: -3.5, text: "Air pressure is forecast to fall about 3.5 hPa in 6 hours tomorrow, unusual for March here." }],
  });
  return data;
}

test("full view: the label is the headline, the score a detail under it and in the rows", () => {
  const html = render(planTwoReply());
  const t = text(html);
  assert.match(html, /<p class="label ">Notable<\/p>\s*<p class="score-detail muted">Score 3\.4 of 10<\/p>/);
  assert.match(t, /Tomorrow Typical · score 0\.4 of 10 Pressure falling about 3\.5 hPa in 6 hours/);
  assert.ok(!/\d \/ 10/.test(t), "no x / 10 on screen");
  // The server's plain words, with the amount, biggest first.
  const six = t.indexOf("Air pressure falls about 6.0 hPa in 6 hours today, unusual for March here.");
  const daily = t.indexOf("fall about 8.0 hPa from today to tomorrow (daily average), rare for March here.");
  assert.ok(six >= 0 && daily > six, t);
  assert.ok(!/points/i.test(t), "no word 'points'");
  assert.ok(t.includes("Some studies link falls like this"), "the fall footer");
  assert.ok(!BANNED.test(t), t.match(BANNED)?.[0]);
});

test("older replies without a number still show the label alone", () => {
  const html = render(reply());
  assert.match(html, /<p class="label ">Notable<\/p>/);
});

test("no number without a label", () => {
  assert.equal(card.indexText(HASS, { label: null, index: 0 }), "");
  assert.equal(card.scoreDetail(HASS, { label: null, index: 0 }), "");
  assert.equal(card.scoreDetail(HASS, { label: "very_notable", index: 4.9, max: 10 }), "Score 4.9 of 10");
  assert.equal(card.indexText(HASS, { label: "typical", index: 0, max: 10 }), "0.0 / 10");
});

test("adjusted from the log: the general number and label", () => {
  const score = { label: "very_notable", index: 4.3, default_label: "notable", default_index: 3.4, max: 10 };
  assert.equal(adjustedText(score, HASS), "Adjusted from your log. General: Notable (score 3.4 of 10).");
  assert.equal(adjustedText({ ...score, index: 3.4, label: "notable" }, HASS), "");
  // Same label, different number: still says so.
  assert.equal(adjustedText({ ...score, index: 3.8, label: "notable" }, HASS), "Adjusted from your log. General: Notable (score 3.4 of 10).");
});

test("short forms of the new reasons", () => {
  const today = "2026-03-01";
  const short = (r) => card.reasonShort(HASS, r, today);
  assert.equal(short({ kind: "fall_6h", value: -6, unit: "hPa" }), "Pressure falling about 6 hPa in 6 hours");
  assert.equal(short({ kind: "rise_24h", value: 22, unit: "hPa" }), "Pressure rising about 22 hPa in 24 hours");
  assert.equal(short({ kind: "fall_3h", value: -3, unit: "hPa" }), "Pressure falling sharply in 3 hours");
  assert.equal(short({ kind: "daily_fall", value: -8, unit: "hPa", to_day: "2026-03-02" }), "Pressure falling about 8 hPa by tomorrow");
  assert.equal(short({ kind: "unusually_warm" }), "Unusually warm for this time of year");
  // New kinds in the full view use the server's sentence.
  assert.equal(reasonSentence(HASS, { kind: "fall_6h", text: "Server sentence." }, today), "Server sentence.");
});

test("quick view: no score on screen, but screen readers hear it; the pressure tile marked", () => {
  const html = quick(planTwoReply());
  assert.ok(!html.includes("gauge-number"));
  assert.ok(!/\d \/ 10/.test(text(html)), "no x / 10 on screen");
  assert.match(html, /aria-label="3\.4 \/ 10, Level 2 of 3: Notable"/);
  assert.match(html, /<li class="tile scored [^"]*">\s*<span class="tile-name"><ha-icon icon="mdi:gauge"/);
  const gauge = quickGauge({ label: "typical", label_text: "Typical" });
  assert.ok(!gauge.includes("gauge-number"), "no number in older replies");
});

test("warmth in any season marks the temperature tile", () => {
  const data = planTwoReply();
  data.days[0].score.groups.push({ group: "warmth", points: 0.6 });
  data.days[0].score.reasons.push({ group: "warmth", kind: "unusually_warm", points: 0.6, text: "Warmer than usual." });
  assert.match(qtext(quick(data)), /unusually warm/);
});

test("early trends from the log show before the start count, changing nothing", () => {
  const data = reply({
    stage: { stage: "general", attacks: 4, attacks_compared: 4, start_after: 6, target: 24, learning_enabled: true, strength: "subtle" },
    patterns: null,
    trends: [{ group: "fall_6h", attacks_with: 2, attacks_compared: 4, usual_share: 0.2 }],
  });
  const t = text(patternsSection(data, true));
  assert.match(t, /Unusual 6-hour pressure falls: 2 of your 4 attack days, about 1 in 5 of your other days\./);
  assert.match(t, /These don't change the number yet\./);
  assert.ok(!/Counts|Not counted/.test(t));
  assert.equal(patternsSection({ ...data, trends: [] }, true), "");
  assert.equal(patternsSection({ ...data, scope: "place" }, true), "");
});

test("the new groups have plain names when not compared", () => {
  assert.equal(
    notComparedText([{ group: "daily_fall", why: "no_next_day" }, { group: "warmth", why: "no_history" }]),
    "Not compared today: the change in daily average pressure (it needs the next day's forecast); warmth (past weather for this place isn't downloaded yet).",
  );
});

test("one attack day is singular", () => {
  assert.equal(
    patternText({ group: "fall_6h", attacks_with: 0, attacks_compared: 1, usual_share: 0.2 }, "subtle"),
    "Unusual 6-hour pressure falls: 0 of your 1 attack day, about 1 in 5 of your other days.",
  );
});

/* --- Running 3 h and 6 h changes ---------------------------- */

function withChanges(relative = true) {
  const data = reply();
  const points = [];
  for (let i = -12; i <= 72; i += 1) {
    const c6 = i === 20 ? -6.5 : -1 + (i % 5) * 0.4;
    points.push({ time: new Date(Date.UTC(2026, 2, 1, 12 + i)).toISOString(), change_3h: c6 / 2, change_6h: c6 });
  }
  data.pressure_changes = { points, fall_6h_from: -4.2, fall_3h_from: -2, relative };
  return data;
}

test("the running changes chart: lines, now, the unusual level and words for screen readers", () => {
  const html = card.changesChart(HASS, withChanges(), 72, NOW);
  assert.match(html, /<path class="c6" d="M/);
  assert.match(html, /<path class="c3" d="M/);
  assert.match(html, /<line class="now"/);
  assert.match(html, /<ul class="legend muted"><li><svg class="key"[^>]*><line class="c6"[^<]*<\/line><\/svg>6-hour change<\/li><li>.*class="c3".*3-hour change<\/li><li>.*class="from".*Unusual fall here<\/li><\/ul>/);
  assert.match(html, /aria-label="[^"]*A 6-hour fall of 4\.2 hPa or more is unusual here at this time of year\./);
  assert.match(html, /Biggest 6-hour fall: 6\.5 hPa \(Mon 08:00\)/);
  assert.match(html, /A 6-hour fall of 4\.2 hPa or more is unusual here at this time of year\./);
  assert.ok(!BANNED.test(text(html)));
  // Without past weather: the fixed step is "large", not "unusual here".
  assert.match(text(card.changesChart(HASS, withChanges(false), 72, NOW)), /Large fall\s*$/);
  // 48 hours: nothing past it.
  const short = card.changesChart(HASS, withChanges(), 48, NOW);
  assert.ok((short.match(/[ML]/g) || []).length < (html.match(/[ML]/g) || []).length);
});

test("the chart sits under the pressure strip in the full view, not in older replies", () => {
  const t = text(render(withChanges()));
  assert.ok(t.indexOf("6-hour change") > t.indexOf("Bars: gusts"), t);
  assert.ok(!render(reply()).includes('class="strip changes"'));
  assert.ok(!render(withChanges(), { show_strip: false }).includes('class="strip changes"'));
  assert.ok(!render(withChanges()).includes("compact"));
});

test("tile text is centered, with the dot in the corner", () => {
  const html = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.match(html, /\.tile \{ position: relative; display: flex; flex-direction: column; align-items: center; text-align: center;/);
  assert.match(html, /\.mark \{ position: absolute; top: 6px; right: 8px;/);
});

test("the quick view has a compact chart under the tiles", () => {
  const html = quick(withChanges());
  assert.match(html, /<figure class="strip changes compact">/);
  assert.match(html, /viewBox="0 0 360 84"/);
  const t = text(html);
  assert.match(t, /6-hour change\s*3-hour change\s*Unusual fall here/);
  assert.ok(!/Solid|Dashed|Dotted/.test(t), "no long sentence");
  assert.ok(t.indexOf("6-hour change") > t.indexOf("Gusts"), "after the tiles");
  assert.ok(t.indexOf("6-hour change") < t.indexOf("Tomorrow"), "before the next days");
  assert.ok(!quick(withChanges(), { show_strip: false }).includes("changes compact"));
  assert.ok(!quick(reply()).includes("changes compact"), "older replies: nothing");
  assert.ok(!BANNED.test(t));
});

/* --- show_header ------------------------------------- */

test("the header row: Migraine Barometer by default, then the person and where", () => {
  const data = reply();
  const head = (html) => html.match(/<div class="q-head">.*?<\/div>/s)[0];
  assert.match(head(quick(data)), /<h2>Migraine Barometer<\/h2><span class="muted where">Alex · At home<\/span>/);
  assert.equal(head(render(data)), head(quick(data)));
  assert.ok(!/Weather forecast/.test(quick(data) + render(data)));
});

test("show_header: false hides the whole row; screen readers still hear it all", () => {
  assert.equal(card.showHeader({}), true);
  assert.equal(card.showHeader({ show_header: false }), false);
  const data = reply();
  for (const html of [quick(data, { show_header: false }), render(data, { show_header: false })]) {
    assert.ok(!html.includes('class="q-head"'));
    assert.match(html, /<h2 class="visually-hidden">Migraine Barometer: Alex · At home<\/h2>/);
    const visible = text(html.replace(/<h2 class="visually-hidden">.*?<\/h2>/g, ""));
    for (const word of ["Migraine Barometer", "Alex", "At home"]) assert.ok(!visible.includes(word), word);
  }
  // A title is spoken too.
  assert.match(quick(data, { show_header: false, title: "Mine" }), /<h2 class="visually-hidden">Mine: Alex · At home<\/h2>/);
});

test("with the row hidden, Away · showing home weather still shows", () => {
  const data = reply({ home_fallback: true });
  for (const html of [quick(data, { show_header: false }), render(data, { show_header: false })]) {
    assert.match(html, /<p class="muted where-note" aria-hidden="true">Away · showing home weather<\/p>/);
  }
  assert.match(text(render(data, { show_header: false })), /Where you are isn't known, so this is the forecast for home\./);
  // Not when the forecast is where they are.
  assert.ok(!/where-note/.test(quick(reply(), { show_header: false })));
  assert.ok(!/where-note/.test(quick(reply({ location: "away", home_fallback: true }), { show_header: false })));
});
/* --- Design review fixes ------------------------------------ */

const parseTimeForTest = (iso) => new Date(iso).getTime();

test("fix 15: one header for both views, the name shown once", () => {
  const data = reply();
  const head = (html) => html.match(/<div class="q-head">.*?<\/div>/s)[0];
  assert.equal(head(render(data)), head(quick(data)));
  // A title with the name in it: just where, not the name again.
  assert.match(text(render(data, { title: "Alex (full)" })), /^ ?Alex \(full\) At home/);
  assert.ok(!/Alex · At home/.test(text(render(data, { title: "Alex (full)" }))));
  // A title without it: the name beside where.
  assert.match(text(render(data, { title: "Weather" })), /^ ?Weather Alex · At home/);
});

test("fix 2: away with no position says it's showing home weather", () => {
  const data = reply({ home_fallback: true });
  assert.match(text(quick(data)), /Alex · Away · showing home weather/);
  const full = text(render(data));
  assert.match(full, /Away · showing home weather/);
  assert.match(full, /Where you are isn't known, so this is the forecast for home\./);
  assert.ok(!/At home/.test(full));
  // Travelling with a position: plain Away, no note.
  assert.ok(!/showing home weather/.test(text(render(reply({ location: "away", home_fallback: false })))));
});

test("fix 1: the Pressure tile shows a short fall when that's what counted", () => {
  const data = reply();
  const today = data.days[0];
  today.pressure_change_to_next = 0.2; // steady by tomorrow
  today.score.reasons = [{ group: "fall_6h", kind: "fall_6h", value: -6.4, unit: "hPa", points: 2.1, day: today.date }];
  const t = text(quick(data));
  assert.match(t, /Pressure ● ↓ 6\.4 hPa in 6 hours today/);
  assert.ok(!/Steady/.test(t), t);
  // A 3 h fall alone, and a 24 h rise.
  today.score.reasons = [{ group: "fall_3h", kind: "fall_3h", value: -2.6, unit: "hPa", points: 0.3 }];
  assert.match(text(quick(data)), /↓ 2\.6 hPa in 3 hours today/);
  today.score.reasons = [{ group: "rise_24h", kind: "rise_24h", value: 24.5, unit: "hPa", points: 1 }];
  assert.match(text(quick(data)), /↑ 24\.5 hPa in 24 hours/);
  // The day-to-day fall counted too: the tile keeps it.
  today.pressure_change_to_next = -7;
  today.score.reasons = [
    { group: "daily_fall", kind: "daily_fall", value: -7, unit: "hPa", points: 1 },
    { group: "fall_6h", kind: "fall_6h", value: -6.4, unit: "hPa", points: 2 },
  ];
  assert.match(text(quick(data)), /↓ 7 hPa falling by tomorrow/);
});

test("fixes 3, 4, 5, 10: colors that pass contrast", () => {
  const css = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  // White button text on a darker blue; Calm keeps its own.
  assert.match(css, /--mb-accent-fill: color-mix\(in srgb, var\(--mb-accent\) 72%, black\)/);
  assert.match(css, /button\.primary, \.button\.primary \{ background: var\(--mb-accent-fill\)/);
  assert.match(css, /\.chip input:checked \+ span \{ background: var\(--mb-accent-fill\)/);
  assert.match(css, /:host\(\[calm\]\) \{\n  --mb-accent-fill: var\(--mb-accent\);/);
  // Darker amber lines in light mode only.
  assert.match(css, /:host\(\[light\]:not\(\[calm\]\)\) \{\n  --mb-mark: color-mix\(in srgb, var\(--mb-ready\) 65%, black\);/);
  for (const sel of [".gauge .seg.top", ".tile.scored.top", ".q-label.top", ".label.top", ".row-label.top"]) {
    assert.match(css, new RegExp(`${sel.replace(/[.[\]()]/g, "\\$&")} \\{[^}]*var\\(--mb-mark\\)`), sel);
  }
  assert.match(css, /\.changes \.from \{ stroke: var\(--mb-mark\); stroke-width: 2;/);
  // Field edges, gust bars, red text.
  assert.match(css, /--mb-edge: var\(--mb-muted\)/);
  assert.match(css, /\.strip \.gusts rect \{ fill: var\(--mb-muted\); opacity: 0\.7; \}/);
  assert.match(css, /button\.danger \{ color: var\(--mb-error-text\)/);
});

test("fix 6: a real button over the quick view, not a div with role=button", () => {
  const src = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.match(src, /<div class="quick">\$\{renderQuick\(.*\)\}<button type="button" class="expand-overlay" data-action="expand" aria-label="Show the full forecast"><\/button><\/div>/);
  assert.ok(!/class="quick" role="button"/.test(src));
  assert.match(src, /\.expand-overlay \{ position: absolute; inset: 0;/);
});

function withPast(data) {
  const first = parseTimeForTest(data.hourly[0].time);
  data.pressure_changes = {
    fall_6h_from: -5,
    points: Array.from({ length: 13 + 72 }, (_, i) => ({
      time: new Date(first - (12 - i) * 3600000).toISOString(),
      change_3h: -1, change_6h: -2, pressure: 1000 + i * 0.1,
    })),
  };
  return data;
}

test("fixes 7 and 8: chart words are HTML at a fixed size, with rising and falling marked", () => {
  const data = withPast(reply());
  const chart = card.changesChart(HASS, data, 72, NOW);
  assert.match(chart, /<div class="chart-words" aria-hidden="true">/);
  assert.match(chart, /class="ct ct-dir"[^>]*>↑ rising</);
  assert.match(chart, /class="ct ct-dir"[^>]*>↓ falling</);
  assert.match(chart, /class="ct "[^>]*>now</);
  assert.ok(!/<text /.test(chart), "no SVG text left");
  assert.match(chart, /above the middle line is rising, below is falling/);
  const strip = forecastStrip(HASS, data, 72, NOW);
  assert.ok(!/<text /.test(strip), "no SVG text left");
  assert.match(strip, /class="ct ct-day"[^>]*>Today</);
});

test("fix 8: the pressure strip starts 12 hours back when the reply has past pressure", () => {
  const data = withPast(reply());
  const strip = forecastStrip(HASS, data, 72, NOW);
  assert.match(strip, /<line class="now"/);
  assert.match(strip, /from 12 hours ago to 72 hours ahead/);
  // Both charts span the same hours, so "now" sits at the same place.
  const nowAt = (html) => html.match(/<line class="now" x1="([\d.]+)"/)[1];
  assert.equal(nowAt(strip), nowAt(card.changesChart(HASS, data, 72, NOW)));
  // Without past pressure (an older integration): as before, no now line.
  assert.ok(!/class="now"/.test(forecastStrip(HASS, reply(), 72, NOW)));
});

test("light mode is marked from Home Assistant's theme", () => {
  const el = { attrs: new Set(), setAttribute(a) { this.attrs.add(a); }, removeAttribute(a) { this.attrs.delete(a); } };
  card.markLight(el, { themes: { darkMode: false } });
  assert.ok(el.attrs.has("light"));
  card.markLight(el, { themes: { darkMode: true } });
  assert.ok(!el.attrs.has("light"));
  card.markLight(el, {});
  assert.ok(!el.attrs.has("light"));
});

/* --- Tap anywhere on the full view to go back --------------- */

function fakeTarget(insideControl) {
  return { closest: (sel) => (insideControl && sel.includes("button") ? {} : null) };
}
const noSelection = { getSelection: () => ({ isCollapsed: true, toString: () => "" }) };

test("a plain tap on the full view goes back; controls, drags, double clicks and selections don't", () => {
  const tap = (patch = {}, down = { x: 10, y: 10 }, root = noSelection) =>
    card.backgroundTap({ target: fakeTarget(false), button: 0, detail: 1, clientX: 12, clientY: 11, ...patch }, root, down);
  assert.equal(tap(), true, "background or text");
  assert.equal(tap({ target: fakeTarget(true) }), false, "a button, link, expander or other control");
  assert.equal(tap({ clientX: 60 }), false, "the end of a drag");
  assert.equal(tap({ detail: 2 }), false, "a double click selects a word");
  assert.equal(tap({ button: 2 }), false, "not the main button");
  const selected = { getSelection: () => ({ isCollapsed: false, toString: () => "6 hPa" }) };
  assert.equal(tap({}, { x: 10, y: 10 }, selected), false, "text is selected");
  assert.equal(tap({}, undefined), true, "no press seen (keyboard or old browser)");
  // Every kind of control is left alone.
  const src = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  const controls = src.match(/const TAP_CONTROLS = '([^']+)'/)[1];
  for (const sel of ["a", "button", "summary", "details", "input", "select", "label", "[data-action]", "[tabindex]"]) {
    assert.ok(controls.split(", ").includes(sel), sel);
  }
});

test("only a quick-view card showing its full view goes back; Escape does too", () => {
  const c = Object.create(MigraineBarometerForecastCard.prototype);
  c._config = { entity: "binary_sensor.alex" };
  c._expanded = true;
  assert.equal(c._canCollapse(), true);
  c._expanded = false;
  assert.equal(c._canCollapse(), false);
  c._config = { entity: "binary_sensor.alex", view: "full" };
  c._expanded = true;
  assert.equal(c._canCollapse(), false, "view: full has nothing to go back to");
  const source = MigraineBarometerForecastCard.toString();
  assert.match(source, /ev\.key === "Escape" && this\._canCollapse\(\)/);
  assert.match(source, /this\._canCollapse\(\) && backgroundTap\(ev, this\.shadowRoot, this\._down\)/);
  assert.match(source, /addEventListener\("pointerdown", this\._onForecastDown\)/);
  assert.match(source, /removeEventListener\("pointerdown", this\._onForecastDown\)/);
  // Going back focuses the control that opens the full view again.
  const focused = [];
  Object.assign(c, { _config: { entity: "x" }, _render() {}, shadowRoot: { querySelector: (s) => ({ focus: () => focused.push(s) }) } });
  c._setExpanded(false);
  assert.deepEqual(focused, ['[data-action="expand"]']);
});
test("pressure tile and strip in bar, cbar and inH₂O (review 2026-12-20)", () => {
  // Home Assistant lets a person pick any pressure unit for an entity.
  // Too few decimals would show "Steady" for any change in bar, or "1 bar"
  // for every hour of the strip.
  const tile = (change, unit) => {
    const data = reply({ units: { pressure: unit, speed: "km/h", temperature: "°C" } });
    data.days[0].pressure_change_to_next = change;
    return qtext(quick(data));
  };
  assert.match(tile(-0.005, "bar"), /Pressure ↓ 0\.005 bar falling by tomorrow/);
  assert.match(tile(0.0004, "bar"), /Pressure → Steady/);
  assert.match(tile(-0.9, "cbar"), /Pressure ↓ 0\.9 cbar falling by tomorrow/);
  assert.match(tile(0.05, "cbar"), /Pressure → Steady/);
  assert.match(tile(-2, "inH₂O"), /Pressure ↓ 2 inH₂O falling by tomorrow/);
  assert.match(tile(-0.005, "atm"), /Pressure ↓ 0\.005 atm falling by tomorrow/);
});

test("the show_strip option is labelled for both charts it hides (review 2026-12-20)", () => {
  const ed = new MigraineBarometerForecastCardEditor();
  ed._hass = { entities: {}, devices: {}, states: {} };
  ed.shadowRoot.innerHTML = "";
  let markup = "";
  Object.defineProperty(ed.shadowRoot, "innerHTML", { set(v) { markup = v; }, get() { return markup; } });
  ed.shadowRoot.getElementById = () => ({ addEventListener() {} });
  ed.setConfig({ entity: "binary_sensor.alex_attack" });
  assert.match(markup, /Show the charts/);
  assert.match(markup, /3-hour \/ 6-hour pressure change/);
  assert.match(markup, /Chart length/);
  assert.ok(!/gust strip/.test(markup));
});

/** The Forecast card's settings, on a page that gives each change straight back, as Home Assistant does. */
function settings37(config) {
  const ed = new MigraineBarometerForecastCardEditor();
  const s = { ed, builds: 0, html: "", sent: [], fields: {} };
  Object.defineProperty(ed.shadowRoot, "innerHTML", { set(v) { s.html = v; s.builds += 1; s.fields = {}; } });
  ed.shadowRoot.getElementById = (id) => (s.fields[id] ||= { addEventListener(_type, fn) { this.change = fn; } });
  ed.dispatchEvent = (ev) => { s.sent.push(ev.detail.config); ed.setConfig(structuredClone(ev.detail.config)); };
  s.set = (id, value) => { const el = s.fields[id]; Object.assign(el, value); el.change({ target: el }); return el; };
  ed.setConfig(config);
  ed.hass = REGISTRY;
  return s;
}

for (const [id, value, saved] of [
  ["entity", { value: "sensor.home_pressure" }, { entity: "sensor.home_pressure" }],
  ["view", { value: "full" }, { view: "full" }],
  ["hours", { value: "48" }, { hours: 48 }],
  ["title", { value: "Weather" }, { title: "Weather" }],
  ["calm", { checked: true }, { calm: true }],
]) {
  test(`the Forecast card's settings keep the same lists after a change (${id})`, () => {
    const s = settings37({ type: "x", person: "binary_sensor.alex_attack" });
    const el = s.set(id, value);
    assert.equal(s.builds, 1, "not built again, also not by the setConfig that follows");
    s.ed.hass = { ...REGISTRY };
    assert.equal(s.builds, 1);
    assert.equal(s.fields[id], el);
    for (const [key, v] of Object.entries(saved)) assert.equal(s.sent.at(-1)[key], v);
  });
}

test("the Forecast card's settings still show changes made elsewhere, also one back to before a choice", () => {
  const start = { type: "x", entity: "binary_sensor.alex_attack" };
  const s = settings37(start);
  s.set("view", { value: "full" });
  s.ed.setConfig({ ...start, view: "full", hours: 48 }); // in the YAML editor
  assert.equal(s.builds, 2);
  assert.match(s.html, /value="48" selected/);
  s.set("hours", { value: "72" });
  s.ed.setConfig(start);
  assert.equal(s.builds, 3);
  assert.match(s.html, /value="quick" selected/);
  // And a person renamed after a choice.
  s.set("view", { value: "full" });
  s.ed.hass = { ...REGISTRY, devices: Object.fromEntries(Object.entries(REGISTRY.devices).map(([k, d]) => [k, { ...d, name: "Renamed" }])) };
  assert.equal(s.builds, 4);
  assert.match(s.html, /Renamed/);
});

test("spaces around the Forecast card's title are taken off in the box too", () => {
  const s = settings37({ type: "x", entity: "binary_sensor.alex_attack" });
  assert.equal(s.set("title", { value: "  Weather " }).value, "Weather");
  assert.equal(s.sent.at(-1).title, "Weather");
});

/* --- The gauge's text stays inside the arc ------------------- */

test("the gauge's label sits inside the arc with room to spare, at any label", () => {
  // The arc: center (100, 100), inside edge 68 from it; its ends reach
  // down to y = 100 at x 22-42 and 158-178.
  const CX = 100, CY = 100, INNER = 68, SPARE = 4;
  const cases = [
    { label: "typical", index: 1.7 },
    { label: "notable", index: 3.4 },
    { label: "very_notable", index: 4.9 },
    { label: null, index: null, label_text: "Not enough data" },
    { label: "odd", label_text: "Something long" },
  ];
  for (const score of cases) {
    const svg = quickGauge(score, HASS);
    assert.ok(!svg.includes("gauge-number"), "no number on screen");
    const height = Number(svg.match(/viewBox="0 0 200 (\d+)"/)[1]);
    const SIZE = /class="gauge-text small"/.test(svg) ? 15 : 18;
    const boxes = [...svg.matchAll(/<tspan x="100" y="([\d.]+)">([^<]*)</g)].map(([, y, text]) => ({ y: Number(y), text }));
    assert.ok(boxes.length >= 1, JSON.stringify(score));
    for (const box of boxes) {
      // Bold Roboto measures 0.56 em a character for "Not enough"; allow
      // 0.62, for other fonts.
      const half = (box.text.length * 0.62 * SIZE) / 2;
      const top = box.y - 0.78 * SIZE;
      const bottom = box.y + 0.22 * SIZE;
      assert.ok(bottom <= height, `${box.text} fits the bottom`);
      if (top < CY) {
        const reach = Math.hypot(half, CY - top);
        assert.ok(reach <= INNER - SPARE, `${box.text} (${JSON.stringify(score)}) reaches ${reach.toFixed(1)}, arc inside edge ${INNER}`);
      }
      if (bottom > CY) assert.ok(half <= CX - 42 - SPARE, `${box.text} clears the arc's ends`);
    }
    const ys = boxes.map((b) => b.y).sort((a, b) => a - b);
    for (let i = 1; i < ys.length; i += 1) assert.ok(ys[i] - ys[i - 1] >= SIZE, "line spacing");
    // Nested in the arc: nothing below the line of the
    // arc's ends, and the block's middle near the arc's optical center
    // (the middle of the half-disc inside it, y 71).
    const blockTop = ys[0] - 0.72 * SIZE;
    const blockBottom = ys[ys.length - 1];
    assert.ok(blockBottom <= CY - 4, `${JSON.stringify(score)} sits above the arc's ends`);
    const middle = (blockTop + blockBottom) / 2;
    assert.ok(Math.abs(middle - 71) <= 5, `${JSON.stringify(score)} centered at ${middle.toFixed(1)}`);
  }
});

/* --- Switching views keeps the dashboard in place ----------- */

test("switching views doesn't scroll the page to the button, and keeps the card's top in place", () => {
  const saved = { getComputedStyle: window.getComputedStyle, scrollBy: window.scrollBy };
  const run = (on, tops) => {
    const c = Object.create(MigraineBarometerForecastCard.prototype);
    const seen = { focus: [], by: [], into: [] };
    let i = 0;
    Object.assign(c, {
      _config: { entity: "x" },
      _render() {},
      shadowRoot: { querySelector: (sel) => ({ focus: (options) => seen.focus.push([sel, options]) }) },
      getBoundingClientRect: () => ({ top: tops[Math.min(i++, tops.length - 1)] }),
      scrollIntoView: (options) => seen.into.push(options),
    });
    c._setExpanded(on);
    return seen;
  };
  try {
    const moves = [];
    window.getComputedStyle = () => ({ scrollMarginTop: "64px" });
    window.scrollBy = (options) => moves.push(options);
    for (const [on, sel] of [[true, '[data-action="collapse"]'], [false, '[data-action="expand"]']]) {
      // In view and not moved: focus moves without scrolling, nothing else.
      let seen = run(on, [200, 200]);
      assert.deepEqual(seen.focus, [[sel, { preventScroll: true }]]);
      assert.equal(seen.into.length + moves.length, 0, "no scrolling");
      // The browser moved the page anyway: put the card's top back.
      seen = run(on, [200, 120]);
      assert.deepEqual(moves.splice(0), [{ top: -80, behavior: "instant" }]);
      assert.equal(seen.into.length, 0);
      // The card's top was above the screen: bring it into view, at once.
      seen = run(on, [-400, -400]);
      assert.deepEqual(seen.into, [{ block: "start", behavior: "instant" }]);
      assert.equal(moves.length, 0);
    }
  } finally {
    Object.assign(window, saved);
  }
  const source = MigraineBarometerForecastCard.toString();
  assert.ok(!/\.focus\?\.\(\)/.test(source), "every focus() in the card leaves the scroll alone");
});

test("the full view ends with Show less; the button at the top is for keyboards and screen readers", () => {
  const c = Object.create(MigraineBarometerForecastCard.prototype);
  Object.assign(c, { _config: { entity: "binary_sensor.alex" }, _hass: HASS, _data: reply(), _status: "ready", _expanded: true, _patternsOpen: false });
  const full = c._body();
  assert.equal(full.match(/data-action="collapse"/g).length, 2);
  assert.match(full, /<button type="button" class="show-less" data-action="collapse"><svg [^>]*aria-hidden="true">.*?<\/svg>Show less<\/button><\/div>$/);
  // view: full has no quick view to go back to.
  c._config = { entity: "binary_sensor.alex", view: "full" };
  assert.ok(!/show-less|to-quick/.test(c._body()));
  const src = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.match(src, /\.to-quick:not\(:focus-visible\) \{ width: 1px; height: 1px;/, "hidden until keyboard focus");
  assert.match(src, /\.show-less \{[^}]*min-height: 44px;[^}]*border: 0;[^}]*color: var\(--mb-muted\);/, "a quiet 44 px target");
});

/* --- Chart words stay clear and readable ------------------------------ */

test("the lowest pressure stays clear of the line's dot and the gust bars, wherever it falls", () => {
  for (const at of [0, 1, 12, 36, 60, 71, 72]) {
    const data = reply();
    data.hourly = data.hourly.map((h, i) => ({ ...h, pressure: i === at ? 990 : 1010 + (i % 5), gust: 40 }));
    const html = forecastStrip(HASS, data, 72, NOW);
    const [, W, H] = html.match(/viewBox="0 0 (\d+) (\d+)"/).map(Number);
    const baseline = (Number(html.match(/ct-value ct-low" style="left:[\d.]+%;top:([\d.]+)%/)[1]) / 100) * H;
    const barTop = Math.min(...[...html.matchAll(/<rect x="[\d.-]+" y="([\d.]+)"/g)].map((m) => Number(m[1])));
    const dotBottom = Math.max(...[...html.matchAll(/<circle cx="[\d.]+" cy="([\d.]+)" r="3"/g)].map((m) => Number(m[1]))) + 3;
    // The words keep their 13 px while the chart scales with the card:
    // 82% of the text is above the baseline, plus 1 px of padding.
    for (const px of [270, 325, 480]) {
      const scale = px / W;
      assert.ok(baseline * scale + 0.18 * 13 + 1 <= barTop * scale, `hour ${at}, ${px} px wide: clear of the bars`);
      assert.ok(baseline * scale - 0.82 * 13 - 1 >= dotBottom * scale, `hour ${at}, ${px} px wide: clear of the dot`);
    }
  }
});

test("chart words are backed by the card's own background, also in Calm; the opened full view is spaced like view: full", () => {
  const src = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  assert.match(src, /:host\(\[calm\]\) \{ --mb-surface: #1F3A5F; \}/);
  assert.match(src, /:host\(\[calm\]\) ha-card \{ background: #1F3A5F;/, "the same navy as the Calm card");
  assert.match(src, /\.ct-dir \{[^}]*var\(--mb-surface\)/);
  assert.match(src, /\.ct-low \{[^}]*var\(--mb-surface\)/);
  const layout = (name) => src.match(new RegExp(`\\n\\.${name} \\{[^}]*(display: flex; flex-direction: column; gap: \\d+px;) \\}`))[1];
  assert.equal(layout("full-tap"), layout("stack"));
});

/* --- Nothing moves by itself -------------------------------- */

/** Just enough of a page to run the card's own _render: elements, text, attributes. */
function tinyPage() {
  const VOID = new Set(["br", "img", "input", "hr"]);
  class El {
    constructor(name, value = null) {
      Object.assign(this, { nodeName: name, nodeType: value === null ? 1 : 3, nodeValue: value, attrs: new Map(), childNodes: [], parent: null });
    }
    get attributes() { return [...this.attrs].map(([name, v]) => ({ name, value: v })); }
    get id() { return this.attrs.get("id") || ""; }
    get content() { return this; }
    get firstChild() { return this.childNodes[0] || null; }
    get nextSibling() { return this.parent?.childNodes[this.parent.childNodes.indexOf(this) + 1] || null; }
    getAttribute(n) { return this.attrs.get(n) ?? null; }
    hasAttribute(n) { return this.attrs.has(n); }
    setAttribute(n, v) { this.attrs.set(n, String(v)); page.changes += 1; }
    removeAttribute(n) { this.attrs.delete(n); page.changes += 1; }
    removeChild(n) { this.childNodes.splice(this.childNodes.indexOf(n), 1); n.parent = null; page.removed += 1; }
    insertBefore(n, ref) {
      if (n.parent) n.parent.childNodes.splice(n.parent.childNodes.indexOf(n), 1);
      this.childNodes.splice(ref ? this.childNodes.indexOf(ref) : this.childNodes.length, 0, n);
      n.parent = this;
    }
    set innerHTML(html) {
      page.removed += this.childNodes.length;
      this.childNodes = [];
      let at = this;
      for (const [, close, name, attrs, self, words] of html.matchAll(/<(\/?)([\w-]+)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*(\/?)>|([^<]+)/g)) {
        if (words !== undefined) at.insertBefore(new El("#text", words), null);
        else if (close) at = at.parent;
        else {
          const el = new El(name);
          for (const [, k, v = ""] of attrs.matchAll(/([\w:-]+)(?:="([^"]*)")?/g)) el.attrs.set(k, v);
          at.insertBefore(el, null);
          if (!self && !VOID.has(name)) at = el;
        }
      }
      assert.equal(at, this, "well-formed HTML");
    }
    get html() {
      if (this.nodeType === 3) return this.nodeValue;
      return `<${this.nodeName}${[...this.attrs].sort().map(([k, v]) => ` ${k}="${v}"`).join("")}>${this.childNodes.map((c) => c.html).join("")}</>`;
    }
    find(test) { return test(this) ? this : this.childNodes.map((c) => c.find(test)).find(Boolean) || null; }
  }
  const page = { removed: 0, changes: 0, El };
  return page;
}

/** Run fn with the tiny page as document and a clock that can be moved. */
async function onPage(fn) {
  const page = tinyPage();
  const saved = { document: globalThis.document, Date: globalThis.Date, setInterval: globalThis.setInterval, setTimeout: globalThis.setTimeout, clearInterval: globalThis.clearInterval, clearTimeout: globalThis.clearTimeout };
  const Real = Date;
  page.now = NOW.getTime();
  globalThis.Date = class extends Real {
    constructor(...a) {
      if (a.length) super(...a);
      else super(page.now);
    }
    static now() { return page.now; }
  };
  globalThis.document = { createElement: (name) => new page.El(name) };
  for (const name of ["setInterval", "setTimeout"]) globalThis[name] = () => 1;
  for (const name of ["clearInterval", "clearTimeout"]) globalThis[name] = () => {};
  page.card = (callWS, config = { entity: "binary_sensor.alex" }) => {
    const c = new MigraineBarometerForecastCard();
    c.isConnected = true;
    c._config = config;
    c._hass = {
      ...HASS,
      config: { ...HASS.config, state: "RUNNING" },
      entities: { "binary_sensor.alex": { platform: "migraine_barometer" } },
      callWS,
      connection: { subscribeMessage: async () => () => {} },
    };
    c._frame = new page.El("div");
    return c;
  };
  page.settle = () => new Promise((r) => setImmediate(r));
  try {
    await fn(page);
  } finally {
    Object.assign(globalThis, saved);
  }
}

const openFull = (c) => Object.assign(c, { _status: "ready", _data: withRunningChanges(reply()), _for: "binary_sensor.alex", _expanded: true });
/** A reply with the running changes, so both charts and "now" are drawn. */
function withRunningChanges(data) {
  const start = NOW.getTime() - 12.5 * 3600000;
  data.pressure_changes = {
    fall_6h_from: -4,
    points: Array.from({ length: 84 }, (_, i) => ({ time: new Date(start + i * 3600000).toISOString(), pressure: 1010 + (i % 7), change_3h: (i % 5) - 2, change_6h: (i % 9) - 4 })),
  };
  return data;
}

test("a minute later, with nothing visible changed, the open full view isn't touched", () =>
  onPage((page) => {
    const c = openFull(page.card());
    c._render();
    assert.ok(c._frame.find((n) => /^ct/.test(n.getAttribute("class") || "") && n.childNodes[0]?.nodeValue === "now"), "the now marker is drawn");
    Object.assign(page, { removed: 0, changes: 0 });
    for (const minutes of [0.5, 1, 2, 4]) {
      page.now = NOW.getTime() + minutes * 60000;
      c._render();
    }
    assert.deepEqual([page.removed, page.changes], [0, 0]);
    // The marker does move on, in place.
    page.now = NOW.getTime() + 20 * 60000;
    c._render();
    assert.equal(page.removed, 0);
    assert.ok(page.changes > 0);
  }));

test("an update changes only what's different, and never empties the card", () =>
  onPage((page) => {
    const c = openFull(page.card());
    c._render();
    const back = c._frame.find((n) => n.getAttribute("class") === "to-quick");
    const strip = c._frame.find((n) => n.getAttribute("class") === "strip");
    page.removed = 0;
    // A new forecast with one more sentence, other numbers and a new time.
    const next = withRunningChanges(reply());
    next.forecast_time = "2026-03-01T12:20:00Z";
    next.hourly = next.hourly.map((h) => ({ ...h, pressure: h.pressure + 3 }));
    next.days[0].score.reasons = [...(next.days[0].score.reasons || []), fall("2026-02-28", "2026-03-01", -9)];
    c._data = next;
    c._render();
    assert.equal(c._frame.find((n) => n.getAttribute("class") === "to-quick"), back, "the focused button is the same element");
    assert.equal(c._frame.find((n) => n.getAttribute("class") === "strip"), strip);
    assert.ok(c._frame.childNodes.length, "never emptied");
    // And the result is exactly what a fresh card would show.
    const fresh = new page.El("div");
    fresh.innerHTML = c._body();
    assert.equal(c._frame.html, fresh.html);
    // The same going back, and to the quick view and back again.
    for (const change of [() => (c._data = withRunningChanges(reply())), () => (c._expanded = false), () => (c._expanded = true), () => (c._data = { ...reply(), stale: true })]) {
      change();
      c._render();
      fresh.innerHTML = c._body();
      assert.equal(c._frame.html, fresh.html);
    }
  }));

test("Home Assistant builds the card again: the new one carries on, full view open", () =>
  onPage(async (page) => {
    const old = openFull(page.card(async () => reply()));
    old._patternsOpen = true;
    old._render();
    old.disconnectedCallback();
    page.now += 1000;
    const waiting = page.card(() => new Promise(() => {})); // no answer yet
    waiting.connectedCallback();
    assert.equal(waiting._expanded, true);
    assert.equal(waiting._patternsOpen, true);
    assert.ok(waiting._frame.find((n) => n.getAttribute("class") === "show-less"), "drawn at once, not after the reply");
    // Used once: another card with the same settings starts closed.
    const second = page.card(() => new Promise(() => {}));
    second.connectedCallback();
    assert.equal(second._expanded, false);
    // Not for another card, nor much later.
    old.disconnectedCallback();
    const other = page.card(() => new Promise(() => {}), { entity: "binary_sensor.alex", view: "quick" });
    other.connectedCallback();
    assert.equal(other._expanded, false);
    page.now += 11000;
    const late = page.card(() => new Promise(() => {}));
    late.connectedCallback();
    assert.equal(late._expanded, false);
  }));

test("while Home Assistant restarts, the open forecast stays; a person really gone shows after two minutes", () =>
  onPage(async (page) => {
    let answer = { code: "not_loaded" };
    const c = openFull(page.card(async () => (answer ? Promise.reject(answer) : reply())));
    c._render();
    for (const code of ["not_loaded", "not_a_person", "unknown_command"]) {
      answer = { code };
      await c._reload(true);
      assert.equal(c._status, "ready", code);
    }
    page.now += 121000;
    answer = { code: "not_a_person" };
    await c._reload(true);
    assert.equal(c._status, "missing");
    answer = null;
    await c._reload(true);
    assert.equal(c._status, "ready");
    answer = { code: "not_a_person" };
    await c._reload(true);
    assert.equal(c._status, "ready", "a new doubt starts over");
  }));

test("only a tap scrolls the page: no redraw or reload does", () => {
  const source = MigraineBarometerForecastCard.toString();
  assert.equal(source.match(/_keepPlace\(/g).length, 2, "defined, and used by _setExpanded only");
  assert.equal(source.match(/scrollBy|scrollIntoView/g).length, 2);
  assert.ok(!/_frame\.innerHTML/.test(source));
});

test("the full view keeps to a small scale of text sizes", () => {
  const source = readFileSync(new URL("../../custom_components/migraine_barometer/www/migraine-barometer-cards.js", import.meta.url), "utf8");
  for (const [rule, size] of [
    [".label", 28], ["h2", 18], [".freq", 17], [".reasons, .reasons li", 17], [".state", 17],
    [".row-score", 15], [".score-detail", 15], [".row-facts", 15], [".row-missing", 15], [".notes", 15],
    [".strip figcaption", 14], [".footer", 14],
  ]) {
    const css = source.split("const FORECAST_STYLES")[1].split("\n").find((l) => l.startsWith(`${rule} {`));
    assert.match(css || "", new RegExp(`font-size: ${size}px`), rule);
  }
});

/* --- set hass builds the page only when something it shows changed --- */

const WATCHED = ["locale.language", "locale.time_zone", "locale.time_format", "config.time_zone"];
const ALEX = "binary_sensor.alex";

function liveHass(patch = {}) {
  return {
    locale: { ...HASS.locale },
    config: { time_zone: "UTC", state: "RUNNING" },
    themes: { darkMode: true },
    entities: { [ALEX]: {} },
    states: {},
    connection: {
      listeners: [],
      addEventListener(name, fn) {
        this.listeners.push(fn);
      },
      removeEventListener() {},
      subscribeMessage: async () => () => {},
    },
    calls: 0,
    async callWS() {
      this.calls += 1;
      return reply();
    },
    ...patch,
  };
}

/** A connected card with a stand-in for the DOM, counting page builds. */
async function liveCard(t, hass = liveHass()) {
  let now = NOW.getTime();
  t.mock.method(Date, "now", () => now);
  const c = new MigraineBarometerForecastCard();
  c.isConnected = true;
  c.builds = [];
  c._body = () => {
    c.builds.push(c._status);
    return c._html; // unchanged, so the DOM is never touched
  };
  c.setConfig({ entity: ALEX });
  c.hass = hass;
  await new Promise((done) => setImmediate(done));
  c.builds.length = 0;
  c.later = (ms) => {
    now += ms;
  };
  return c;
}

const settle = () => new Promise((done) => setImmediate(done));

test("another entity changing doesn't rebuild the page", async (t) => {
  const c = await liveCard(t);
  const hass = c._hass;
  c.hass = { ...hass, states: { "light.kitchen": { state: "on" } } };
  c.hass = { ...hass, locale: { ...hass.locale }, config: { ...hass.config }, entities: { ...hass.entities, "light.kitchen": {} } };
  c.later(1000);
  c.hass = { ...hass };
  assert.deepEqual(c.builds, []);
});

test("each thing the page shows from hass rebuilds it, once", async (t) => {
  const c = await liveCard(t);
  let hass = c._hass;
  const values = { "locale.language": "de", "locale.time_zone": "local", "locale.time_format": "12", "config.time_zone": "Europe/Paris" };
  for (const path of WATCHED) {
    const [part, key] = path.split(".");
    hass = { ...hass, [part]: { ...hass[part], [key]: values[path] } };
    c.builds.length = 0;
    c.hass = hass;
    c.hass = { ...hass };
    assert.equal(c.builds.length, 1, path);
  }
});

test("a new minute rebuilds the page", async (t) => {
  const c = await liveCard(t);
  c.later(60000);
  c.hass = { ...c._hass };
  c.hass = { ...c._hass };
  assert.equal(c.builds.length, 1);
});

test("a theme change is still followed without a rebuild", async (t) => {
  const c = await liveCard(t);
  const set = [];
  c.setAttribute = (name) => set.push(name);
  c.hass = { ...c._hass, themes: { darkMode: false } };
  assert.deepEqual(set, ["light"]);
  assert.deepEqual(c.builds, []);
});

test("the person's entity going and coming back is noticed", async (t) => {
  const c = await liveCard(t);
  const hass = c._hass;
  c.hass = { ...hass, entities: {} };
  assert.equal(c.builds.length, 1);
  await c._reload(true); // the timer or the subscription
  assert.equal(c.builds.at(-1), "missing");
  c.builds.length = 0;
  c.hass = { ...hass, entities: { [ALEX]: {} } };
  assert.equal(c.builds.length, 1);
  await c._reload(true);
  assert.equal(c.builds.at(-1), "ready");
});

test("first load shows loading then the forecast; a reconnect fetches again", async (t) => {
  const hass = liveHass();
  const c = new MigraineBarometerForecastCard();
  c.isConnected = true;
  const builds = [];
  c._body = () => {
    builds.push(c._status);
    return c._html;
  };
  c.setConfig({ entity: ALEX });
  c.hass = hass;
  await settle();
  assert.ok(builds.includes("loading"));
  assert.equal(builds.at(-1), "ready");
  assert.equal(hass.calls, 1);
  // Home Assistant restarts: the connection says it's ready again.
  builds.length = 0;
  hass.connection.listeners[0]();
  await settle();
  assert.equal(hass.calls, 2);
  assert.deepEqual(builds, ["ready"]);
  // And a new connection object gets the same listener.
  const next = liveHass();
  c.hass = next;
  assert.equal(next.connection.listeners.length, 1);
});

test("the page reads nothing from hass that set hass doesn't watch", () => {
  const read = new Set();
  const spy = (value, path) =>
    value && typeof value === "object"
      ? new Proxy(value, {
          get(target, key) {
            const name = path ? `${path}.${String(key)}` : String(key);
            const inner = target[key];
            if (!inner || typeof inner !== "object") read.add(name);
            return spy(inner, name);
          },
        })
      : value;
  const hass = () => spy(liveHass({ locale: { language: "en", time_format: "system", time_zone: "server" } }), "");
  const config = { entity: ALEX };
  const data = [reply(), reply({ stale: true, days: [], unavailable_reason: { since: "2026-02-20T01:00:00+00:00" } })];
  for (const item of data) {
    renderForecast(hass(), config, item, NOW, { patternsOpen: true });
    renderQuick(hass(), config, item, NOW);
  }
  assert.ok(read.size, "the spy saw something");
  assert.deepEqual([...read].filter((name) => !WATCHED.includes(name)), []);
});

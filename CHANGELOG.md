# Changelog

What changed for someone using Migraine Barometer, newest first.

> Settings, entities and the dashboard can still change between 0.x
> versions. Your logged attacks are kept.

## 0.2.1
Small fixes to setup and the guides.

- **A warning for swapped pressure sensors:** if a sensor picked as
  sea-level pressure reads like station (absolute) pressure, setup and
  Configure now say so. You can change it or keep it. It stays quiet when it
  can't tell, such as near sea level or with online data turned off. The two
  pressure fields also explain the difference better.
- **The last setup screen says to reload the page**, so the cards show up in
  the card picker.
- **A new tip in the README:** show each person only their own cards.
- **Setup buttons:** the README now has a button that starts setup, and the
  Marketplace button uses the newer link.
- **Less work for your Home Assistant and your screen:** the Forecast card
  redraws only when something it shows changes, or once a minute. Readings
  from sensors that report often, such as every minute, are worked out much
  faster.
- The logo is centered on the Marketplace page.
- **Still known:** a page opened while Home Assistant is starting can show
  "Configuration error" until you reload it. It's
  [a Home Assistant issue](https://github.com/home-assistant/frontend/issues/56060).

## 0.2.0
The dashboard cards now come with the integration, so there's one thing to
install and update.

**Before you update:** to cut clutter, the place's pressure change over 3,
6, 12 and 48 h, pressure range 24 h and temperature range 24 h, and the
same away measures, are no longer entities. Their values are still saved
with every attack and in the CSV, and pressure change over 24 h stays. If
an automation or dashboard uses one of them, change it first.

- **A forecast for today, tomorrow and the day after:** a label for each
  day (Typical, Notable or Very notable), from a score between 0 and 10. It
  says how out of the ordinary the weather and air look for
  your place at this time of year, compared with about 10 years of past
  weather there, with the reasons in plain words. It isn't a chance of a
  migraine. Pressure falls count most; very large rises, unusual warmth
  and air quality count less. Unusually cold winter days count only if
  your own log supports it.
- **The Forecast card** shows it on a dashboard:
  - **Quick view** (the default): a gauge, four tiles, a small chart of
    the 3 and 6 hour pressure change, and the next two days. Tap it for
    the full view; tap Show less or an empty part of the full view, or
    press Escape, to go back.
  - **Full view:** the reasons, the next two days, and charts of hourly
    pressure and gusts and of the pressure change.
  - Follows a person when they travel, and says when it's showing the
    home weather instead.
  - Options: person or place, title, view, chart length, Show the charts,
    Show labels, Show the header and Calm colors.
- **Past weather** for the comparison is downloaded in the background and
  kept on your Home Assistant. Only your rounded location and the dates are
  sent.
- **Learns gently from your log:** once 6 attacks can be compared, each
  sign's weight is nudged a little to match your log. It can be turned
  off, started later or made stronger in each person's settings.
- **Pressure where you are:** a new sensor on each person that follows
  them from home to wherever they travel, including the change from the
  journey. Saved with every attack.
- **Sunlight** over the 24 hours before an attack is saved with it.
- **New CSV columns** at the end: sunlight and Pressure where you are,
  each with its source. Existing columns don't move.
- **Safer CSV exports:** text that starts with `=`, `+`, `-` or `@`, such as
  a note, could be run as a formula by a spreadsheet. It now gets a `'` in
  front, so it stays text. Numbers don't change. Exports made with 0.1 don't
  have this.
- **Read-only accounts can't change a log any more.** They could still add,
  edit or delete attacks. Normal accounts, automations and scripts work as
  before. Version 0.1 has the same problem.
- **One migraine in progress at a time, for each person:** starting a new one
  now concludes the one before, also from a button or an automation. The old
  log is kept, no end time is made up, and you can still change it. If one
  person's log has several in progress, only the newest stays so after the
  update. Two people can each have one at the same time.
- **Log card:** stronger button and warning colors that pass contrast
  checks in light and dark themes, a severity slider that clearly shows
  "Not set", and arrows on sections you can expand.
- **Log card, when the connection drops:** what you were typing is kept, and
  a save that got no answer is sent again by itself. It's stored once, and the card says "logged" only when Home Assistant has
  confirmed it. If it can't be sure, it asks you.
- **Log card: the same migraine, or a new one?** Starting a log while one is
  in progress asks which it is. Same migraine opens that log. New migraine concludes
  it, keeps it in History and starts a new one. Each person has one migraine
  in progress at a time; two people can each have one.
- **Fixed in the Log card: a dose could be lost.** With two attacks in
  progress, which 0.1 allowed, two doses logged quickly on the older one
  could end up as only the second. A symptom or trigger ticked on another
  device could be undone the same way.
- **Sensor faults are ignored:** an impossible reading, such as a pressure of
  0 from a sensor that's restarting, counts as no reading. It could look
  like a huge pressure fall. Old ones in your history are ignored too.
- **A silent phone on a trip no longer means home:** if it's switched off or
  offline while you're away, you stay away, with the weather of the last
  place it reported, until it reports again. After a Home Assistant restart
  in between, the home weather is shown until then.
- Impossible positions, and exactly 0, 0 (a phone without a GPS fix), are
  ignored.
- An internet outage of a day or two no longer fills the log with errors.
- Clearer help text for quiet hours and for people whose tracker goes silent.
- **Fixed in History:** if the attack you were looking at is deleted on another
  device, the list and the details now always show the same attack.
- **Faster start** when Open-Meteo doesn't answer: weather and air quality
  are asked for at the same time.

**Known issue:** a page opened while Home Assistant is still starting can show
"Configuration error" on the cards until it's reloaded. See
[Troubleshooting](docs/install.md#9-troubleshooting).

## 0.1.1
- **CSV exports open correctly in Excel.** The file now starts with a UTF-8
  marker, so units such as °C and μg/m³, and anything typed with accents,
  no longer show as garbled characters like "Â°C". Column names are
  unchanged.

## 0.1.0
The first public release.

- **One-tap logging** for one person or several, with medication, severity,
  aura, symptoms, possible triggers and notes added when you feel able to.
- **Conditions recorded with each attack:** air pressure and how it changed,
  temperature, humidity, wind gusts, elevation and air quality, from
  Open-Meteo or your own sensors. Lightning if you have a sensor for it.
- **Weather where you are:** outside the home area, a person's log uses the
  weather at their location.
- **Check-ins** two hours after the start or a dose and the next day, held
  until your quiet hours are over. Every log ends by itself after 72 hours.
- **History:** edit, add and delete past attacks, a calendar, and export to
  CSV.
- **Actions** for everything you can log, for automations and voice, and an
  event when a check-in is due.
- **Calm colors:** an optional dim navy and amber look for when bright
  screens hurt.

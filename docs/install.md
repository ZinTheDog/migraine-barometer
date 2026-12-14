# Installing Migraine Barometer

A checklist for putting Migraine Barometer on a Home Assistant you use
every day, checking it in the first hour, and taking it off again cleanly.
It's generic: replace the example names ("Home", "Alex") with your own.

> Read it through once before you start.

## 1. Before you start

- [ ] **Take a full backup** and keep a copy off the machine: Settings >
      System > Backups > Back up now, then download it. This is the way back
      if anything goes wrong.
- [ ] Note your Home Assistant version (Settings > About). The integration
      needs 2026.12 or newer.
- [ ] Check that Home Assistant has a **media folder** (it has one by
      default). Exports are saved there, never in `www`.
- [ ] Know who will log attacks and which **person** (or device tracker)
      follows each of them, and which pressure sensors or weather entity you
      want to use, if any. Open-Meteo works without any of your own sensors.

## 2. Install

### With the Marketplace (recommended)

1. [ ] Marketplace (HACS) > three dots > Custom repositories: add
       `https://github.com/ZinTheDog/migraine-barometer`, type
       **Integration**.
2. [ ] Find Migraine Barometer, download the version you want, and restart
       Home Assistant.

The Marketplace then offers updates like any other download.

### By hand: copy the folder

1. [ ] On a computer, download the release you want from GitHub as a ZIP
       and unpack it.
2. [ ] Copy the folder `custom_components/migraine_barometer` into your
       Home Assistant configuration folder, so you end up with
       `config/custom_components/migraine_barometer/manifest.json`. Use
       whatever you normally use to reach that folder: the Samba share or
       File editor app (Settings > Apps), SSH, or a file share.
       Don't copy anything else from the repository.
3. [ ] Open `manifest.json` in the copied folder and check `"version"` is
       the one you meant to install.
4. [ ] Restart Home Assistant (Settings > System > the power icon >
       Restart Home Assistant).

## 3. Set it up

Follow `docs/setup.md` (6 steps): add the place, add each person, install
the **Migraine Barometer card** (a separate Marketplace download, type
Dashboard) and add it to a dashboard. The card is required for the
dashboard; the integration's actions work without it.

## 4. What you should see

Under Settings > Devices & services > Migraine Barometer:

- **One place device** (for example "Home") with the measures: pressure,
  pressure changes over 3, 6, 12, 24 and 48 h, pressure range, forecast
  pressure change, surface pressure, temperature, humidity, max wind gust,
  elevation, PM2.5, nitrogen dioxide and ozone (with previous-day
  averages), lightning (only if you picked lightning sensors), a
  **Weather source** diagnostic sensor and a **Get dashboard** button under
  Configuration.
- **One device per person** (for example "Alex") with: **Attack in
  progress** and **Outside home area** (binary sensors); **Location**, **Last
  attack**, **Days since last attack**, **Attacks in last 30 days** and
  **Last export** (sensors); an **Attacks** calendar; and the buttons
  **I'm having a migraine** and **Export to CSV**. While someone travels,
  their device also shows **Away** measures; these are unavailable at
  home, which is normal. Everything else (medication, severity, notes,
  past attacks) is done in the card, through the actions.
- Some measures are **unavailable** until there's a source for them (for
  example, no air quality without Open-Meteo or your own sensors). That's
  on purpose: no source never shows as 0.

Entity IDs come from the names, so yours depend on what you called the
place and the people.

## 5. The first hour: what to check

- [ ] **The log.** Settings > System > Logs, search for
      `migraine_barometer`. Expect only:
      - the warning every custom integration gets: "We found a custom
        integration migraine_barometer which has not been tested by Home
        Assistant";
      - after a refused action (for example a time in the future), one
        ERROR line from
        `homeassistant.components.websocket_api` with the plain message.
        That's how Home Assistant logs a refused action; it isn't a fault.
- [ ] **Not expected:** a traceback mentioning `migraine_barometer`,
      "Unexpected error fetching", or the integration failing to set up.
      If you see one, download diagnostics (below) and report it.
- [ ] **Open-Meteo.** The pressure sensor has a value within a minute or
      two. If Open-Meteo is down you'll see one line "Error fetching
      migraine_barometer Open-Meteo weather data: …"; it retries after 10,
      20 and 40 minutes, then hourly, until it's back (the "recovered" line
      only shows if you turn on info logging). It never asks more than once an hour while things work.
- [ ] **Log a test attack** for one person, then **Discard** it. Discard
      deletes it from storage.
- [ ] **Export to CSV** once from the card's History in the app and download
      the file, to check exports work on your phone.
- [ ] **Diagnostics.** Settings > Devices & services > Migraine Barometer >
      three dots > Download diagnostics. Open the file: it should hold no
      names, entity IDs or places, only settings shapes ("1 selected") and
      source health. That's the file to attach to a bug report.

## 6. Uninstall cleanly

1. [ ] **Export first** if you want to keep the history: Export to CSV for
       each person (or the `export_csv` action with nobody picked, for
       everyone).
2. [ ] Settings > Devices & services > Migraine Barometer > three dots >
       **Delete**. This removes the place, the people, their devices and
       entities.
3. [ ] Delete the Migraine dashboard (Settings > Dashboards), remove the
       card in the Marketplace if you no longer want it, and remove
       any automations or scripts that call `migraine_barometer` actions.
4. [ ] Delete the folder `config/custom_components/migraine_barometer` (or
       remove it in the Marketplace), then restart.

**What's left behind, on purpose.** Health history is never deleted as a
side effect, so these stay until you delete them yourself (with the same
file-access app or SSH):

- `config/.storage/migraine_barometer.<long ID>`: every logged attack for
  that place (one file per place). Delete it to remove the history for
  good. Only do this with Home Assistant stopped or after the integration
  is removed.
- `<media folder>/migraine_barometer/exports/`: every CSV export.
- The recorder's history of the sensors (attack in progress, days since,
  pressure and so on) until Home Assistant's normal purge removes it
  (10 days by default). Download links are never recorded.
- If you installed the Calm theme: `config/themes/migraine_barometer_calm.yaml`.

**Removing one person** (instead of everything) removes their device and
entities but keeps their saved attacks; exports for everyone list them as
"(removed person)". Adding them again makes a new person who doesn't see
the old entries.

## 7. Roll back

- **To an earlier version of the integration:** copy that version's
  `custom_components/migraine_barometer` folder over the current one (or
  pick the version in the Marketplace) and restart. Your logged attacks
  stay: the store keeps its format between these versions. If a later
  version ever changes the storage format, its release notes will say so;
  then an older version can't read it, and rolling back needs the backup.
- **Everything back as it was before the install:** restore the backup
  from step 1 (Settings > System > Backups > the backup > Restore). This
  also removes anything logged since, so export first if you want to keep
  it.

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

The Marketplace is HACS, built into Home Assistant since 2026.11. Only
admins see it.

1. [ ] Go to **Settings > Marketplace > Add from link**, paste
       `https://github.com/ZinTheDog/migraine-barometer` and select **Add**.
       If it asks for the type, choose **Integration**. The first time, it
       also asks you to connect a GitHub account.
2. [ ] Open Migraine Barometer in the list and select **Install**. Restart
       Home Assistant if it asks you to.

The Marketplace then offers updates like any other download (see
[Update](#6-update)).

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

Follow [docs/setup.md](setup.md) (6 steps): add the place, add each person,
reload the page and add the cards to a dashboard. The two cards come with the
integration. There's nothing else to download and no dashboard resource to
add.

## 4. What you should see

Under Settings > Devices & services > Migraine Barometer:

- **One place device** (for example "Home") with the measures: pressure,
  pressure change over 24 h, forecast pressure change, surface pressure,
  temperature, humidity, max wind gust,
  elevation, PM2.5, nitrogen dioxide and ozone (with previous-day
  averages), lightning (only if you picked lightning sensors), the
  **Weather source** and **Online data** sensors and a **Get dashboard**
  button.
- **One device per person** (for example "Alex") with: **Attack in
  progress** and **Outside home area** (binary sensors); **Location**, **Last
  attack**, **Days since last attack**, **Attacks in last 30 days** and
  **Last export** (sensors); **Pressure where you are** and its 24 h
  change, which follow the person from home to wherever they travel; an
  **Attacks** calendar; and the buttons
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
      two. If there's no internet or Open-Meteo is down, weather and air
      quality each log their own error: "Error fetching migraine_barometer
      Open-Meteo weather data: …" and "Error fetching migraine_barometer
      Open-Meteo air_quality data: …". Someone who's away can add another
      pair for where they are. You may also see one warning, "Couldn't
      download past weather for the forecast card", if that download hadn't
      finished. None of these repeat while the outage lasts. Each one
      retries after 10, 20 and 40 minutes, then hourly, until it's back (the
      "recovered" lines only show if you turn on info logging). While things
      work, each asks at most once an hour.
- [ ] **Log a test attack** for one person, then tap **Delete this log**.
      That deletes it from storage.
- [ ] **Export to CSV** once from the card's History in the app and download
      the file, to check exports work on your phone.
- [ ] **Diagnostics.** Settings > Devices & services > Migraine Barometer >
      three dots > Download diagnostics. Open the file: it should hold no
      names, entity IDs or places, only settings shapes ("1 selected") and
      source health. That's the file to attach to a bug report.

- [ ] **The forecast** (if you added the Forecast card). It shows a label
      within a minute or two. The past weather it compares with downloads in
      the background after Home Assistant starts, one year at a time. Until
      then the reasons say there's no past weather to compare with.

## 6. Update

1. [ ] Read [CHANGELOG.md](../CHANGELOG.md) for the versions you're skipping,
       and take a backup.
2. [ ] **Coming from 0.1:** these sensors are removed in 0.2, for the place
       and the matching Away ones: pressure change over 3, 6, 12 and 48 h,
       pressure range 24 h and temperature range 24 h. Change any automation
       or dashboard that uses them first. Their values are still saved with
       every attack.
3. [ ] Update the integration (in the Marketplace, or by copying the new
       folder over the old one) and restart Home Assistant.
4. [ ] Reload the page. On a phone, fully close the Home Assistant app and
       reopen it. A page that was open during the update keeps the old cards
       until then.

Your logged attacks and settings are kept. After an update from 0.1, each
person has **Learn from my log** turned on. To change it, select the gear
next to the person (**Reconfigure**) > **Change settings**.

## 7. Uninstall cleanly

1. [ ] **Take the cards off your dashboards.** A card that's left behind
       shows "Custom element doesn't exist". For a dashboard made with Get
       dashboard, delete the dashboard: Settings > Dashboards.
2. [ ] **Export first** if you want to keep the history: Export to CSV for
       each person (or the `export_csv` action with nobody picked, for
       everyone). An administrator can [import](setup.md#importing-an-export)
       those files again later.
3. [ ] Settings > Devices & services > Migraine Barometer > three dots >
       **Delete**. This removes the place, the people, their devices and
       entities.
4. [ ] Remove any automations or scripts that call `migraine_barometer`
       actions.
5. [ ] Delete the folder `config/custom_components/migraine_barometer` (or
       remove it in the Marketplace), then restart.

**What's left behind, on purpose.** Health history is never deleted as a
side effect, so these stay until you delete them yourself (with the same
file-access app or SSH):

- `config/.storage/migraine_barometer.<long ID>`: every logged attack for
  that place (one file per place), with the city of each attack if you
  turned that on, and rounded coordinates for attacks away from home. Delete it to remove the history for
  good. Only do this with Home Assistant stopped or after the integration
  is removed.
- `config/.storage/migraine_barometer.<long ID>.history`: the past weather
  and air quality for the forecast. It holds no attacks and no coordinates.
- `<media folder>/migraine_barometer/exports/`: every CSV export.
- The recorder's history of the sensors (attack in progress, days since,
  pressure and so on) until Home Assistant's normal purge removes it
  (10 days by default). Download links are never recorded.
- If you installed the Calm theme: `config/themes/migraine_barometer_calm.yaml`.

**Removing one person** (instead of everything) removes their device and
entities but keeps their saved attacks; exports for everyone list them as
"(removed person)". Adding them again makes a new person who doesn't see
the old entries. An administrator can import a CSV export into the new
person only if those old entries are no longer in the log, such as after a
full reinstall.

## 8. Roll back

- **To an earlier version of the integration:** copy that version's
  `custom_components/migraine_barometer` folder over the current one (or
  in the Marketplace, open Migraine Barometer, then three dots > **Install
  another version**) and restart, then reload the page. Your logged attacks
  stay: the store keeps its format between these versions. If a later
  version ever changes the storage format, its release notes will say so;
  then an older version can't read it, and rolling back needs the backup.
- **Everything back as it was before the install:** restore the backup
  from step 1 (Settings > System > Backups > the backup > Restore). This
  also removes anything logged since, so export first if you want to keep
  it.

## 9. Troubleshooting

**"Custom element doesn't exist" or "Configuration error" on a card, or the
cards aren't in the card picker**
- The page or app was already open when Migraine Barometer was added or
  updated. Reload the page (Ctrl+Shift+R, or Cmd+Shift+R on a Mac), or fully
  close and reopen the app.
- Check that Migraine Barometer is there and running under Settings > Devices &
  services. Home Assistant loads the cards only while it is.
- Home Assistant doesn't load any added cards in safe mode.
- In the iPhone or iPad app, if that doesn't help: Settings > Companion app >
  Debugging > **Reset frontend cache**, then reopen the app. On Android, clear
  the app's cache in Android's own app settings.

**"Configuration error" after Home Assistant restarts (known issue)**
A page that's opened while Home Assistant is still starting can show
"Configuration error" instead of the cards, and it stays until the page is
reloaded. Wait until Home Assistant has started, then reload the page, or
fully close and reopen the app. Your log isn't affected. Pages that were
already open during the restart keep their cards. A wall tablet that reloads
itself right after a restart is the most likely to show this. It's a Home
Assistant issue that affects any integration that adds its own cards:
[home-assistant/frontend#56060](https://github.com/home-assistant/frontend/issues/56060).

**"Now" or a save is refused right after a tap**
The clock on your phone or computer may be a little behind Home Assistant's.
Wait a moment and tap again. If it keeps happening, set the device's time
automatically.

**The card says to restart Home Assistant**
An update is copied but not running yet. Restart Home Assistant, then reload
the page.

**No people in the card's Person list, or "Can't find the Migraine Barometer
person"**
- There are no people yet. Add one under Settings > Devices & services >
  Migraine Barometer > **Add person**.
- The person's **Attack in progress** entity is disabled. Enable it under the
  person's device.
- If the person was removed and added again, pick them again in the card's
  settings.

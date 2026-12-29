# Setting up Migraine Barometer

## The short version: 6 steps

1. **Install** Migraine Barometer ([docs/install.md](install.md) has both
   ways: the Marketplace, or copying the folder yourself), then restart
   Home Assistant.
2. **Add the place:** Settings > Devices & services > Add integration >
   Migraine Barometer. The first screen asks only for a name ("Home" is
   fine); it uses your home location.
3. **Add each person:** on the Migraine Barometer page, choose **Add
   person**. Pick their medications, which details they want to log,
   whether to save the [city with each attack](#the-city-of-each-attack),
   and their **quiet hours** (below). (Repeat for each person.)
4. **Reload the page**, or fully close the Home Assistant app on your phone
   and reopen it. That loads the two cards that come with the integration:
   **Migraine Barometer Log** and **Migraine Barometer Forecast**. There's
   nothing else to download.
5. **Make a dashboard:** Settings > Dashboards > Add dashboard > New
   dashboard from scratch. Give it a name (for example "Migraine") and
   create it.
6. **Add the card:** open the new dashboard, tap the pencil, **Add card**,
   open **By card**, pick **Migraine Barometer Log**, choose the person, and Save. For more
   people, add another card (or another view with one card each). For the
   days ahead, add the **Migraine Barometer Forecast** card the same way.

The Log card shows the person's whole flow: the big "I'm having a migraine"
button, one screen for the attack in progress (medication, aura ended,
severity, notes, check-ins, more details, and the ending), and History (edit,
add or delete past attacks, and CSV export). It follows your Home Assistant
theme.

**Everything saves as you go.** There's no save button to look for: each
change says "✓ Saved" once Home Assistant has it. You can close the card any
time. The attack's screen is there when you come back, until you tap
**Conclude migraine log** or 72 hours have passed since the start. Fill in
what you like, in any order.

**Fixing a mistake.** On the attack's screen:
- **Change start time.** The weather recorded at the start isn't taken again
  for the new time.
- **History**, to change or remove a dose that's already logged. The attack
  in progress is in the list too.
- **This is a new migraine**, if you forgot to conclude the last one. It
  concludes the old log, keeps it in History, and starts a new one.
- **Delete this log**, if it was a mistake. It asks first, and it can't be
  undone.

Concluded too early? **Reopen this log** is under History on the main screen,
and in History itself. It's there for the newest log only, until 72 hours
after its start, and while no other migraine is in progress. Everything
recorded in it is kept, including a Headache eased time, which you can
change or clear.

**Which questions it asks.** Each person has their own set: **Basics**
(such as severity, nausea, sleep and notes), **Common triggers** (such as
alcohol, bright light and screen time) and **Symptom detail** (such as
light sensitivity and where the headache is). All three are on for a new
person, and every question is optional. **Track menstrual cycle?** is off
unless you turn it on. To change them, select the gear next to the person
(**Reconfigure**) > **Change settings**. People added before 0.3.0 keep
the settings they had, which may leave the last two off. The card then says
under More details that they can be switched on, and where.

**Check-ins and quiet hours.** After an attack starts,
Migraine Barometer asks short check-ins (how bad the pain is, and how
well you're managing): 2 hours after the first dose (or after the start,
if no dose was taken by then), 2 hours after each later dose, and the
next day. **Conclude migraine log** ends the log and its check-ins, and
every log ends by itself 72 hours after the start.
Starting a new attack also ends the one before: each person has at most
one migraine in progress, and two people can each have one. The old log
is kept, no end time is made up, and you can still change it or add a
dose in History. A
check-in that falls in the person's **quiet hours** waits until they
end. They're 10 PM (22:00) to 7 AM (07:00) unless you change them: on the Migraine
Barometer page, select the gear next to the person (**Reconfigure**) >
**Change settings**. The end
of quiet hours is also the time used for "Slept it off".

A check-in of "none" or "mild" also fills in **Headache eased**, unless you
set that time yourself. It only counts once there was a headache to ease: a
severity of 1 or more, or a check-in of "moderate" or "severe", recorded
before it. A pain-free check-in during the aura, before the headache starts,
is kept but doesn't count as eased. Check-ins show
in the card; to get a phone notification as well, make an automation
triggered by the event `migraine_barometer_check_in_due` (its data has
the person's name, the entry ID, the kind of check-in and when it was
due).

**When "Attack in progress" turns off.** The person's **Attack in progress**
sensor (`binary_sensor.<person>_attack_in_progress`) is on while a log is
open. With the card, that's from the start until the log is concluded or
deleted, or 72 hours have passed. (Before 0.3.0 it turned off earlier, at the
card's Done for now button, which is gone.)

The `save` action still works for automations that use it: it turns the
sensor off without concluding the log. Check-ins and doses can still be
added, and the card shows the same screen as before.

**Last attack**, **Days since last attack** and **Attacks in last 30 days**
count an attack from its start. Deleting the log takes it back out.

To know whether the headache itself is over, use the person's **Attacks**
calendar (`calendar.<person>_attacks`) instead: it's on while the newest log
isn't concluded and no Headache eased time has passed.

**You can log without the cards too:** every action (start, medication,
update, save, list entries, export and the rest) can be used from
automations, scripts, voice and Developer tools, and each person's device has
**I'm having a migraine** and **Export to CSV** buttons.

**A ready-made dashboard instead of step 6** (one view per person, each
with the Log card; add the Forecast card yourself): on the place's device ("Home") press **Get dashboard**
under Configuration. The "Migraine Barometer dashboard" notification
holds a short text to copy (and a **Download** link to it as a file, for
5 minutes; anyone with the link can use it until then). Open your new dashboard, pencil, three dots >
**Raw configuration editor**, paste over everything, and Save. Or use
Settings > Developer tools > Actions > "Migraine Barometer: Get
dashboard", where you can also pick only some people or turn on **Use the
Calm colors**.

## Card options

Everything here is also in each card's editor.

### Log card options

```yaml
type: custom:migraine-barometer-log-card
person: binary_sensor.alex_attack_in_progress
calm: false
```

| Option | What it does |
|---|---|
| `person` | Required. The person's **Attack in progress** entity. |
| `calm` | Optional. `true` uses the dim colors, inside the card only. Otherwise the card follows your Home Assistant theme. |

Medications, quiet hours and which details to ask about are set for each
person in the integration, not in the card.

### Forecast card options

```yaml
type: custom:migraine-barometer-forecast-card
entity: binary_sensor.alex_attack_in_progress
```

| Option | In the card's editor | What it does |
|---|---|---|
| `entity` | Person or place | Required. A person's **Attack in progress** entity, or one of the place's entities. A place's forecast is always for home and doesn't use anyone's log. |
| `title` | Title | The heading. **Migraine Barometer** unless you change it. |
| `view` | View | `quick` (the default) or `full`, which always shows the full view. |
| `hours` | Chart length | How far ahead the charts go: `72` (the default) or `48`. |
| `show_strip` | Show the charts | `false` hides all the charts. |
| `show_score` | Show labels | `false` hides the labels and scores, how often each label comes up, and what your log shows. |
| `show_header` | Show the header | `false` hides the top row: the title, the person, and whether they're at home or away. |
| `calm` | Calm colors | `true` uses the dim colors, inside the card only. |

## The forecast and your log

The Forecast card describes how unusual the weather and air look for today,
tomorrow and the day after. It isn't a chance of a migraine.
[The research page](research.md#how-the-forecast-cards-score-works) explains
the score.

Each person has three settings for it. On the Migraine Barometer page, select
the gear next to the person (**Reconfigure**) > **Change settings**:

| Setting | What it does |
|---|---|
| **Learn from my log** | On unless you turn it off. Slowly adjusts how much each weather sign counts for this person, from their logged attacks. Off goes back to the general score straight away. |
| **Start after this many attacks** | 6 by default, up to 50. Counts attacks at home that can be compared with past weather. |
| **How much it can change the score** | **Subtle** (the default): each sign can count up to a quarter more or less. **Moderate**: up to half more or less. |

It's not proof of a trigger: with few attacks, most differences are luck.

**Pressure where you are** is a sensor on each person's device: the pressure
at their elevation, at home or away, and its change over 24 hours. When they
travel, the change includes the journey, so driving up a mountain shows as a
fall. It's saved with every attack.

## The city of each attack

An attack's log says where it started only as "Home", the name of one of your
zones or "Away". If you also want the city, state and country, turn on **Save
the city with each attack** for that person, under **Add person** or
**Reconfigure** > **Change settings**. It's off unless you turn it on.

- **Where it comes from:** the **Geocoded Location** sensor of the Home
  Assistant app, on the phone the person is followed by. The phone has
  already worked out the address, so Migraine Barometer contacts nobody and
  never asks the phone. Check in the app's settings that the sensor is on.
- **What's saved:** the city, state and country where the person is when the
  attack is started, even if they enter an earlier start time. The street,
  postal code and full address are never saved.
- **Where it goes:** into the attack's log on your Home Assistant (and so into
  its backups), and into CSV exports. It isn't on the dashboard, in the
  calendar or in diagnostics.
- **When it's left empty:** if it isn't sure. That's when the sensor is
  missing, or its position is more than 1 km from home (at home) or from the
  person's tracker (anywhere else). Away from home it's also left empty if the
  phone last sent it more than 2 hours ago or before Home Assistant started,
  or if the app is set to send only zone names. If the person is also followed
  by something other than the phone app, such as a router, the city is empty
  whenever that's the tracker in use.
- **Past attacks** added more than an hour after they started get no city.
- **Turning it off** stops it for new attacks. Cities already saved stay in
  the log.

## Exporting to CSV

Use **Export to CSV** on a person's device or in the Log card's History. The
file opens in Excel, Google Sheets or LibreOffice, with one row per attack.

If text such as a note, a name or a medication starts with `=`, `+`, `-` or
`@`, the file has a `'` in front of it. Without that, a spreadsheet could run
the text as a formula. Numbers, such as a pressure change of -3.2, are never
changed.

The file holds health information, so think before you share it. It also says
whether each attack started at home, in one of your zones (by name) or away,
how many km from home, and the city, state and country if you
[turned that on](#the-city-of-each-attack). It never holds coordinates.

## Importing an export

An administrator can add the attacks in one of these files back to a person's
log, for example after a reinstall. It reads only files made with **Export to
CSV**, not logs from other apps.

1. On the Migraine Barometer page, select the gear next to the person
   (**Reconfigure**) > **Import attacks**.
2. Pick the file. If it holds more than one person, pick whose attacks to add.
3. Check the preview. Nothing is saved until you select **Submit**.

- **It only adds.** An attack that's already in the log is skipped, even if
  the file has it differently. So is one that starts in the same minute as an
  attack in the log. A row that can't be read is left out, and the preview
  says which row and why.
- **Attacks you deleted after making the file come back.**
- **Everything you logged comes back**, with the weather and any city in the
  file, even if that question group or the city is now turned off for the
  person. Coordinates of attacks away from home don't, because they're never
  exported.
- Imported attacks are always concluded, so a migraine in progress isn't
  affected.
- **Learn from my log** uses the imported attacks. It compares them with the
  weather at your current home, so attacks from when you lived somewhere else
  can mislead it.
- **To take it back,** use **Reconfigure** > **Undo last import**. It removes
  the attacks that import added, except any you've changed since.
- Use the original file. If you saved it again in a spreadsheet, choose the
  format "CSV UTF-8". A file can be up to 5 MB and 10,000 attacks.

## Optional: the Calm colors

A dim navy and amber look for using the card during an attack. Tick
**Calm colors** in either card's editor (or add `calm: true` to the card's
YAML). It changes only the card's own colors; there's nothing to
install, and the rest of Home Assistant keeps your theme.

The older **Migraine Barometer Calm theme**
(`dashboards/themes/migraine_barometer_calm.yaml`) still works as an
ordinary Home Assistant theme if you want a whole dashboard dimmed and
with larger text, but the card doesn't need it. Install it the usual
way: copy it into a `themes` folder next to `configuration.yaml`, make
sure `configuration.yaml` has `frontend: themes: !include_dir_merge_named
themes`, restart, then pick it for the dashboard's view (view settings >
Theme) or in your profile.

## Units
Readings start in your Home Assistant unit system (or the units picked
when the place was added). To change one, open the sensor, then the cog,
and pick another unit. **Each sensor keeps its own unit,** so if you
change Temperature, change Temperature change 24 h too, or they'll show
different units. Changes are converted as differences: a change of 5 °C
is 9 °F.

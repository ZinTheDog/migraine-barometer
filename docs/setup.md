# Setting up Migraine Barometer

## The short version: 6 steps

1. **Install** Migraine Barometer ([docs/install.md](install.md) has both
   ways: the Marketplace, or copying the folder yourself), then restart
   Home Assistant.
2. **Add the place:** Settings > Devices & services > Add integration >
   Migraine Barometer. The first screen asks only for a name ("Home" is
   fine); it uses your home location.
3. **Add each person:** on the Migraine Barometer page, choose **Add
   person**. Pick their medications, which details they want to log, and
   their **quiet hours** (below). (Repeat for each person.)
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
button, the follow-ups while an attack is open (medication, severity,
aura ended, notes, Done for now or Discard, check-ins, and Conclude
migraine log), and History (edit, add
or delete past attacks, and CSV export). It follows your Home Assistant
theme.

**Check-ins and quiet hours.** After an attack starts,
Migraine Barometer asks short check-ins (how bad the pain is, and how
well you're managing): 2 hours after the first dose (or after the start,
if no dose was taken by then), 2 hours after each later dose, and the
next day. **Done for now** saves what you've logged without ending it,
so check-ins and doses can still be added; **Conclude migraine log**
ends it, and every log ends by itself 72 hours after the start.
Starting a new attack also ends the one before: each person has at most
one migraine in progress, and two people can each have one. The old log
is kept, no end time is made up, and you can still change it or add a
dose in History. A
check-in that falls in the person's **quiet hours** waits until they
end. They're 10 PM (22:00) to 7 AM (07:00) unless you change them: on the Migraine
Barometer page, open the person's three dots > **Reconfigure**. The end
of quiet hours is also the time used for "Slept it off". Check-ins show
in the card; to get a phone notification as well, make an automation
triggered by the event `migraine_barometer_check_in_due` (its data has
the person's name, the entry ID, the kind of check-in and when it was
due).

**"Attack in progress" turns off at Done for now.** The person's
**Attack in progress** sensor (`binary_sensor.<person>_attack_in_progress`)
is on only while a log is open, before Done for now. After Done for now
it turns off, although the log isn't concluded yet: check-ins and doses
can still be added until you tap Conclude migraine log or 72 hours pass.
If an automation needs to know that the attack is still going after
Done for now, use the person's **Attacks** calendar
(`calendar.<person>_attacks`) instead: it's on while the newest log isn't
concluded and no Headache eased time has passed, and turns off when the
log is concluded or the headache has eased.

**You can log without the cards too:** every action (start, medication,
update, save, list entries, export and the rest) can be used from
automations, scripts, voice and Developer tools, and each person's device has
**I'm having a migraine** and **Export to CSV** buttons.

**A ready-made dashboard instead of step 6** (one view per person, each
with the Log card; add the Forecast card yourself): on the place's device ("Home") press **Get dashboard**
under Configuration. The "Migraine Barometer dashboard" notification
holds a short text to copy (and a **Download** link to it as a file, for
5 minutes, only for you). Open your new dashboard, pencil, three dots >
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

Each person has three settings for it. On the Migraine Barometer page, open
the person's three dots > **Reconfigure**:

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

## Exporting to CSV

Use **Export to CSV** on a person's device or in the Log card's History. The
file opens in Excel, Google Sheets or LibreOffice, with one row per attack.

If text such as a note, a name or a medication starts with `=`, `+`, `-` or
`@`, the file has a `'` in front of it. Without that, a spreadsheet could run
the text as a formula. Numbers, such as a pressure change of -3.2, are never
changed.

The file holds health information, so think before you share it.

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

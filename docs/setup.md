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
4. **Install the cards.** The dashboard is the **Migraine Barometer Log**
   card, a separate download: Settings > Marketplace > three dots > Custom
   repositories, add `https://github.com/ZinTheDog/migraine-barometer-cards`
   with type **Dashboard**, then download it. The Marketplace adds it to
   your dashboards' resources. Reload the page in your browser or app.
5. **Make a dashboard:** Settings > Dashboards > Add dashboard > New
   dashboard from scratch. Give it a name (for example "Migraine") and
   create it.
6. **Add the card:** open the new dashboard, tap the pencil, **Add card**,
   pick **Migraine Barometer Log**, choose the person, and Save. For more
   people, add another card (or another view with one card each).

The card shows the person's whole flow: the big "I'm having a migraine"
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
ends it, and every log ends by itself 72 hours after the start. A
check-in that falls in the person's **quiet hours** waits until they
end. They're 22:00 to 07:00 unless you change them: on the Migraine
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

**The card is required for the dashboard.** Without it, the integration
still works: every action (start, medication, update, save, list entries,
export and the rest) can be used from automations, scripts, voice and
Developer tools, and each person's device keeps its **I'm having a
migraine** and **Export to CSV** buttons.

**A ready-made dashboard instead of step 6** (one view per person, each
with the card): on the place's device ("Home") press **Get dashboard**
under Configuration. The "Migraine Barometer dashboard" notification
holds a short text to copy (and a **Download** link to it as a file, for
5 minutes, only for you). Open your new dashboard, pencil, three dots >
**Raw configuration editor**, paste over everything, and Save. Or use
Settings > Developer tools > Actions > "Migraine Barometer: Get
dashboard", where you can also pick only some people or turn on **Use the
Calm colors**.

## Optional: the Calm colors

A dim navy and amber look for using the card during an attack. Tick
**Calm colors** in the card's editor (or add `calm: true` to the card's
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
change Temperature, change Temperature change 24 h and Temperature range
24 h too, or they'll show different units. Changes and ranges are
converted as differences: a change of 5 °C is 9 °F.

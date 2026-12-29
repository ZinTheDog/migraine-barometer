<div align="center">
<center>

![Migraine Barometer logo](custom_components/migraine_barometer/brand/icon.png)

</center>
</div>

# Migraine Barometer

Log migraine attacks in Home Assistant with one tap, keep a record of the
weather and air quality around each one, and see how unusual the weather
looks for the next few days.

It works for one person or several in the same home. There's no account to
create, and your log stays on your own Home Assistant.

> **Not medical advice.** Migraine Barometer keeps a record and describes
> the weather. It doesn't diagnose, predict or treat migraine, and it
> doesn't replace advice from a doctor.
>
> The forecast doesn't predict migraines. It highlights weather patterns
> that are unusual for where you are and the time of year. As you log attacks,
> it compares them with the weather on those days and adjusts a little to the
> patterns in your own log. Those patterns can be chance, especially with only
> a few attacks.

![The Log card in a dark theme: the big "I'm having a migraine" button, a migraine in progress with its medication, and a 2-hour check-in that offers to send and conclude](docs/images/log-card-dark.png)

## What it does

It comes with two dashboard cards: the **Log card**, for logging an attack and
looking back at past ones, and the **Forecast card**, for the days ahead.

**Logging**
- **Starts a log with one tap.** Press **I'm having a migraine** and add
  the rest when you feel able to: medication, severity, when the aura
  ended, symptoms, possible triggers and notes. Everything saves as you go,
  so you can close it any time and come back.
- **Lets you fix mistakes.** Change the start time, delete a log you didn't
  mean to start, or reopen your newest log if you concluded it too early
  (within 72 hours of its start).
- **Records the conditions for you.** Each log keeps the air pressure and
  how it changed over the past 3 to 48 hours, plus temperature, humidity,
  wind gusts, sunlight, elevation and air quality (PM2.5, nitrogen dioxide
  and ozone).
- **Checks in afterward.** Short questions about pain and how well you're
  managing: two hours after the start or a dose, and the next day. They wait
  until your quiet hours are over.
- **Easy on the eyes.** The cards follow your theme, or can use dim navy and
  amber **Calm colors** for when bright screens hurt.
- **Can save where each attack started.** Turn on **Save the city with each
  attack** for a person to keep the city, state and country from their
  phone. It's off unless you turn it on.
  [How it works](docs/setup.md#the-city-of-each-attack)
- **Keeps the history yours.** Edit, add or delete past attacks, see them on
  a calendar, and export everything to CSV. An administrator can bring that
  file back in, for example after a reinstall: select the gear next to the
  person (**Reconfigure**) > **Import attacks**. **Undo last import** takes
  it back. [How importing works](docs/setup.md#importing-an-export)
- **Works with automations.** Everything you can log is also a Home
  Assistant action, so you can use a phone notification, a button or a voice
  assistant.

In Calm colors, with History on the right:

![The Log card in its dim navy and amber Calm colors: the start button, a migraine in progress with its medication, and the History screen for editing a past attack](docs/images/log-card-calm-history.png)

And in a light theme:

![The same three screens as in the dark theme, in a light theme](docs/images/log-card.png)

**Following each person**
- **Weather where you are.** When someone is outside the home area (20 miles
  or 32 km unless you change it), their log and forecast use the weather
  where they are.
- **Pressure where you are.** A sensor for each person with the pressure
  they're actually in, not adjusted to sea level. It follows them from home
  to wherever they travel, so its 24-hour change includes a drive up a
  mountain as well as the weather.

**Looking ahead**

The Forecast card covers today, tomorrow and the day after. Each day gets
one of three labels, **Typical**, **Notable** or **Very notable**, from a
score between 0 and 10.

- **It says how unusual the weather and air look for your place** at this
  time of year, compared with about 10 years of past weather there. The same
  pressure fall counts for more where such falls are rare.
- **Pressure falls count most.** Very large rises, unusual warmth and air
  quality count less. Unusually cold winter days count only if your own log
  supports it, because studies disagree about them.
- **It gives its reasons** in plain words, with the actual amounts.
- **It adjusts gently to your log.** Once 6 of your attacks at home can be
  compared with past weather, each sign can count up to a quarter more or
  less for you. You can start this later, make it stronger or turn it off
  for each person.

The quick view shows today at a glance, with a small chart of the pressure
changes. A dot marks what counted toward the label:

![The Forecast card's quick view three times: a Very notable day in a dark theme, the same day in Calm colors, and a Notable day in a light theme](docs/images/forecast-card.png)

Tap it for the full view, with the reasons, the scores and an hourly chart of
pressure and gusts:

![The Forecast card's full view in a dark theme, in Calm colors and in a light theme: the label with its score, the reasons, the next two days, two charts, and what the person's log shows so far](docs/images/forecast-card-full.png)

All the screenshots use made-up data.

**The score isn't your chance of a migraine.** A Very notable day can pass
without one, and an attack can come on a Typical day. The weights are our own
judgement, guided by the studies below but not taken from them.
[How the score works](docs/research.md#how-the-forecast-cards-score-works)
has the details.

Weather and air quality come from [Open-Meteo](https://open-meteo.com), or
from your own sensors if you pick them. The forecast and the past weather
always come from Open-Meteo. Lightning is recorded only if you have a
lightning sensor.

## What you need

- **Home Assistant 2026.12 or newer.**
- **An internet connection** for the forecast. Logging works without one.

<!-- ha-marketplace:exclude-start -->
## Install

This uses the Marketplace (HACS, built into Home Assistant). The first time,
it asks you to connect a GitHub account. To copy the files yourself, see
[docs/install.md](docs/install.md).

[![Open this repository in the Marketplace (HACS) on your Home Assistant](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=ZinTheDog&repository=migraine-barometer&category=integration)

Or do it by hand: go to **Settings > Marketplace > Add from link**, paste
`https://github.com/ZinTheDog/migraine-barometer` and select **Add** (type
**Integration**, if it asks). Open it in the list and select **Install**.
<!-- ha-marketplace:exclude-end -->

## Set it up

1. If Home Assistant asks you to restart after installing, do that first.
2. Go to **Settings > Devices & services > Add integration** and choose
   **Migraine Barometer**. It uses your home location. This button starts the
   same setup:

   [![Add Migraine Barometer to your Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=migraine_barometer)

3. Choose **Add person** for each person who'll log attacks.
4. **Reload the page.** On a phone, fully close the Home Assistant app and
   reopen it. This loads the cards.
5. Edit a dashboard, choose **Add card** and open **By card**. Pick
   **Migraine Barometer Log** and choose the person. Do the same with **Migraine Barometer Forecast** to see
   the days ahead.

The past weather for the forecast downloads by itself in the background after
Home Assistant starts. Until it's done, the score uses simple fixed steps for
pressure and says so.

[docs/setup.md](docs/setup.md) goes through setup in more detail, with every
card option and a ready-made logging dashboard for several people.

## Tips

### Show each person their own cards

If several people log attacks, you can put everyone's cards on one dashboard
and have each person see only their own. Everyone needs their own Home
Assistant sign-in for this.

1. Add a **Migraine Barometer Log** card and a **Migraine Barometer Forecast**
   card for each person.
2. Edit a card and open its **Visibility** tab.
3. Choose **Add condition**, then **User**, and select that person's account.
4. Save, and do the same for the other cards.

Then sign in as each person to check. While you're editing the dashboard, you
see every card. A shared account, such as one on a wall tablet, sees a card
only if you select that account too.

**This tidies the dashboard. It doesn't make a log private.** Anyone who can
sign in can still reach every person's log in other ways. See
[Privacy](#privacy).

## Update

Update Migraine Barometer in the Marketplace and restart Home Assistant. Then
reload the page. On a phone, fully close the Home Assistant app and reopen it.
Your logged attacks are kept.

**Coming from 0.1?** Some sensors are gone in 0.2, such as the pressure
change over 3, 6, 12 and 48 hours. If an automation or dashboard uses one,
change it before you update. [CHANGELOG.md](CHANGELOG.md) lists them all.

## What it doesn't do

- **It doesn't predict attacks.** Studies find that weather has a small
  effect on migraine, and that it differs between people. The forecast score
  describes the weather, not you.
- **It doesn't prove what triggers your attacks.** With a few attacks, most
  patterns are luck, so the adjustments from your log are kept small.
- **It doesn't send phone notifications by itself.** It fires an event when
  a check-in is due, which your own automation can use. See
  [docs/setup.md](docs/setup.md). There are no weather alerts.
- **It compares with past weather only at home.** When you travel, the
  forecast uses simple fixed steps for pressure and leaves out warmth and air
  quality.
- **It supports one home** for now, with as many people as you like.
- **It doesn't import** a log from another app, only
  [its own CSV exports](docs/setup.md#importing-an-export).
- **It's in English only** for now.

## Privacy

**What leaves your home**
- Only requests to Open-Meteo: a location rounded to two decimal places
  (about 1 km), the list of readings wanted and, for past weather, the dates.
  The location is your home's or, while someone you've added is outside the
  home area, theirs. No name, city, account or log data is sent. Like any website,
  Open-Meteo sees your public IP address.
- You can turn online data off and use only your own sensors. There's no
  forecast then.
- There are no analytics, and the cards load nothing from the internet.

**What stays on your Home Assistant**
- The cards store nothing in your browser, and never show coordinates.
- The log is in Home Assistant's own storage folder, so it's in your Home
  Assistant backups too.
- If an attack started outside the home area, its log keeps that rounded
  location (the coordinates). They're never shown on the dashboard, in the
  calendar or in exports.
- **The city, state and country are saved only if you turn that on** for a
  person (**Save the city with each attack**, off by default). They come from
  the Home Assistant app on that person's phone, and are kept in the log and
  written to CSV exports. They're never shown on the dashboard or in the
  calendar, and Migraine Barometer doesn't send them anywhere. The street,
  postal code and full address are never saved.
- Adjusting the score to your log happens on your Home Assistant.
- While a log is open, a short summary (such as severity and medication)
  can appear in Home Assistant's history, which is normally cleared after
  10 days. If you also send your history to another database, such as
  InfluxDB, it stays there until you delete it.
- Exports go to the private media folder. Their download links work for
  5 minutes, and anyone with the link can download the file until then, so
  don't share it. An export holds everything logged, including whether you were at
  home, in one of your zones (by name) or away, how far from home you were
  and, if you turned it on, the city.
- A file you import is read on your Home Assistant, and the uploaded copy is
  deleted straight after.
- Diagnostics files leave out names, places and everything you've logged.

**Who can see it**
- **Anyone who can sign in to your Home Assistant can read every person's
  log**, even with a read-only account.
- **Every normal account can also change, delete and export every person's
  log**, not only admins. A read-only account can't change or delete
  anything, but it can list and export the logs.
- **Only administrators can import a file** or undo an import.
- Keep that in mind if you share your Home Assistant with others.

Removing the integration doesn't delete your log.
[docs/install.md](docs/install.md) explains how to delete it for good.

## Help and feedback

Some things may still change between versions until 1.0.
[CHANGELOG.md](CHANGELOG.md) lists what's new.

Found a problem or have an idea?
[Open an issue](https://github.com/ZinTheDog/migraine-barometer/issues).
For a problem, attach the diagnostics file (**Settings > Devices & services >
Migraine Barometer > ⋮ > Download diagnostics**). Issues are public, so
please don't post your CSV export or anything else about your health, and
check screenshots for names before you share them. If a card doesn't appear,
see [Troubleshooting](docs/install.md#9-troubleshooting).

Bug reports and ideas are the best way to help.

## The research behind it

These published studies shaped what Migraine Barometer records and what the
forecast looks at, and why it doesn't claim to predict attacks. Overall, the links they found are small and
differ from person to person.

**Air pressure, weather and air quality**
- [Portt et al. 2026](https://doi.org/10.1097/EE9.0000000000000475),
  *Environmental Epidemiology*: 7,418 people in Ontario. Attacks were
  slightly more likely with large pressure swings, cold winter days, hot
  summer days, nitrogen dioxide and ozone.
- [Li et al. 2025](https://doi.org/10.1007/s00415-025-13078-0), *Journal of
  Neurology*: a review pooling earlier studies. It found small links for
  temperature and pressure, and no significant link for humidity.
- [Kimoto et al. 2011](https://doi.org/10.2169/internalmedicine.50.5640),
  *Internal Medicine*: 28 people for a year. A pressure fall of more than
  5 hPa by the next day went with more headache days, but only in people who
  called themselves weather-sensitive.
- [Okuma et al. 2015](https://pubmed.ncbi.nlm.nih.gov/26702379/),
  *SpringerPlus*: 34 people as a typhoon passed. Attacks were most frequent
  when pressure was 6 to 10 hPa below standard.
- [Szyszkowicz et al. 2009](https://pubmed.ncbi.nlm.nih.gov/19819836/),
  *International Journal of Occupational Medicine and Environmental Health*:
  emergency visits for migraine and headache, compared with air pollution.
- [Arngrim et al. 2016](https://doi.org/10.1093/brain/awv359), *Brain*: very
  low oxygen brought on migraine-like attacks in 8 of 15 people who have
  migraine with aura. The levels were far below those of everyday travel.

**Why it doesn't predict**
- [Hoffmann et al. 2015](https://doi.org/10.1002/acn3.139), *Annals of
  Clinical and Translational Neurology*: 13 of 100 people were
  weather-sensitive, in different directions, and individual attacks couldn't
  be predicted.
- [Holsteen et al. 2020](https://doi.org/10.1111/head.13960), *Headache*:
  forecasts from 178 people's daily diaries did little better than chance.
- [Zebenholzer et al. 2011](https://doi.org/10.1177/0333102410385580),
  *Cephalalgia*: 238 people's diaries. No weather link held up once the
  number of comparisons was taken into account.

**Check-ins and how long a log stays open**
- [Diener et al. 2019](https://doi.org/10.1177/0333102419828967),
  *Cephalalgia*: the International Headache Society's guidelines for
  treatment trials, which check pain two hours after treatment.
- [International Classification of Headache Disorders, 3rd edition
  (2018)](https://doi.org/10.1177/0333102417738202), *Cephalalgia*: an
  untreated migraine attack lasts 4 to 72 hours, so a log closes by itself
  after 72.

[docs/research.md](docs/research.md) goes further: what each study found, its
limits, where studies disagree, and how to read your own data with care.

## Credits and license

- [Weather data by Open-Meteo.com](https://open-meteo.com/), under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Air quality data
  by Open-Meteo.com and CAMS (Copernicus Atmosphere Monitoring Service).
  Migraine Barometer works out changes, ranges and averages from this data.
  Open-Meteo's free service is for non-commercial use.
- Licensed under the [GNU General Public License v3.0](LICENSE) (GPL-3.0).

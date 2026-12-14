<div align="center">

![Migraine Barometer logo](custom_components/migraine_barometer/brand/icon.png)

</div>

# Migraine Barometer

Log migraine attacks in Home Assistant with one tap, and keep a record of
the weather and air quality around each one.

It works for one person or several in the same home. There's no account to
create, and your log stays on your own Home Assistant.

> **Not medical advice.** Migraine Barometer keeps a record. It doesn't
> diagnose, predict or treat migraine, and it doesn't replace advice from a
> doctor.

## What it does

- **Starts a log with one tap.** Press **I'm having a migraine** and add
  the rest when you feel able to: medication, severity, when the aura
  ended, symptoms, possible triggers and notes.
- **Records the conditions for you.** Each log keeps the air pressure and
  how it changed over the past 3 to 48 hours, plus temperature, humidity,
  wind gusts, elevation and air quality (PM2.5, nitrogen dioxide and ozone).
- **Checks in afterward.** Short questions about pain and how well you're
  managing: two hours after the start or a dose, and the next day. They wait
  until your quiet hours are over.
- **Follows each person.** When someone is outside the home area (20 miles
  or 32 km unless you change it), their log uses the weather where they are.
- **Keeps the history yours.** Edit, add or delete past attacks, see them on
  a calendar, and export everything to CSV.
- **Works with automations.** Everything you can log is also a Home
  Assistant action, so you can use a phone notification, a button or a voice
  assistant.

Weather and air quality come from [Open-Meteo](https://open-meteo.com), or
from your own sensors if you pick them. Lightning is recorded only if you
have a lightning sensor.

## What you need

- **Home Assistant 2026.12 or newer.**
- **The Migraine Barometer cards**, a separate download that gives you the
  screen for logging:
  [migraine-barometer-cards](https://github.com/ZinTheDog/migraine-barometer-cards).
  Without them you can still log through actions, but there's no logging
  screen.

## Install

Steps 1 and 2 use the Marketplace (HACS). To copy the files yourself, see
[docs/install.md](docs/install.md).

**1. Download the integration**

[![Open this repository in the Marketplace (HACS) on your Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=ZinTheDog&repository=migraine-barometer&category=integration)

Or do it by hand: in the Marketplace, open the ⋮ menu > **Custom
repositories**, paste `https://github.com/ZinTheDog/migraine-barometer`,
and choose the type **Integration**. Download it, then restart Home
Assistant.

**2. Download the cards**

Do the same with `https://github.com/ZinTheDog/migraine-barometer-cards`
and the type **Dashboard**, then reload the page.

**3. Set it up**

Go to **Settings > Devices & services > Add integration** and choose
**Migraine Barometer**. It uses your home location. Then choose **Add
person** for each person who'll log attacks.

**4. Make the dashboard**

Edit a dashboard, choose **Add card**, pick **Migraine Barometer Log** and
choose the person.

[docs/setup.md](docs/setup.md) goes through setup in more detail, including
a ready-made dashboard for several people.

## What it doesn't do

- **It doesn't predict attacks or give a risk score.** Studies find that
  weather has a small effect on migraine, and that it differs between
  people. A number that looked like a prediction would promise more than the
  evidence supports.
- **It doesn't look for patterns for you yet.** You can export your log and
  explore it yourself.
- **It doesn't send phone notifications by itself.** It fires an event when
  a check-in is due, which your own automation can use. See
  [docs/setup.md](docs/setup.md).
- **It doesn't import** a log from another app.
- **It's in English only** for now.

Next up: a Forecast card that shows how unusual the coming days' weather
looks for your area. Translations are planned before 1.0.

## Privacy

**What leaves your home**
- Only requests to Open-Meteo: a location rounded to two decimal places
  (about 1 km) and the list of readings wanted. No name, account or log data
  is sent. Like any website, Open-Meteo sees your public IP address.
- You can turn online data off and use only your own sensors.
- The integration has no analytics.

**What stays on your Home Assistant**
- The log is in Home Assistant's own storage folder, so it's in your Home
  Assistant backups too.
- If an attack started outside the home area, its log keeps that rounded
  location. It's never shown on the dashboard, in the calendar or in
  exports.
- While a log is open, a short summary (such as severity and medication)
  can appear in Home Assistant's history, which is normally cleared after
  10 days.
- Exports go to the private media folder. Their download links work for
  5 minutes.
- Diagnostics files leave out names, places and everything you've logged.

**Who can see it**
- **Anyone who can sign in to your Home Assistant can read every person's
  log.** Keep that in mind if you share your Home Assistant with others.

Removing the integration doesn't delete your log.
[docs/install.md](docs/install.md) explains how to delete it for good.

## Help and feedback

This is an early release, so some things may still change between versions.
[CHANGELOG.md](CHANGELOG.md) lists what's new.

Found a problem or have an idea?
[Open an issue](https://github.com/ZinTheDog/migraine-barometer/issues).
For a problem, attach the diagnostics file (**Settings > Devices & services >
Migraine Barometer > ⋮ > Download diagnostics**). Issues are public, so
please don't post your CSV export or anything else about your health.

Bug reports and ideas are the best way to help. Please don't send code (pull
requests) for now.

## The research behind it

These published studies shaped what Migraine Barometer records, and why it
doesn't claim to predict attacks. Overall, the links they found are small and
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
- [Okuma et al. 2015](https://doi.org/10.1186/s40064-015-1592-4),
  *SpringerPlus*: 34 people as a typhoon passed. Attacks were most frequent
  when pressure was 6 to 10 hPa below standard.
- [Szyszkowicz et al. 2009](https://doi.org/10.2478/v10001-009-0024-5),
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

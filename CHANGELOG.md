# Changelog

What changed for someone using Migraine Barometer, newest first.

> This is an early release. Settings, entities and the dashboard can still
> change between 0.x versions. Your logged attacks are kept.

## 0.1.1
- **CSV exports open correctly in Excel.** The file now starts with a UTF-8
  marker, so units such as °C and μg/m³, and anything typed with accents,
  no longer show as garbled characters like "Â°C". Column names are
  unchanged.

## 0.1.0
The first public release. Use it with
[Migraine Barometer Cards](https://github.com/ZinTheDog/migraine-barometer-cards)
0.1.0.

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

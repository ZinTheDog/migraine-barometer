# The research behind Migraine Barometer

Many people with migraine say the weather sets off their attacks. This
page explains what published research has found about that, why the
findings are hard to turn into a forecast for any one person, and how
Migraine Barometer uses the research. It also says what the integration
deliberately doesn't claim.

It's written for a general reader.

> **Not medical advice.** Migraine Barometer is a journal and a weather
> log. It doesn't diagnose, predict, prevent or treat migraine, and
> nothing on this page or in the integration should replace advice from
> a doctor or other health professional. If your attacks change, become
> more frequent or come with new symptoms, talk to a health
> professional.

---

## In short
- Studies find links between migraine and some weather and air-quality
  measures, especially **changes in air pressure (in both directions)**,
  **temperature**, and **nitrogen dioxide and ozone**. The evidence for
  fine particles (PM2.5) is weaker and mixed.
- The links are **small** on average, **differ from person to person**,
  and sometimes **point in opposite directions** for different people.
- Attempts to **predict** an individual's attacks from the weather or from
  daily triggers have scored **close to chance**.
- So Migraine Barometer **records** the conditions around each attack and
  **describes** how unusual the coming weather is, instead of warning you
  about an attack. Your own log is what can show whether, and how, the
  weather matters for you.

---

## What the studies found

The studies were checked against their bibliographic records (Europe
PMC, PubMed Central) on 2026-12-10, and Kimoto 2011 and Portt 2026
against their full texts on 2026-12-12. The findings below are what the
abstracts or full texts say, in our own words; where a figure couldn't
be confirmed, this page says so rather than filling one in.

### Air pressure: changes, in both directions
- **Kimoto et al. 2011** followed **28 people** for a year with headache
  diaries. 18 described themselves as weather-sensitive in an interview,
  and 10 didn't. The study compared the **daily mean pressure** on each
  headache day with the days two and one before it and the days one and
  two after it, grouping each change as a rise of more than 5 hPa, a fall
  of more than 5 hPa, or in between.
  - **A fall of more than 5 hPa from the headache day to the next day**
    went with more headache days (odds ratio 1.27), **only in the
    weather-sensitive group**.
  - A rise of more than 5 hPa from the headache day to two days later
    went with fewer headache days (odds ratio 0.78 in all 28 people, 0.84
    in the weather-sensitive group).
  - Nothing was significant in the group who didn't call themselves
    weather-sensitive, for changes in the days **before** a headache, or
    for the pressure level itself.
  - **Limits:** it's small; it made many comparisons, and the paper
    doesn't mention correcting for that; and it counted headache days,
    not only the day an attack started, so the authors say the fall may
    make attacks last longer or feel worse rather than start them.
  - This is why the integration tracks the **forecast** change for the
    next 24 hours: the change that mattered came **after** the headache
    day.
- **Portt et al. 2026**, a case-time series study of **7,418 people**
  (69,808 attacks logged in a smartphone app, Ontario, 2017–2019),
  measured the pressure change as **today's 07:00 value minus
  yesterday's**. The link wasn't a straight line, and the paper gives no
  single odds ratio for pressure, only a figure and a description.
  - **On the same day**, attacks were more likely after a **drop of
    10–20 hPa**, or after a **rise of 20 hPa or more**. There was little
    evidence of effects on later days.
  - **Over the same day and the next three together**, the odds were
    highest after a drop of about **20 hPa** (an odds ratio of roughly
    1.2, read by eye from the paper's figure, so approximate) and lower
    after rises.
  - Changes of about 5 hPa were **ordinary** where the study took place:
    the middle half of all 24-hour changes spanned 9.4 hPa, centered
    close to zero.
- **Li et al. 2025**, a meta-analysis (a study that pools the results of
  many earlier studies), found a **small pooled effect for pressure**: an
  odds ratio of **1.07** (1.01–1.15). The abstract doesn't say whether
  that is for the level or the change of pressure, and we haven't been able
  to check the full text of this paper.

### Air pressure: low absolute pressure
- **Okuma et al. 2015** followed **34 people** for 19 days while a typhoon
  passed. Attacks were most frequent when pressure was **6–10 hPa below
  the 1013 hPa standard**. It is small, from one hospital, and isn't
  cited here for anything about aura: the paper contradicts itself on
  whether people with aura were affected more.

### Temperature
- **Li et al. 2025** found a pooled **odds ratio of 1.15** for
  temperature. An odds ratio compares the odds of an attack with and
  without the exposure: 1.15 means the odds were about 15 % higher, and
  1.0 would mean no difference.
- **Portt et al. 2026** found that in **winter**, a day 10 °C colder went
  with an odds ratio of **1.06** (1.04–1.07) on the same day. In
  **summer**, a day 10 °C warmer went with **1.09** (1.05–1.13) on the
  same day, then with lower odds for the next three days.
- **Cold winter days: the studies conflict.** Portt 2026 found a small
  same-day link with colder winter days, but Mukamal 2009 found higher
  temperatures, not lower, in the 24 hours before severe headache visits.
  So the forecast card's score gives unusual winter cold **no weight by
  default** and lets it count only when a person's own log supports it.
  Unusual warmth counts in any season (see the score section below).

### Humidity
- Humidity is studied often, but **Li et al. 2025 found no significant
  pooled effect.** The integration tracks it for completeness, so your own
  log can test it.

### Wind gusts and storm fronts
- Wind and storm fronts are commonly reported as triggers. **None of the
  studies cited here measures them directly**, so wind gusts are tracked
  only so that personal analysis can test them.

### Air quality
- **Portt et al. 2026** found **nitrogen dioxide (NO₂) and ozone** linked
  with attacks a day or two later: the previous days' levels mattered.
  - **NO₂**, per 10 ppb: an odds ratio of **1.06** (1.03–1.08) one day
    later. Over the same day and the next three together, it wasn't
    significant.
  - **Ozone**, per 10 ppb: **1.05** (1.04–1.06) one day later and
    **1.03** (1.02–1.03) two days later, and significant over the four
    days together.
  - For both, the odds were below 1 on the third day.
  - It found **no link with PM2.5** (fine particles).
- **Szyszkowicz et al. 2009** studied **emergency department visits** for
  migraine and headache in several Canadian cities. In women's migraine
  visits, **PM2.5 was linked in the cold season, 2 days later**, and
  sulphur dioxide in the warm season; in men's headache visits, NO₂ was
  linked in the warm season on the same day. These are counts of hospital
  visits across a population, not individuals' attacks, and the study
  **didn't look at ozone**.
- **PM2.5 rests on weak, mixed evidence.** Its only support here is that
  cold-season, 2-day-lag link in women's emergency visits (Szyszkowicz
  2009); Portt 2026 found no link. Li 2025's pooled odds ratio for PM2.5
  is 1.04. It's tracked so that your own log can test it.

### Lightning
- Lightning is a commonly reported trigger, but **no study cited here
  measures it.** It's tracked only if you have your own lightning sensor,
  so personal analysis can test it. The look-back window (3 hours by
  default) is a user setting, not a value from research.

### Elevation and oxygen
- **Arngrim et al. 2016** (in the journal *Brain*) gave people with
  migraine with aura air with less oxygen in it (normobaric hypoxia),
  lowering their blood oxygen saturation to **70–75 %**. **8 of 15**
  had migraine-like attacks, against **1** after a sham (dummy) session.
- Those oxygen levels are **far beyond everyday travel**, so this study
  doesn't show that ordinary trips to higher ground trigger attacks. The
  integration records elevation and the pressure you actually experience
  (surface pressure) so that you can look at it in your own data, and
  uses no threshold for it.

### Overall size of the effects
Across the studies, the effects are small. Li 2025's pooled odds ratios
run from **1.04** (PM2.5) to **1.15** (temperature). Portt 2026 puts the overall size of its
associations at **2–9 % higher odds**, across all its exposures rather
than for pressure alone.

---

## Why predicting your own attacks is hard
- **Effects differ between people.** **Hoffmann et al. 2015** found that
  weather sensitivity **differs between people and is rare**, and some
  people react in opposite directions to the same change. A population
  average can hide that: a small average effect can be a large effect in
  a few people and none in most.
- **The effects are small.** With odds ratios like those above, weather
  shifts the odds of an attack only a little, and many other things
  (sleep, stress, hormones, food, medication) change at the same time.
- **Forecasts from triggers score close to chance.** **Holsteen et al.
  2020** tried to forecast individuals' attacks from the triggers they
  noted each day, and reached a **C-statistic of about
  0.56**. A C-statistic measures how well a forecast separates days with
  an attack from days without: 0.5 is a coin toss and 1.0 is perfect.
  Hoffmann 2015 concluded that individual attacks couldn't be predicted
  from the weather. A 2026 model did better at forecasting the next day's
  headaches (Faisal et al. 2026), but it mostly used people's recent
  headaches and had no weather data.

---

## Why the integration describes the weather, instead of warning
Given those findings, a built-in warning such as "pressure is dropping,
expect a migraine" would be wrong for most people most of the time. So
Migraine Barometer:
- **tracks** the measures research has linked to migraine, from the best
  source available, wherever you are;
- **records** a snapshot of all of them at the start of every attack you
  log, so your own history doesn't depend on how long Home Assistant
  keeps its records;
- **shows** them, and lets you **export** your log with the conditions,
  so you (and, if you choose, your doctor) can look for your own
  pattern;
- **describes** the days ahead with a score for how unusual the weather and
  air look, which is not a chance of a migraine (see the next section);
- gives **no alerts** in this version.

Even a published cut-off doesn't fit everyone. Kimoto 2011's **fall of
more than 5 hPa** in the daily mean pressure, from one day to the next,
applied only to people who described themselves as weather-sensitive.

---

## How the forecast card's score works
The forecast card gives each day a number from **0 to 10** and a label:
below 2 **Typical**, 2 up to 4 **Notable**, 4 and above **Very notable**.
It describes how out of the ordinary the weather and air look; it is not a
chance of a migraine. The weights and cut-offs are **our judgement**, not
from a study, and may change in a later version.

**Why unusual for the place, not a fixed number of hPa.** The same fall
means different things in different climates: one that comes with every
passing front on a stormy coast can be rare somewhere with settled weather.
So most signs are compared with the place's own past weather for the same
time of year (the same calendar day ±15 days, over 10 years; air quality has
about 10 years in Europe and fewer elsewhere). A sign
scores nothing below a set percentile of those days and rises in a
straight line to its full weight at a higher one:

| Sign | Full weight | Scores from → full at |
|---|---|---|
| Biggest 6 h pressure fall | 3.5 | 80th → 99th percentile |
| Sharp 3 h pressure fall | 1 | 2 hPa → 4 hPa (the same everywhere) |
| Fall in daily mean pressure to the next day (Kimoto 2011's measure) | 1.5 | 85th → 99th percentile |
| Very large 24 h rise, only from about 20 hPa (Portt 2026) | 1.5 | 97th → 99.8th percentile of rises |
| Unusual warmth for the time of year, any season | 1.25 | 80th → 99th percentile of daily mean temperature |
| Air quality: the higher of the ozone rank (two days before) and the NO₂ rank (the day before) | 1.25 | rank 0.80 → 0.99 |
| Unusual winter cold | 0, unless your log supports it | 20th → 1st percentile |

Sunlight is recorded with each attack but doesn't count.

**Today and the next two days.** Today's 3 h and 6 h falls use the hours
just measured (your own sensor, or Pressure where you are) together with
the forecast for the rest of the day; the next two days use the hourly
forecast. Without past weather (a travel spot, or before the download
finishes) the pressure signs use rough fixed steps instead (a 6 h fall of
3 to 7 hPa, a daily fall of 5 to 12 hPa, a rise of 20 to 30 hPa), warmth and
air quality don't count, and the reasons say there was nothing to compare
with.

**What the reasons say.** Every reason is plain words with the actual
amount, for example "Air pressure is forecast to fall about 6.0 hPa in 6
hours tomorrow, unusual for December here". "Rare" replaces "unusual"
when a sign is more than halfway up its ramp. They never predict
anything, and never show a location.

**Learning from your log.** From 6 compared attacks (you can choose a higher
number, use Subtle or Moderate strength, or turn it off),
each sign's weight is multiplied by a small factor fitted to how often
that sign came on the days your attacks started, compared with your other
days that month. Attacks that started while you were travelling aren't
used. Subtle allows 0.75 to 1.25 times the weight, Moderate 0.5 to 1.5.
Before that, the card can already show the plain counts ("2 of your 4
attacks came on days with an unusual 6 hour fall"), which change
nothing.

**What it can't tell you.** Studies that tried to forecast attacks from
weather or daily triggers did little better than chance, and this score isn't
an exception to that. It's there to describe the weather clearly. Its default
weights are the same for everyone, and only your own log changes them for
you.

---

## How each measure maps to the research

| What the integration records | Window | Research basis |
|---|---|---|
| Pressure change | 24 hours | Portt 2026 (the change since the same time yesterday; drops of 10–20 hPa and rises of 20 hPa or more, same day); Kimoto 2011 (a fall of more than 5 hPa between daily means, the day after the headache day; weather-sensitive group only); Li 2025 (small pooled effect, odds ratio 1.07) |
| Pressure change | 3, 6, 12, 48 hours | None directly: Portt 2026 measured 24-hour changes. These windows are the integration's choice, not taken from a study. |
| Pressure range | 24 hours | No study: captures swings that cancel out over the day |
| Forecast pressure change | next 24 hours | Kimoto 2011 (a fall of more than 5 hPa from the headache day to the next, weather-sensitive group only) |
| Pressure (sea level) | now | Okuma 2015 (low absolute pressure, 6–10 hPa below 1013 hPa) |
| Surface pressure, its 24-hour change; elevation; elevation change from home | now, 24 hours | Arngrim 2016, indirectly (low oxygen); tracked, no threshold |
| Pressure where you are, and its changes | now, 3 to 48 hours | None directly: the surface pressure at each person's own spot, including the change from travelling. The windows are the integration's choice. |
| Temperature, its change and range | now, 24 hours | Li 2025 (odds ratio 1.15); Portt 2026 (colder winter days and warmer summer days, same day) |
| Humidity | now | Li 2025 (no significant pooled effect); kept for completeness |
| Highest wind gust | 24 hours | No study cited; commonly reported |
| Sunlight: hours of sunshine and average brightness | 24 hours | No study cited; recorded with each attack, never scored |
| NO₂ | now | Portt 2026 (one day later); Szyszkowicz 2009 (men's headache visits, warm season, same day) |
| Ozone | now | Portt 2026 (one and two days later). Szyszkowicz 2009 didn't study ozone. |
| PM2.5 | now | Weak, mixed evidence: only Szyszkowicz 2009 (women's emergency visits, cold season, 2 days later). Portt 2026 found no link. |
| NO₂, ozone: previous day's average | yesterday | Portt 2026 (NO₂ one day later; ozone one and two days later) |
| PM2.5: previous day's average | yesterday | Szyszkowicz 2009 (2-day lag, cold season, women's emergency visits) only |
| Lightning strikes and closest strike | user-set look-back (3 hours by default) | No study cited; commonly reported; own sensor only |

Two settings that look like research numbers but aren't:
- **The home area distance** (20 miles by default) comes from weather physics
  and the coarseness of online weather data, not from migraine research.
- **The lightning look-back** is a user choice.

---

## What Migraine Barometer doesn't claim
- It doesn't claim the weather **causes** your migraines, or that it
  matters for you at all. For many people it may not.
- It doesn't **predict** attacks. The forecast score and its labels describe
  the weather and air, not your risk.
- The score **hasn't been shown** to tell attack days from other days, and the
  research above gives no reason to expect that it would do so well.
- The research findings are **averages across groups**. They don't tell
  you your personal risk.
- A pattern in your own log is an **observation**, not proof: a handful of
  attacks can line up with a weather change by coincidence.
- The **online data** (Open-Meteo weather and CAMS air-quality models) is
  a model estimate for an area about 1 km and larger, not a measurement
  at your door.
- Nothing in it is a **medical** finding about you.

---

## How to read your own data
The value of the integration is your own record. Some care makes it more
useful and less misleading.

1. **Log every attack, including mild ones,** and as close to the onset
   as you can. Conditions are recorded when you log: an attack started
   with an earlier onset gets the conditions at the time of logging and
   is marked as late, and a past attack added more than an hour after
   its onset gets none.
2. **Export it.** The person's **Export to CSV** button (or the
   `export_csv` action) gives a spreadsheet with one row per attack: the
   details you logged (and the city, if you turned that on), then every measure at the onset with the source it
   came from. Measures are metric, with the unit in the column name.
   Missing values are empty, with the reason in the matching source
   column; they are never 0.
3. **Compare attack days with your ordinary days,** not only with each
   other. A big pressure change at most of your attacks means little if
   big changes happen on most days where you live. Researchers do this by
   comparing each attack with the same person's other days in the same
   month (a "case-crossover" design). The Forecast card does a simple
   version of this for the signs in its score, under "What your log shows
   so far".
4. **Wait for enough attacks.** A couple of dozen attacks can show only
   large effects. Small ones, like those in the studies above, need far
   more data than one person usually has.
5. **Look at one or two measures you suspect,** rather than all of them.
   Checking many measures at once makes it likely that one looks linked
   just by chance.
6. **Remember everything else.** Sleep, stress, meals, alcohol, the
   menstrual cycle and medication can all change on the same days as the
   weather. The optional log fields let you record them.
7. **Take it to a professional.** A CSV export is an easy thing to bring
   to a doctor or headache clinic. They can help you read it alongside
   the rest of your history.

---

## Check-ins and how an attack ends

For many people the end of an attack isn't a clear moment: the headache
fades, and they stumble through the rest of the day. So
Migraine Barometer doesn't ask for an end time. Instead it asks short
**check-ins**, on the measures headache researchers use, and ending the
log (**Conclude migraine log**) is a step of its own.

- **The scales.** Each check-in asks about pain on the 4-point scale that
  the International Headache Society's guidelines for trials of acute
  migraine treatment recommend (none, mild, moderate, severe), and about
  how well the person can function. The guidelines' disability scale
  has 4 points: none, mild (everyday activities with some difficulty),
  moderate (unable to do some), and severe (unable to do most or all, or
  needing bed rest). Migraine Barometer asks a simpler 3-point version:
  normal, slowed down, or had to lie down. The 0–10 severity stays as
  well (Diener et al. 2019).
- **The times.** The guidelines' main measure of a treatment is being
  **pain free 2 hours** after taking it, and a key secondary one is
  **sustained pain freedom**: pain free at 2 hours with no relapse or
  rescue medication within 24 (or 48) hours. A relapse is moderate or
  severe headache coming back after it had gone or eased (Diener et al.
  2019). So the check-ins are 2 hours after the first dose (or after the
  onset if no dose was taken by then), 2 hours after each later dose,
  and the next day, 24 hours after the onset.
- **Headache eased.** The time the headache became no worse than mild
  and didn't come back. Unless the person enters it, it's taken from
  the first check-in with no or mild pain, and cleared again if a later
  check-in reports moderate or severe pain, matching the guidelines'
  idea of relapse.
- **72 hours.** The international classification of headache disorders
  defines a migraine attack as lasting 4–72 hours when untreated or
  unsuccessfully treated; an attack lasting more than 72 hours is
  status migrainosus (Headache Classification Committee of the IHS
  2018). So every log is concluded by itself 72 hours after its onset,
  and check-ins stop then. If an attack really lasts longer than that,
  it's worth talking to a health professional.

Migraine Barometer doesn't judge from check-ins whether a treatment
works; they're there so you (and your doctor) can see how attacks went,
in the terms research uses.

## References
Checked against Europe PMC and PubMed Central on 2026-12-10 (the
check-in references on 2026-12-11: the guideline against its open full
text, the classification against its record and the ICHD-3 website;
Kimoto 2011 and Portt 2026 against their full texts on 2026-12-12;
Faisal 2026, Hoffmann 2011, Katsuki 2023, Li 2019, Mukamal 2009, Peris
2017 and Zebenholzer 2011 against their records and abstracts on
2026-12-12). The subjects
are summaries of what each paper's abstract or open full text says, not
the papers' titles.

| Study | Full reference | Subject, as checked |
|---|---|---|
| Arngrim et al. 2016 | Arngrim N, Schytz HW, Britze J, Amin FM, Vestergaard MB, Hougaard A, Wolfram F, de Koning PJ, Olsen KS, Secher NH, Larsson HB, Olesen J, Ashina M. Migraine induced by hypoxia: an MRI spectroscopy and angiography study. *Brain*. 2016;139(Pt 3):723–737. doi:[10.1093/brain/awv359](https://doi.org/10.1093/brain/awv359) | Normobaric hypoxia (blood oxygen 70–75 %) induced migraine-like attacks in 8 of 15 people with migraine with aura, against 1 after sham |
| Diener et al. 2019 | Diener HC, Tassorelli C, Dodick DW, Silberstein SD, Lipton RB, Ashina M, Becker WJ, Ferrari MD, Goadsby PJ, Pozo-Rosich P, Wang SJ, Mandrekar J; International Headache Society Clinical Trials Standing Committee. Guidelines of the International Headache Society for controlled trials of acute treatment of migraine attacks in adults: fourth edition. *Cephalalgia*. 2019;39(6):687–710. doi:[10.1177/0333102419828967](https://doi.org/10.1177/0333102419828967) | Primary endpoint: pain freedom at 2 hours; sustained pain freedom (no relapse or rescue within 24 or 48 hours); headache intensity on a 4-point scale (none, mild, moderate, severe); functional disability on a 4-point scale (none to severe, including needing bed rest); relapse as moderate or severe headache returning |
| Faisal et al. 2026 | Faisal F, Poole AC, Danelakis A, Wergeland T, Bjørk M, Khanevski AN, Kristoffersen ES, Kumelj T, Larsen ICK, Lunder OV, Matharu M, Nachev P, Simpson MR, Tronvik E, Vetvik KG, Winsvold BS, Øie LR, Øvrevik AB, Stubberud A. Forecasting migraine with time-series machine learning from mobile health data. *The Journal of Headache and Pain*. 2026;27(1):91. doi:[10.1186/s10194-026-02346-7](https://doi.org/10.1186/s10194-026-02346-7) | 146 people in an app-based biofeedback trial; no weather data. Next-day moderate-to-severe headache forecast with a test-set AUC of 0.84 (0.76 over three days) by a time-series model; most important inputs: headache intensity, headache duration and heart-rate scores |
| Headache Classification Committee of the IHS 2018 | Headache Classification Committee of the International Headache Society (IHS). The International Classification of Headache Disorders, 3rd edition. *Cephalalgia*. 2018;38(1):1–211. doi:[10.1177/0333102417738202](https://doi.org/10.1177/0333102417738202) | Migraine attacks last 4–72 hours (untreated or unsuccessfully treated); status migrainosus is an attack lasting more than 72 hours |
| Hoffmann et al. 2011 | Hoffmann J, Lo H, Neeb L, Martus P, Reuter U. Weather sensitivity in migraineurs. *Journal of Neurology*. 2011;258(4):596–602. doi:[10.1007/s00415-010-5798-7](https://doi.org/10.1007/s00415-010-5798-7) | 20 people's diaries over 12 months, Berlin, in 4-hour steps: a strong link with some weather measure in 6 people; onset and high intensity with lower temperature and higher humidity |
| Hoffmann et al. 2015 | Hoffmann J, Schirra T, Lo H, Neeb L, Reuter U, Martus P. The influence of weather on migraine – are migraine attacks predictable? *Annals of Clinical and Translational Neurology*. 2015;2(1):22–28 (published online 16 December 2014). doi:[10.1002/acn3.139](https://doi.org/10.1002/acn3.139) | 13 of 100 people were significantly weather-sensitive, in different directions; no pooled link; individual attacks couldn't be predicted |
| Holsteen et al. 2020 | Holsteen KK, Hittle M, Barad M, Nelson LM. Development and internal validation of a multivariable prediction model for individual episodic migraine attacks based on daily trigger exposures. *Headache*. 2020;60(10):2364–2379. doi:[10.1111/head.13960](https://doi.org/10.1111/head.13960) | 178 people's 90-day diaries; forecasting individual attacks from self-reported triggers reached a C-statistic of 0.56 |
| Katsuki et al. 2023 | Katsuki M, Tatsumoto M, Kimoto K, Iiyama T, Tajima M, Munakata T, Miyamoto T, Shimazu T. Investigating the effects of weather on headache occurrence using a smartphone application and artificial intelligence: a retrospective observational cross-sectional study. *Headache*. 2023;63(5):585–600. doi:[10.1111/head.14482](https://doi.org/10.1111/head.14482) | 4,375 users of a headache-diary app, hourly counts of any headache: low pressure, pressure changes, higher humidity and rainfall went with more headaches |
| Kimoto et al. 2011 | Kimoto K, Aiba S, Takashima R, Suzuki K, Takekawa H, Watanabe Y, Tatsumoto M, Hirata K. Influence of barometric pressure in patients with migraine headache. *Internal Medicine*. 2011;50(18):1923–1928. doi:[10.2169/internalmedicine.50.5640](https://doi.org/10.2169/internalmedicine.50.5640) | 28 people's one-year diaries (18 self-described weather-sensitive): a fall of more than 5 hPa in daily mean pressure from the headache day to the next went with more headache days (OR 1.27), in the weather-sensitive group only; a rise of more than 5 hPa to two days later went with fewer (OR 0.78 overall). Nothing for changes before the headache or for the level. No multiple-testing correction mentioned; counts headache days, not only onsets |
| Li et al. 2019 | Li W, Bertisch SM, Mostofsky E, Buettner C, Mittleman MA. Weather, ambient air pollution, and risk of migraine headache onset among patients with migraine. *Environment International*. 2019;132:105100. doi:[10.1016/j.envint.2019.105100](https://doi.org/10.1016/j.envint.2019.105100) | 98 people, Greater Boston, about 45 days each: higher humidity with onset in the warm season; ozone and carbon monoxide possibly in the cold season; no pressure result in the abstract |
| Li et al. 2025 | Li S, Liu Q, Ma M, Fang J, He L. Association between weather conditions and migraine: a systematic review and meta-analysis. *Journal of Neurology*. 2025;272(5):346. doi:[10.1007/s00415-025-13078-0](https://doi.org/10.1007/s00415-025-13078-0) | Pooled odds ratios: temperature 1.15, pressure 1.07, humidity not significant; NO₂ 1.08, ozone 1.12, PM2.5 1.04 |
| Mukamal et al. 2009 | Mukamal KJ, Wellenius GA, Suh HH, Mittleman MA. Weather and air pollution as triggers of severe headaches. *Neurology*. 2009;72(10):922–927. doi:[10.1212/01.wnl.0000344152.56020.94](https://doi.org/10.1212/01.wnl.0000344152.56020.94) | 7,054 emergency headache visits (case-crossover): higher temperature in the previous 24 h, OR 1.075 per 5 °C; lower pressure only for non-migraine headaches (48–72 h before); no clear link with pollutants |
| Okuma et al. 2015 | Okuma H, Okuma Y, Kitagawa Y. Examination of fluctuations in atmospheric pressure related to migraine. *SpringerPlus*. 2015;4:790. doi:10.1186/s40064-015-1592-4 ([PubMed](https://pubmed.ncbi.nlm.nih.gov/26702379/)) | 34 people during a typhoon: most attacks at 6–10 hPa below 1013 hPa. Not cited for aura (the paper contradicts itself on it) |
| Peris et al. 2017 | Peris F, Donoghue S, Torres F, Mian A, Wöber C. Towards improved migraine management: determining potential trigger factors in individual patients. *Cephalalgia*. 2017;37(5):452–463. doi:[10.1177/0333102416649761](https://doi.org/10.1177/0333102416649761) | 326 people's 90-day diaries, each analyzed alone: on average four factors linked per person; profiles unique in 85 % of those with at least one link |
| Portt et al. 2026 | Portt AE, Gasparrini A, Ge E, Lay C, Chen H, Smith PM. Weather, air pollution, and migraine: a case-time series analysis examining environmental exposures and transient health outcomes recorded via smartphone application. *Environmental Epidemiology*. 2026;10(3):e475. doi:[10.1097/EE9.0000000000000475](https://doi.org/10.1097/EE9.0000000000000475) | 7,418 people, Ontario 2017–2019; pressure change = today's 07:00 value minus yesterday's, non-linear: same-day links with drops of 10–20 hPa and rises of 20 hPa or more, and over 0–3 days a peak at a drop of about 20 hPa (OR roughly 1.2, read from a figure). NO₂ per 10 ppb OR 1.06 a day later; ozone 1.05 a day later and 1.03 two days later; 10 °C colder in winter 1.06 and 10 °C warmer in summer 1.09, same day; no association with PM2.5. Overall associations 2–9 % higher odds |
| Szyszkowicz et al. 2009 | Szyszkowicz M, Kaplan GG, Grafstein E, Rowe BH. Emergency department visits for migraine and headache: a multi-city study. *International Journal of Occupational Medicine and Environmental Health*. 2009;22(3):235–242. doi:10.2478/v10001-009-0024-5 ([PubMed](https://pubmed.ncbi.nlm.nih.gov/19819836/)) | Emergency visits: PM2.5 (cold season, 2-day lag) and SO₂ (warm season) in women's migraine visits; NO₂ (warm season, same day) in men's headache visits. No ozone |
| Zebenholzer et al. 2011 | Zebenholzer K, Rudel E, Frantal S, Brannath W, Schmidt K, Wöber-Bingöl C, Wöber C. Migraine and weather: a prospective diary-based analysis. *Cephalalgia*. 2011;31(4):391–400. doi:[10.1177/0333102410385580](https://doi.org/10.1177/0333102410385580) | 238 people's 90-day diaries, Vienna: 11 weather measures and their day-to-day changes; no finding survived correction for multiple testing; weather's influence called small and questionable |

## What this page couldn't check
- **Li et al. 2025:** its full text is behind a paywall, so the figures here
  come from its abstract. Which kinds of exposure (the level or the change,
  and how many days later) sit behind its pooled odds ratios isn't known.
- **Faisal 2026, Hoffmann 2011, Katsuki 2023, Li 2019, Mukamal 2009, Peris
  2017 and Zebenholzer 2011** were mostly checked against their abstracts,
  not their full texts.

# Sources for `data/mock_spec.json`

The numbers aim at plausibility, not calibration. Most checks rely on abstracts and secondary summaries. Values with no source below are stated assumptions.

## Deliberate oversampling of severe cases

Time-critical conditions (STEMI, stroke, sepsis, shock variants) are far more frequent than in a real ED, so that scheduling policies have visible differences to show. In national Korean data, STEMI, ischemic stroke and sepsis are each about 0.6–1.9% of visits. Severe-variant shares (for example 40% unstable STEMI, 30% hemorrhagic shock) are kept above the published rates for the same reason. Report results with this caveat.

## Arrivals

- Hourly rates follow the national arrival curve for KTAS 1–3 visits in NEDIS 2016–2018, scaled to about 111 patients/day (Park SJ et al., 2021, Emerg Med Int, https://pmc.ncbi.nlm.nih.gov/articles/PMC8068549, Table 3). Lowest at 05h, peaks late morning and in the evening.
- Corroboration: Kang & Park, 2015, CEEM 2(3):150; Park HA et al., 2025, CEEM 12(4):405 (08–16h 37.3%, 16–24h 43.8%, 00–08h 18.9%).

## Disease mix

- Injury is 26.5% of Korean ED visits; gastroenteritis is the most frequent diagnosis; ischemic stroke (14.7 per 1,000 visits) is about 2.5× all myocardial infarction (5.8) (Park HA et al., 2025). Weights: injury diseases sum to 31, stroke 4 > STEMI 2, gastroenteritis is the largest.
- Resulting arrival acuity (20 seeds): level 2 11%, 3 29%, 4 38%, 5 23%. National adult mix is about 1/5/36/45/12 (Park SJ 2021; Park HA 2025); level 2 is high on purpose (see above).

## Deadlines

- STEMI door-to-reperfusion 90 min (ACCF/AHA 2013). Stroke door-to-needle 60 min (AHA/ASA 2019).
- Sepsis antibiotics: 60 min for septic shock, 180 min for sepsis without shock (Surviving Sepsis Campaign 2021, Evans et al., Crit Care Med).
- Stroke thrombolysis window, 180 min after arrival: a simplification of the 4.5 h onset window. Real onset-to-door times vary widely (Tong et al., 2012, Stroke).

## Harm slopes

Relative slopes follow the published increase in mortality per hour of delay, as an order of magnitude:

| Variant | Evidence | First slope |
| --- | --- | --- |
| Hemorrhagic shock | about 0.35% death probability per minute in the ED (Clarke et al., 2002, J Trauma 52:420) | 4.0 |
| Septic shock | +1.8% absolute mortality per hour (Liu et al., 2017, AJRCCM 196:856); Kumar et al., 2006 | 0.8 |
| Unstable STEMI | shock or arrhythmia, grouped with septic shock | 0.8 |
| Stable STEMI | RR 1.075 per 30 min (De Luca et al., 2004, Circulation 109:1223) | 0.4 |
| Ischemic stroke | HR 1.04 per 15 min of door-to-needle (Man et al., 2020, JAMA); plus a lump if the window closes | 0.4 |
| Sepsis without shock | +0.4% per hour (Liu et al., 2017) | 0.2 |
| Severe pneumonia, severe asthma/COPD | no per-hour data; grouped with sepsis | 0.2, 0.3 |
| Perforated appendicitis | perforation risk builds over tens of hours (Bickell et al., 2006, J Am Coll Surg 202:401) | 0.05 |
| Open fracture | antibiotics within about 1 h (Lack et al., 2015, J Orthop Trauma) | 0.05 |

Severe head trauma (0.5), mild cases, stage multipliers and deterioration times are assumptions. Hemorrhagic deaths have a median of 2.0–2.6 h after admission (PROPPR secondary analysis, https://pmc.ncbi.nlm.nih.gov/articles/PMC5392160), consistent with deterioration at about 30 min.

## Task durations

| Task | Expected | Evidence |
| --- | --- | --- |
| Triage | 5 | ESI triage median 5.9 min, IQR 4.2–8.7 (Villa et al., 2018, Int J Qual Health Care 30(5):375) |
| Exam + reassessment | 10 + 5 | about 20 min of physician time per patient (Odorizzi et al., 2025, West J Emerg Med 26(4)) |
| Blood draw, IV start | 5, 10 | 8–10 min per draw; 15 min per IV insertion process (Hawkins et al., 2018, Acad Emerg Med) |
| Nebulizer | 15 | 10–15 min per salbutamol dose (MSF guidelines) |
| Suture | 35 | simple laceration repair mean 36.9 min, SD 25 (Ghiardi et al., 2024, Spartan Med Res J) |
| Stabilization | 30 | in-hospital CPR median 12–20 min (Goldberger et al., 2012, Lancet) |
| Discharge teaching | 5 | about 3 min (Int J Emerg Med, 2020) |
| X-ray, CT | 15, 25 | patient occupancy only; order-to-completion medians are 69 and 108 min including waits (Int J Emerg Med, 2019; Dhanik et al., 2024, West J Emerg Med 25(2):226) |

Other task times are assumptions.

## Delays and spread

- Lab result 60 min: common target of 90% of results within 60 min (Hawkins, 2007, Clin Biochem Rev 28:179).
- Consultant arrival 50 min: median 55 min, IQR 21–115 (Lee, Rowe et al., 2014, CJEM 16(3)).
- Blood preparation 20 min: between group-specific (about 10 min) and crossmatched (30–40 min) release (Australian Red Cross Lifeblood).
- Lognormal sigma, estimated as ln(Q3/Q1)/1.349 from published IQRs: about 0.5–0.6 for tasks (triage 0.54, suturing 0.55–0.6), about 0.9–1.3 for waits. Catalog sigmas are 0.4–0.6 and delay sigmas 0.8.

## Staff

The roster (2/4, 3/6, 3/5 doctors/nurses) gives about 1.7 patients per physician-hour, a little below the 2.1–2.5 benchmarks (West J Emerg Med 2023, https://pmc.ncbi.nlm.nih.gov/articles/PMC10284533; EDBA 2014). The evening block is the busiest after the arrival change.

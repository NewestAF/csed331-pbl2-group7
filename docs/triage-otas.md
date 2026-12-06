# OTAS-based triage

Reference: Kim SW et al. (2022), *Yonsei Medical Journal*, 63(3), 272–281.
[DOI: 10.3349/ymj.2022.63.3.272](https://doi.org/10.3349/ymj.2022.63.3.272).

## How the simulator assigns a level

`OTASTriage.classify()` looks up the chief complaint's baseline acuity and
evaluates four objective modifiers. It returns the smallest level among those
five results. Level 1 is the most urgent. A modifier with no matching criterion
contributes level 5. The baseline mapping draws on the complaint categories in
Supplementary Table 2 of the paper.

## OTAS objective modifiers

| Modifier | Criteria used by the simulator |
| --- | --- |
| Oxygen saturation (SpO₂) | Level 1 below 90%, level 2 from 90% to below 92%, and level 3 from 92% to below 94%. |
| Circulation (SBP and HR) | SBP below 80 mmHg gives level 1. SBP from 80 to below 100 mmHg gives level 2 with HR below 60 or above 100 bpm, and level 3 otherwise. At SBP of at least 100 mmHg, HR outside 60–100 bpm gives level 3. |
| Consciousness (AVPU) | An unresponsive patient (`U`) receives level 1. A response to voice (`V`) or to pain (`P`) gives level 2. An alert patient (`A`) receives no escalation from this modifier. |
| Temperature and SIRS | Temperature below 36°C or above 38°C is required. With HR above 90 bpm **and** RR above 20 breaths/min the modifier gives level 2. With just one of those two thresholds met it gives level 3. Temperature alone gives level 4. |

These rules come from Table 1 and the Methods text. The Methods text explicitly
includes the level 3 circulation case for SBP from 80 to below 100 mmHg with HR
from 60 through 100 bpm. Respiratory rate (`rr`) participates only in the
temperature/SIRS modifier. [Table 1 and Methods](https://ymj.or.kr/Synapse/Data/PDFData/0069YMJ/ymj-63-272.pdf#page=3).

The classifier deliberately leaves out `pain_score` because OTAS excludes
subjective pain scoring from its modifiers. AVPU `P` describes an observed
response to a painful stimulus. The authors assigned it level 2 because that
response did not correspond closely enough to a Glasgow Coma Scale score of
3–8. [OTAS development methods](https://doi.org/10.3349/ymj.2022.63.3.272).

The simulator implements these four first-order modifiers. The paper also
describes second-order modifiers and a separate age-adjusted variant (S-OTAS).

## Project-specific complaint levels

The following baseline levels are simulator choices informed by the Canadian
Triage and Acuity Scale (CTAS). They apply to the project's more specific
complaint codes. The objective modifiers above still apply to these complaints.

| Simulator complaint code | Project baseline level |
| --- | ---: |
| `severe_dyspnea` | 2 |
| `mild_dyspnea` | 3 |
| `rlq_abdominal_pain` | 3 |
| `severe_abdominal_pain` | 2 |
| `major_trauma` | 2 |
| `open_fracture` | 2 |

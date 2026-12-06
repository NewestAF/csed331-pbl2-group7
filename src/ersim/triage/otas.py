from ..model import Observation

# Baseline triage level by chief complaint. Level 1 is most urgent; level 5 is least urgent.
COMPLAINT_LEVEL = {
    "cardiac_chest_pain": 2,
    "noncardiac_chest_pain": 4,
    "palpitation": 4,
    "neuro_deficit": 2,
    "dizziness": 4,
    "altered_mental_status": 3,
    "severe_dyspnea": 2,
    "mild_dyspnea": 3,
    "cough_fever": 4,
    "uri_symptoms": 5,
    "high_fever_chills": 4,
    "general_weakness": 4,
    "rlq_abdominal_pain": 3,
    "severe_abdominal_pain": 2,
    "epigastric_pain": 4,
    "vomiting_diarrhea": 4,
    "major_trauma": 2,
    "head_trauma": 4,
    "open_fracture": 2,
    "closed_extremity_injury": 5,
    "laceration": 5,
    "minor_trauma": 5,
}

class OTASTriage:
    def retriage_intervals(self) -> dict[int, float]:
        # Map each triage level to the interval before the next re-triage, in minutes.
        return {
            1: -1.0,  # Disable periodic re-triage for level 1.
            2: 10.0,
            3: 30.0,
            4: 60.0,
            5: 120.0,
        }
    
    def classify(self, obs: Observation) -> int:
        # Use the most urgent level from the chief complaint and all observation criteria.
        return min(
            COMPLAINT_LEVEL[obs.chief_complaint],
            oxygen_level(obs.spo2),
            circulation_level(obs.sbp, obs.hr),
            consciousness_level(obs.avpu),
            sirs_level(obs.temp, obs.hr, obs.rr),
        )

def oxygen_level(spo2: int) -> int:
    # SpO₂ is oxygen saturation (%). Check the thresholds from lowest to highest.
    if spo2 < 90:
        return 1  # Below 90%.
    if spo2 < 92:
        return 2  # 90% up to but not including 92%.
    if spo2 < 94:
        return 3  # 92% up to but not including 94%.
    return 5  # 94% or higher: no escalation from oxygen saturation.

def circulation_level(sbp: int, hr: int) -> int:
    # SBP is systolic blood pressure (mmHg); HR is heart rate (beats per minute).
    # This rule flags heart rates below 60 bpm or above 100 bpm.
    abnormal_hr = hr < 60 or hr > 100
    if sbp < 80:
        return 1  # SBP below 80 mmHg, regardless of heart rate.
    if sbp < 100 and abnormal_hr:
        return 2  # SBP from 80 to below 100 mmHg and an abnormal heart rate.
    if sbp < 100 or abnormal_hr:
        return 3  # Either SBP from 80 to below 100 mmHg or an abnormal heart rate.
    return 5  # SBP at least 100 mmHg and heart rate from 60 to 100 bpm.


def consciousness_level(avpu: str) -> int:
    if avpu == "U":
        return 1  # U (Unresponsive): no response to stimulation.
    if avpu in ("V", "P"):
        return 2  # V (Voice): responds to voice. P (Pain): responds to pain.
    return 5  # A (Alert): no escalation from the level of consciousness.


def sirs_level(temp: float, hr: int, rr: int) -> int:
    abnormal_temp = temp < 36 or temp > 38  # Temperature below 36°C or above 38°C.
    high_hr = hr > 90  # Heart rate above 90 beats per minute.
    high_rr = rr > 20  # Respiratory rate above 20 breaths per minute.

    # This rule increases urgency only when the temperature criterion is met.
    if abnormal_temp and high_hr and high_rr:
        return 2  # All three criteria are met.
    if abnormal_temp and (high_hr or high_rr):
        return 3  # Abnormal temperature with either elevated heart or respiratory rate.
    if abnormal_temp:
        return 4  # Only the temperature criterion is met.
    return 5  # Temperature from 36°C to 38°C: no escalation from this rule.

"""Seed script for Expert Echo ('Water Treatment Plant' demo dataset)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.db import get_db, init_db, log_audit

AREA = "Water Treatment Plant"

EXPERTS = [
    {
        "name": "Rajesh Kulkarni",
        "role": "Senior Plant Operator",
        "years_experience": 18,
        "organization": "Metro Water Works",
    },
    {
        "name": "Elena Morales",
        "role": "Process Control Engineer",
        "years_experience": 12,
        "organization": "Metro Water Works",
    },
    {
        "name": "Samuel Okafor",
        "role": "Maintenance Lead",
        "years_experience": 15,
        "organization": "Metro Water Works",
    },
]

# 12 scenarios: 9 covered by the 10 approved records, 3 intentionally left UNCOVERED.
SCENARIOS = [
    (
        "Pump vibration",
        "Diagnosing abnormal vibration, cavitation, or bearing wear on centrifugal pumps.",
    ),
    (
        "Chlorine dosing drift",
        "Handling residual chlorine drift caused by injector fouling, air lock, or feed-rate lag.",
    ),
    (
        "Filter backwash",
        "Managing rapid sand filter headloss, mudballing, and air-scour/backwash cycles.",
    ),
    (
        "Monsoon turbidity spike",
        "Responding to sudden raw-water turbidity surges during heavy seasonal rainfall.",
    ),
    (
        "Coagulant jar test adjustment",
        "Tuning alum or PACl coagulant dosage when raw water alkalinity or temperature shifts.",
    ),
    (
        "Clarifier sludge blanket rise",
        "Preventing floc carryover when the clarifier sludge blanket rises unexpectedly.",
    ),
    (
        "pH sensor fouling",
        "Identifying and correcting drifted inline pH probes before dosing loops overcompensate.",
    ),
    (
        "Intake screen clogging",
        "Clearing river debris, algae mats, and differential-level spikes at raw-water intake screens.",
    ),
    (
        "High-lift pump priming loss",
        "Recovering suction prime and preventing dry-run damage on high-lift distribution pumps.",
    ),
    (
        "Night-shift failure",
        "Handling multi-alarm equipment faults during reduced-staffing overnight shifts.",
    ),
    (
        "Emergency shutdown",
        "Executing safe, rapid plant isolation and shutdown during severe contamination or main breaks.",
    ),
    (
        "Power outage",
        "Managing transfer to backup generators, UPS valve states, and restart sequencing on grid loss.",
    ),
]

RECORDS = [
    {
        "expert_index": 2,
        "equipment_or_process": "High-Lift Centrifugal Pump #2 (350 HP)",
        "situation": "High-demand morning ramp-up with suction header level slightly below nominal.",
        "symptoms": "Low-frequency rumble at 14 Hz, discharge gauge needle fluttering +/- 4 psi, bearing housing warm to touch (72 C).",
        "expert_observations": "A steady high-pitched whine means bearing wear, whereas a gravelly sound like marbles tumbling in the casing indicates early cavitation from throttled suction.",
        "decisions": "Throttle discharge slightly to raise suction pressure; if gravelly noise clears within 60 seconds, inspect suction strainer rather than pulling the pump for bearings.",
        "troubleshooting": "1. Check suction isolation valve full-open stop. 2. Bleed air from top volute petcock. 3. Compare vibration velocity on inboard vs outboard housing. 4. Switch to standby Pump #1 if velocity exceeds 7.1 mm/s.",
        "lessons_learned": "Never trust only the SCADA vibration trend—feel the volute for cavitation rattle before scheduling an unnecessary bearing tear-down.",
        "scenario_tags": "pump_vibration, cavitation, bearing_wear",
        "classification": "personal_experience",
        "access": "organization",
        "recorded_at": "2026-01-12T08:15:00+00:00",
        "approved_at": "2026-01-12T10:30:00+00:00",
    },
    {
        "expert_index": 2,
        "equipment_or_process": "Raw Water Booster Pump #1 Coupling",
        "situation": "Following routine motor replacement and laser-free alignment check.",
        "symptoms": "2x shaft-speed vibration spike on horizontal axis and fine black elastomer dust under coupling guard.",
        "expert_observations": "Rubber dust under the guard shows up hours before vibration sensors cross the alarm threshold.",
        "decisions": "Schedule immediate controlled changeover to Booster #2 during the next planned handover rather than waiting for weekend maintenance.",
        "troubleshooting": "1. Shine flashlight under coupling guard to inspect for elastomer shavings. 2. Check foundation anchor bolt torque. 3. Perform dial-indicator alignment after thermal soak.",
        "lessons_learned": "Always inspect the floor plate under flexible couplings during walkdowns; visual dust catches soft-foot misalignment early.",
        "scenario_tags": "pump_vibration, coupling_misalignment",
        "classification": "personal_experience",
        "access": "team",
        "recorded_at": "2026-01-18T14:20:00+00:00",
        "approved_at": "2026-01-18T16:00:00+00:00",
    },
    {
        "expert_index": 1,
        "equipment_or_process": "Sodium Hypochlorite Dosing Skid (Post-Chlorination)",
        "situation": "Warm afternoon ambient temperatures (>34 C) with low clearwell flow.",
        "symptoms": "Free chlorine analyzer drops from 1.2 mg/L to 0.65 mg/L despite dosing pump stroke command climbing to 90%.",
        "expert_observations": "Sodium hypochlorite off-gasses oxygen bubbles in warm suction lines, causing diaphragm dosing pumps to vapor-lock while still clicking normally.",
        "decisions": "Verify actual drawdown in the calibration column before raising pump setpoint; otherwise a sudden prime recovery will over-chlorinate the clearwell.",
        "troubleshooting": "1. Open degassing bleed valve on pump head until steady liquid stream appears. 2. Run 30-second drawdown test to confirm mL/min delivery. 3. Flush injector quill with dilute acetic acid if backpressure is elevated.",
        "lessons_learned": "Never chase a falling chlorine residual solely by increasing stroke speed without confirming physical drawdown.",
        "scenario_tags": "chlorine_dosing_drift, vapor_lock, disinfection",
        "classification": "verified",
        "access": "organization",
        "recorded_at": "2026-01-25T11:05:00+00:00",
        "approved_at": "2026-01-25T15:10:00+00:00",
    },
    {
        "expert_index": 0,
        "equipment_or_process": "Rapid Gravity Sand Filter Beds #1-#4",
        "situation": "Differential headloss reaches 1.8 m earlier than the usual 36-hour run time.",
        "symptoms": "Filter effluent turbidity creeps from 0.12 NTU to 0.28 NTU and air bubbles appear unevenly across the media surface during backwash.",
        "expert_observations": "Dead zones without boiling air bubbles during the air-scour phase indicate subsurface mudballs binding the anthracite-sand interface.",
        "decisions": "Extend air-scour duration by 90 seconds and run a manual surface-wash sweep before initiating full high-rate water backwash.",
        "troubleshooting": "1. Drain water level to 10 cm above media top. 2. Run air scour at full blower pressure for 4.5 minutes while probing dead spots with a rake. 3. Ramp backwash water slowly to 50% then 100% bed expansion.",
        "lessons_learned": "Jumping straight to full backwash water flow lifts mudballs intact instead of breaking them up; low-water air scour does the real cleaning.",
        "scenario_tags": "filter_backwash, mudballing, turbidity",
        "classification": "personal_experience",
        "access": "organization",
        "recorded_at": "2026-02-02T09:40:00+00:00",
        "approved_at": "2026-02-02T12:00:00+00:00",
    },
    {
        "expert_index": 0,
        "equipment_or_process": "Rapid Mix & Flocculation Train (Monsoon Intake)",
        "situation": "Heavy upstream catchment rain pushes raw water turbidity from 25 NTU to 420 NTU within two hours.",
        "symptoms": "Pinpoint floc in flocculation basin #1, cloudy clarifier weir overflow, and fast-rising polymer demand.",
        "expert_observations": "During the first flush of monsoon runoff, colloidal clay arrives before dissolved organics, making water look chocolate-brown yet needing higher flash-mix energy and a cationic polymer aid.",
        "decisions": "Switch from base alum feed alone to dual alum + 0.4 mg/L cationic polymer immediately, and cut plant throughput by 15% to preserve clarifier detention time.",
        "troubleshooting": "1. Grab 6-beaker jar test sample directly from intake flume. 2. Boost rapid-mix G-value by engaging secondary impeller. 3. Increase clarifier blowdown frequency from every 4 hours to every 45 minutes.",
        "lessons_learned": "Waiting for automated streaming-current monitors during a rapid monsoon spike puts you 45 minutes behind the turbidity front—start jar testing as soon as upstream rain gauge crosses 20 mm/hr.",
        "scenario_tags": "monsoon_turbidity_spike, coagulant_jar_test_adjustment, flocculation",
        "classification": "personal_experience",
        "access": "organization",
        "recorded_at": "2026-02-09T06:50:00+00:00",
        "approved_at": "2026-02-09T11:20:00+00:00",
    },
    {
        "expert_index": 1,
        "equipment_or_process": "PACl Coagulant Dosing Loop",
        "situation": "Early morning winter cold snap drops raw water temperature from 22 C to 11 C with low alkalinity (38 mg/L as CaCO3).",
        "symptoms": "Floc remains small and fragile despite increasing PACl dose by 25%; settled water turbidity stays above 2.5 NTU.",
        "expert_observations": "Cold water slows hydrolysis kinetics and low alkalinity starves floc formation, so extra coagulant alone actually restabilizes particles.",
        "decisions": "Add 8 mg/L hydrated lime ahead of PACl injection rather than pushing PACl dose higher.",
        "troubleshooting": "1. Measure raw alkalinity and pH before changing coagulant dose. 2. Run jar tests pairing lime pre-dosing with baseline PACl. 3. Verify floc settling velocity over a 15-minute settleometer test.",
        "lessons_learned": "When extra coagulant makes turbidity worse in cold water, check alkalinity first—charge reversal happens fast.",
        "scenario_tags": "coagulant_jar_test_adjustment, low_alkalinity, cold_water",
        "classification": "verified",
        "access": "team",
        "recorded_at": "2026-02-14T07:30:00+00:00",
        "approved_at": "2026-02-14T13:45:00+00:00",
    },
    {
        "expert_index": 0,
        "equipment_or_process": "Circular Pulsator Clarifier #2",
        "situation": "Afternoon solar heating causes thermal stratification across the clarifier surface.",
        "symptoms": "Sludge blanket depth rises from 1.6 m to 0.7 m below launder weirs; wispy floc clouds spill into filter influent.",
        "expert_observations": "Sun-warmed surface water traps rising sludge puffs on the south quadrant first; sludge judge readings on the shaded north side still look normal.",
        "decisions": "Open manual desludging valve on south hopper for two 90-second pulses and pause automatic scraper speed boost.",
        "troubleshooting": "1. Sample sludge blanket depth on both sunny and shaded quadrants using a core-sampler sludge judge. 2. Pulse south hopper blowdown slowly to avoid rat-holing. 3. Trim influent flow split 5% toward Clarifier #1 until blanket settles below 1.2 m.",
        "lessons_learned": "Always take sludge blanket readings on the sun-facing side on clear afternoons; single-point ultrasonic sensors miss quadrant turnovers.",
        "scenario_tags": "clarifier_sludge_blanket_rise, floc_carryover, thermal_turnover",
        "classification": "personal_experience",
        "access": "organization",
        "recorded_at": "2026-02-20T15:10:00+00:00",
        "approved_at": "2026-02-20T17:05:00+00:00",
    },
    {
        "expert_index": 1,
        "equipment_or_process": "Post-Filter Lime/CO2 pH Control Loop",
        "situation": "SCADA shows steady pH 6.3 while lime slurry feeder runs continuously at maximum output.",
        "symptoms": "PID loop saturated at 100%, effluent water visibly milky with precipitated calcium carbonate, benchtop grab sample reads pH 8.7.",
        "expert_observations": "Calcium scaling coats the glass bulb of the inline pH probe, freezing its signal right around neutral/acidic and tricking the PID loop into dumping excess lime.",
        "decisions": "Place the pH PID loop into manual immediately at historical baseline output (32%) before cleaning the probe.",
        "troubleshooting": "1. Switch pH controller to MANUAL and hold last known good feed rate. 2. Pull inline probe and compare against calibrated portable meter. 3. Soak probe tip in 5% HCl or probe-cleaning solution for 10 minutes, rinse, and perform 2-point buffer calibration.",
        "lessons_learned": "Whenever lime feed hits 100% and clearwell turbidity rises, suspect a scaled pH probe before touching the lime slaker.",
        "scenario_tags": "ph_sensor_fouling, pid_loop, lime_dosing",
        "classification": "official_procedure",
        "access": "organization",
        "recorded_at": "2026-02-27T10:00:00+00:00",
        "approved_at": "2026-02-27T12:15:00+00:00",
    },
    {
        "expert_index": 2,
        "equipment_or_process": "River Intake Traveling Band Screen",
        "situation": "Late-summer reservoir drawdown pulls filamentous algae mats toward the intake bay.",
        "symptoms": "Screen differential level spikes to 0.45 m, automatic spray wash fails to drop headloss, intake wet-well level drops 0.3 m.",
        "expert_observations": "Stringy algae weaves through the mesh and resists low-pressure spray nozzles once differential exceeds 0.35 m, pinning the mat tightly against the bars.",
        "decisions": "Temporarily slow one raw-water pump to relieve suction drag while running continuous screen rotation and high-pressure manual hose wash.",
        "troubleshooting": "1. Reduce intake pumping rate by 25% to relieve hydraulic pinning force. 2. Switch screen drive from auto-intermittent to continuous fast speed. 3. Clear spray-header nozzle bar by opening end flush cap. 4. Inspect shear pin on gearbox if torque alarm trips.",
        "lessons_learned": "Trying to out-pump a clogged traveling screen only pins algae harder onto the mesh; reducing suction flow for five minutes clears it twice as fast.",
        "scenario_tags": "intake_screen_clogging, raw_water_intake, algae",
        "classification": "personal_experience",
        "access": "team",
        "recorded_at": "2026-03-04T13:25:00+00:00",
        "approved_at": "2026-03-04T16:40:00+00:00",
    },
    {
        "expert_index": 0,
        "equipment_or_process": "High-Lift Pump #3 Foot Valve & Vacuum Priming System",
        "situation": "Restarting Pump #3 after a 48-hour maintenance isolation.",
        "symptoms": "Vacuum primer runs continuously for >3 minutes without drawing water into the sight glass; pump casing stays hollow-sounding.",
        "expert_observations": "A small piece of scale often props the discharge check-valve flapper slightly open or dries out the mechanical seal gland, pulling air backward during priming.",
        "decisions": "Abort vacuum priming after 3 minutes to protect the vacuum pump, back-flood the casing briefly from the distribution header bypass, and check gland seal water flow.",
        "troubleshooting": "1. Verify seal-water solenoid is open and needle valve shows 2 L/min flow. 2. Crack the 1-inch header bypass line to fill pump volute and seat the check valve. 3. Re-open top air-release valve until solid water appears, then start pump against closed discharge valve.",
        "lessons_learned": "Never bump-start a dry high-lift pump hoping it will catch prime—two minutes of dry running ruins mechanical seal faces.",
        "scenario_tags": "high_lift_pump_priming_loss, pump_priming, mechanical_seal",
        "classification": "personal_experience",
        "access": "organization",
        "recorded_at": "2026-03-10T08:05:00+00:00",
        "approved_at": "2026-03-10T09:50:00+00:00",
    },
]


def seed_database(db_path: str | Path | None = None, reset: bool = False) -> dict[str, int]:
    """Initialize schema and insert the Water Treatment Plant seed dataset."""
    resolved = init_db(db_path)

    with get_db(resolved) as conn:
        if reset:
            conn.execute("DELETE FROM audit_log")
            conn.execute("DELETE FROM knowledge_records")
            conn.execute("DELETE FROM interviews")
            conn.execute("DELETE FROM scenarios")
            conn.execute("DELETE FROM experts")

        existing_experts = conn.execute("SELECT COUNT(*) FROM experts").fetchone()[0]
        if existing_experts > 0 and not reset:
            return {
                "experts": existing_experts,
                "scenarios": conn.execute("SELECT COUNT(*) FROM scenarios").fetchone()[0],
                "interviews": conn.execute("SELECT COUNT(*) FROM interviews").fetchone()[0],
                "knowledge_records": conn.execute("SELECT COUNT(*) FROM knowledge_records").fetchone()[0],
                "audit_log": conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
                "skipped": 1,
            }

        expert_ids: list[int] = []
        for expert in EXPERTS:
            cur = conn.execute(
                """
                INSERT INTO experts (name, role, years_experience, organization)
                VALUES (?, ?, ?, ?)
                """,
                (
                    expert["name"],
                    expert["role"],
                    expert["years_experience"],
                    expert["organization"],
                ),
            )
            expert_ids.append(int(cur.lastrowid))

        for name, description in SCENARIOS:
            conn.execute(
                """
                INSERT OR IGNORE INTO scenarios (area, name, description)
                VALUES (?, ?, ?)
                """,
                (AREA, name, description),
            )

        for rec in RECORDS:
            expert_idx = rec["expert_index"]
            expert_id = expert_ids[expert_idx]
            expert_name = EXPERTS[expert_idx]["name"]

            transcript = [
                {
                    "role": "interviewer",
                    "content": (
                        f"Walk me through a tricky incident with {rec['equipment_or_process']} "
                        f"during {rec['situation']}"
                    ),
                },
                {
                    "role": "expert",
                    "content": (
                        f"We saw {rec['symptoms']} {rec['expert_observations']} "
                        f"My call was to {rec['decisions']} Specifically: {rec['troubleshooting']} "
                        f"Key takeaway: {rec['lessons_learned']}"
                    ),
                },
            ]

            interview_cur = conn.execute(
                """
                INSERT INTO interviews (expert_id, area, transcript_json, status, created_at)
                VALUES (?, ?, ?, 'completed', ?)
                """,
                (expert_id, AREA, json.dumps(transcript), rec["recorded_at"]),
            )
            interview_id = int(interview_cur.lastrowid)

            kr_cur = conn.execute(
                """
                INSERT INTO knowledge_records (
                    expert_id, interview_id, area, equipment_or_process, situation,
                    symptoms, expert_observations, decisions, troubleshooting,
                    lessons_learned, scenario_tags, classification, status, access,
                    recorded_at, approved_at, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'approved', ?, ?, ?, NULL)
                """,
                (
                    expert_id,
                    interview_id,
                    AREA,
                    rec["equipment_or_process"],
                    rec["situation"],
                    rec["symptoms"],
                    rec["expert_observations"],
                    rec["decisions"],
                    rec["troubleshooting"],
                    rec["lessons_learned"],
                    rec["scenario_tags"],
                    rec["classification"],
                    rec["access"],
                    rec["recorded_at"],
                    rec["approved_at"],
                ),
            )
            record_id = int(kr_cur.lastrowid)
            log_audit(
                conn,
                action="approve",
                actor=expert_name,
                record_id=record_id,
                timestamp=rec["approved_at"],
            )

        return {
            "experts": conn.execute("SELECT COUNT(*) FROM experts").fetchone()[0],
            "scenarios": conn.execute("SELECT COUNT(*) FROM scenarios").fetchone()[0],
            "interviews": conn.execute("SELECT COUNT(*) FROM interviews").fetchone()[0],
            "knowledge_records": conn.execute("SELECT COUNT(*) FROM knowledge_records").fetchone()[0],
            "audit_log": conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0],
            "skipped": 0,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the Expert Echo SQLite database.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear existing data before inserting seed records.",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=None,
        help="Optional path to the SQLite database file.",
    )
    args = parser.parse_args()
    counts = seed_database(db_path=args.db, reset=args.reset)
    if counts.get("skipped"):
        print(f"Database already seeded (skipping). Counts: {counts}")
    else:
        print(f"Seeded Expert Echo database successfully: {counts}")


if __name__ == "__main__":
    main()

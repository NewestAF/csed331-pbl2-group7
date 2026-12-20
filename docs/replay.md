# Replay videos

`ersim.replay` turns one simulated day into a video per scheduling policy. Each video
shows the same scenario, seed, time window and highlighted patients, so videos of
different policies can be compared side by side after the fact.

## Run

From the repository root:

```sh
PYTHONPATH=src .venv/bin/python -m ersim.replay --out runs/replay --video
```

This writes `runs/replay/<algorithm>.html` and, with `--video`, `<algorithm>.mp4`
(1920x1080, 30 fps, H.264). Open an HTML file in a browser to watch it play;
add `#still` to the URL to stop autoplay. `--video` needs Node.js 22 or newer,
Google Chrome (set `CHROME` if it is not in the usual place) and `ffmpeg`.

| Option | Default | Meaning |
| --- | --- | --- |
| `--config` | `data/evaluation.json` | Scenarios and algorithms, as in [evaluation.md](evaluation.md) |
| `--scenario` | `crowded` | Scenario name from the config |
| `--seed` | `0` | Day seed |
| `--algorithms` | `S2,S3,S1-arrivals` | Algorithm names from the config, one video each |
| `--start`, `--end` | `19:00`, `22:00` | Time window shown, `HH:MM` or minutes |
| `--highlights` | `3` | Number of highlighted patients |

## What the video shows

The video is a board of cards. A card is one task of one patient: the patient's
portrait, the task, and the staff it needs (`D` doctor, `N` nurse). The ring is
the triage level the policy sees; the dot is the true level, hidden from the
policy. The face frowns as the patient's hidden harm grows (full frown at 20).

- Waiting: every task that could start now (`World.ready_tasks()` after the
  policy's step), in the order the policy would start them. A `+n` badge marks a
  task that just moved ahead of `n` others. Up to 12 cards are shown.
- On hold: tasks of patients who are busy with another task, and the next
  pending task of patients who wait for a lag (results) before anything is ready.
- Floor: one station per doctor and nurse on duty in the window, and imaging bays
  for tasks that need no staff. A running task sits in its first staff member's
  station with a countdown of its actual remaining time; the other staff of the
  same task show the patient and "team with", joined by a dashed line. A station
  turns amber ("Idle while tasks wait") when it is empty while a waiting task needs
  that role, even if it needs more staff than are idle.

Cards move between these places: arrivals fly in from the right, a started task
flies to its station, a finished task's patient returns to waiting or on hold, and
a discharged patient leaves to the right. A ring pulses when re-triage raises the
level. Shift changes are not drawn: stations are the staff on duty at any time in
the window.

The header shows the cumulative harm of the day so far and the clock. Captions
cover arrivals, re-triage, first doctor contact, stabilization and discharge of
highlighted patients, a highlighted task pushed back by two or more places, and
any task that jumps ahead of four or more waiting tasks. The end card shows the
total harm of the day and the outcome of each highlighted patient.

Portraits are drawn from the patient ID and age only, so a patient looks the
same in every video.

## Highlighted patients and timing

Highlighted patients arrive inside the window (at least 30 minutes before its
end) and have the largest spread of harm across the selected algorithms. They
are tagged A, B, C in order of ID.
Render the videos you want to compare in one run: a run with other algorithms
picks other patients.

Time runs at 3 simulated minutes per second and slows to 0.75 around each
highlighted arrival (from one minute before to five minutes after). The timing
depends only on the instance and the highlighted patients, so videos of the same
run have the same length and show each moment at the same point.

## Policy order

A policy may keep `ranking`, a list of `(pid, tid)` in the order it would start
tasks, updated by each `step` (see [contract.md](contract.md), 2.2). The queue
shows waiting tasks in that order, then any task the ranking leaves out in
`ready_tasks()` order. A policy without `ranking` is shown in `ready_tasks()`
order.

| Policy | `ranking` |
| --- | --- |
| `mlq` | Queues in `QUEUE_ORDER`, each sorted by priority |
| `rolling_mh` | Planned tasks by planned start, then the backfill order |
| `offline` | Open tasks by decoded start, ties in priority order |
| `greedy` | None (ready order, which is what it starts) |

Recording runs the same loop as `ersim.run` and only reads the world after each
step, so the result is identical to `run`.

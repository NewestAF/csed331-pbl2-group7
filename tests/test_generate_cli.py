from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from ersim.io import load_instance
from gen_helpers import generate_from, make_spec

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(REPO_ROOT / "src"), env.get("PYTHONPATH")]))
    return subprocess.run([sys.executable, "-m", "ersim.generate", *args], cwd=REPO_ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


def write_spec(tmp_path: Path) -> tuple[dict, Path]:
    spec = make_spec()
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return spec, path


def test_cli_with_required_flags_writes_instance_of_default_config(tmp_path):
    spec, spec_path = write_spec(tmp_path)
    out = tmp_path / "instance.json"
    done = run_cli("--spec", str(spec_path), "--seed", "1", "--out", str(out))
    assert done.returncode == 0, done.stderr
    assert load_instance(str(out)) == generate_from(spec, seed=1)


def test_cli_passes_every_optional_flag_to_the_config(tmp_path):
    spec, spec_path = write_spec(tmp_path)
    out = tmp_path / "instance.json"
    done = run_cli("--spec", str(spec_path), "--seed", "4", "--out", str(out), "--horizon", "600",
                   "--rate-scale", "2.0", "--atypical-rate", "0.5", "--noise-scale", "0.5",
                   "--sigma-scale", "0.25")
    assert done.returncode == 0, done.stderr
    expected = generate_from(spec, seed=4, horizon=600.0, rate_scale=2.0, atypical_rate=0.5,
                             noise_scale=0.5, sigma_scale=0.25)
    assert load_instance(str(out)) == expected

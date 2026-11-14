"""R13: the same inputs give the same bytes whatever the hash seed, time zone or locale; each child reports what its
runtime really uses, so the claim is checked inside the run."""

import json
import subprocess
import sys

import pytest

from helpers import CASES, REPO, run_cli, standard

NEW = CASES / "status-enum-added" / "new.contract.yaml"
SETTINGS = [
    {"PYTHONHASHSEED": "0", "TZ": "UTC", "LC_ALL": "C.UTF-8"},
    {"PYTHONHASHSEED": "1", "TZ": "Asia/Kolkata", "LC_ALL": "C.UTF-8"},
    {"PYTHONHASHSEED": "4242", "TZ": "America/Los_Angeles", "LC_ALL": "C"},
    {"PYTHONHASHSEED": "random", "TZ": "Pacific/Kiritimati", "LC_ALL": "C.UTF-8", "LANG": "C"},
]
PROBE = ("import json,locale,os,sys,time;sys.path.insert(0,'src');locale.setlocale(locale.LC_ALL,'');"
         "time.tzset();from contract_impact.cli import main;"
         "print(json.dumps({'hashseed':sys.flags.hash_randomization,'tz':time.tzname[0],'utcoffset':time.timezone,"
         "'locale':locale.setlocale(locale.LC_ALL)}));sys.stdout.flush();sys.exit(main(sys.argv[1:]))")


def child(settings, fmt):
    import os

    env = {"PATH": os.environ["PATH"], "HOME": "/tmp", **settings}
    done = subprocess.run([sys.executable, "-c", PROBE, *map(str, standard(NEW, fmt=fmt))], cwd=REPO, env=env,
                          capture_output=True, timeout=120)
    first, _, rest = done.stdout.partition(b"\n")
    return json.loads(first), rest, done.returncode


@pytest.mark.parametrize("fmt", ["json", "human"])
def test_the_report_bytes_are_identical_across_hash_seeds_time_zones_and_locales(fmt):
    runs = [child(s, fmt) for s in SETTINGS]
    assert {code for _, _, code in runs} == {1}
    assert len({body for _, body, _ in runs}) == 1 and len(runs[0][1]) > 1000
    reported = [info for info, _, _ in runs]
    assert [i["tz"] for i in reported] == ["UTC", "IST", "PST", "+14"]
    assert [i["utcoffset"] for i in reported] == [0, -19800, 28800, -50400]
    assert [i["locale"] for i in reported] == ["C.UTF-8", "C.UTF-8", "C", "C.UTF-8"]
    assert [i["hashseed"] for i in reported] == [0, 1, 1, 1]  # sys.flags.hash_randomization: 0 only for seed 0


def test_two_runs_in_different_directories_give_the_same_bytes(tmp_path):
    one = run_cli(*standard(NEW))
    other = run_cli(*standard(NEW), cwd=tmp_path)
    assert one.out == other.out and one.code == other.code == 1

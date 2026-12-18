"""Execute the real workflow shell against synthetic GitHub state, never GitHub."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


# Windows jq emits CRLF unless binary mode is selected for Git Bash.
_JQ_MODE = 'jq() { command jq -b "$@"; }\n' if os.name == "nt" else ""


def _add_jq(env):
    if os.name != "nt" or shutil.which("jq"):
        return
    packages = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Packages"
    for exe in [ROOT / ".review-tools/jq.exe", *packages.glob("jqlang.jq_*/jq.exe")]:
        if exe.is_file():
            env["PATH"] = str(exe.parent) + os.pathsep + env["PATH"]
            return


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("updates,token,pending,disable_exit,readback,expected,success", [
    ({}, "synthetic-pat", False, "0", "true", "--auto", True),
    ({}, "synthetic-pat", False, "0", "false", "--auto", False),
    ({}, "", False, "0", "true", "", False),
    ({}, "synthetic-pat", True, "0", "true", "", True),
    ({"labels": [{"name": "no-automerge"}]}, "", True, "0", "true", "--disable-auto", True),
    ({"labels": [{"name": "no-automerge"}]}, "", False, "0", "true", "", True),
    ({"labels": [{"name": "no-automerge"}]}, "", True, "1", "true", "--disable-auto", False),
    ({"labels": [{"name": "no-automerge"}]}, "", True, "0", "false", "--disable-auto", False),
    ({"isDraft": True}, "synthetic-pat", True, "0", "true", "--disable-auto", True),
    ({"isCrossRepository": True}, "synthetic-pat", False, "0", "true", "", True),
    ({"state": "CLOSED"}, "synthetic-pat", True, "0", "true", "", True),
])
def test_reconcile_live_state(tmp_path, updates, token, pending, disable_exit, readback, expected, success):
    bash = shutil.which("bash")
    if os.name == "nt":
        bash = "C:/Program Files/Git/bin/bash.exe"
    assert bash, "bash is required to verify the workflow shell"
    state = dict(state="OPEN", isDraft=False, isCrossRepository=False, labels=[],
                 autoMergeRequest={} if pending else None, headRefOid="synthetic-head")
    state.update(updates)
    (tmp_path / "state.json").write_text(json.dumps(state))
    workflow = yaml.safe_load((ROOT / ".github/workflows/auto-merge.yml").read_text())
    script = workflow["jobs"]["reconcile"]["steps"][0]["run"]
    prelude = """
    gh() {
      if [[ "$2" == view ]]; then
        if [[ "$*" == *--jq* ]]; then echo "$READBACK"; else cat state.json; fi
      else
        echo "$GH_TOKEN $*" >> actions.txt
        return "$DISABLE_EXIT"
      fi
    }
    """
    script_path = tmp_path / "run.sh"
    script_path.write_text(_JQ_MODE + prelude + script, encoding="utf-8", newline="\n")
    env = dict(os.environ, PR="1190", REPO="synthetic/repo", GH_TOKEN="synthetic-read",
               MERGE_TOKEN=token, DISABLE_EXIT=disable_exit, READBACK=readback)
    _add_jq(env)
    result = subprocess.run([bash, "run.sh"], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=15)
    assert (result.returncode == 0) == success, result.stderr
    actions_file = tmp_path / "actions.txt"
    actions = actions_file.read_text() if actions_file.exists() else ""
    if expected:
        assert expected in actions
        if expected == "--auto":
            assert "synthetic-pat pr merge" in actions
            assert "--match-head-commit synthetic-head" in actions
    else:
        assert actions == ""


def _workflow():
    return yaml.safe_load((ROOT / ".github/workflows/auto-merge.yml").read_text(encoding="utf-8"))


def test_trigger_is_allowed_in_public_repo_and_pat_only_enables():
    workflow = _workflow()
    # PyYAML parses the bare key "on" as True.
    assert set(workflow[True]) == {"pull_request", "schedule"}
    job = workflow["jobs"]["reconcile"]
    assert "head.repo.full_name == github.repository" in job["if"]
    assert job["steps"][0]["env"]["GH_TOKEN"] == "${{ github.token }}"


def test_sweep_disables_only_opted_out_pending_prs(tmp_path):
    bash = "C:/Program Files/Git/bin/bash.exe" if os.name == "nt" else shutil.which("bash")

    def pr(number, pending=True, labels=(), draft=False, fork=False):
        return dict(number=number, isDraft=draft, isCrossRepository=fork,
                    labels=[{"name": n} for n in labels], autoMergeRequest={} if pending else None)

    prs = [pr(1), pr(2, labels=["no-automerge"]), pr(3, pending=False, labels=["no-automerge"]),
           pr(4, draft=True), pr(5, fork=True), pr(6, labels=["other"])]
    (tmp_path / "prs.json").write_text(json.dumps(prs))
    prelude = """
    gh() {
      if [[ "$2" == list ]]; then cat prs.json; else echo "$3 $4" >> actions.txt; fi
    }
    """
    script = _workflow()["jobs"]["sweep-opt-outs"]["steps"][0]["run"]
    (tmp_path / "run.sh").write_text(_JQ_MODE + prelude + script, encoding="utf-8", newline="\n")
    env = dict(os.environ, REPO="synthetic/repo")
    _add_jq(env)
    result = subprocess.run([bash, "run.sh"], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "actions.txt").read_text().splitlines() == [
        "2 --disable-auto", "4 --disable-auto", "5 --disable-auto"]

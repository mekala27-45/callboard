"""Rules about the workflows, kept as tests.

A workflow is code that only runs on the host of the repository. The first time one of its
branches runs is often the day it is needed. These rules read the files and catch what can
be caught without running them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parent.parent.parent / ".github" / "workflows"
BLOCK_MARKS = {"|", "|-", "|+", ">", ">-", ">+"}


def run_blocks(text: str) -> list[tuple[int, str]]:
    """Every run block of a workflow with the number of its first line. A block is read by
    its indentation, which is all the structure a run block has."""
    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        key = line.lstrip().removeprefix("- ")
        index += 1
        if not key.startswith("run:"):
            continue
        indent = len(line) - len(key)
        head = key.removeprefix("run:").strip()
        if head not in BLOCK_MARKS:
            blocks.append((index, head))
            continue
        first, body = index + 1, []
        while index < len(lines) and (
            not lines[index].strip() or len(lines[index]) - len(lines[index].lstrip()) > indent
        ):
            body.append(lines[index].strip())
            index += 1
        blocks.append((first, "\n".join(body)))
    return blocks


def hidden_failures(block: str) -> list[str]:
    """The lines of a run block where a script of this repository is piped into another
    command and the shell does not look at how the script ended.

    A run block is started with bash -e. That stops at a command that fails, but a pipe
    ends the way its last command ends. So `scripts/backup.sh | tee file` is a success
    whenever tee could write, whatever the backup did. `set -o pipefail` makes the pipe
    end the way its first failing command ended.
    """
    found = []
    safe = False
    for line in block.splitlines():
        command = line.strip()
        if command.startswith("set ") and "pipefail" in command:
            safe = True
        first, pipe, _rest = command.replace("||", "  ").partition("|")
        if pipe and "scripts/" in first and not safe:
            found.append(command)
    return found


@pytest.mark.parametrize(
    ("block", "found"),
    [
        ('scripts/backup.sh backup | tee -a "$GITHUB_STEP_SUMMARY"', 1),
        ("if uv run python scripts/statement_job.py | tee result.txt; then\n  echo ok\nfi", 1),
        ('set -o pipefail\nscripts/backup.sh backup | tee -a "$GITHUB_STEP_SUMMARY"', 0),
        ("set -euo pipefail\nif python3 scripts/smoke.py | tee out.txt; then echo ok; fi", 0),
        # A pipe that starts with echo hides nothing. Neither does a script that is not piped.
        ('echo "No backup was made." | tee -a "$GITHUB_STEP_SUMMARY"', 0),
        ("python3 scripts/smoke.py $arguments || true", 0),
        ("docker logs callboard 2>&1 | grep -v request | tail -n 150", 0),
    ],
)
def test_the_rule_finds_a_script_whose_end_a_pipe_hides(block: str, found: int) -> None:
    assert len(hidden_failures(block)) == found


def test_a_run_block_is_read_whole_whether_it_has_one_line_or_many() -> None:
    text = (
        "    steps:\n"
        "      - name: one line\n"
        "        run: scripts/backup.sh backup | tee out\n"
        "      - name: many lines\n"
        "        run: |\n"
        "          set -o pipefail\n"
        "\n"
        "          scripts/backup.sh backup | tee out\n"
        "      - run: echo done\n"
    )
    assert run_blocks(text) == [
        (3, "scripts/backup.sh backup | tee out"),
        (6, "set -o pipefail\n\nscripts/backup.sh backup | tee out"),
        (9, "echo done"),
    ]


def test_no_workflow_pipes_a_script_away_without_looking_at_how_it_ended() -> None:
    """Found on the live system on 28 November 2026. The statement job failed in a drill, as
    it was meant to, and the step that keeps its screenshot and its trace was skipped: the
    script had been piped into tee, so the step took the failure for a success. The nightly
    backup had the same pipe. A backup that failed would have been a green run."""
    files = sorted(WORKFLOWS.glob("*.yml"))
    assert len(files) >= 5
    problems = [
        f"{path.name}:{first} {command}"
        for path in files
        for first, block in run_blocks(path.read_text())
        for command in hidden_failures(block)
    ]
    assert problems == []

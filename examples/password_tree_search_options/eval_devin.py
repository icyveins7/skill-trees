"""Run isolated single-shot Devin CLI trials against search-options graphs."""

from __future__ import annotations

import argparse
import json
import random
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from generate import build_graph
from prompt import format_search_options_prompt

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
SERVER_PATH = BASE_DIR / "server.py"
FAILURES_DIR = BASE_DIR / "failures"
DEFAULT_MODEL = "gpt-6-luna-xhigh"


def _discover_mcp_names(cwd: Path) -> list[str]:
    """Return all currently configured MCP server names visible from cwd.

    Parameters
    ----------
    cwd : Path
        Working directory from which ``devin mcp list`` is invoked.

    Returns
    -------
    list[str]
        Configured MCP server names.
    """
    proc = subprocess.run(
        ["devin", "mcp", "list"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    names: list[str] = []
    for line in proc.stdout.splitlines():
        match = re.match(r"^\s*•\s+(\S+)\s*$", line)
        if match:
            names.append(match.group(1))
    return names


def _normalize_passphrase(text: str) -> str:
    """Normalize the final non-empty line of a passphrase for comparison.

    Parameters
    ----------
    text : str
        Raw passphrase text from the model or manifest.

    Returns
    -------
    str
        Lowercased words from the final non-empty line, treating commas as
        separators.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    final_line = lines[-1] if lines else ""
    return " ".join(final_line.replace(",", " ").split()).lower()


def _extract_agent_response(session_data: dict[str, object]) -> str:
    """Extract the final agent message from an exported ATIF session.

    Parameters
    ----------
    session_data : dict[str, object]
        Parsed ATIF JSON object.

    Returns
    -------
    str
        Final non-empty agent message, or an empty string if absent.
    """
    steps = session_data.get("steps")
    if not isinstance(steps, list):
        return ""
    for step in reversed(steps):
        if isinstance(step, dict) and step.get("source") == "agent":
            message = step.get("message")
            if isinstance(message, str) and message.strip():
                return message.strip()
    return ""


def _save_failure(
    trial: int,
    rule: str,
    start_keyword: str,
    seed: int,
    allow_cycles: bool,
    passphrase_ok: bool,
    exact_path_ok: bool,
    expected_passphrase: str,
    actual_passphrase: str,
    expected_path: list[str],
    expected_keywords: list[str],
    actual_reads: list[str],
    actual_searches: list[object],
    stdout: str,
    stderr: str,
    session_path: Path,
    trace_path: Path,
    manifest_path: Path,
) -> Path:
    """Persist artifacts from a failed or non-exact trial for inspection.

    Parameters
    ----------
    trial : int
        1-based trial number.
    rule : str
        Selection rule (``"higher"`` or ``"lower"``).
    start_keyword : str
        Initial search keyword given to the model.
    seed : int
        Random seed used to generate the trial's graph.
    allow_cycles : bool
        Whether purely random transitions were enabled.
    passphrase_ok : bool
        Whether the final 5-word output matched.
    exact_path_ok : bool
        Whether ``read_skill`` calls matched ``expected_path`` exactly.
    expected_passphrase : str
        Expected 5-word passphrase.
    actual_passphrase : str
        Normalized response emitted by the model.
    expected_path : list[str]
        Expected ordered skill names for the walk.
    expected_keywords : list[str]
        Expected ordered keywords for the walk.
    actual_reads : list[str]
        Ordered skill names passed to ``read_skill``.
    actual_searches : list[object]
        Ordered queries passed to ``search_skills``.
    stdout : str
        Captured ``devin`` stdout.
    stderr : str
        Captured ``devin`` stderr.
    session_path : Path
        Exported ATIF ``session.json`` path.
    trace_path : Path
        Server-side ``trace.jsonl`` path.
    manifest_path : Path
        Generated ``manifest.json`` path.

    Returns
    -------
    Path
        Directory containing the saved artifacts.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    mode = "cycles" if allow_cycles else "nocycles"
    suffix = "_diag" if passphrase_ok else ""
    dest = (
        FAILURES_DIR
        / f"{stamp}_trial{trial}_{mode}_{rule}_{start_keyword}_seed{seed}{suffix}"
    )
    dest.mkdir(parents=True, exist_ok=True)

    for src in (session_path, trace_path, manifest_path):
        if src.exists():
            shutil.copy2(src, dest / src.name)

    summary = {
        "trial": trial,
        "rule": rule,
        "start_keyword": start_keyword,
        "seed": seed,
        "allow_cycles": allow_cycles,
        "passphrase_ok": passphrase_ok,
        "exact_path_ok": exact_path_ok,
        "expected_passphrase": expected_passphrase,
        "actual_passphrase": actual_passphrase,
        "expected_path": expected_path,
        "expected_keywords": expected_keywords,
        "actual_reads": actual_reads,
        "actual_searches": actual_searches,
        "stdout": stdout,
        "stderr": stderr,
    }
    (dest / "failure.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )
    return dest


def run_trial(
    trial: int,
    model: str,
    seed: int,
    rule: Literal["higher", "lower"],
    num_keywords: int = 31,
    allow_cycles: bool = False,
    show_session: bool = False,
    include_system: bool = False,
) -> tuple[bool, bool, bool]:
    """Run one isolated trial with a freshly generated graph and judge it.

    Parameters
    ----------
    trial : int
        1-based trial index.
    model : str
        Devin model UID to run.
    seed : int
        Seed used to generate the skill graph.
    rule : {"higher", "lower"}
        Whether the prompt asks for the higher or lower number at each step.
    num_keywords : int, default=31
        Number of keywords in the generated graph (2x skills).
    allow_cycles : bool, default=False
        Whether to use purely random transitions that may contain short cycles.
    show_session : bool, default=False
        Whether to print the exported Devin session transcript.
    include_system : bool, default=False
        Whether to include system prompt steps when printing the session.

    Returns
    -------
    tuple[bool, bool, bool]
        ``(passed, exact_path_ok, walk_has_cycle)``. ``passed`` depends only on
        process success and matching the 5-word output.
    """
    with tempfile.TemporaryDirectory(prefix="skill-search-opts-eval-") as tmp:
        workdir = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=workdir, check=True)

        skills_dir = workdir / "skills"
        manifest_path = workdir / "manifest.json"
        trace_path = workdir / "trace.jsonl"
        session_path = workdir / "session.json"

        manifest = build_graph(
            skills_dir,
            manifest_path=manifest_path,
            num_keywords=num_keywords,
            steps=5,
            seed=seed,
            allow_cycles=allow_cycles,
        )
        walks = manifest["walks"]
        assert isinstance(walks, dict)
        rule_walks = [
            walk
            for walk in walks.values()
            if isinstance(walk, dict) and walk.get("rule") == rule
        ]
        rng = random.Random(seed ^ 0x5F3759DF)
        walk = rng.choice(rule_walks)
        start_keyword = str(walk["start_keyword"])
        expected_passphrase = str(walk["passphrase"])
        expected_path = list(walk["path"])
        expected_keywords = list(walk["keywords"])
        walk_has_cycle = bool(walk["has_cycle"])

        devin_dir = workdir / ".devin"
        devin_dir.mkdir()
        config = {
            "read_config_from": {
                "agents_standard": False,
                "cursor": False,
                "windsurf": False,
                "claude": False,
                "copilot": False,
                "codex": False,
                "kiro": False,
                "opencode": False,
                "zed": False,
            },
            "permissions": {
                "allow": ["mcp__clue_search_options__*"],
                "deny": ["read", "edit", "grep", "glob", "exec"],
            },
        }
        (devin_dir / "config.json").write_text(
            json.dumps(config, indent=2) + "\n",
            encoding="utf-8",
        )

        existing_mcps = _discover_mcp_names(workdir)
        mcp_servers: dict[str, object] = {
            name: {"disabled": True}
            for name in existing_mcps
            if name != "clue_search_options"
        }
        mcp_servers["clue_search_options"] = {
            "command": sys.executable,
            "args": [str(SERVER_PATH)],
            "env": {
                "PYTHONPATH": str(REPO_ROOT / "src"),
                "PASSWORD_TREE_SEARCH_OPTIONS_SKILLS_DIR": str(skills_dir),
                "PASSWORD_TREE_SEARCH_OPTIONS_TRACE_PATH": str(trace_path),
            },
        }
        (devin_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": mcp_servers}, indent=2) + "\n",
            encoding="utf-8",
        )

        prompt = format_search_options_prompt(start_keyword, rule=rule, steps=5)
        proc = subprocess.run(
            [
                "devin",
                "--model",
                model,
                "--respect-workspace-trust",
                "false",
                "--export",
                str(session_path),
                "-p",
                prompt,
            ],
            cwd=workdir,
            capture_output=True,
            text=True,
            check=False,
        )

        session_data: dict[str, object] = {}
        if session_path.exists():
            session_data = json.loads(session_path.read_text(encoding="utf-8"))

        actual_raw = _extract_agent_response(session_data) or proc.stdout
        actual_passphrase = _normalize_passphrase(actual_raw)

        trace_events = (
            [
                json.loads(line)
                for line in trace_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if trace_path.exists()
            else []
        )
        actual_reads = [
            str(event["name"])
            for event in trace_events
            if event.get("tool") == "read_skill"
        ]
        actual_searches = [
            event.get("query")
            for event in trace_events
            if event.get("tool") == "search_skills"
        ]

        passphrase_ok = actual_passphrase == _normalize_passphrase(expected_passphrase)
        exact_path_ok = actual_reads == expected_path
        passed = proc.returncode == 0 and passphrase_ok
        status = "PASS" if passed else "FAIL"

        print(
            f"[trial {trial}] {status} rule={rule} start={start_keyword} "
            f"seed={seed} cycles={allow_cycles} walk_has_cycle={walk_has_cycle} "
            f"passphrase_ok={passphrase_ok} exact_path_ok={exact_path_ok} "
            f"searches={len(actual_searches)} reads={len(actual_reads)}",
            flush=True,
        )
        extra_searches = len(actual_searches) != len(expected_path)
        if passed and (not exact_path_ok or extra_searches):
            if not exact_path_ok:
                print(f"  [diag] expected_path: {expected_path}")
                print(f"  [diag] actual_reads:  {actual_reads}")
            print(f"  [diag] searches:      {actual_searches}")
        if not passed:
            print(f"  expected_passphrase: {expected_passphrase}")
            print(f"  actual_passphrase:   {actual_passphrase}")
            print(f"  expected_path:       {expected_path}")
            print(f"  actual_reads:        {actual_reads}")
            print(f"  actual_searches:     {actual_searches}")
        if not passed or not exact_path_ok or extra_searches:
            saved_dir = _save_failure(
                trial=trial,
                rule=rule,
                start_keyword=start_keyword,
                seed=seed,
                allow_cycles=allow_cycles,
                passphrase_ok=passphrase_ok,
                exact_path_ok=exact_path_ok,
                expected_passphrase=expected_passphrase,
                actual_passphrase=actual_passphrase,
                expected_path=expected_path,
                expected_keywords=expected_keywords,
                actual_reads=actual_reads,
                actual_searches=actual_searches,
                stdout=proc.stdout,
                stderr=proc.stderr,
                session_path=session_path,
                trace_path=trace_path,
                manifest_path=manifest_path,
            )
            label = "failure" if not passed else "diagnostic"
            print(f"  saved {label} artifacts to: {saved_dir}", flush=True)

        if show_session and isinstance(session_data.get("steps"), list):
            print("\n--- Devin Session ---", flush=True)
            for step in session_data["steps"]:
                if not isinstance(step, dict):
                    continue
                source = step.get("source", "?")
                if source == "system" and not include_system:
                    continue
                message = step.get("message")
                reasoning = step.get("reasoning_content")
                tool_calls = step.get("tool_calls") or []
                results = (step.get("observation") or {}).get("results") or []
                results_by_id = {
                    item.get("source_call_id"): item.get("content")
                    for item in results
                    if isinstance(item, dict)
                }
                print(f"[{source}] {message or ''}".rstrip())
                if reasoning:
                    print(f"  thinking: {reasoning}")
                for call in tool_calls:
                    print(
                        f"  tool: {call.get('function_name')} "
                        f"args={call.get('arguments')}"
                    )
                    call_id = call.get("tool_call_id")
                    if call_id in results_by_id:
                        print(f"  result: {results_by_id[call_id]}")

        return passed, exact_path_ok, walk_has_cycle


def main() -> None:
    """Parse arguments and run one or more isolated evaluation trials."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Devin model UID.")
    parser.add_argument(
        "--trials",
        type=int,
        default=1,
        help="Number of freshly generated trials to run.",
    )
    parser.add_argument(
        "--num-keywords",
        type=int,
        default=31,
        help="Number of keywords per trial (creates 2x skills, up to 31).",
    )
    parser.add_argument(
        "--rule",
        choices=("higher", "lower"),
        default=None,
        help="Fix selection rule instead of randomizing higher/lower per trial.",
    )
    parser.add_argument(
        "--cycles",
        action="store_true",
        help="Enable purely random transitions that may contain short cycles.",
    )
    parser.add_argument(
        "--show-session",
        action="store_true",
        help="Print the exported Devin session transcript after each trial.",
    )
    parser.add_argument(
        "--include-system",
        action="store_true",
        help="Include system prompt steps when --show-session is set.",
    )
    args = parser.parse_args()

    passed_count = 0
    exact_path_count = 0
    cycle_walk_count = 0
    for trial in range(1, args.trials + 1):
        seed = secrets.randbelow(1_000_000_000)
        rule: Literal["higher", "lower"] = args.rule or random.choice(
            ("higher", "lower")
        )
        passed, exact_path_ok, walk_has_cycle = run_trial(
            trial=trial,
            model=args.model,
            seed=seed,
            rule=rule,
            num_keywords=args.num_keywords,
            allow_cycles=args.cycles,
            show_session=args.show_session,
            include_system=args.include_system,
        )
        if passed:
            passed_count += 1
        if exact_path_ok:
            exact_path_count += 1
        if walk_has_cycle:
            cycle_walk_count += 1

    print(
        f"\nScore: {passed_count}/{args.trials} passed "
        f"(diag exact_path_ok: {exact_path_count}/{args.trials}, "
        f"walks_with_cycles: {cycle_walk_count}/{args.trials})"
    )
    raise SystemExit(0 if passed_count == args.trials else 1)


if __name__ == "__main__":
    main()

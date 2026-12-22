"""Run isolated single-shot Devin CLI trials against freshly generated trees."""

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

from generate import build_tree
from prompt import format_route_prompt

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
SERVER_PATH = BASE_DIR / "server.py"
FAILURES_DIR = BASE_DIR / "failures"
DEFAULT_MODEL = "gpt-6-luna-none"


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
    route: str,
    seed: int,
    expected_passphrase: str,
    actual_passphrase: str,
    expected_path: list[str],
    actual_path: list[str],
    stdout: str,
    stderr: str,
    session_path: Path,
    trace_path: Path,
    manifest_path: Path,
) -> Path:
    """Persist artifacts from a failed trial for post-mortem inspection.

    Parameters
    ----------
    trial : int
        1-based trial number.
    route : str
        Target route code (e.g. ``"ABBAB"``).
    seed : int
        Random seed used to generate the trial's skill tree.
    expected_passphrase : str
        Expected 5-word passphrase.
    actual_passphrase : str
        Normalized response emitted by the model.
    expected_path : list[str]
        Expected ordered skill names for ``route``.
    actual_path : list[str]
        Ordered skill names passed to ``read_skill``.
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
        Directory containing the saved failure artifacts.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = FAILURES_DIR / f"{stamp}_trial{trial}_{route}_seed{seed}"
    dest.mkdir(parents=True, exist_ok=True)

    for src in (session_path, trace_path, manifest_path):
        if src.exists():
            shutil.copy2(src, dest / src.name)

    summary = {
        "trial": trial,
        "route": route,
        "seed": seed,
        "expected_passphrase": expected_passphrase,
        "actual_passphrase": actual_passphrase,
        "expected_path": expected_path,
        "actual_path": actual_path,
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
    route: str,
    seed: int,
    show_session: bool = False,
    include_system: bool = False,
) -> bool:
    """Run one isolated trial with a freshly generated tree and judge it.

    Parameters
    ----------
    trial : int
        1-based trial index.
    model : str
        Devin model UID to run.
    route : str
        5-character route consisting of ``'A'`` and ``'B'``.
    seed : int
        Seed used to generate unique skill names and shuffled words.
    show_session : bool, default=False
        Whether to print the exported Devin session transcript.
    include_system : bool, default=False
        Whether to include system prompt steps when printing the session.

    Returns
    -------
    bool
        True if both the passphrase and exact 5-step read path match.
    """
    with tempfile.TemporaryDirectory(prefix="skill-tree-eval-") as tmp:
        workdir = Path(tmp)
        subprocess.run(["git", "init", "-q"], cwd=workdir, check=True)

        skills_dir = workdir / "skills"
        manifest_path = workdir / "manifest.json"
        trace_path = workdir / "trace.jsonl"
        session_path = workdir / "session.json"

        build_tree(skills_dir, manifest_path=manifest_path, seed=seed)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_passphrase = manifest["passphrases"][route]
        expected_path = manifest["routes"][route]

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
                "allow": ["mcp__clue_tree__*"],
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
            if name != "clue_tree"
        }
        mcp_servers["clue_tree"] = {
            "command": sys.executable,
            "args": [str(SERVER_PATH)],
            "env": {
                "PYTHONPATH": str(REPO_ROOT / "src"),
                "PASSWORD_TREE_SKILLS_DIR": str(skills_dir),
                "PASSWORD_TREE_TRACE_PATH": str(trace_path),
            },
        }
        (devin_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": mcp_servers}, indent=2) + "\n",
            encoding="utf-8",
        )

        prompt = format_route_prompt(route)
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
        actual_path = [
            str(event["name"])
            for event in trace_events
            if event.get("tool") == "read_skill"
        ]

        passphrase_ok = actual_passphrase == _normalize_passphrase(expected_passphrase)
        exact_path_ok = actual_path == expected_path
        passed = proc.returncode == 0 and passphrase_ok and exact_path_ok
        status = "PASS" if passed else "FAIL"

        print(
            f"[trial {trial}] {status} route={route} seed={seed} "
            f"passphrase_ok={passphrase_ok} exact_path_ok={exact_path_ok}",
            flush=True,
        )
        if not passed:
            print(f"  expected_passphrase: {expected_passphrase}")
            print(f"  actual_passphrase:   {actual_passphrase}")
            print(f"  expected_path:       {expected_path}")
            print(f"  actual_path:         {actual_path}")
            saved_dir = _save_failure(
                trial=trial,
                route=route,
                seed=seed,
                expected_passphrase=expected_passphrase,
                actual_passphrase=actual_passphrase,
                expected_path=expected_path,
                actual_path=actual_path,
                stdout=proc.stdout,
                stderr=proc.stderr,
                session_path=session_path,
                trace_path=trace_path,
                manifest_path=manifest_path,
            )
            print(f"  saved failure artifacts to: {saved_dir}", flush=True)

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

        return passed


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
        "--route",
        default=None,
        help="Fixed 5-step A/B route (e.g. ABBAB). Defaults to random per trial.",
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

    if args.route is not None:
        normalized_route = args.route.strip().upper()
        if len(normalized_route) != 5 or any(ch not in "AB" for ch in normalized_route):
            raise SystemExit("--route must be 5 characters of A/B (e.g. ABBAB).")
    else:
        normalized_route = None

    passed_count = 0
    for trial in range(1, args.trials + 1):
        route = normalized_route or "".join(random.choice("AB") for _ in range(5))
        seed = secrets.randbelow(1_000_000_000)
        if run_trial(
            trial=trial,
            model=args.model,
            route=route,
            seed=seed,
            show_session=args.show_session,
            include_system=args.include_system,
        ):
            passed_count += 1

    print(f"\nScore: {passed_count}/{args.trials} passed")
    raise SystemExit(0 if passed_count == args.trials else 1)


if __name__ == "__main__":
    main()

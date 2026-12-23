"""Run isolated single-shot OpenCode CLI trials against search-options graphs."""

from __future__ import annotations

import argparse
import json
import os
import random
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from generate import build_graph
from prompt import format_search_options_prompt

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent.parent
SERVER_PATH = BASE_DIR / "server.py"
FAILURES_DIR = BASE_DIR / "failures"
LLAMA_MODELS_URL = "http://localhost:8989/v1/models"


def _opencode_env(config_dir: Path) -> dict[str, str]:
    """Return an environment that isolates OpenCode from user config.

    Parameters
    ----------
    config_dir : Path
        Empty directory used as ``OPENCODE_CONFIG_DIR``.

    Returns
    -------
    dict[str, str]
        Process environment for isolated ``opencode`` commands.
    """
    env = os.environ.copy()
    env["OPENCODE_CONFIG_DIR"] = str(config_dir)
    env["OPENCODE_DISABLE_AUTOUPDATE"] = "1"
    env["OPENCODE_DISABLE_CLAUDE_CODE_PROMPT"] = "1"
    env["OPENCODE_DISABLE_CLAUDE_CODE_SKILLS"] = "1"
    return env


def _user_opencode_config_paths() -> list[Path]:
    """Return candidate user OpenCode config files.

    Returns
    -------
    list[Path]
        ``opencode.jsonc`` then ``opencode.json`` under the user config dir.
    """
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    config_dir = config_home / "opencode"
    return [config_dir / "opencode.jsonc", config_dir / "opencode.json"]


def _load_user_providers() -> dict[str, object]:
    """Load provider definitions from the user's OpenCode config.

    Returns
    -------
    dict[str, object]
        Provider map copied into each isolated trial config.

    Raises
    ------
    SystemExit
        If no readable provider config is found.
    """
    for path in _user_opencode_config_paths():
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"Could not parse OpenCode config {path}: {exc}") from exc
        if not isinstance(data, dict):
            continue
        providers = data.get("provider", data.get("providers"))
        if isinstance(providers, dict) and providers:
            return providers
    searched = ", ".join(str(path) for path in _user_opencode_config_paths())
    raise SystemExit(f"No OpenCode providers found in: {searched}")


def _loaded_llama_model_id() -> str:
    """Return the model ID currently served by the local llama.cpp server.

    Returns
    -------
    str
        Loaded model ID reported by ``/v1/models``.

    Raises
    ------
    SystemExit
        If the local server is unreachable or reports no model.
    """
    try:
        with urllib.request.urlopen(LLAMA_MODELS_URL, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
        raise SystemExit(
            f"Could not query local llama.cpp server at {LLAMA_MODELS_URL}: {exc}"
        ) from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise SystemExit(f"No model loaded at {LLAMA_MODELS_URL}")
    model_id = data[0].get("id")
    if not isinstance(model_id, str) or not model_id:
        raise SystemExit(f"No model loaded at {LLAMA_MODELS_URL}")
    return model_id


def _resolve_local_model(providers: dict[str, object]) -> str:
    """Map the loaded llama.cpp model to an OpenCode ``provider/model`` selector.

    Parameters
    ----------
    providers : dict[str, object]
        Provider map from the user's OpenCode config.

    Returns
    -------
    str
        OpenCode model selector for the currently loaded local model.

    Raises
    ------
    SystemExit
        If the loaded model does not match exactly one configured model.
    """
    loaded = _loaded_llama_model_id()
    matches: list[str] = []
    for provider_id, provider in providers.items():
        if not isinstance(provider, dict):
            continue
        models = provider.get("models")
        if not isinstance(models, dict):
            continue
        for model_id, info in models.items():
            names = {str(model_id), str(model_id).rsplit("/", 1)[-1]}
            if isinstance(info, dict) and isinstance(info.get("name"), str):
                names.add(info["name"])
            if loaded in names:
                matches.append(f"{provider_id}/{model_id}")
    if len(matches) == 1:
        return matches[0]
    configured = ", ".join(matches) if matches else "none"
    raise SystemExit(
        f"Loaded llama.cpp model {loaded!r} matched {len(matches)} OpenCode "
        f"models ({configured}). Pass --model explicitly."
    )


def _discover_mcp_names(cwd: Path, env: dict[str, str]) -> list[str]:
    """Return MCP server names visible from the isolated OpenCode config.

    Parameters
    ----------
    cwd : Path
        Working directory from which ``opencode debug config`` is invoked.
    env : dict[str, str]
        Isolated OpenCode environment.

    Returns
    -------
    list[str]
        Configured MCP server names.
    """
    proc = subprocess.run(
        ["opencode", "debug", "config", "--standalone"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    names: list[str] = []
    try:
        sources = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return names
    if not isinstance(sources, list):
        return names
    for source in sources:
        if not isinstance(source, dict):
            continue
        info = source.get("info")
        if not isinstance(info, dict):
            continue
        mcp = info.get("mcp")
        servers = mcp.get("servers") if isinstance(mcp, dict) else None
        if isinstance(servers, dict):
            names.extend(str(name) for name in servers)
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


def _parse_json_events(stdout: str) -> list[dict[str, object]]:
    """Parse newline-delimited JSON events from ``opencode run --format json``.

    Parameters
    ----------
    stdout : str
        Captured OpenCode stdout.

    Returns
    -------
    list[dict[str, object]]
        Parsed event objects, skipping non-JSON lines.
    """
    events: list[dict[str, object]] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _extract_agent_response(events: list[dict[str, object]]) -> str:
    """Extract the final assistant text from OpenCode JSON events.

    Parameters
    ----------
    events : list[dict[str, object]]
        Parsed ``--format json`` events.

    Returns
    -------
    str
        Last non-empty assistant text, or an empty string if absent.
    """
    texts: dict[str, str] = {}
    order: list[str] = []
    for event in events:
        if event.get("type") != "text":
            continue
        part = event.get("part")
        if not isinstance(part, dict):
            continue
        message_id = str(part.get("messageID") or "")
        chunk = part.get("text")
        if not isinstance(chunk, str):
            continue
        if message_id not in texts:
            order.append(message_id)
            texts[message_id] = ""
        texts[message_id] += chunk
    for message_id in reversed(order):
        text = texts[message_id].strip()
        if text:
            return text
    return ""


def _session_id(events: list[dict[str, object]]) -> str:
    """Return the session ID from the first JSON event that includes one.

    Parameters
    ----------
    events : list[dict[str, object]]
        Parsed ``--format json`` events.

    Returns
    -------
    str
        Session ID, or an empty string if none is present.
    """
    for event in events:
        session_id = event.get("sessionID")
        if isinstance(session_id, str) and session_id:
            return session_id
    return ""


def _export_session(
    session_id: str,
    cwd: Path,
    env: dict[str, str],
    session_path: Path,
) -> dict[str, object]:
    """Export an OpenCode session to ``session_path`` and return the parsed JSON.

    Parameters
    ----------
    session_id : str
        Session ID emitted by ``opencode run``.
    cwd : Path
        Trial workspace directory.
    env : dict[str, str]
        Isolated OpenCode environment.
    session_path : Path
        Destination path for the exported session JSON.

    Returns
    -------
    dict[str, object]
        Parsed export object, or an empty dict if export failed.
    """
    if not session_id:
        return {}
    proc = subprocess.run(
        ["opencode", "session", "export", session_id, "--standalone"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {}
    session_path.write_text(proc.stdout, encoding="utf-8")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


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
        Captured ``opencode`` stdout.
    stderr : str
        Captured ``opencode`` stderr.
    session_path : Path
        Exported OpenCode ``session.json`` path.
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


def _print_session(session_data: dict[str, object], include_system: bool) -> None:
    """Print an exported OpenCode session transcript.

    Parameters
    ----------
    session_data : dict[str, object]
        Parsed ``opencode session export`` object.
    include_system : bool
        Whether to include non-user, non-assistant messages.
    """
    messages = session_data.get("messages")
    if not isinstance(messages, list):
        return
    print("\n--- OpenCode Session ---", flush=True)
    for message in messages:
        if not isinstance(message, dict):
            continue
        kind = str(message.get("type") or "?")
        if kind not in {"user", "assistant"} and not include_system:
            continue
        if kind == "user":
            print(f"[user] {message.get('text') or ''}".rstrip())
            continue
        if kind != "assistant":
            print(f"[{kind}] {message.get('text') or message.get('error') or ''}".rstrip())
            continue
        content = message.get("content")
        if not isinstance(content, list):
            print(f"[assistant] {message.get('text') or ''}".rstrip())
            continue
        for item in content:
            if not isinstance(item, dict):
                continue
            item_type = item.get("type")
            if item_type == "text":
                print(f"[assistant] {item.get('text') or ''}".rstrip())
            elif item_type == "reasoning":
                print(f"  thinking: {item.get('text') or ''}")
            elif item_type == "tool":
                state = item.get("state") if isinstance(item.get("state"), dict) else {}
                print(
                    f"  tool: {item.get('name')} "
                    f"args={state.get('input') if isinstance(state, dict) else None}"
                )
                if isinstance(state, dict) and state.get("status") == "completed":
                    print(f"  result: {state.get('output') or state.get('content')}")


def run_trial(
    trial: int,
    model: str,
    seed: int,
    rule: Literal["higher", "lower"],
    providers: dict[str, object],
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
        OpenCode model selector in ``provider/model#variant`` form.
    seed : int
        Seed used to generate the skill graph.
    rule : {"higher", "lower"}
        Whether the prompt asks for the higher or lower number at each step.
    providers : dict[str, object]
        User OpenCode providers copied into the isolated trial config.
    num_keywords : int, default=31
        Number of keywords in the generated graph (2x skills).
    allow_cycles : bool, default=False
        Whether to use purely random transitions that may contain short cycles.
    show_session : bool, default=False
        Whether to print the exported OpenCode session transcript.
    include_system : bool, default=False
        Whether to include non-chat messages when printing the session.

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
        config_dir = workdir / "opencode-config"
        config_dir.mkdir()
        env = _opencode_env(config_dir)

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

        existing_mcps = _discover_mcp_names(workdir, env)
        mcp_servers: dict[str, object] = {
            name: {
                "type": "local",
                "command": ["true"],
                "disabled": True,
            }
            for name in existing_mcps
            if name != "clue_search_options"
        }
        mcp_servers["clue_search_options"] = {
            "type": "local",
            "command": [sys.executable, str(SERVER_PATH)],
            "environment": {
                "PYTHONPATH": str(REPO_ROOT / "src"),
                "PASSWORD_TREE_SEARCH_OPTIONS_SKILLS_DIR": str(skills_dir),
                "PASSWORD_TREE_SEARCH_OPTIONS_TRACE_PATH": str(trace_path),
            },
            "codemode": False,
            "protocol": "legacy",
        }
        config = {
            "$schema": "https://opencode.ai/config.json",
            "provider": providers,
            "mcp": {"servers": mcp_servers},
            "permissions": [
                {"action": "*", "resource": "*", "effect": "deny"},
                {
                    "action": "clue_search_options_*",
                    "resource": "*",
                    "effect": "allow",
                },
            ],
            "policies": [
                {"action": "mcp.use", "resource": "*", "effect": "deny"},
                {
                    "action": "mcp.use",
                    "resource": "clue_search_options",
                    "effect": "allow",
                },
                {"action": "skill.use", "resource": "*", "effect": "deny"},
            ],
        }
        (workdir / "opencode.json").write_text(
            json.dumps(config, indent=2) + "\n",
            encoding="utf-8",
        )

        prompt = format_search_options_prompt(start_keyword, rule=rule, steps=5)
        proc = subprocess.run(
            [
                "opencode",
                "run",
                "--standalone",
                "--auto",
                "--model",
                model,
                "--format",
                "json",
                prompt,
            ],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

        events = _parse_json_events(proc.stdout)
        session_data = _export_session(
            _session_id(events),
            workdir,
            env,
            session_path,
        )
        actual_raw = _extract_agent_response(events) or proc.stdout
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

        if show_session:
            _print_session(session_data, include_system)

        return passed, exact_path_ok, walk_has_cycle


def main() -> None:
    """Parse arguments and run one or more isolated evaluation trials."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        default=None,
        help=(
            "OpenCode model selector (provider/model#variant). "
            "Defaults to the local llama.cpp model currently loaded."
        ),
    )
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
        help="Print the exported OpenCode session transcript after each trial.",
    )
    parser.add_argument(
        "--include-system",
        action="store_true",
        help="Include non-chat messages when --show-session is set.",
    )
    args = parser.parse_args()

    providers = _load_user_providers()
    model = args.model or _resolve_local_model(providers)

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
            model=model,
            seed=seed,
            rule=rule,
            providers=providers,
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

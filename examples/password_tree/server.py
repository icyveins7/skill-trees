"""Run a traced SkillTreeServer over the generated password tree."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from skilltrees import SkillIndex, SkillTreeServer

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SKILLS_DIR = BASE_DIR / "skills"
DEFAULT_MANIFEST_PATH = BASE_DIR / "manifest.json"
DEFAULT_TRACE_PATH = BASE_DIR / "trace.jsonl"


class TracedSkillTreeServer(SkillTreeServer):
    """SkillTreeServer subclass that records every MCP tool invocation."""

    def __init__(
        self,
        index: SkillIndex,
        trace_path: Path | None = DEFAULT_TRACE_PATH,
    ) -> None:
        """Create a server with search disabled and entry skills exposed.

        Parameters
        ----------
        index : SkillIndex
            Indexed skill collection.
        trace_path : Path | None, default=DEFAULT_TRACE_PATH
            Optional JSONL file where tool call records are appended.
        """
        super().__init__(
            index,
            name="Clue Tree",
            allow_search=False,
            expose_entry_skills=True,
        )
        self.trace_path = trace_path
        self.history: list[dict[str, Any]] = []

    def _record(self, event: dict[str, Any]) -> None:
        """Append a tool invocation event to memory, stderr, and JSONL log.

        Parameters
        ----------
        event : dict[str, Any]
            Structured record of the MCP tool call.
        """
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            **event,
        }
        self.history.append(entry)
        line = json.dumps(entry)
        print(f"[trace] {line}", file=sys.stderr, flush=True)
        if self.trace_path is not None:
            with self.trace_path.open("a", encoding="utf-8") as stream:
                stream.write(f"{line}\n")

    def list_entry_skills(self) -> str:
        """List entry skills with descriptions and record the call."""
        response = super().list_entry_skills()
        self._record(
            {
                "tool": "list_entry_skills",
                "result": list(self.index.entry_skill_names),
            }
        )
        return response

    def read_skill(self, name: str) -> str:
        """Read a skill, log the requested name, and return its formatted body.

        Parameters
        ----------
        name : str
            Name of the skill to read.

        Returns
        -------
        str
            Skill contents followed by linked metadata or guidance.
        """
        try:
            response = super().read_skill(name)
        except Exception as exc:
            self._record(
                {
                    "tool": "read_skill",
                    "name": name,
                    "ok": False,
                    "error": str(exc),
                }
            )
            raise
        self._record({"tool": "read_skill", "name": name, "ok": True})
        return response


def create_server(
    skills_dir: Path = DEFAULT_SKILLS_DIR,
    manifest_path: Path | None = None,
    trace_path: Path | None = DEFAULT_TRACE_PATH,
) -> TracedSkillTreeServer:
    """Load the password tree index and return a configured traced server.

    Parameters
    ----------
    skills_dir : Path, default=DEFAULT_SKILLS_DIR
        Directory containing the generated password tree skills.
    manifest_path : Path | None, default=None
        Manifest JSON containing ``entry_skill_names``. Defaults to
        ``skills_dir.parent / "manifest.json"``.
    trace_path : Path | None, default=DEFAULT_TRACE_PATH
        Optional JSONL trace file path.

    Returns
    -------
    TracedSkillTreeServer
        Configured MCP server ready to run.
    """
    resolved_manifest = (
        manifest_path
        if manifest_path is not None
        else skills_dir.parent / "manifest.json"
    )
    manifest = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    entry_skill_names = manifest["entry_skill_names"]
    index = SkillIndex(skills_dir, entry_skill_names=entry_skill_names)
    return TracedSkillTreeServer(index, trace_path=trace_path)


if __name__ == "__main__":
    skills_env = os.environ.get("PASSWORD_TREE_SKILLS_DIR")
    skills_dir = Path(skills_env) if skills_env else DEFAULT_SKILLS_DIR
    manifest_env = os.environ.get("PASSWORD_TREE_MANIFEST_PATH")
    manifest_path = Path(manifest_env) if manifest_env else None
    trace_env = os.environ.get("PASSWORD_TREE_TRACE_PATH")
    trace_path = Path(trace_env) if trace_env else DEFAULT_TRACE_PATH
    create_server(
        skills_dir=skills_dir,
        manifest_path=manifest_path,
        trace_path=trace_path,
    ).mcp.run()

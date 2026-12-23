"""Run a traced SkillTreeServer over the search-options clue graph."""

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
DEFAULT_TRACE_PATH = BASE_DIR / "trace.jsonl"


class TracedSearchOptionsServer(SkillTreeServer):
    """SkillTreeServer subclass with search enabled and every call traced."""

    def __init__(
        self,
        index: SkillIndex,
        trace_path: Path | None = DEFAULT_TRACE_PATH,
    ) -> None:
        """Create a server with search enabled and entry skills disabled.

        Parameters
        ----------
        index : SkillIndex
            Indexed skill collection.
        trace_path : Path | None, default=DEFAULT_TRACE_PATH
            Optional JSONL file where tool call records are appended.
        """
        super().__init__(
            index,
            name="Clue Search Options",
            allow_search=True,
            expose_entry_skills=False,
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

    def search_skills(self, query: str | list[str]) -> list[dict[str, str]] | str:
        """Search skills by name/description and record the query and matches.

        Parameters
        ----------
        query : str | list[str]
            Search string or list of alternative search strings.

        Returns
        -------
        list[dict[str, str]] | str
            Matching skill summaries or a no-match message.
        """
        try:
            response = super().search_skills(query)
        except Exception as exc:
            self._record(
                {
                    "tool": "search_skills",
                    "query": query,
                    "ok": False,
                    "error": str(exc),
                }
            )
            raise
        matches = (
            [item["name"] for item in response]
            if isinstance(response, list)
            else []
        )
        self._record(
            {
                "tool": "search_skills",
                "query": query,
                "ok": True,
                "match_count": len(matches),
                "matches": matches,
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
            Skill contents followed by no-link guidance.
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
    trace_path: Path | None = DEFAULT_TRACE_PATH,
) -> TracedSearchOptionsServer:
    """Load the clue graph index and return a configured traced server.

    Parameters
    ----------
    skills_dir : Path, default=DEFAULT_SKILLS_DIR
        Directory containing the generated clue skills.
    trace_path : Path | None, default=DEFAULT_TRACE_PATH
        Optional JSONL trace file path.

    Returns
    -------
    TracedSearchOptionsServer
        Configured MCP server ready to run.
    """
    index = SkillIndex(skills_dir)
    return TracedSearchOptionsServer(index, trace_path=trace_path)


if __name__ == "__main__":
    skills_env = os.environ.get("PASSWORD_TREE_SEARCH_OPTIONS_SKILLS_DIR")
    skills_dir = Path(skills_env) if skills_env else DEFAULT_SKILLS_DIR
    trace_env = os.environ.get("PASSWORD_TREE_SEARCH_OPTIONS_TRACE_PATH")
    trace_path = Path(trace_env) if trace_env else DEFAULT_TRACE_PATH
    create_server(
        skills_dir=skills_dir,
        trace_path=trace_path,
    ).mcp.run()

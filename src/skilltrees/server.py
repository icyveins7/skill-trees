"""FastMCP server for navigating a graph of skills."""

from __future__ import annotations

from typing import Annotated

import yaml
from fastmcp import FastMCP
from pydantic import Field

from skilltrees.index import SkillIndex, SkillSummary

_SERVER_INSTRUCTIONS = (
    "Navigate this directed skill graph one skill at a time. "
    "Start from an entry skill or a search, read one skill, then follow "
    "one of its links. "
    "read_skill returns that skill's body plus a metadata-only list of "
    "directly linked skills. "
    "That list does not include their bodies, so call read_skill again to "
    "open a link. "
    "A search string matches when all of its words match; a list of strings "
    "matches when any item matches."
)


class SkillTreeServer:
    """Expose indexed skills through a subclassable FastMCP server.

    The server reports the skilltrees package version and instructions for
    walking the skill graph: start from an entry skill or a search, read one
    skill, then follow one of its links.

    Subclasses can override the tool methods or register additional tools on
    ``self.mcp`` after calling the base initializer.
    """

    def __init__(
        self,
        index: SkillIndex,
        name: str = "Skill Tree",
        allow_search: bool = False,
        expose_entry_skills: bool = False,
    ) -> None:
        """Create a FastMCP server for an existing skill index.

        Parameters
        ----------
        index : SkillIndex
            Indexed skill collection to expose.
        name : str, default="Skill Tree"
            Name of the FastMCP server.
        allow_search : bool, default=False
            Whether to register the search_skills tool.
        expose_entry_skills : bool, default=False
            Whether to register the list_entry_skills tool.
        """
        self.index = index
        self._allow_search = allow_search
        self._expose_entry_skills = expose_entry_skills
        self.mcp = FastMCP(
            name,
            instructions=_SERVER_INSTRUCTIONS,
            version=_package_version(),
        )

        self.mcp.tool(self.read_skill)
        if allow_search:
            self.mcp.tool(self.search_skills)
        if expose_entry_skills:
            self.mcp.tool(self.list_entry_skills)

    def read_skill(
        self,
        name: Annotated[
            str,
            Field(
                description=(
                    "Name of the skill to read. Matching ignores letter case "
                    "and Unicode normalization differences; the skill's "
                    "declared name is the one used in results."
                )
            ),
        ],
    ) -> str:
        """Read one skill and list the skills it links to.

        Skills form a directed graph. Each skill has a body and optional
        links to other skills. The response is that skill's body, then a
        metadata-only list of the directly linked skills (name, description,
        and their links). That list does not include linked bodies; call
        read_skill again for each skill you decide to open. When a skill has
        no links, the response suggests other ways to continue.

        Parameters
        ----------
        name : str
            Skill name to read. Look-alike names resolve to the declared name.

        Returns
        -------
        str
            Skill body followed by linked-skill metadata or continuation guidance.
        """
        skill = self.index.get(name)
        content = skill.contents()
        linked_summaries = [
            linked.summary() for linked in self.index.linked_skills(name)
        ]
        if linked_summaries:
            # Provide linked skill names if available
            postcontentstring = (
                "\n\nLinked skills (metadata only):\n"
                f"{self._format_summaries(linked_summaries)}"
            )
        else:
            # Otherwise suggest what else to do if the agent still needs more
            suggestions = []
            if self._allow_search:
                suggestions.append("search for another skill")
            if self._expose_entry_skills and any(
                entry_name != skill.name for entry_name in self.index.entry_skills
            ):
                suggestions.append("choose another configured entry skill")
            suggestions.append(
                "read another relevant skill you already identified"
            )
            next_steps = ", ".join(suggestions)
            postcontentstring = (
                "\n\n"
                "No linked skills are available. If more information is needed, "
                f"try one of the following: {next_steps}."
            )

        return f"{content.rstrip()}{postcontentstring}"

    def search_skills(
        self,
        query: Annotated[
            str | list[str],
            Field(
                description=(
                    "Search query against skill names and descriptions. "
                    "A string matches only when every whitespace-separated "
                    "word appears. A list of strings matches when any item "
                    "matches; each item uses the same all-words rule."
                )
            ),
        ],
    ) -> list[str]:
        """Search skill names and descriptions for a place to start.

        Results are declared skill names in alphabetical order, not skill
        bodies. Read a result with read_skill, then follow one of its links.
        A string query matches only when every word matches. A list of
        strings matches when any item matches.

        Parameters
        ----------
        query : str | list[str]
            A string requires all its words to match. List items are alternative
            queries, any of which may match.

        Returns
        -------
        list[str]
            Matching skill names in alphabetical order.
        """
        return self.index.search(query)

    def list_entry_skills(self) -> list[str]:
        """List the configured entry skills.

        Entry skills are chosen by the server and are not inferred from the
        graph. They are starting points: pick one, read it with read_skill,
        then follow one of its links. This tool returns names only.

        Returns
        -------
        list[str]
            Configured entry skill names, in selection order. Empty when none
            are configured.
        """
        return self.index.entry_skills

    @staticmethod
    def _format_summaries(summaries: list[SkillSummary]) -> str:
        """Serialize skill summaries as YAML.

        Parameters
        ----------
        summaries : list[SkillSummary]
            Skill discovery metadata.

        Returns
        -------
        str
            YAML representation of the summaries.
        """
        return yaml.safe_dump(summaries, sort_keys=False, allow_unicode=True).rstrip()


def _package_version() -> str:
    """Return this package's version.

    Returns
    -------
    str
        Version declared by the skilltrees package.

    Notes
    -----
    Imported lazily so loading this module during package initialization
    does not require ``skilltrees.__version__`` to exist yet.
    """
    from skilltrees import __version__

    return __version__

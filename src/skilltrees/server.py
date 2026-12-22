"""FastMCP server for navigating a graph of skills."""

from __future__ import annotations

import yaml
from fastmcp import FastMCP

from skilltrees.index import SkillIndex
from skilltrees.skill import SkillSummary


class SkillTreeServer:
    """Expose indexed skills through a subclassable FastMCP server.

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
            Whether to register the :meth:`search_skills` tool.
        expose_entry_skills : bool, default=False
            Whether to register the :meth:`list_entry_skills` tool.
        """
        self.index = index
        self._allow_search = allow_search
        self._expose_entry_skills = expose_entry_skills
        self.mcp = FastMCP(name)

        self.mcp.tool(self.read_skill)
        if allow_search:
            self.mcp.tool(self.search_skills)
        if expose_entry_skills:
            self.mcp.tool(self.list_entry_skills)

    def read_skill(self, name: str) -> str:
        """Read a skill and append link metadata or no-link guidance.

        Parameters
        ----------
        name : str
            Name of the skill to read.

        Returns
        -------
        str
            Skill contents followed by linked metadata or guidance.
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
                entry_name != skill.name
                for entry_name in self.index.entry_skill_names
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

    def search_skills(self, query: str | list[str]) -> list[dict[str, str]] | str:
        """Search skill names and descriptions.

        Parameters
        ----------
        query : str | list[str]
            A string requires all its words to match. List items are alternative
            queries, any of which may match.

        Returns
        -------
        list[dict[str, str]] | str
            Matching skill names and descriptions ordered alphabetically by
            name, or a message when no skills match.
        """
        matches = self.index.search(query)
        if not matches:
            return "No matching skills found."
        return [
            {"name": skill.name, "description": skill.description}
            for skill in matches
        ]

    def list_entry_skills(self) -> str:
        """List explicitly selected entry skills with their descriptions.

        Returns
        -------
        str
            YAML list of entry skill names and descriptions, or a message
            when no entry skills are configured.
        """
        summaries = [skill.summary() for skill in self.index.entry_skills]
        if not summaries:
            return "No entry skills configured."
        return self._format_summaries(summaries)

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

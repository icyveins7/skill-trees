"""Tests for the directed skill graph and FastMCP server."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from typing import Any

from fastmcp.exceptions import ToolError

from skilltrees import Skill, SkillIndex, SkillTreeServer
from skilltrees.skill import Skill as DirectSkill


class SkillIndexTests(unittest.TestCase):
    """Verify skill indexing and directed-link behavior."""

    def setUp(self) -> None:
        """Create a temporary skills directory."""
        self.temp_dir = tempfile.TemporaryDirectory()
        self.skills_dir = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        """Remove the temporary skills directory."""
        self.temp_dir.cleanup()

    def write_skill(
        self,
        folder: str,
        name: str,
        description: str,
        content: str,
        links: tuple[str, ...] = (),
    ) -> None:
        """Write a SKILL.md fixture.

        Parameters
        ----------
        folder : str
            Folder for the skill.
        name : str
            Skill name.
        description : str
            Skill description.
        content : str
            Skill body.
        links : tuple[str, ...], default=()
            Directed links declared by the skill.
        """
        skill_dir = self.skills_dir / folder
        skill_dir.mkdir(parents=True, exist_ok=True)
        links_yaml = "\n".join(f"  - {link}" for link in links)
        link_field = f"links:\n{links_yaml}\n" if links else "links: []\n"
        (skill_dir / "SKILL.md").write_text(
            "---\n"
            f"name: {name}\n"
            f"description: {description}\n"
            f"{link_field}"
            "---\n"
            f"{content}",
            encoding="utf-8",
        )

    def write_raw_skill(self, folder: str, text: str) -> Path:
        """Write a SKILL.md file exactly as given.

        Parameters
        ----------
        folder : str
            Folder for the skill.
        text : str
            Full file text.

        Returns
        -------
        Path
            Path of the written SKILL.md file.
        """
        skill_dir = self.skills_dir / folder
        skill_dir.mkdir(parents=True, exist_ok=True)
        path = skill_dir / "SKILL.md"
        path.write_text(text, encoding="utf-8")
        return path

    def call_tool(
        self,
        server: SkillTreeServer,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> Any:
        """Invoke an MCP tool through FastMCP and return its result.

        Parameters
        ----------
        server : SkillTreeServer
            Server exposing the FastMCP instance.
        tool_name : str
            Registered MCP tool name.
        arguments : dict[str, Any] | None, default=None
            Tool arguments passed to FastMCP.

        Returns
        -------
        Any
            Structured tool result returned by FastMCP.
        """
        result = asyncio.run(server.mcp.call_tool(tool_name, arguments or {}))
        return result.structured_content["result"]

    def test_entry_skills_are_explicit_and_may_be_middle_nodes(self) -> None:
        """Allow users to choose entry skills independent of graph topology."""
        self.write_skill("a", "alpha", "Alpha root", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta child", "Beta body")
        self.write_skill("c", "gamma", "Gamma root", "Gamma body")

        index = SkillIndex(self.skills_dir)

        self.assertEqual(index.entry_skill_names, ())
        index.entry_skill_names = ["beta", "gamma"]
        self.assertEqual(index.entry_skill_names, ("beta", "gamma"))
        index.entry_skill_names = [*index.entry_skill_names, "alpha"]
        self.assertEqual(index.entry_skill_names, ("beta", "gamma", "alpha"))
        self.assertEqual(
            index.entry_skills,
            (index.get("beta"), index.get("gamma"), index.get("alpha")),
        )

    def test_list_entry_skills_returns_summaries(self) -> None:
        """Return YAML entry metadata or a message when unset."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        server = SkillTreeServer(index, expose_entry_skills=True)

        self.assertEqual(
            self.call_tool(server, "list_entry_skills"),
            "No entry skills configured.",
        )
        index.entry_skill_names = ["beta", "alpha"]
        response = self.call_tool(server, "list_entry_skills")
        self.assertIn("name: beta", response)
        self.assertIn("description: Beta skill", response)
        self.assertIn("name: alpha", response)
        self.assertIn("description: Alpha skill", response)
        self.assertNotIn("links:", response)
        self.assertLess(response.index("name: beta"), response.index("name: alpha"))

    def test_invalid_entry_skills_are_rejected(self) -> None:
        """Reject entry names that are missing or duplicated."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        index = SkillIndex(self.skills_dir)

        with self.assertRaisesRegex(ValueError, "Unknown entry skill"):
            index.entry_skill_names = ["missing"]
        with self.assertRaisesRegex(ValueError, "must be unique"):
            index.entry_skill_names = ["alpha", "alpha"]

    def test_entry_skill_names_can_be_passed_to_constructor(self) -> None:
        """Validate and resolve initial entry skill names during initialization."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")

        index = SkillIndex(self.skills_dir, entry_skill_names=["BETA", "alpha"])
        self.assertEqual(index.entry_skill_names, ("beta", "alpha"))

        with self.assertRaisesRegex(ValueError, "Unknown entry skill"):
            SkillIndex(self.skills_dir, entry_skill_names=["missing"])
        with self.assertRaisesRegex(ValueError, "not a string"):
            SkillIndex(self.skills_dir, entry_skill_names="alpha")

    def test_discovery_tools_are_opt_in(self) -> None:
        """Register search and entry tools only when requested."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        index = SkillIndex(self.skills_dir)
        index.entry_skill_names = ["alpha"]

        default_server = SkillTreeServer(index)
        default_tools = asyncio.run(default_server.mcp.list_tools())
        default_names = [tool.name for tool in default_tools]
        self.assertIn("read_skill", default_names)
        self.assertNotIn("search_skills", default_names)
        self.assertNotIn("list_entry_skills", default_names)

        search_server = SkillTreeServer(index, allow_search=True)
        search_tools = asyncio.run(search_server.mcp.list_tools())
        self.assertIn("search_skills", [tool.name for tool in search_tools])

        entry_server = SkillTreeServer(index, expose_entry_skills=True)
        entry_tools = asyncio.run(entry_server.mcp.list_tools())
        self.assertIn("list_entry_skills", [tool.name for tool in entry_tools])

    def test_skill_names_follow_discovery_order(self) -> None:
        """Return all skill names in discovery order."""
        self.write_skill("a", "zeta", "Zeta skill", "Zeta body")
        self.write_skill("z", "alpha", "Alpha skill", "Alpha body")

        index = SkillIndex(self.skills_dir)

        self.assertEqual(index.skill_names, ["zeta", "alpha"])
        self.assertEqual(list(index.skills), ["zeta", "alpha"])
        skills_copy = index.skills
        skills_copy.clear()
        self.assertEqual(list(index.skills), ["zeta", "alpha"])

    def test_search_skills_returns_names_and_descriptions(self) -> None:
        """Return matching name/description dicts or a no-match message."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        server = SkillTreeServer(SkillIndex(self.skills_dir), allow_search=True)

        self.assertEqual(
            self.call_tool(server, "search_skills", {"query": "alpha"}),
            [{"name": "alpha", "description": "Alpha skill"}],
        )
        self.assertEqual(
            self.call_tool(server, "search_skills", {"query": ["alpha", "beta"]}),
            [
                {"name": "alpha", "description": "Alpha skill"},
                {"name": "beta", "description": "Beta skill"},
            ],
        )
        miss = asyncio.run(
            server.mcp.call_tool("search_skills", {"query": "unmatched"})
        )
        self.assertEqual(miss.content[0].text, "No matching skills found.")
        self.assertEqual(miss.structured_content["result"], "No matching skills found.")

    def test_cycles_are_allowed_and_searchable(self) -> None:
        """Allow directed cycles without inventing an entry point."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body", ("alpha",))

        index = SkillIndex(self.skills_dir)

        self.assertEqual(index.entry_skill_names, ())
        self.assertEqual(index.search("alpha"), (index.get("alpha"),))
        self.assertEqual(index.search("unmatched"), ())
        self.assertFalse(hasattr(index.get("alpha"), "content"))
        self.assertEqual(index.get("alpha").contents(), "Alpha body")

    def test_missing_link_fails_during_indexing(self) -> None:
        """Reject links to skills that are not indexed."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("missing",))

        with self.assertRaisesRegex(ValueError, "links to missing skill"):
            SkillIndex(self.skills_dir)

    def test_duplicate_names_fail_during_indexing(self) -> None:
        """Reject duplicate skill names."""
        self.write_skill("a", "same", "First skill", "First body")
        self.write_skill("b", "same", "Second skill", "Second body")

        with self.assertRaisesRegex(ValueError, "Duplicate skill name"):
            SkillIndex(self.skills_dir)

    def test_case_insensitive_duplicate_names_fail_during_indexing(self) -> None:
        """Reject duplicate skill names that differ only by case."""
        self.write_skill("a", "Alpha", "First skill", "First body")
        self.write_skill("b", "alpha", "Second skill", "Second body")

        with self.assertRaisesRegex(ValueError, "Duplicate skill name"):
            SkillIndex(self.skills_dir)

    def test_non_ascii_skill_name_is_rejected(self) -> None:
        """Reject skill names containing non-ASCII characters."""
        self.write_skill("a", "café", "Non-ascii name", "Body")

        with self.assertRaisesRegex(ValueError, "must be ASCII"):
            SkillIndex(self.skills_dir)

    def test_ascii_punctuation_allowed_in_skill_name(self) -> None:
        """Allow ASCII punctuation in skill names."""
        self.write_skill("a", "alpha-beta_1", "Name with punctuation", "Body")
        index = SkillIndex(self.skills_dir)
        self.assertEqual(index.skills["alpha-beta_1"].name, "alpha-beta_1")

    def test_case_insensitive_duplicate_links_are_rejected(self) -> None:
        """Reject link duplicates that differ only by case within a skill."""
        self.write_skill("a", "alpha", "Alpha skill", "Body", ("Beta", "beta"))

        with self.assertRaisesRegex(ValueError, "Skill links contain duplicates"):
            SkillIndex(self.skills_dir)

    def test_undirected_mode_is_not_implemented(self) -> None:
        """Reject undirected mode until it is implemented."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")

        with self.assertRaises(NotImplementedError):
            SkillIndex(self.skills_dir, link_mode="undirected")

    def test_read_skill_appends_only_linked_frontmatter(self) -> None:
        """Append linked name and description without exposing deeper links or bodies."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body", ("gamma",))
        self.write_skill("c", "gamma", "Gamma skill", "Gamma body")
        server = SkillTreeServer(SkillIndex(self.skills_dir))

        response = self.call_tool(server, "read_skill", {"name": "alpha"})

        self.assertIn("Alpha body", response)
        self.assertIn("name: beta", response)
        self.assertIn("description: Beta skill", response)
        self.assertNotIn("links:", response)
        self.assertNotIn("gamma", response)
        self.assertNotIn("Beta body", response)
        self.assertNotIn("Gamma skill", response)
        self.assertNotIn("Gamma body", response)

        with self.assertRaisesRegex(ToolError, "No skill named"):
            self.call_tool(server, "read_skill", {"name": "missing"})

    def test_read_skill_without_links_suggests_available_paths(self) -> None:
        """Recommend only discovery tools exposed by the server."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        index.entry_skill_names = ["alpha", "beta"]

        default_response = self.call_tool(
            SkillTreeServer(index),
            "read_skill",
            {"name": "alpha"},
        )
        self.assertIn("No linked skills are available.", default_response)
        self.assertNotIn("Linked skills", default_response)
        self.assertNotIn("search for another skill", default_response)
        self.assertNotIn("entry skill", default_response)
        self.assertIn(
            "read another relevant skill you already identified",
            default_response,
        )

        configured_server = SkillTreeServer(
            index,
            allow_search=True,
            expose_entry_skills=True,
        )
        configured_response = self.call_tool(
            configured_server,
            "read_skill",
            {"name": "alpha"},
        )
        self.assertIn("search for another skill", configured_response)
        self.assertIn("choose another configured entry skill", configured_response)

    def test_subclass_can_register_custom_tools(self) -> None:
        """Allow subclasses to add tools to the FastMCP instance."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")

        class SpecializedServer(SkillTreeServer):
            """A server with one additional tool."""

            def __init__(self, index: SkillIndex) -> None:
                """Create the server and register a custom tool.

                Parameters
                ----------
                index : SkillIndex
                    Indexed skill collection.
                """
                super().__init__(index)

                @self.mcp.tool()
                def custom_tool() -> str:
                    """Return a custom response."""
                    return "custom"

        server = SpecializedServer(SkillIndex(self.skills_dir))
        tool_names = [
            tool.name for tool in asyncio.run(server.mcp.list_tools())
        ]

        self.assertIn("custom_tool", tool_names)
        self.assertIn("read_skill", tool_names)
        self.assertEqual(self.call_tool(server, "custom_tool"), "custom")

    def test_body_reread_ignores_frontmatter_length_changes(self) -> None:
        """Return the current body when frontmatter grows or shrinks."""
        self.write_skill("a", "alpha", "Short", "Alpha body")
        index = SkillIndex(self.skills_dir)
        server = SkillTreeServer(index)
        path = self.skills_dir / "a" / "SKILL.md"

        path.write_text(
            "---\n"
            "name: alpha\n"
            "description: A much longer description that shifts the body\n"
            "links: []\n"
            "---\n"
            "Updated body\n",
            encoding="utf-8",
        )
        response = self.call_tool(server, "read_skill", {"name": "alpha"})
        self.assertTrue(response.startswith("Updated body"))
        self.assertNotIn("---", response)
        self.assertNotIn("longer description", response)
        self.assertEqual(index.get("alpha").contents(), "Updated body\n")

        path.write_text(
            "---\n"
            "name: alpha\n"
            "description: Tiny\n"
            "links: []\n"
            "---\n"
            "Shrunk body",
            encoding="utf-8",
        )
        self.assertEqual(index.get("alpha").contents(), "Shrunk body")

    def test_indexing_does_not_decode_the_body(self) -> None:
        """Index a skill whose body is not valid UTF-8."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        path = self.skills_dir / "a" / "SKILL.md"
        frontmatter, _body = path.read_bytes().split(b"Alpha body", maxsplit=1)
        path.write_bytes(frontmatter + b"\xff\xfe")
        skill = SkillIndex(self.skills_dir).get("alpha")
        with self.assertRaises(ValueError):
            skill.contents()

    def test_changed_name_or_links_mark_the_index_stale(self) -> None:
        """Reject reads when the on-disk name or links differ from the snapshot."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        self.write_skill("c", "gamma", "Gamma skill", "Gamma body")
        index = SkillIndex(self.skills_dir)
        server = SkillTreeServer(index)
        path = self.skills_dir / "a" / "SKILL.md"
        original = path.read_text(encoding="utf-8")

        path.write_text(
            original.replace("description: Alpha skill", "description: Revised"),
            encoding="utf-8",
        )
        self.assertEqual(index.get("alpha").contents().strip(), "Alpha body")
        self.assertEqual(index.get("alpha").description, "Alpha skill")

        path.write_text(original.replace("name: alpha", "name: omega"), encoding="utf-8")
        with self.assertRaisesRegex(ToolError, "index is stale"):
            self.call_tool(server, "read_skill", {"name": "alpha"})
        self.assertEqual(index.get("alpha").name, "alpha")

        path.write_text(original.replace("  - beta", "  - gamma"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "rebuilt"):
            index.get("alpha").contents()
        self.assertEqual(index.get("alpha").links, ("beta",))

    def test_reload_rebuilds_snapshot_and_keeps_entry_skills(self) -> None:
        """Rebuild metadata while keeping entry skills that still exist."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        index.entry_skill_names = ["alpha"]
        path = self.skills_dir / "a" / "SKILL.md"
        path.write_text(
            "---\n"
            "name: alpha\n"
            "description: Alpha revised\n"
            "links:\n"
            "  - beta\n"
            "---\n"
            "Revised body\n",
            encoding="utf-8",
        )

        self.assertEqual(index.get("alpha").description, "Alpha skill")
        index.reload()
        skill = index.get("alpha")
        self.assertEqual(index.entry_skill_names, ("alpha",))
        self.assertEqual(skill.description, "Alpha revised")
        self.assertEqual(skill.contents(), "Revised body\n")

    def test_failed_reload_keeps_the_previous_snapshot(self) -> None:
        """Leave the index in place when a rebuild cannot complete."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        index.entry_skill_names = ["alpha"]
        alpha_path = self.skills_dir / "a" / "SKILL.md"

        alpha_path.write_text("not a skill file\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Missing YAML frontmatter"):
            index.reload()
        self.assertEqual(index.skill_names, ["alpha", "beta"])
        self.assertEqual(index.get("alpha").description, "Alpha skill")

        alpha_path.write_text(
            "---\n"
            "name: omega\n"
            "description: Omega skill\n"
            "links: []\n"
            "---\n"
            "Omega body\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "entry skill"):
            index.reload()
        self.assertEqual(index.skill_names, ["alpha", "beta"])
        self.assertEqual(index.entry_skill_names, ("alpha",))

    def test_utf8_bom_is_stripped_from_frontmatter(self) -> None:
        """Accept a leading UTF-8 BOM instead of reporting missing frontmatter."""
        path = self.write_raw_skill(
            "a",
            "---\nname: alpha\ndescription: Alpha skill\nlinks: []\n---\nAlpha body\n",
        )
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        skill = SkillIndex(self.skills_dir).get("alpha")
        self.assertEqual(skill.name, "alpha")
        self.assertEqual(skill.contents(), "Alpha body\n")
        self.assertNotIn("\ufeff", skill.contents())

    def test_indented_fence_stays_inside_a_block_scalar(self) -> None:
        """Keep indented --- and ... lines inside a YAML block scalar."""
        self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: |-\n"
            "  keep going\n"
            "  ---\n"
            "  still description\n"
            "  ...\n"
            "links: []\n"
            "---\n"
            "Body text\n",
        )
        skill = SkillIndex(self.skills_dir).get("alpha")
        self.assertEqual(skill.description, "keep going\n---\nstill description\n...")
        self.assertEqual(skill.contents(), "Body text\n")

    def test_names_resolve_case_insensitively_to_the_declared_name(self) -> None:
        """Resolve any ASCII case to the skill name declared in the file."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("BETA",))
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        self.write_skill("c", "gamma", "Gamma skill", "Gamma body")
        index = SkillIndex(self.skills_dir)
        server = SkillTreeServer(index, expose_entry_skills=True)

        self.assertEqual(index.get("ALPHA").name, "alpha")
        self.assertEqual(
            tuple(skill.name for skill in index.linked_skills("AlPhA")),
            ("beta",),
        )
        response = self.call_tool(server, "read_skill", {"name": "ALPHA"})
        self.assertIn("Alpha body", response)
        self.assertIn("name: beta", response)
        self.assertNotIn("Beta body", response)

        index.entry_skill_names = ["GAMMA"]
        entry_response = self.call_tool(server, "list_entry_skills")
        self.assertIn("name: gamma", entry_response)
        self.assertIn("description: Gamma skill", entry_response)
        alone = self.call_tool(server, "read_skill", {"name": "GAMMA"})
        self.assertNotIn("choose another configured entry skill", alone)

        with self.assertRaisesRegex(ValueError, "must be unique"):
            index.entry_skill_names = ["alpha", "ALPHA"]

    def test_case_only_rename_is_stale_until_reload(self) -> None:
        """Treat a case-only rename as a snapshot change, then keep the new name."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        index = SkillIndex(self.skills_dir)
        index.entry_skill_names = ["alpha"]
        path = self.skills_dir / "a" / "SKILL.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace("name: alpha", "name: Alpha"),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "index is stale"):
            index.get("alpha").contents()
        index.reload()
        self.assertEqual(index.get("ALPHA").name, "Alpha")
        self.assertEqual(index.entry_skill_names, ("Alpha",))
        self.assertEqual(index.get("Alpha").contents(), "Alpha body")

    def test_column_zero_end_marker_closes_frontmatter(self) -> None:
        """Close frontmatter on --- or ... only when it starts at column 0."""
        self.write_raw_skill(
            "a",
            "---\nname: alpha\ndescription: Alpha skill\nlinks: []\n...\nAlpha body\n",
        )
        self.write_raw_skill(
            "b",
            "---\nname: beta\ndescription: Beta skill\nlinks: []\n--- # end\nBeta body\n",
        )
        index = SkillIndex(self.skills_dir)
        self.assertEqual(index.get("alpha").contents(), "Alpha body\n")
        self.assertEqual(index.get("beta").contents(), "Beta body\n")
        self.assertNotIn("# end", index.get("beta").contents())

    def test_empty_or_omitted_links_normalize_to_empty_tuple(self) -> None:
        """Accept omitted, null, or blank YAML links as no links."""
        self.write_raw_skill(
            "a",
            "---\nname: alpha\ndescription: Alpha skill\nlinks:\n---\nAlpha body\n",
        )
        self.write_raw_skill(
            "b",
            "---\nname: beta\ndescription: Beta skill\nlinks: null\n---\nBeta body\n",
        )
        self.write_raw_skill(
            "c",
            "---\nname: gamma\ndescription: Gamma skill\n---\nGamma body\n",
        )
        index = SkillIndex(self.skills_dir)
        self.assertEqual(index.get("alpha").links, ())
        self.assertEqual(index.get("beta").links, ())
        self.assertEqual(index.get("gamma").links, ())

    def test_non_list_links_still_fail_validation(self) -> None:
        """Reject non-null scalar values for links."""
        self.write_raw_skill(
            "a",
            "---\nname: alpha\ndescription: Alpha skill\nlinks: beta\n---\nBody\n",
        )
        with self.assertRaisesRegex(ValueError, "Skill links must be a list"):
            SkillIndex(self.skills_dir)

    def test_skill_repr_and_str(self) -> None:
        """Format readable repr and str outputs for Skill instances."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)

        alpha = index.get("alpha")
        beta = index.get("beta")
        self.assertIs(Skill, DirectSkill)
        self.assertEqual(
            repr(alpha),
            f"Skill(name='alpha', links=('beta',), path={alpha.path!r})",
        )
        self.assertEqual(str(alpha), "alpha: Alpha skill (links: beta)")
        self.assertEqual(str(beta), "beta: Beta skill")
        self.assertEqual(
            alpha.summary(),
            {"name": "alpha", "description": "Alpha skill"},
        )
        self.assertEqual(
            alpha.summary(include_links=True),
            {"name": "alpha", "description": "Alpha skill", "links": ["beta"]},
        )


if __name__ == "__main__":
    unittest.main()

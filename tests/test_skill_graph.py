"""Tests for the directed skill graph and FastMCP server."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from skilltrees import SkillIndex, SkillTreeServer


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

    def test_entry_skills_are_explicit_and_may_be_middle_nodes(self) -> None:
        """Allow users to choose entry skills independent of graph topology."""
        self.write_skill("a", "alpha", "Alpha root", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta child", "Beta body")
        self.write_skill("c", "gamma", "Gamma root", "Gamma body")

        index = SkillIndex(self.skills_dir)

        self.assertEqual(index.entry_skills, [])
        index.entry_skills = ["beta", "gamma"]
        self.assertEqual(index.entry_skills, ["beta", "gamma"])
        index.entry_skills.append("alpha")
        self.assertEqual(index.entry_skills, ["beta", "gamma", "alpha"])

    def test_list_entry_skills_returns_name_lists(self) -> None:
        """Return configured entry names and an empty list when unset."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        server = SkillTreeServer(index, expose_entry_skills=True)

        self.assertEqual(server.list_entry_skills(), [])
        index.entry_skills = ["beta", "alpha"]
        self.assertEqual(server.list_entry_skills(), ["beta", "alpha"])

    def test_invalid_entry_skills_are_rejected(self) -> None:
        """Reject entry names that are missing or duplicated."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        index = SkillIndex(self.skills_dir)

        with self.assertRaisesRegex(ValueError, "Unknown entry skill"):
            index.entry_skills = ["missing"]
        with self.assertRaisesRegex(ValueError, "must be unique"):
            index.entry_skills = ["alpha", "alpha"]

    def test_discovery_tools_are_opt_in(self) -> None:
        """Register search and entry tools only when requested."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        index = SkillIndex(self.skills_dir)
        index.entry_skills = ["alpha"]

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

    def test_search_skills_returns_name_lists(self) -> None:
        """Return matching names for string and alternative-list queries."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        server = SkillTreeServer(SkillIndex(self.skills_dir), allow_search=True)

        self.assertEqual(server.search_skills("alpha"), ["alpha"])
        self.assertEqual(server.search_skills(["alpha", "beta"]), ["alpha", "beta"])
        self.assertEqual(server.search_skills("unmatched"), [])

    def test_cycles_are_allowed_and_searchable(self) -> None:
        """Allow directed cycles without inventing an entry point."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body", ("alpha",))

        index = SkillIndex(self.skills_dir)

        self.assertEqual(index.entry_skills, [])
        self.assertEqual(index.search("alpha"), ["alpha"])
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

    def test_undirected_mode_is_not_implemented(self) -> None:
        """Reject undirected mode until it is implemented."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")

        with self.assertRaises(NotImplementedError):
            SkillIndex(self.skills_dir, link_mode="undirected")

    def test_read_skill_appends_only_linked_frontmatter(self) -> None:
        """Append linked metadata without exposing linked skill bodies."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body", ("beta",))
        self.write_skill("b", "beta", "Beta skill", "Beta body", ("gamma",))
        self.write_skill("c", "gamma", "Gamma skill", "Gamma body")
        server = SkillTreeServer(SkillIndex(self.skills_dir))

        response = server.read_skill("alpha")

        self.assertIn("Alpha body", response)
        self.assertIn("name: beta", response)
        self.assertIn("description: Beta skill", response)
        self.assertIn("- gamma", response)
        self.assertNotIn("Beta body", response)
        self.assertNotIn("Gamma skill", response)
        self.assertNotIn("Gamma body", response)

    def test_read_skill_without_links_suggests_available_paths(self) -> None:
        """Recommend only discovery tools exposed by the server."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        index.entry_skills = ["alpha", "beta"]

        default_response = SkillTreeServer(index).read_skill("alpha")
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
        configured_response = configured_server.read_skill("alpha")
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
        response = server.read_skill("alpha")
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
        with self.assertRaisesRegex(ValueError, "index is stale"):
            server.read_skill("alpha")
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
        index.entry_skills = ["alpha"]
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
        self.assertEqual(index.entry_skills, ["alpha"])
        self.assertEqual(skill.description, "Alpha revised")
        self.assertEqual(skill.contents(), "Revised body\n")

    def test_failed_reload_keeps_the_previous_snapshot(self) -> None:
        """Leave the index in place when a rebuild cannot complete."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        index = SkillIndex(self.skills_dir)
        index.entry_skills = ["alpha"]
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
        self.assertEqual(index.entry_skills, ["alpha"])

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

    def test_unknown_frontmatter_keys_are_rejected(self) -> None:
        """Reject frontmatter keys other than name, description, and links."""
        path = self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: Alpha skill\n"
            "link: beta\n"
            "owner: docs\n"
            "---\n"
            "Alpha body\n",
        )
        with self.assertRaises(ValueError) as caught:
            SkillIndex(self.skills_dir)
        message = str(caught.exception)
        self.assertIn(str(path), message)
        self.assertIn("'link'", message)
        self.assertIn("'owner'", message)
        self.assertIn("Allowed keys: description, links, name.", message)

    def test_allow_extra_keys_permits_unknown_frontmatter(self) -> None:
        """Index extra frontmatter keys only when the index opts in."""
        self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: Alpha skill\n"
            "link: beta\n"
            "links:\n"
            "  - beta\n"
            "---\n"
            "Alpha body\n",
        )
        self.write_raw_skill(
            "b",
            "---\n"
            "name: beta\n"
            "description: Beta skill\n"
            "owner: docs\n"
            "links: []\n"
            "---\n"
            "Beta body\n",
        )
        with self.assertRaisesRegex(ValueError, "Unknown frontmatter key"):
            SkillIndex(self.skills_dir)
        index = SkillIndex(self.skills_dir, allow_extra_keys=True)
        self.assertEqual(index.get("alpha").links, ("beta",))
        self.assertEqual(index.linked_skills("alpha")[0].name, "beta")
        index.reload()
        self.assertEqual(index.get("alpha").contents(), "Alpha body\n")

    def test_duplicate_yaml_keys_are_rejected(self) -> None:
        """Reject repeated YAML keys instead of keeping the last value."""
        path = self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: First description\n"
            "name: beta\n"
            "links: []\n"
            "---\n"
            "Body\n",
        )
        with self.assertRaises(ValueError) as caught:
            SkillIndex(self.skills_dir)
        message = str(caught.exception)
        self.assertIn(str(path), message)
        self.assertIn("duplicate key", message)
        self.assertIn("'name'", message)

    def test_duplicate_nested_yaml_keys_are_rejected(self) -> None:
        """Reject duplicate keys nested under another frontmatter mapping."""
        self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: Alpha skill\n"
            "links: []\n"
            "extra:\n"
            "  a: 1\n"
            "  a: 2\n"
            "---\n"
            "Body\n",
        )
        with self.assertRaisesRegex(ValueError, "duplicate key"):
            SkillIndex(self.skills_dir, allow_extra_keys=True)

    def test_block_description_keeps_content_without_trailing_newline(self) -> None:
        """Accept a YAML block description by stripping trailing whitespace."""
        self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: |\n"
            "  keep going\n"
            "  ---\n"
            "  still description\n"
            "links: []\n"
            "---\n"
            "Body text\n",
        )
        skill = SkillIndex(self.skills_dir).get("alpha")
        self.assertEqual(skill.description, "keep going\n---\nstill description")
        self.assertEqual(skill.contents(), "Body text\n")

    def test_blank_or_indented_descriptions_are_rejected(self) -> None:
        """Reject descriptions that are empty or have leading whitespace."""
        self.write_raw_skill(
            "a",
            "---\nname: alpha\ndescription: |\n\nlinks: []\n---\nBody\n",
        )
        with self.assertRaisesRegex(ValueError, "description must be a non-empty"):
            SkillIndex(self.skills_dir)
        self.write_raw_skill(
            "a",
            '---\nname: alpha\ndescription: "  hello"\nlinks: []\n---\nBody\n',
        )
        with self.assertRaisesRegex(ValueError, "description must be a non-empty"):
            SkillIndex(self.skills_dir)

    def test_non_ascii_skill_names_are_rejected(self) -> None:
        """Reject a skill name that contains characters outside ASCII."""
        path = self.write_raw_skill(
            "a",
            "---\n"
            "name: caf\u00e9\n"
            "description: Cafe skill\n"
            "links: []\n"
            "---\n"
            "Cafe body\n",
        )
        with self.assertRaises(ValueError) as caught:
            SkillIndex(self.skills_dir)
        message = str(caught.exception)
        self.assertIn(str(path), message)
        self.assertIn("ASCII", message)
        self.assertIn("caf\u00e9", message)

    def test_case_insensitive_duplicate_names_are_rejected(self) -> None:
        """Reject skill names that differ only by ASCII letter case."""
        self.write_skill("a", "Alpha", "First skill", "First body")
        self.write_skill("b", "alpha", "Second skill", "Second body")
        with self.assertRaises(ValueError) as caught:
            SkillIndex(self.skills_dir)
        message = str(caught.exception)
        self.assertIn("Duplicate skill name", message)
        self.assertIn("'Alpha'", message)
        self.assertIn("'alpha'", message)
        self.assertIn("case-insensitively", message)

    def test_ascii_names_may_contain_punctuation(self) -> None:
        """Allow ASCII names that are not restricted to a slug character set."""
        self.write_raw_skill(
            "a",
            "---\n"
            'name: "Hello, World!"\n'
            "description: Greeting skill\n"
            "links: []\n"
            "---\n"
            "Hello body\n",
        )
        skill = SkillIndex(self.skills_dir).get("Hello, World!")
        self.assertEqual(skill.contents(), "Hello body\n")

    def test_case_insensitive_duplicate_links_are_rejected(self) -> None:
        """Reject links that differ only by letter case."""
        self.write_raw_skill(
            "a",
            "---\n"
            "name: alpha\n"
            "description: Alpha skill\n"
            "links:\n"
            "  - Beta\n"
            "  - beta\n"
            "---\n"
            "Alpha body\n",
        )
        self.write_skill("b", "beta", "Beta skill", "Beta body")
        with self.assertRaisesRegex(ValueError, "Skill links contain duplicates"):
            SkillIndex(self.skills_dir)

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
        response = server.read_skill("ALPHA")
        self.assertIn("Alpha body", response)
        self.assertIn("name: beta", response)
        self.assertNotIn("Beta body", response)

        index.entry_skills = ["GAMMA"]
        self.assertEqual(server.list_entry_skills(), ["gamma"])
        alone = server.read_skill("GAMMA")
        self.assertNotIn("choose another configured entry skill", alone)

        with self.assertRaisesRegex(ValueError, "must be unique"):
            index.entry_skills = ["alpha", "ALPHA"]

    def test_case_only_rename_is_stale_until_reload(self) -> None:
        """Treat a case-only rename as a snapshot change, then keep the new name."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        index = SkillIndex(self.skills_dir)
        index.entry_skills = ["alpha"]
        path = self.skills_dir / "a" / "SKILL.md"
        path.write_text(
            path.read_text(encoding="utf-8").replace("name: alpha", "name: Alpha"),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "index is stale"):
            index.get("alpha").contents()
        index.reload()
        self.assertEqual(index.get("ALPHA").name, "Alpha")
        self.assertEqual(index.entry_skills, ["Alpha"])
        self.assertEqual(index.get("Alpha").contents(), "Alpha body")

    def test_server_reports_package_version_and_navigation_instructions(self) -> None:
        """Expose the skilltrees version and a short guide for walking the graph."""
        import fastmcp

        from skilltrees import __version__

        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        server = SkillTreeServer(SkillIndex(self.skills_dir))
        instructions = (server.mcp.instructions or "").lower()

        self.assertEqual(server.mcp.version, __version__)
        self.assertNotEqual(server.mcp.version, fastmcp.__version__)
        self.assertIn("entry skill", instructions)
        self.assertIn("search", instructions)
        self.assertIn("read one skill", instructions)
        self.assertIn("link", instructions)
        self.assertIn("metadata", instructions)

    def test_tool_descriptions_explain_the_skill_graph(self) -> None:
        """Describe read, search, and entry tools, including their parameters."""
        self.write_skill("a", "alpha", "Alpha skill", "Alpha body")
        server = SkillTreeServer(
            SkillIndex(self.skills_dir),
            allow_search=True,
            expose_entry_skills=True,
        )
        tools = {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}

        read_skill = tools["read_skill"]
        read_description = read_skill.description.lower()
        self.assertIn("directed graph", read_description)
        self.assertIn("metadata", read_description)
        self.assertIn("does not include linked bodies", read_description)
        name_description = read_skill.parameters["properties"]["name"]["description"]
        self.assertIn("declared name", name_description.lower())

        search = tools["search_skills"]
        query_description = search.parameters["properties"]["query"]["description"]
        self.assertIn("every", query_description.lower())
        self.assertIn("any item", query_description.lower())
        self.assertIn("every word", search.description.lower())

        entry = tools["list_entry_skills"]
        self.assertIn("not inferred", entry.description.lower())
        self.assertIn("read_skill", entry.description)
        self.assertEqual(entry.parameters.get("properties"), {})


if __name__ == "__main__":
    unittest.main()

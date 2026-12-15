"""Load and query skills from a directory of SKILL.md files."""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from pathlib import Path
from typing import Any, Literal

import yaml

LinkMode = Literal["directed", "undirected"]
SkillSummary = dict[str, str | list[str]]


class Skill:
    """Load and expose one SKILL.md file."""

    _ALLOWED_FRONTMATTER_KEYS = frozenset({"name", "description", "links"})

    class _UniqueKeyLoader(yaml.SafeLoader):
        """Safe YAML loader that rejects duplicate mapping keys."""

        def construct_mapping(
            self,
            node: yaml.Node,
            deep: bool = False,
        ) -> dict[Any, Any]:
            """Build a mapping and reject repeated keys.

            Parameters
            ----------
            node : yaml.Node
                YAML node being constructed.
            deep : bool, default=False
                Whether to construct nested nodes deeply.

            Returns
            -------
            dict[Any, Any]
                The constructed mapping.

            Raises
            ------
            yaml.constructor.ConstructorError
                If a mapping contains the same key more than once.
            """
            if isinstance(node, yaml.MappingNode):
                seen: set[Any] = set()
                for key_node, _value_node in node.value:
                    if key_node.tag == "tag:yaml.org,2002:merge":
                        continue
                    key = self.construct_object(key_node, deep=deep)
                    if not isinstance(key, Hashable):
                        continue
                    if key in seen:
                        raise yaml.constructor.ConstructorError(
                            "while constructing a mapping",
                            node.start_mark,
                            f"found duplicate key {key!r}",
                            key_node.start_mark,
                        )
                    seen.add(key)
            return super().construct_mapping(node, deep)

    def __init__(self, path: str | Path, *, allow_extra_keys: bool = False) -> None:
        """Read and validate a skill's frontmatter.

        Parameters
        ----------
        path : str | Path
            Path to the skill's SKILL.md file.
        allow_extra_keys : bool, default=False
            Whether keys other than name, description, and links are accepted.

        Raises
        ------
        ValueError
            If the file or its frontmatter is invalid.
        """
        self._path = Path(path)
        self._allow_extra_keys = allow_extra_keys
        try:
            with self.path.open("rb") as stream:
                opening_line = stream.readline()
                if not self._is_opening_fence(opening_line):
                    raise ValueError(f"Missing YAML frontmatter in {self.path}")

                frontmatter_lines: list[bytes] = []
                while True:
                    line = stream.readline()
                    if not line:
                        raise ValueError(f"Unclosed YAML frontmatter in {self.path}")
                    if self._is_closing_fence(line):
                        break
                    frontmatter_lines.append(line)
        except OSError as exc:
            raise ValueError(f"Could not read skill file {self.path}: {exc}") from exc

        self._name, self._description, self._links = self._fields_from_metadata(
            self._parse_frontmatter_lines(frontmatter_lines)
        )

    @property
    def name(self) -> str:
        """Return the skill name."""
        return self._name

    @property
    def description(self) -> str:
        """Return the skill description."""
        return self._description

    @property
    def links(self) -> tuple[str, ...]:
        """Return the skill's directed links."""
        return self._links

    @property
    def path(self) -> Path:
        """Return the source SKILL.md path."""
        return self._path

    @staticmethod
    def _is_opening_fence(line: bytes) -> bool:
        """Return whether a line opens YAML frontmatter.

        Parameters
        ----------
        line : bytes
            One line from the skill file, including its line ending.

        Returns
        -------
        bool
            True when the line is ``---``. A leading UTF-8 BOM is ignored.
        """
        if line.startswith(b"\xef\xbb\xbf"):
            line = line[3:]
        return line.strip() == b"---"

    @staticmethod
    def _is_closing_fence(line: bytes) -> bool:
        """Return whether a line closes YAML frontmatter at column 0.

        Parameters
        ----------
        line : bytes
            One line from the skill file, including its line ending.

        Returns
        -------
        bool
            True for ``---`` or ``...`` at column 0. An indented marker is
            content. Trailing whitespace or a comment may follow the marker.
        """
        if not line or line[:1] in b" \t":
            return False
        parts = line.split(maxsplit=1)
        if not parts:
            return False
        return parts[0] in {b"---", b"..."}

    def contents(self) -> str:
        """Re-read the skill body from its source file.

        Skip lines until the closing frontmatter fence and return the rest.
        If the name or links no longer match the snapshot, the index is stale.
        The body is not read while the skill is indexed.

        Returns
        -------
        str
            Skill body, excluding YAML frontmatter.

        Raises
        ------
        ValueError
            If the skill file cannot be read, its frontmatter is invalid, or
            its name or links differ from the indexed snapshot.
        """
        try:
            with self.path.open("rb") as stream:
                opening_line = stream.readline()
                if not self._is_opening_fence(opening_line):
                    raise ValueError(f"Missing YAML frontmatter in {self.path}")
                frontmatter_lines: list[bytes] = []
                while True:
                    line = stream.readline()
                    if not line:
                        raise ValueError(f"Unclosed YAML frontmatter in {self.path}")
                    if self._is_closing_fence(line):
                        body = stream.read().decode("utf-8")
                        break
                    frontmatter_lines.append(line)
        except (OSError, UnicodeDecodeError) as exc:
            raise ValueError(
                f"Could not read skill body from {self.path}: {exc}"
            ) from exc

        name, _description, links = self._fields_from_metadata(
            self._parse_frontmatter_lines(frontmatter_lines)
        )
        if name != self._name or links != self._links:
            raise ValueError(
                "Skill index is stale and must be rebuilt "
                f"for {self.path}: name or links changed since indexing "
                f"(indexed name {self._name!r}, links {list(self._links)!r}; "
                f"file now has name {name!r}, links {list(links)!r}). "
                "Call SkillIndex.reload() to rebuild the snapshot."
            )
        return body

    def _parse_frontmatter_lines(self, frontmatter_lines: list[bytes]) -> dict[str, Any]:
        """Parse frontmatter lines that were already read.

        Parameters
        ----------
        frontmatter_lines : list[bytes]
            Lines between the frontmatter fences, without the fences.

        Returns
        -------
        dict[str, Any]
            Parsed frontmatter mapping.

        Raises
        ------
        ValueError
            If the lines are not valid YAML or are not a mapping.
        """
        try:
            frontmatter = b"".join(frontmatter_lines).decode("utf-8")
            metadata = yaml.load(frontmatter, Loader=self._UniqueKeyLoader)
        except (UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ValueError(
                f"Invalid YAML frontmatter in {self.path}: {exc}"
            ) from exc
        if not isinstance(metadata, dict):
            raise ValueError(f"YAML frontmatter must be a mapping in {self.path}")
        return metadata

    def _fields_from_metadata(
        self,
        metadata: dict[str, Any],
    ) -> tuple[str, str, tuple[str, ...]]:
        """Validate the name, description, and links in frontmatter.

        Parameters
        ----------
        metadata : dict[str, Any]
            Parsed YAML frontmatter.

        Returns
        -------
        tuple[str, str, tuple[str, ...]]
            Skill name, description, and declared links.

        Raises
        ------
        ValueError
            If name, description, or links are invalid.
        """
        if not self._allow_extra_keys:
            unknown = sorted(
                (
                    key
                    for key in metadata
                    if key not in self._ALLOWED_FRONTMATTER_KEYS
                ),
                key=str,
            )
            if unknown:
                unknown_text = ", ".join(repr(key) for key in unknown)
                allowed_text = ", ".join(sorted(self._ALLOWED_FRONTMATTER_KEYS))
                raise ValueError(
                    f"Unknown frontmatter key(s) {unknown_text} in {self.path}. "
                    f"Allowed keys: {allowed_text}."
                )

        name = metadata.get("name")
        description = metadata.get("description")
        links = metadata.get("links", [])

        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ValueError(f"Skill name must be a non-empty string in {self.path}")
        if not name.isascii():
            raise ValueError(f"Skill name must be ASCII in {self.path}: {name!r}")
        if not isinstance(description, str):
            raise ValueError(
                f"Skill description must be a non-empty string in {self.path}"
            )
        description = description.rstrip()
        if not description or description != description.lstrip():
            raise ValueError(
                f"Skill description must be a non-empty string in {self.path}"
            )
        if not isinstance(links, list) or any(
            not isinstance(link, str) or not link.strip() or link != link.strip()
            for link in links
        ):
            raise ValueError(
                f"Skill links must be a list of non-empty names in {self.path}"
            )
        link_keys = [self._canonical_name(link) for link in links]
        if len(set(link_keys)) != len(link_keys):
            raise ValueError(f"Skill links contain duplicates in {self.path}")

        return name, description, tuple(links)

    @staticmethod
    def _canonical_name(name: str) -> str:
        """Return the case-insensitive key for a skill name.

        Parameters
        ----------
        name : str
            Skill name. Indexed names are ASCII.

        Returns
        -------
        str
            Lowercase key used to detect and resolve look-alike names.
        """
        return name.lower()

    def summary(self) -> SkillSummary:
        """Return the discovery metadata for this skill.

        Returns
        -------
        SkillSummary
            The skill name, description, and outgoing links.
        """
        return {
            "name": self.name,
            "description": self.description,
            "links": list(self.links),
        }


class SkillIndex:
    """Index skills and their directed links from a directory tree.

    Names, descriptions, and links are a snapshot. Call ``reload`` after
    they change. Skill bodies are re-read from disk.
    """

    def __init__(
        self,
        skills_dir: str | Path,
        link_mode: LinkMode = "directed",
        *,
        allow_extra_keys: bool = False,
    ) -> None:
        """Build an index from all SKILL.md files beneath a directory.

        Parameters
        ----------
        skills_dir : str | Path
            Root directory containing skill folders.
        link_mode : LinkMode, default="directed"
            Direction semantics for links. Undirected links are not implemented.
        allow_extra_keys : bool, default=False
            Whether frontmatter keys other than name, description, and links
            are accepted. Unknown keys are rejected by default.

        Raises
        ------
        FileNotFoundError
            If the skills directory does not exist.
        NotImplementedError
            If undirected links are requested.
        ValueError
            If a skill file or link is invalid.
        """
        if link_mode == "undirected":
            raise NotImplementedError("Undirected skill links are not implemented.")
        if link_mode != "directed":
            raise ValueError(f"Unsupported link mode: {link_mode!r}")

        self.skills_dir = Path(skills_dir)
        self._allow_extra_keys = allow_extra_keys
        self._entry_skills: list[str] = []
        self._skills: dict[str, Skill] = {}
        self._by_lower: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        """Rebuild the skill snapshot from SKILL.md files on disk.

        Entry skills are kept when every selected name is still indexed.
        If rebuilding fails, the previous snapshot is left unchanged.

        Raises
        ------
        FileNotFoundError
            If the skills directory does not exist.
        ValueError
            If a skill file or link is invalid, or a selected entry skill is
            no longer indexed.
        """
        skills, by_lower = self._load_skills()
        missing: list[str] = []
        resolved: list[str] = []
        for name in self._entry_skills:
            real_name = by_lower.get(Skill._canonical_name(name))
            if real_name is None:
                missing.append(name)
            else:
                resolved.append(real_name)
        if missing:
            raise ValueError(
                "Cannot rebuild the skill index; entry skill(s) no longer "
                f"indexed: {', '.join(missing)}"
            )
        self._skills = skills
        self._by_lower = by_lower
        if resolved != self._entry_skills:
            self._entry_skills = resolved

    def _load_skills(self) -> tuple[dict[str, Skill], dict[str, str]]:
        """Load and validate every SKILL.md file under the skills directory.

        Returns
        -------
        tuple[dict[str, Skill], dict[str, str]]
            Skills keyed by declared name, and a map from the lowercase name
            to that declared name.

        Raises
        ------
        FileNotFoundError
            If the skills directory does not exist.
        ValueError
            If a skill file or link is invalid.
        """
        if not self.skills_dir.is_dir():
            raise FileNotFoundError(
                f"Skills directory does not exist: {self.skills_dir}"
            )

        skill_files = sorted(self.skills_dir.rglob("SKILL.md"))
        if not skill_files:
            raise ValueError(f"No SKILL.md files found under: {self.skills_dir}")

        skills: dict[str, Skill] = {}
        by_lower: dict[str, str] = {}
        for skill_file in skill_files:
            skill = Skill(skill_file, allow_extra_keys=self._allow_extra_keys)
            key = Skill._canonical_name(skill.name)
            if key in by_lower:
                other = skills[by_lower[key]]
                raise ValueError(
                    f"Duplicate skill name {skill.name!r} in {skill_file} "
                    f"collides with {other.name!r} in {other.path} "
                    "when compared case-insensitively"
                )
            by_lower[key] = skill.name
            skills[skill.name] = skill

        for skill in skills.values():
            for linked_name in skill.links:
                if Skill._canonical_name(linked_name) not in by_lower:
                    raise ValueError(
                        f"Skill {skill.name!r} links to missing skill "
                        f"{linked_name!r} in {skill.path}"
                    )
        return skills, by_lower

    @property
    def entry_skills(self) -> list[str]:
        """Return explicitly selected entry skill names.

        Returns
        -------
        list[str]
            Entry skill names in selection order.
        """
        return self._entry_skills

    @property
    def skill_names(self) -> list[str]:
        """Return all skill names in index order.

        Returns
        -------
        list[str]
            All indexed skill names in discovery order.
        """
        return list(self._skills)

    @entry_skills.setter
    def entry_skills(self, names: Iterable[str]) -> None:
        """Set entry skills by name.

        Parameters
        ----------
        names : Iterable[str]
            Names of the skills to expose as entry points.

        Raises
        ------
        ValueError
            If a name is invalid, duplicated, or not in the index.
        """
        if isinstance(names, str):
            raise ValueError("Entry skills must be an iterable of names, not a string")

        selected = tuple(names)
        if any(not isinstance(name, str) or not name.strip() for name in selected):
            raise ValueError("Entry skill names must be non-empty strings")
        canonical_keys = [Skill._canonical_name(name) for name in selected]
        if len(set(canonical_keys)) != len(canonical_keys):
            raise ValueError("Entry skill names must be unique")

        missing: list[str] = []
        resolved: list[str] = []
        for name in selected:
            real_name = self._by_lower.get(Skill._canonical_name(name))
            if real_name is None:
                missing.append(name)
            else:
                resolved.append(real_name)
        if missing:
            raise ValueError(f"Unknown entry skill(s): {', '.join(missing)}")

        self._entry_skills = resolved

    def get(self, name: str) -> Skill:
        """Return a skill by its name.

        ASCII letter case is ignored. The returned skill uses the declared name.

        Parameters
        ----------
        name : str
            Skill name, or the same name in another ASCII case.

        Returns
        -------
        Skill
            The matching skill. ``Skill.name`` is the declared name.

        Raises
        ------
        ValueError
            If no skill has the requested name.
        """
        if not isinstance(name, str):
            raise ValueError(f"No skill named {name!r}")
        real_name = self._by_lower.get(Skill._canonical_name(name))
        if real_name is None:
            raise ValueError(f"No skill named {name!r}")
        return self._skills[real_name]

    def linked_skills(self, name: str) -> tuple[Skill, ...]:
        """Return the skills directly linked from a skill.

        Link text is matched case-insensitively and returned under each
        target's declared name.

        Parameters
        ----------
        name : str
            Name of the source skill, in any ASCII case.

        Returns
        -------
        tuple[Skill, ...]
            Directly linked skills in declaration order.
        """
        skill = self.get(name)
        return tuple(self.get(linked_name) for linked_name in skill.links)

    def search(self, query: str | list[str]) -> list[str]:
        """Search skill names and descriptions.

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
        queries = [query] if isinstance(query, str) else query
        if not isinstance(queries, list) or any(
            not isinstance(item, str) for item in queries
        ):
            raise TypeError("Search query must be a string or a list of strings")

        term_groups = [
            item.casefold().split() for item in queries if item.strip()
        ]
        if not term_groups:
            return []

        return [
            skill.name
            for skill in sorted(self._skills.values(), key=lambda item: item.name)
            if any(
                all(
                    term in f"{skill.name} {skill.description}".casefold()
                    for term in terms
                )
                for terms in term_groups
            )
        ]

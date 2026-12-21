"""Load and represent a single SKILL.md file."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

SkillSummary = dict[str, str | list[str]]


class Skill:
    """Load and expose one SKILL.md file."""

    def __init__(self, path: str | Path) -> None:
        """Read and validate a skill's frontmatter.

        Parameters
        ----------
        path : str | Path
            Path to the skill's SKILL.md file.

        Raises
        ------
        ValueError
            If the file or its frontmatter is invalid.
        """
        self._path = Path(path)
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

    def __repr__(self) -> str:
        """Return an unambiguous representation of the skill.

        Returns
        -------
        str
            Representation showing the skill name, links, and path.
        """
        return (
            f"{type(self).__name__}("
            f"name={self._name!r}, links={self._links!r}, path={self._path!r})"
        )

    def __str__(self) -> str:
        """Return a readable summary of the skill.

        Returns
        -------
        str
            Skill name and description, followed by declared links if any.
        """
        if self._links:
            links = ", ".join(self._links)
            return f"{self._name}: {self._description} (links: {links})"
        return f"{self._name}: {self._description}"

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
        """Return the names of skills directly linked from this skill.

        Returns
        -------
        tuple[str, ...]
            Declared target skill names in order (strings only, not
            :class:`Skill` objects).

        Notes
        -----
        To resolve these names to :class:`Skill` objects, use
        :meth:`skilltrees.index.SkillIndex.linked_skills`.
        """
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
            metadata = yaml.safe_load(frontmatter)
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
        name = metadata.get("name")
        description = metadata.get("description")
        links = metadata.get("links")
        # YAML parses a blank `links:` key or `links: null` as None rather than [].
        if links is None:
            links = []

        if not isinstance(name, str) or not name.strip() or name != name.strip():
            raise ValueError(f"Skill name must be a non-empty string in {self.path}")
        if not name.isascii():
            raise ValueError(f"Skill name must be ASCII in {self.path}: {name!r}")
        if (
            not isinstance(description, str)
            or not description.strip()
            or description != description.strip()
        ):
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

    def summary(self, include_links: bool = False) -> SkillSummary:
        """Return the discovery metadata for this skill.

        Parameters
        ----------
        include_links : bool, default=False
            Whether to include the skill's outgoing link names.

        Returns
        -------
        SkillSummary
            The skill name and description, plus outgoing links when
            ``include_links`` is true.
        """
        metadata: SkillSummary = {
            "name": self.name,
            "description": self.description,
        }
        if include_links:
            metadata["links"] = list(self.links)
        return metadata

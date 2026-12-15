"""Load and query skills from a directory of SKILL.md files."""

from __future__ import annotations

import unicodedata
from collections.abc import Hashable, Iterable
from pathlib import Path
from typing import Any, Literal

import yaml

LinkMode = Literal["directed", "undirected"]
SkillSummary = dict[str, str | list[str]]
_ALLOWED_FRONTMATTER_KEYS = frozenset({"name", "description", "links"})
_CLOSING_FENCE_MARKERS = frozenset({"---", "..."})
_YAML_MERGE_TAG = "tag:yaml.org,2002:merge"


def _canonical_name(name: str) -> str:
    """Return the look-alike key for a skill name.

    Parameters
    ----------
    name : str
        Skill name as declared or requested.

    Returns
    -------
    str
        NFC-normalized, casefolded key. Names that share this key refer to
        the same skill.
    """
    return unicodedata.normalize("NFC", name).casefold()


def _read_skill_text(path: Path) -> str:
    """Read a skill file as text.

    Parameters
    ----------
    path : Path
        SKILL.md path.

    Returns
    -------
    str
        The file's full text. A leading UTF-8 BOM is removed.

    Raises
    ------
    ValueError
        If the file cannot be read as UTF-8.
    """
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read skill file {path}: {exc}") from exc


def _split_frontmatter(text: str, path: Path) -> tuple[str, str]:
    """Split a skill file into frontmatter YAML and body text.

    Parameters
    ----------
    text : str
        Full skill file text.
    path : Path
        Skill file path, included in error messages.

    Returns
    -------
    tuple[str, str]
        Frontmatter YAML without the fences, and the body that follows the
        closing fence.

    Raises
    ------
    ValueError
        If the opening or closing frontmatter fence is missing.
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"Missing YAML frontmatter in {path}")

    frontmatter_lines: list[str] = []
    for index, line in enumerate(lines[1:], start=1):
        if _is_closing_fence(line):
            return "".join(frontmatter_lines), "".join(lines[index + 1 :])
        frontmatter_lines.append(line)
    raise ValueError(f"Unclosed YAML frontmatter in {path}")


def _is_closing_fence(line: str) -> bool:
    """Return whether a line is a YAML document-end marker at column 0.

    Parameters
    ----------
    line : str
        One line from the skill file, including its line ending.

    Returns
    -------
    bool
        True when the line is ``---`` or ``...`` starting at column 0.
        Indented markers are ordinary content. Trailing whitespace or a
        comment may follow the marker.
    """
    content = line.splitlines()[0] if line.splitlines() else ""
    if not content or content[0].isspace():
        return False
    token = content.split(maxsplit=1)[0]
    return token in _CLOSING_FENCE_MARKERS


class _UniqueKeyLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys."""

    def construct_mapping(self, node: yaml.Node, deep: bool = False) -> dict[Any, Any]:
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
                if key_node.tag == _YAML_MERGE_TAG:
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


def _parse_frontmatter_yaml(frontmatter: str, path: Path) -> dict[str, Any]:
    """Parse frontmatter YAML into a mapping.

    Parameters
    ----------
    frontmatter : str
        YAML text between the frontmatter fences.
    path : Path
        Skill file path, included in error messages.

    Returns
    -------
    dict[str, Any]
        Parsed frontmatter mapping.

    Raises
    ------
    ValueError
        If the YAML is invalid or is not a mapping.
    """
    try:
        metadata = yaml.load(frontmatter, Loader=_UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML frontmatter in {path}: {exc}") from exc
    if not isinstance(metadata, dict):
        raise ValueError(f"YAML frontmatter must be a mapping in {path}")
    return metadata


def _validated_frontmatter(
    metadata: dict[str, Any],
    path: Path,
    *,
    allow_extra_keys: bool = False,
) -> tuple[str, str, tuple[str, ...]]:
    """Validate required skill frontmatter fields.

    Parameters
    ----------
    metadata : dict[str, Any]
        Parsed YAML frontmatter.
    path : Path
        Skill file path, included in error messages.
    allow_extra_keys : bool, default=False
        Whether keys other than ``name``, ``description``, and ``links`` are
        accepted. Extra keys are ignored either way.

    Returns
    -------
    tuple[str, str, tuple[str, ...]]
        Skill name, description, and declared links.

    Raises
    ------
    ValueError
        If name, description, or links are invalid, or an unknown key is
        present and ``allow_extra_keys`` is false.
    """
    if not allow_extra_keys:
        unknown = sorted(
            (key for key in metadata if key not in _ALLOWED_FRONTMATTER_KEYS),
            key=str,
        )
        if unknown:
            unknown_text = ", ".join(repr(key) for key in unknown)
            allowed_text = ", ".join(sorted(_ALLOWED_FRONTMATTER_KEYS))
            raise ValueError(
                f"Unknown frontmatter key(s) {unknown_text} in {path}. "
                f"Allowed keys: {allowed_text}."
            )

    name = metadata.get("name")
    description = metadata.get("description")
    links = metadata.get("links", [])

    if not isinstance(name, str) or not name.strip() or name != name.strip():
        raise ValueError(f"Skill name must be a non-empty string in {path}")
    if (
        not isinstance(description, str)
        or not description.strip()
        or description != description.strip()
    ):
        raise ValueError(f"Skill description must be a non-empty string in {path}")
    if not isinstance(links, list) or any(
        not isinstance(link, str) or not link.strip() or link != link.strip()
        for link in links
    ):
        raise ValueError(f"Skill links must be a list of non-empty names in {path}")
    link_keys = [_canonical_name(link) for link in links]
    if len(set(link_keys)) != len(link_keys):
        raise ValueError(f"Skill links contain duplicates in {path}")

    return name, description, tuple(links)


class Skill:
    """Load and expose one SKILL.md file."""

    def __init__(self, path: str | Path, *, allow_extra_keys: bool = False) -> None:
        """Read and validate a skill's frontmatter.

        Parameters
        ----------
        path : str | Path
            Path to the skill's SKILL.md file.
        allow_extra_keys : bool, default=False
            Whether frontmatter keys other than ``name``, ``description``,
            and ``links`` are accepted.

        Raises
        ------
        ValueError
            If the file or its frontmatter is invalid.
        """
        self._path = Path(path)
        self._allow_extra_keys = allow_extra_keys
        metadata, _body = self._read_document()
        name, description, links = _validated_frontmatter(
            metadata,
            self.path,
            allow_extra_keys=self._allow_extra_keys,
        )
        self._name = name
        self._description = description
        self._links = links
        self._remember_file_stat()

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

    @property
    def indexed_size(self) -> int:
        """Return the file size in bytes recorded when this skill was indexed.

        Returns
        -------
        int
            Size of the SKILL.md file at index time.
        """
        return self._indexed_size

    @property
    def indexed_mtime_ns(self) -> int:
        """Return the file mtime recorded when this skill was indexed.

        Returns
        -------
        int
            ``stat`` mtime in nanoseconds at index time.
        """
        return self._indexed_mtime_ns

    def contents(self) -> str:
        """Re-read the skill body from its source file.

        The file is read and split again on every call, so a longer or shorter
        frontmatter cannot leak into the body. Name, description, and links
        stay as they were at index time. If the file's name or links no longer
        match that snapshot, the index is stale and must be rebuilt.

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
        metadata, body = self._read_document()
        name, _description, links = _validated_frontmatter(
            metadata,
            self.path,
            allow_extra_keys=self._allow_extra_keys,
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

    def _read_document(self) -> tuple[dict[str, Any], str]:
        """Read the skill file and split it into metadata and body.

        Returns
        -------
        tuple[dict[str, Any], str]
            Parsed frontmatter and the skill body.

        Raises
        ------
        ValueError
            If the file or its frontmatter cannot be read.
        """
        text = _read_skill_text(self.path)
        frontmatter, body = _split_frontmatter(text, self.path)
        metadata = _parse_frontmatter_yaml(frontmatter, self.path)
        return metadata, body

    def _remember_file_stat(self) -> None:
        """Record the skill file's size and mtime for this snapshot.

        Raises
        ------
        ValueError
            If the file cannot be stat'ed.
        """
        try:
            stat_result = self.path.stat()
        except OSError as exc:
            raise ValueError(f"Could not read skill file {self.path}: {exc}") from exc
        self._indexed_size = stat_result.st_size
        self._indexed_mtime_ns = stat_result.st_mtime_ns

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

    The link graph, names, and descriptions are a snapshot. Skill bodies are
    re-read from disk. Call ``reload`` after names or links change.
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
            Whether frontmatter keys other than ``name``, ``description``,
            and ``links`` are accepted. Unknown keys are rejected by default
            so typos such as ``link`` are not ignored.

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
        self._by_canonical: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        """Rebuild the skill snapshot from SKILL.md files on disk.

        Entry skills are kept when every selected name is still indexed. If
        rebuilding fails, the previous snapshot is left unchanged.

        Raises
        ------
        FileNotFoundError
            If the skills directory does not exist.
        ValueError
            If a skill file or link is invalid, or a selected entry skill is
            no longer indexed.
        """
        skills, by_canonical = self._load_skills()
        missing: list[str] = []
        resolved: list[str] = []
        for name in self._entry_skills:
            real_name = by_canonical.get(_canonical_name(name))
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
        self._by_canonical = by_canonical
        if resolved != self._entry_skills:
            self._entry_skills = resolved

    def _load_skills(self) -> tuple[dict[str, Skill], dict[str, str]]:
        """Load and validate every SKILL.md file under the skills directory.

        Returns
        -------
        tuple[dict[str, Skill], dict[str, str]]
            Skills keyed by declared name, and a map from canonical name to
            that declared name.

        Raises
        ------
        FileNotFoundError
            If the skills directory does not exist.
        ValueError
            If a skill file or link is invalid, or two names collide after
            Unicode NFC normalization and case folding.
        """
        if not self.skills_dir.is_dir():
            raise FileNotFoundError(
                f"Skills directory does not exist: {self.skills_dir}"
            )

        skill_files = sorted(self.skills_dir.rglob("SKILL.md"))
        if not skill_files:
            raise ValueError(f"No SKILL.md files found under: {self.skills_dir}")

        skills: dict[str, Skill] = {}
        by_canonical: dict[str, str] = {}
        for skill_file in skill_files:
            skill = Skill(skill_file, allow_extra_keys=self._allow_extra_keys)
            key = _canonical_name(skill.name)
            if key in by_canonical:
                other = skills[by_canonical[key]]
                raise ValueError(
                    f"Duplicate skill name {skill.name!r} in {skill_file} "
                    f"collides with {other.name!r} in {other.path} after "
                    "Unicode NFC normalization and case folding"
                )
            by_canonical[key] = skill.name
            skills[skill.name] = skill

        for skill in skills.values():
            for linked_name in skill.links:
                if _canonical_name(linked_name) not in by_canonical:
                    raise ValueError(
                        f"Skill {skill.name!r} links to missing skill "
                        f"{linked_name!r} in {skill.path}"
                    )
        return skills, by_canonical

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
        canonical_keys = [_canonical_name(name) for name in selected]
        if len(set(canonical_keys)) != len(canonical_keys):
            raise ValueError("Entry skill names must be unique")

        missing: list[str] = []
        resolved: list[str] = []
        for name in selected:
            real_name = self._by_canonical.get(_canonical_name(name))
            if real_name is None:
                missing.append(name)
            else:
                resolved.append(real_name)
        if missing:
            raise ValueError(f"Unknown entry skill(s): {', '.join(missing)}")

        self._entry_skills = resolved

    def get(self, name: str) -> Skill:
        """Return a skill by its name.

        Look-alike names resolve to the skill's declared name. Two names look
        alike when they match after Unicode NFC normalization and case folding.

        Parameters
        ----------
        name : str
            Skill name, or a look-alike of one.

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
        real_name = self._by_canonical.get(_canonical_name(name))
        if real_name is None:
            raise ValueError(f"No skill named {name!r}")
        return self._skills[real_name]

    def linked_skills(self, name: str) -> tuple[Skill, ...]:
        """Return the skills directly linked from a skill.

        Link text is resolved the same way as ``get``: case and Unicode
        normalization differences still find the declared skill.

        Parameters
        ----------
        name : str
            Name of the source skill, or a look-alike of one.

        Returns
        -------
        tuple[Skill, ...]
            Directly linked skills in declaration order. Each skill's name is
            the name declared in its file.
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

        term_groups = [item.casefold().split() for item in queries if item.strip()]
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

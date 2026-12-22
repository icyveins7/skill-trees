"""Index and query skills from a directory of SKILL.md files."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from skilltrees.skill import Skill

LinkMode = Literal["directed", "undirected"]


class SkillIndex:
    """Index skills and their directed links from a directory tree.

    Names, descriptions, and links are a snapshot. Call :meth:`reload` after
    they change. Skill bodies are re-read from disk.
    """

    def __init__(
        self,
        skills_dir: str | Path,
        link_mode: LinkMode = "directed",
        entry_skill_names: Iterable[str] | None = None,
    ) -> None:
        """Build an index from all SKILL.md files beneath a directory.

        Parameters
        ----------
        skills_dir : str | Path
            Root directory containing skill folders.
        link_mode : LinkMode, default="directed"
            Direction semantics for links. Undirected links are not implemented.
        entry_skill_names : Iterable[str] | None, default=None
            Optional initial entry skill names to validate and select.

        Raises
        ------
        FileNotFoundError
            If the skills directory does not exist.
        NotImplementedError
            If undirected links are requested.
        ValueError
            If a skill file, link, or entry skill name is invalid.
        """
        if link_mode == "undirected":
            raise NotImplementedError("Undirected skill links are not implemented.")
        if link_mode != "directed":
            raise ValueError(f"Unsupported link mode: {link_mode!r}")

        self.skills_dir = Path(skills_dir)
        self._entry_skill_names: tuple[str, ...] = ()
        self._skills: dict[str, Skill] = {}
        self._by_lower: dict[str, str] = {}
        self.reload()
        if entry_skill_names is not None:
            self.entry_skill_names = entry_skill_names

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
            skill = Skill(skill_file)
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

        resolved: list[str] = []
        missing: list[str] = []
        for name in self._entry_skill_names:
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
        resolved_tuple = tuple(resolved)
        if resolved_tuple != self._entry_skill_names:
            self._entry_skill_names = resolved_tuple

    @property
    def entry_skill_names(self) -> tuple[str, ...]:
        """Return explicitly selected entry skill names.

        Returns
        -------
        tuple[str, ...]
            Entry skill names in selection order.

        Notes
        -----
        The returned tuple is immutable so updates always run through setter
        validation. To append a skill, reassign the property:
        ``index.entry_skill_names = (*index.entry_skill_names, "skill-name")``.
        """
        return self._entry_skill_names

    @property
    def entry_skills(self) -> tuple[Skill, ...]:
        """Return explicitly selected entry skills in selection order.

        Returns
        -------
        tuple[Skill, ...]
            Entry skills in selection order.

        See Also
        --------
        entry_skill_names : Return or set entry skills by name.
        """
        return tuple(self._skills[name] for name in self._entry_skill_names)

    @property
    def skills(self) -> dict[str, Skill]:
        """Return all indexed skills keyed by declared name.

        Returns
        -------
        dict[str, Skill]
            Shallow copy of the indexed skills in discovery order.

        See Also
        --------
        get : Look up a single skill by name without copying the index.

        Notes
        -----
        A shallow copy is returned so callers cannot mutate the index's
        internal snapshot out of sync with link validation, case lookups, or
        entry skills. Prefer :meth:`get` when looking up a single skill by
        name, since it resolves names case-insensitively without copying the
        dictionary.
        """
        return dict(self._skills)

    @property
    def skill_names(self) -> list[str]:
        """Return all skill names in index order.

        Returns
        -------
        list[str]
            All indexed skill names in discovery order.
        """
        return list(self._skills)

    @entry_skill_names.setter
    def entry_skill_names(self, names: Iterable[str]) -> None:
        """Set entry skills by name.

        Parameters
        ----------
        names : Iterable[str]
            Names of the skills to expose as entry points.

        Raises
        ------
        ValueError
            If a name is invalid, duplicated, or not in the index.

        Notes
        -----
        To append to the existing entry skills, reassign with the current
        tuple unpacked:
        ``index.entry_skill_names = (*index.entry_skill_names, "skill-name")``.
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

        self._entry_skill_names = tuple(resolved)

    def get(self, name: str) -> Skill:
        """Return a skill by its name.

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

    def search(self, query: str | list[str]) -> tuple[Skill, ...]:
        """Search skill names and descriptions.

        Parameters
        ----------
        query : str | list[str]
            A string requires all its words to match. List items are alternative
            queries, any of which may match.

        Returns
        -------
        tuple[Skill, ...]
            Matching skills ordered alphabetically by name.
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
            return ()

        return tuple(
            skill
            for skill in sorted(self._skills.values(), key=lambda item: item.name)
            if any(
                all(
                    term in f"{skill.name} {skill.description}".casefold()
                    for term in terms
                )
                for terms in term_groups
            )
        )

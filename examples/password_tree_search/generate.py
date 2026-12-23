"""Generate a search-driven clue skill graph with opaque skill names."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

import yaml

WORDS: tuple[str, ...] = (
    "amber", "anchor", "apple", "apron", "arrow", "aspen", "atlas", "badge",
    "baker", "basil", "beacon", "berry", "birch", "blade", "bloom", "boulder",
    "branch", "breeze", "brick", "bridge", "brook", "cabin", "cactus", "canyon",
    "cedar", "chalk", "cinder", "clover", "cobalt", "comet", "copper", "coral",
    "crane", "creek", "crown", "daisy", "delta", "dune", "eagle", "ember",
    "falcon", "fern", "flint", "forest", "fossil", "frost", "garden", "garnet",
    "geyser", "glacier", "granite", "harbor", "hazel", "hollow", "horizon", "ivory",
    "jasper", "juniper", "lantern", "laurel", "meadow", "silver",
)

KEYWORDS: tuple[str, ...] = (
    "acorn", "almond", "alpine", "apollo", "arcade", "arctic", "bamboo", "banjo",
    "banner", "barley", "barrel", "basket", "bison", "blossom", "bonfire", "bronze",
    "bubble", "buffalo", "butter", "candle", "canvas", "carbon", "carpet", "castle",
    "cavern", "cherry", "chimney", "cipher", "citrus", "compass", "condor", "cotton",
    "cougar", "crystal", "cypress", "dagger", "desert", "diamond", "dolphin", "dragon",
    "driftwood", "eclipse", "emerald", "engine", "feather", "fiddle", "flannel", "flute",
    "fountain", "galaxy", "garlic", "gazelle", "ginger", "goblet", "gopher", "gravel",
    "griffin", "hammer", "harvest", "helmet", "hermit", "hickory",
)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SKILLS_DIR = BASE_DIR / "skills"
DEFAULT_MANIFEST_PATH = BASE_DIR / "manifest.json"


def _node_name(index: int, seed: int) -> str:
    """Return a non-guessable skill name for a node in the graph.

    Parameters
    ----------
    index : int
        Zero-based node index.
    seed : int
        Random seed used to salt the hash.

    Returns
    -------
    str
        Opaque skill name of the form ``skill-<6-hex>``.
    """
    digest = hashlib.sha256(f"{seed}:{index}".encode()).hexdigest()[:6]
    return f"skill-{digest}"


def build_graph(
    output_dir: Path,
    manifest_path: Path | None = DEFAULT_MANIFEST_PATH,
    num_skills: int = 62,
    steps: int = 5,
    seed: int = 42,
    allow_cycles: bool = False,
) -> dict[str, object]:
    """Write unlinked SKILL.md files connected by search keywords.

    Parameters
    ----------
    output_dir : Path
        Directory where skill folders will be created.
    manifest_path : Path | None, default=DEFAULT_MANIFEST_PATH
        Optional JSON file storing skill mappings and expected walks.
    num_skills : int, default=62
        Number of skills to generate (up to 62).
    steps : int, default=5
        Number of clue words collected per walk.
    seed : int, default=42
        Random seed for skill names, words, keywords, and transitions.
    allow_cycles : bool, default=False
        When False, wire skills as a single random permutation cycle of length
        ``num_skills`` so every ``steps``-step walk visits distinct skills.
        When True, choose each skill's next skill purely at random.

    Returns
    -------
    dict[str, object]
        Manifest dictionary containing skill metadata and walks keyed by
        starting keyword.
    """
    max_skills = min(len(WORDS), len(KEYWORDS))
    if num_skills < 1 or num_skills > max_skills:
        raise ValueError(f"num_skills must be between 1 and {max_skills}.")
    if steps < 1:
        raise ValueError("steps must be at least 1.")
    if not allow_cycles and steps > num_skills:
        raise ValueError("steps cannot exceed num_skills when allow_cycles is False.")

    rng = random.Random(seed)
    node_names = [_node_name(idx, seed) for idx in range(num_skills)]
    if len(set(node_names)) != num_skills:
        raise ValueError("Hash collision generating opaque skill names; try another seed.")

    shuffled_words = list(WORDS)
    rng.shuffle(shuffled_words)
    skill_words = shuffled_words[:num_skills]

    shuffled_keywords = list(KEYWORDS)
    rng.shuffle(shuffled_keywords)
    skill_keywords = shuffled_keywords[:num_skills]

    if allow_cycles:
        next_indices = [rng.randrange(num_skills) for _ in range(num_skills)]
    else:
        order = list(range(num_skills))
        rng.shuffle(order)
        next_indices = [0] * num_skills
        for pos, idx in enumerate(order):
            next_indices[idx] = order[(pos + 1) % num_skills]

    skills_meta: dict[str, dict[str, str]] = {}
    for idx in range(num_skills):
        name = node_names[idx]
        keyword = skill_keywords[idx]
        clue_word = skill_words[idx]
        next_idx = next_indices[idx]
        next_name = node_names[next_idx]
        next_keyword = skill_keywords[next_idx]

        description = f"Keyword: {keyword}."
        body = (
            f"Clue word: {clue_word}\n\n"
            f"Next keyword: {next_keyword}\n"
        )
        frontmatter = yaml.safe_dump(
            {
                "name": name,
                "description": description,
                "links": [],
            },
            sort_keys=False,
        ).rstrip()

        skill_dir = output_dir / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\n{frontmatter}\n---\n{body}",
            encoding="utf-8",
        )
        skills_meta[name] = {
            "keyword": keyword,
            "clue_word": clue_word,
            "next_skill": next_name,
            "next_keyword": next_keyword,
        }

    walks: dict[str, dict[str, object]] = {}
    for start_idx in range(num_skills):
        cur = start_idx
        walk_path: list[str] = []
        walk_words: list[str] = []
        walk_keywords: list[str] = []
        for _ in range(steps):
            walk_path.append(node_names[cur])
            walk_words.append(skill_words[cur])
            walk_keywords.append(skill_keywords[cur])
            cur = next_indices[cur]

        start_keyword = skill_keywords[start_idx]
        walks[start_keyword] = {
            "start_skill": node_names[start_idx],
            "passphrase": " ".join(walk_words),
            "path": walk_path,
            "keywords": walk_keywords,
            "has_cycle": len(set(walk_path)) < len(walk_path),
        }

    manifest: dict[str, object] = {
        "allow_cycles": allow_cycles,
        "num_skills": num_skills,
        "steps": steps,
        "skills": skills_meta,
        "walks": walks,
    }
    if manifest_path is not None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )

    return manifest


def main() -> None:
    """Parse CLI arguments and generate the search-based skill graph."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_SKILLS_DIR,
        help="Target directory for generated SKILL.md folders.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Output path for the manifest JSON.",
    )
    parser.add_argument(
        "--num-skills",
        type=int,
        default=62,
        help="Number of skills to generate (1-62).",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=5,
        help="Number of clue words per walk.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for generating skills and transitions.",
    )
    parser.add_argument(
        "--cycles",
        action="store_true",
        help="Use purely random next-skill pointers (allows short cycles).",
    )
    args = parser.parse_args()
    manifest = build_graph(
        args.output,
        manifest_path=args.manifest,
        num_skills=args.num_skills,
        steps=args.steps,
        seed=args.seed,
        allow_cycles=args.cycles,
    )
    walks = manifest["walks"]
    assert isinstance(walks, dict)
    first_kw = next(iter(walks))
    sample = walks[first_kw]
    assert isinstance(sample, dict)
    print(f"Generated {args.num_skills} skills in {args.output} (cycles={args.cycles})")
    print(f"Sample start={first_kw}: {sample['passphrase']}")


if __name__ == "__main__":
    main()

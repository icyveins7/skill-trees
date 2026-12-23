"""Generate a search-driven clue graph where each keyword matches two options."""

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


def _permutation_next(count: int, rng: random.Random) -> list[int]:
    """Return a single Hamiltonian cycle mapping over ``range(count)``.

    Parameters
    ----------
    count : int
        Number of items in the cycle.
    rng : random.Random
        Random generator instance.

    Returns
    -------
    list[int]
        Mapping where ``result[i]`` is the next index after ``i``.
    """
    order = list(range(count))
    rng.shuffle(order)
    mapping = [0] * count
    for pos, idx in enumerate(order):
        mapping[idx] = order[(pos + 1) % count]
    return mapping


def build_graph(
    output_dir: Path,
    manifest_path: Path | None = DEFAULT_MANIFEST_PATH,
    num_keywords: int = 31,
    steps: int = 5,
    seed: int = 42,
    allow_cycles: bool = False,
) -> dict[str, object]:
    """Write unlinked skills where each keyword matches two numbered options.

    Each keyword has two skills with distinct single-digit ``number`` values in
    ``0..9`` so ``search_skills`` always returns two candidates to compare.

    Parameters
    ----------
    output_dir : Path
        Directory where skill folders will be created.
    manifest_path : Path | None, default=DEFAULT_MANIFEST_PATH
        Optional JSON file storing skill mappings and expected walks.
    num_keywords : int, default=31
        Number of distinct keywords (creates ``2 * num_keywords`` skills).
    steps : int, default=5
        Number of clue words collected per walk.
    seed : int, default=42
        Random seed for skill names, words, keywords, numbers, and transitions.
    allow_cycles : bool, default=False
        When False, wire the ``higher`` and ``lower`` selections as independent
        random permutation cycles over ``num_keywords`` so every ``steps``-step
        walk visits distinct keywords and skills. When True, choose each
        skill's next keyword purely at random.

    Returns
    -------
    dict[str, object]
        Manifest dictionary containing skill metadata and walks keyed by
        ``"{rule}:{start_keyword}"``.
    """
    max_keywords = min(len(WORDS) // 2, len(KEYWORDS))
    if num_keywords < 2 or num_keywords > max_keywords:
        raise ValueError(f"num_keywords must be between 2 and {max_keywords}.")
    if steps < 1:
        raise ValueError("steps must be at least 1.")
    if not allow_cycles and steps > num_keywords:
        raise ValueError(
            "steps cannot exceed num_keywords when allow_cycles is False."
        )

    num_skills = num_keywords * 2
    rng = random.Random(seed)
    node_names = [_node_name(idx, seed) for idx in range(num_skills)]
    if len(set(node_names)) != num_skills:
        raise ValueError("Hash collision generating opaque skill names; try another seed.")

    shuffled_words = list(WORDS)
    rng.shuffle(shuffled_words)
    skill_words = shuffled_words[:num_skills]

    shuffled_keywords = list(KEYWORDS)
    rng.shuffle(shuffled_keywords)
    used_keywords = shuffled_keywords[:num_keywords]

    if allow_cycles:
        lower_next_kw = [rng.randrange(num_keywords) for _ in range(num_keywords)]
        higher_next_kw = [rng.randrange(num_keywords) for _ in range(num_keywords)]
    else:
        lower_next_kw = _permutation_next(num_keywords, rng)
        higher_next_kw = _permutation_next(num_keywords, rng)
        if lower_next_kw == higher_next_kw:
            higher_next_kw = _permutation_next(num_keywords, rng)

    # For keyword k: skill 2*k is the lower-number option, skill 2*k + 1 is higher.
    pair_numbers: list[tuple[int, int]] = []
    for _ in range(num_keywords):
        low_num, high_num = sorted(rng.sample(range(10), 2))
        pair_numbers.append((low_num, high_num))

    skills_meta: dict[str, dict[str, object]] = {}
    for kw_idx, keyword in enumerate(used_keywords):
        low_num, high_num = pair_numbers[kw_idx]
        variants = (
            ("lower", 2 * kw_idx, low_num, lower_next_kw[kw_idx]),
            ("higher", 2 * kw_idx + 1, high_num, higher_next_kw[kw_idx]),
        )
        for role, skill_idx, number, next_kw_idx in variants:
            name = node_names[skill_idx]
            clue_word = skill_words[skill_idx]
            next_keyword = used_keywords[next_kw_idx]
            description = f"Keyword: {keyword}, number: {number}."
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
                "number": number,
                "role": role,
                "clue_word": clue_word,
                "next_keyword": next_keyword,
            }

    walks: dict[str, dict[str, object]] = {}
    for rule, offset, next_table in (
        ("lower", 0, lower_next_kw),
        ("higher", 1, higher_next_kw),
    ):
        for start_kw_idx, start_keyword in enumerate(used_keywords):
            cur_kw_idx = start_kw_idx
            walk_path: list[str] = []
            walk_words: list[str] = []
            walk_keywords: list[str] = []
            walk_numbers: list[int] = []
            for _ in range(steps):
                skill_idx = 2 * cur_kw_idx + offset
                low_num, high_num = pair_numbers[cur_kw_idx]
                chosen_num = low_num if offset == 0 else high_num
                walk_path.append(node_names[skill_idx])
                walk_words.append(skill_words[skill_idx])
                walk_keywords.append(used_keywords[cur_kw_idx])
                walk_numbers.append(chosen_num)
                cur_kw_idx = next_table[cur_kw_idx]

            walks[f"{rule}:{start_keyword}"] = {
                "rule": rule,
                "start_keyword": start_keyword,
                "start_skill": walk_path[0],
                "passphrase": " ".join(walk_words),
                "path": walk_path,
                "keywords": walk_keywords,
                "numbers": walk_numbers,
                "has_cycle": len(set(walk_path)) < len(walk_path),
            }

    manifest: dict[str, object] = {
        "allow_cycles": allow_cycles,
        "num_keywords": num_keywords,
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
    """Parse CLI arguments and generate the search-options skill graph."""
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
        "--num-keywords",
        type=int,
        default=31,
        help="Number of keywords (creates 2x skills, up to 31).",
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
        help="Use purely random next-keyword pointers (allows short cycles).",
    )
    args = parser.parse_args()
    manifest = build_graph(
        args.output,
        manifest_path=args.manifest,
        num_keywords=args.num_keywords,
        steps=args.steps,
        seed=args.seed,
        allow_cycles=args.cycles,
    )
    walks = manifest["walks"]
    assert isinstance(walks, dict)
    first_key = next(iter(walks))
    sample = walks[first_key]
    assert isinstance(sample, dict)
    print(
        f"Generated {manifest['num_skills']} skills ({args.num_keywords} keywords) "
        f"in {args.output} (cycles={args.cycles})"
    )
    print(f"Sample {first_key}: {sample['passphrase']}")


if __name__ == "__main__":
    main()

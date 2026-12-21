"""Generate a 5-level binary skill tree with opaque child names."""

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

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_SKILLS_DIR = BASE_DIR / "skills"
DEFAULT_MANIFEST_PATH = BASE_DIR / "manifest.json"


def _node_name(code: str, seed: int) -> str:
    """Return a non-guessable skill name for levels 2+ and clear entry names."""
    if len(code) == 1:
        return f"start-{code.lower()}"
    digest = hashlib.sha256(f"{seed}:{code}".encode()).hexdigest()[:6]
    return f"skill-{digest}"


def build_tree(
    output_dir: Path,
    manifest_path: Path | None = DEFAULT_MANIFEST_PATH,
    depth: int = 5,
    seed: int = 42,
) -> dict[str, str]:
    """Write a binary tree of SKILL.md files and return path-to-passphrase map.

    Parameters
    ----------
    output_dir : Path
        Directory where skill folders will be created.
    manifest_path : Path | None, default=DEFAULT_MANIFEST_PATH
        Optional JSON file storing entry skill names and expected passphrases.
    depth : int, default=5
        Number of levels in the binary tree (1 through 5).
    seed : int, default=42
        Seed used to derive opaque skill names for levels 2 and deeper.

    Returns
    -------
    dict[str, str]
        Mapping of path code (e.g. ``"ABBAB"``) to its 5-word passphrase.
    """
    if depth < 1 or depth > 5:
        raise ValueError("Depth must be between 1 and 5 for the built-in word list.")

    paths: list[str] = ["A", "B"]
    all_nodes: list[str] = []
    for level in range(1, depth + 1):
        all_nodes.extend(paths)
        if level < depth:
            paths = [f"{prefix}{choice}" for prefix in paths for choice in ("A", "B")]

    node_names = {code: _node_name(code, seed) for code in all_nodes}
    if len(set(node_names.values())) != len(all_nodes):
        raise ValueError("Hash collision generating opaque skill names; try another seed.")

    shuffled_words = list(WORDS)
    random.Random(seed).shuffle(shuffled_words)
    node_words = dict(zip(all_nodes, shuffled_words, strict=False))
    passphrases: dict[str, str] = {}
    routes: dict[str, list[str]] = {}

    for code in all_nodes:
        level = len(code)
        name = node_names[code]
        word = node_words[code]
        choice = code[-1]

        if level == 1:
            description = f"Start at branch {choice}."
        else:
            description = f"Step {level}: choice {choice}."

        if level < depth:
            links = [node_names[f"{code}A"], node_names[f"{code}B"]]
            body = (
                f"Clue word {level}: {word}\n\n"
                f"Follow the linked skill for step {level + 1} of your route.\n"
            )
        else:
            links = []
            routes[code] = [node_names[code[:idx]] for idx in range(1, depth + 1)]
            passphrases[code] = " ".join(
                node_words[code[:idx]] for idx in range(1, depth + 1)
            )
            body = (
                f"Clue word {level}: {word}\n\n"
                f"You reached the end of this branch. Return all {depth} collected "
                "clue words in order from step 1 to step "
                f"{depth}.\n"
            )

        frontmatter = yaml.safe_dump(
            {
                "name": name,
                "description": description,
                "links": links,
            },
            sort_keys=False,
        ).rstrip()

        skill_dir = output_dir / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\n{frontmatter}\n---\n{body}",
            encoding="utf-8",
        )

    if manifest_path is not None:
        manifest = {
            "entry_skill_names": [node_names["A"], node_names["B"]],
            "passphrases": passphrases,
            "routes": routes,
        }
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )

    return passphrases


def main() -> None:
    """Parse CLI arguments and generate the example skill tree."""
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
        "--seed",
        type=int,
        default=42,
        help="Seed for generating opaque child skill names.",
    )
    args = parser.parse_args()
    passphrases = build_tree(
        args.output,
        manifest_path=args.manifest,
        seed=args.seed,
    )
    print(f"Generated {len(WORDS)} skills in {args.output}")
    print(f"Sample ABBAB passphrase: {passphrases['ABBAB']}")


if __name__ == "__main__":
    main()

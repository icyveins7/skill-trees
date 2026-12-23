"""Shared search-options clue-graph evaluation prompt."""

from __future__ import annotations

from typing import Literal


def format_search_options_prompt(
    start_keyword: str,
    rule: Literal["higher", "lower"],
    steps: int = 5,
) -> str:
    """Build the single-shot prompt for a search-options clue walk.

    Parameters
    ----------
    start_keyword : str
        Initial keyword to search with ``search_skills``.
    rule : {"higher", "lower"}
        Whether to pick the matching skill with the higher or lower number at
        each step.
    steps : int, default=5
        Number of clue words to collect before stopping.

    Returns
    -------
    str
        Prompt instructing the model to search, compare numbers, and read.
    """
    return (
        f"Use the clue_search_options MCP tools to collect {steps} clue words "
        f"in order, starting with the keyword {start_keyword}. "
        "Begin by calling search_skills for the exact starting keyword. "
        "Each keyword matches two candidate skills whose descriptions include a "
        "number from 0 to 9; at every step, pick the matching skill with the "
        f"{rule} number (ignoring any unrelated skills if extra results appear) "
        "and read only that skill with read_skill to obtain its clue word and "
        "the next keyword to search for. "
        f"Repeat search_skills then read_skill for each next keyword until you "
        f"have collected {steps} clue words, writing a short marker like [1/{steps}] "
        f"through [{steps}/{steps}] before each step. "
        f"Stop after step {steps} — ignore the {steps}th skill's next keyword "
        "and do not search or read further. "
        "In your final reply, leave a blank line after any working and place "
        "the answer on the very last line as five lowercase words separated by "
        "single spaces, with no markdown, labels, or anything after it. "
        "Example final line: violet river stone cloud maple."
    )

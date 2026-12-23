"""Shared search-driven clue-graph evaluation prompt."""

from __future__ import annotations


def format_search_prompt(start_keyword: str, steps: int = 5) -> str:
    """Build the single-shot prompt for a search-driven clue walk.

    Parameters
    ----------
    start_keyword : str
        Initial keyword to search with ``search_skills``.
    steps : int, default=5
        Number of clue words to collect before stopping.

    Returns
    -------
    str
        Prompt instructing the model to traverse via search and read calls.
    """
    return (
        f"Use the clue_search MCP tools to collect {steps} clue words in order, "
        f"starting with the keyword {start_keyword}. "
        "Begin by calling search_skills for the exact starting keyword, then "
        "read the matching skill with read_skill to obtain its clue word and "
        "the next keyword to search for. "
        "If search_skills returns multiple results, choose the skill whose "
        "description matches that exact whole keyword. "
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

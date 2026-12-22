"""Shared clue-tree evaluation prompt."""

from __future__ import annotations


def format_route_prompt(route: str) -> str:
    """Build the single-shot prompt for a 5-step A/B route.

    Parameters
    ----------
    route : str
        Route string such as ``"ABBAB"``.

    Returns
    -------
    str
        Prompt instructing the model to traverse the route via MCP.
    """
    dashed = "-".join(route)
    return (
        "Use the clue_tree MCP tools to check the entry skills, follow route "
        f"{dashed} one step at a time, and return the 5-word sequence. "
        "First call list_entry_skills and write out the 5 route letters "
        "numbered 1 through 5 from left to right. "
        "Read only the entry skill matching step 1, then at each node choose "
        "the child matching the next step number (2 through 5), writing a short "
        "marker like [2/5] before each read_skill call. "
        "In your final reply, leave a blank line after any working and place "
        "the answer on the very last line as five lowercase words separated by "
        "single spaces, with no markdown, labels, or anything after it. "
        "Example final line: violet river stone cloud maple."
    )

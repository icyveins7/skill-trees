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
        f"{dashed} one step at a time, and return only the final 5-word sequence. "
        "List the entry skills, read only the entry skill that matches the first "
        "letter, then at each node choose the child for the next route letter. "
        "The entry skill you read IS step 1 (the first letter). For example, on "
        "A-B-..., start-a completes step 1 (A) so step 2 is choice B; on B-A-..., "
        "start-b completes step 1 (B) so step 2 is choice A. "
        "Example final reply: violet river stone cloud maple. "
        "Your final reply must be exactly five lowercase words separated by "
        "single spaces, with no markdown, labels, or extra text."
    )

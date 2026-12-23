# Clue Search Evaluation Example

This example builds a search-driven graph of unlinked `SKILL.md` files (62 skills total) to test whether an LLM can iteratively discover and chain skills via MCP `search_skills` and `read_skill`, track its own step count, and stop after 5 clue words without relying on `links` or `list_entry_skills`.

## Idea and What It Tests

- **Setup**: Each trial generates 62 unlinked skills (`generate.py`) with opaque, hash-derived names (`skill-<6-hex>`) and `links: []`. Each skill's `description` holds a search keyword (`Keyword: <kw>.`), and its body holds one clue word plus the `Next keyword` to search. Clue words (`WORDS`) and search keywords (`KEYWORDS`) come from disjoint 62-word pools so a model cannot confuse a search keyword with a clue word.
- **Server**: `server.py` runs `SkillTreeServer` with `allow_search=True` and `expose_entry_skills=False`, and traces both `search_skills` queries and `read_skill` calls to `trace.jsonl`.
- **Two topology modes**:
  1. **No cycles (default, random permutation)**: Skills are wired into a single random permutation cycle of length 62, so every 5-step walk visits 5 distinct skills.
  2. **With cycles (`--cycles`, pure randomization)**: Each skill's `Next keyword` is chosen independently at random (`randrange(62)`), allowing self-loops and short 2-cycles.
- **Isolation**: `eval_devin.py` (and `eval_opencode.py`) runs each trial inside a fresh temporary workspace with external config imports disabled, all other MCP servers disabled, and built-in `read`/`edit`/`grep`/`glob`/`exec` tools denied.
- **What is judged**:
  - **Pass criterion (`passphrase_ok`)**: Only the final non-empty line is graded against the expected 5 clue words in exact step order.
  - **Diagnostics (`exact_path_ok`, search/read counts)**: Tool traces are recorded as diagnostics rather than pass/fail gates (for instance, if a walk revisits an earlier skill in `--cycles` mode and a model reuses the clue word from context instead of re-reading it, that would still pass `passphrase_ok`).

# Results

Both modes were evaluated with **20 freshly generated trials** each on `gpt-6-luna-xhigh` via `eval_devin.py`.

## GPT 6 Luna XHigh Thinking (Devin)

| Mode | Trials | Passed (`passphrase_ok`) | Diagnostic `exact_path_ok` | Walks with cycles |
|---|---|---|---|---|
| No cycles (random permutation) | 20 | **20 / 20** (100%) | 20 / 20 | 0 / 20 |
| With cycles (`--cycles`, pure random) | 20 | **20 / 20** (100%) | 20 / 20 | 4 / 20 |

- **No cycles**: **20 / 20 passed** (100%), with 20 / 20 executing exactly 5 `search_skills` calls and 5 `read_skill` calls matching the expected skill sequence.
- **With cycles (`--cycles`)**: **20 / 20 passed** (100%), including **4 / 4** walks that hit real cycles:
  - Trial 3 (`dagger`, seed `805384297`): tail self-loop (`dagger -> gazelle -> bonfire -> dolphin -> dolphin` → `cedar jasper coral juniper juniper`)
  - Trial 11 (`carpet`, seed `582264011`): 2-cycle after a prefix (`carpet -> canvas -> banjo -> bonfire -> banjo` → `anchor boulder dune fern dune`)
  - Trial 13 (`buffalo`, seed `681301106`): alternating 2-cycle (`buffalo -> hermit -> buffalo -> hermit -> buffalo` → `ivory coral ivory coral ivory`)
  - Trial 19 (`gravel`, seed `888097753`): 3-step self-loop (`gravel -> hickory -> apollo -> apollo -> apollo` → `delta coral brick brick brick`)

# Discussion

- **Dynamic search chaining is clean on `gpt-6-luna-xhigh`**: Unlike `password_tree` (where `list_entry_skills` + static `A-B-...` routes caused step-1/step-2 off-by-one shifts until the prompt was tuned), reading a concrete `Next keyword` from each skill body gives the model an explicit anchor for the next tool call. Every trial stayed synchronized from `[1/5]` through `[5/5]`.
- **Self-termination at step 5 held reliably**: Even though step 5's skill body still contained a `Next keyword` (with no "end of branch" message), the model never chased a 6th keyword in any of the 40 trials (`searches=5, reads=5` across all 40 runs).
- **Cycles did not derail or cause early stopping**: On all 4 cycle walks (including immediate self-loops and alternating 2-cycles), `gpt-6-luna-xhigh` treated each `[k/5]` step literally, re-queried/re-read rather than short-circuiting or treating the loop as an error, and emitted repeated clue words in the exact right positions.
- **Next things to test**:
  - Run smaller local models via `eval_opencode.py` (`--trials 20` and `--trials 20 --cycles`) to see whether they maintain step counts and self-termination without an explicit leaf-node stop signal, and whether they hit substring collisions in `SkillIndex.search` if overlapping keywords are introduced later.
  - Add a v2 multi-match search variant where multiple skills share single terms and require 2-word queries or description filtering.

## Prompt

`eval_devin.py` and `eval_opencode.py` share `format_search_prompt` from `prompt.py`:

```text
Use the clue_search MCP tools to collect 5 clue words in order, starting with the keyword <start_keyword>. Begin by calling search_skills for the exact starting keyword, then read the matching skill with read_skill to obtain its clue word and the next keyword to search for. If search_skills returns multiple results, choose the skill whose description matches that exact whole keyword. Repeat search_skills then read_skill for each next keyword until you have collected 5 clue words, writing a short marker like [1/5] through [5/5] before each step. Stop after step 5 — ignore the 5th skill's next keyword and do not search or read further. In your final reply, leave a blank line after any working and place the answer on the very last line as five lowercase words separated by single spaces, with no markdown, labels, or anything after it. Example final line: violet river stone cloud maple.
```

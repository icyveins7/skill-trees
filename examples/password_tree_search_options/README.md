# Clue Search Options Evaluation Example

This example extends `examples/password_tree_search/` so every keyword matches **two** unlinked `SKILL.md` files (62 skills total across 31 keywords) with distinct single-digit `number` values (`0`–`9`), testing whether an LLM can disambiguate `search_skills` results by comparing numbers (`higher` or `lower`) before reading.

## Idea and What It Tests

- **Setup**: Each trial generates 62 unlinked skills (`generate.py`) with opaque, hash-derived names (`skill-<6-hex>`) and `links: []`. Thirty-one keywords from `KEYWORDS` are each shared by a pair of skills whose descriptions have the form `Keyword: <kw>, number: <d>.`, where the two digits in `0..9` are guaranteed unequal. Each skill holds a unique clue word from the disjoint `WORDS` pool and a `Next keyword` in its body.
- **Why `number` comparison**: Because `SkillIndex.search` matches all query words against `name` and `description`, putting a literal label like `Option 1` in the description would allow a model to bypass options by searching `<kw> Option 1`. Using two distinct random digits `0..9` and instructing the model to pick the `higher` or `lower` number forces it to search `<kw>`, inspect both returned results, and choose the right skill before calling `read_skill`.
- **Server**: `server.py` runs `SkillTreeServer` with `allow_search=True` and `expose_entry_skills=False`, and traces both `search_skills` queries and `read_skill` calls to `trace.jsonl`.
- **Two topology modes**:
  1. **No cycles (default)**: The `lower` skills and `higher` skills are each wired into independent 31-keyword random permutation cycles, so every 5-step walk under either rule visits 5 distinct keywords and 5 distinct skills.
  2. **With cycles (`--cycles`, pure randomization)**: Every skill picks its `Next keyword` independently at random (`randrange(31)`), allowing self-loops and short cycles.
- **Isolation**: `eval_devin.py` (and `eval_opencode.py`) runs each trial inside a fresh temporary workspace with external config imports disabled, all other MCP servers disabled, and built-in `read`/`edit`/`grep`/`glob`/`exec` tools denied.
- **What is judged**:
  - **Pass criterion (`passphrase_ok`)**: Only the final non-empty line is graded against the expected 5 clue words in exact step order.
  - **Diagnostics (`exact_path_ok`, search/read counts)**: Tool traces are recorded as diagnostics rather than pass/fail gates.

# Results

Both modes were evaluated with **20 freshly generated trials** each on `gpt-6-luna-xhigh` via `eval_devin.py`, randomizing `rule` (`higher` vs. `lower`) and `start_keyword` per trial.

## GPT 6 Luna XHigh Thinking (Devin)

| Mode | Trials | Passed (`passphrase_ok`) | Diagnostic `exact_path_ok` | Walks with cycles |
|---|---|---|---|---|
| No cycles (independent permutations) | 20 | **20 / 20** (100%) | 20 / 20 | 0 / 20 |
| With cycles (`--cycles`, pure random) | 20 | **20 / 20** (100%) | 20 / 20 | 5 / 20 |

- **No cycles**: **20 / 20 passed** (100%; 15 `lower`, 5 `higher`), with 20 / 20 reading the exact 5 expected skills (`18/20` used 5 searches + 5 reads; `2/20` issued 6 searches + 5 reads).
- **With cycles (`--cycles`)**: **20 / 20 passed** (100%; 9 `lower`, 11 `higher`), with 20 / 20 executing 5 `search_skills` + 5 `read_skill` calls, including **5 / 5** walks that hit cycles:
  - Trial 1 (`lower:fountain`, seed `405957064`): revisit on step 5 (`fountain -> harvest -> fiddle -> bronze -> harvest` → `coral silver garden apple silver`)
  - Trial 4 (`higher:cipher`, seed `364450597`): tail self-loop (`cipher -> carpet -> ginger -> bubble -> bubble` → `boulder garden ember frost frost`)
  - Trial 9 (`higher:fiddle`, seed `780086691`): 3-cycle (`fiddle -> buffalo -> galaxy -> fiddle -> buffalo` → `apron coral juniper apron coral`)
  - Trial 10 (`higher:buffalo`, seed `799105204`): 1-node self-loop across all 5 steps (`buffalo -> buffalo -> buffalo -> buffalo -> buffalo` → `garnet garnet garnet garnet garnet`)
  - Trial 17 (`lower:barley`, seed `309119407`): 3-step tail self-loop (`barley -> bronze -> feather -> feather -> feather` → `lantern boulder cactus cactus cactus`)

# Discussion

- **Single-digit `number` comparison adds no friction on `gpt-6-luna-xhigh`**: Across all 60 trials (40 no-cycles across two runs + 20 `--cycles`; 300 search-and-compare steps), the model never once read the wrong branch of a pair (`exact_path_ok`: 60 / 60) and never overshot step 5.
- **Why occasional `searches=6, reads=5` trials occurred**: Saving diagnostic artifacts on extra-search runs reproduced the behavior on a second 20-trial no-cycles run (`20 / 20 passed`, 19 with `5` searches and 1 with `6`). In trial 2 (`lower:acorn`, seed `666557635`), after reading `Clue word: dune` / `Next keyword: engine` with empty `reasoning_content`, the model accidentally called `search_skills("dune")`, saw `"No matching skills found."` (because `WORDS` and `KEYWORDS` are disjoint), realized its mistake, searched `"engine"`, and completed the exact path cleanly.
- **Self-loops and cycles remained stable**: Even on an immediate 1-node self-loop repeating `buffalo` (`garnet`) five times in a row (trial 10), `gpt-6-luna-xhigh` followed all 5 steps sequentially and returned the 5 repeated words accurately.
- **Next things to test**:
  - Run smaller local models via `eval_opencode.py` (`--trials 20` and `--trials 20 --cycles`) to see whether comparing `number: 0..9` (`higher` vs. `lower`) introduces branch-selection errors or extra `read_skill` calls at smaller parameter counts.

## Prompt

`eval_devin.py` and `eval_opencode.py` share `format_search_options_prompt` from `prompt.py`:

```text
Use the clue_search_options MCP tools to collect 5 clue words in order, starting with the keyword <start_keyword>. Begin by calling search_skills for the exact starting keyword. Each keyword matches two candidate skills whose descriptions include a number from 0 to 9; at every step, pick the matching skill with the <higher|lower> number (ignoring any unrelated skills if extra results appear) and read only that skill with read_skill to obtain its clue word and the next keyword to search for. Repeat search_skills then read_skill for each next keyword until you have collected 5 clue words, writing a short marker like [1/5] through [5/5] before each step. Stop after step 5 — ignore the 5th skill's next keyword and do not search or read further. In your final reply, leave a blank line after any working and place the answer on the very last line as five lowercase words separated by single spaces, with no markdown, labels, or anything after it. Example final line: violet river stone cloud maple.
```

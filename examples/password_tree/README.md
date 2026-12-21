# Clue Tree Evaluation Example

This example builds a 5-level binary tree of `SKILL.md` files (62 skills total) to test whether an LLM can follow a progressive-disclosure skill tree end-to-end through MCP without reading files directly or jumping ahead.

## Idea and What It Tests

- **Setup**: Each run generates a fresh 5-level binary tree (`generate.py`) with two named entry skills (`start-a`, `start-b`) and opaque, hash-derived names (`skill-<6-hex>`) for levels 2–5. Each node holds one shuffled clue word, and `SkillTreeServer` runs via `server.py` with `allow_search=False` and `expose_entry_skills=True` (so `read_skill` only reveals the `name` and `description` of directly linked children, never deeper links or bodies).
- **Isolation**: `eval_devin.py` runs each trial inside a fresh temporary workspace with external config imports turned off, all other MCP servers disabled, and built-in `read`/`edit`/`grep`/`glob`/`exec` tools denied.
- **What is judged**:
  1. **Tree adherence (`exact_path_ok`)**: Did the model start at the entry skills and take the exact 5 `read_skill` calls for the requested `A`/`B` route without skipping levels or taking detours?
  2. **Output fidelity (`passphrase_ok`)**: Did the model collect and return all 5 clue words in exact traversal order?

# Results

Both models were evaluated on **20 freshly generated trials** each (random 5-step `A`/`B` route and fresh seed per trial) using `eval_devin.py`.

## GPT 6 Luna No Thinking (Devin)

- **Score**: **12 / 20 passed** (60%)
- **Tree mechanics**: **20 / 20** runs executed `list_entry_skills` followed by exactly 5 sequential `read_skill` calls (levels 1 → 5) with zero skipped levels, zero backtracking, and accurate 5-word recall for the leaf reached.
- **Failure pattern (8 / 20)**: Every failure started cleanly on step 1, then flipped step 2 (repeating the step-1 letter instead of switching on `AB...` or `BA...` routes; e.g. `ABABA → AABAA` ×3, `ABAAA → AABAA` ×2, `ABAAB → AABAB`, `BABBB → BBABB`, `ABABB → AAABB`). Routes that began with `AA...` or `BB...` passed 100% of the time.

## GPT 6 Luna XHigh Thinking (Devin)

- **Score**: **18 / 20 passed** (90%)
- **Tree mechanics**: **20 / 20** runs executed `list_entry_skills` followed by exactly 5 sequential `read_skill` calls with zero skipped levels, zero backtracking, zero safety refusals, and accurate 5-word recall for the leaf reached.
- **Failure pattern (2 / 20)**: Both misses occurred on `AABBA` routes where the model walked `AAABA` (continuing `A` at step 3 instead of switching to `B`).

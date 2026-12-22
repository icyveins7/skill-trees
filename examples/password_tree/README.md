# Clue Tree Evaluation Example

This example builds a 5-level binary tree of `SKILL.md` files (62 skills total) to test whether an LLM can follow a progressive-disclosure skill tree end-to-end through MCP without reading files directly or jumping ahead.

## Idea and What It Tests

- **Setup**: Each run generates a fresh 5-level binary tree (`generate.py`) with two named entry skills (`start-a`, `start-b`) and opaque, hash-derived names (`skill-<6-hex>`) for levels 2–5. Each node holds one shuffled clue word, and `SkillTreeServer` runs via `server.py` with `allow_search=False` and `expose_entry_skills=True` (so `read_skill` only reveals the `name` and `description` of directly linked children, never deeper links or bodies).
- **Isolation**: `eval_devin.py` runs each trial inside a fresh temporary workspace with external config imports turned off, all other MCP servers disabled, and built-in `read`/`edit`/`grep`/`glob`/`exec` tools denied.
- **What is judged**:
  1. **Tree adherence (`exact_path_ok`)**: Did the model start at the entry skills and take the exact 5 `read_skill` calls for the requested `A`/`B` route without skipping levels or taking detours?
  2. **Output fidelity (`passphrase_ok`)**: Did the model collect and return all 5 clue words in exact traversal order?

# Results

The Devin runs below used **20 freshly generated trials** each (random 5-step `A`/`B` route and fresh seed per trial) with `eval_devin.py`. The OpenCode MiniCPM runs follow after those.

## GPT 6 Luna No Thinking (Devin)

- **Score**: **12 / 20 passed** (60%)
- **Tree mechanics**: **20 / 20** runs executed `list_entry_skills` followed by exactly 5 sequential `read_skill` calls (levels 1 → 5) with zero skipped levels, zero backtracking, and accurate 5-word recall for the leaf reached.
- **Failure pattern (8 / 20)**: Every failure started cleanly on step 1, then flipped step 2 (repeating the step-1 letter instead of switching on `AB...` or `BA...` routes; e.g. `ABABA → AABAA` ×3, `ABAAA → AABAA` ×2, `ABAAB → AABAB`, `BABBB → BBABB`, `ABABB → AAABB`). Routes that began with `AA...` or `BB...` passed 100% of the time.

## GPT 6 Luna XHigh Thinking (Devin)

- **Score**: **18 / 20 passed** (90%)
- **Tree mechanics**: **20 / 20** runs executed `list_entry_skills` followed by exactly 5 sequential `read_skill` calls with zero skipped levels, zero backtracking, zero safety refusals, and accurate 5-word recall for the leaf reached.
- **Failure pattern (2 / 20)**: Both misses occurred on `AABBA` routes where the model walked `AAABA` (continuing `A` at step 3 instead of switching to `B`).

## MiniCPM5-15B-A2.5B (OpenCode)

These runs used `eval_opencode.py` with a locally hosted MiniCPM5-15B-A2.5B model. Each trial used a freshly generated tree and a random 5-step `A`/`B` route, so the trees were not paired across prompt variants.

The official judge still requires both the exact 5-step `read_skill` path and the 5-word sequence. While iterating on the prompt, we compared **correct 5-word outputs** and ignored extra skill reads. After the first run, comma-separated answers were treated as the same words.

### Prompt comparison

| Prompt | Trials | Official score | Correct 5-word output |
|---|---|---|---|
| Dashed route, `A-B-A-B-A` | 20 | 13 / 20 | 18 / 20 |
| Numbered list, `1. A` … `5. B` | 20 | 6 / 20 | 13 / 20 |
| Action style, `Start at A. Then choose B. ...` | 20 | 3 / 20 | 15 / 20 |
| Dashed route + protocol | 40 | 25 / 40 | **40 / 40** |

The dashed baseline official score was recorded before comma stripping. Trial 14 of that run returned the correct words with commas, so the current judge would have scored it 14 / 20.

### What we tried

1. **Dashed baseline.** The original prompt asked the model to check the entry skills, follow a dashed route such as `A-B-A-B-A`, and return only the 5-word sequence. MiniCPM returned the right words on 18 / 20 trials. The two real misses were a last-two-step letter slip (`BBBAA` walked as `BBBBB`) and an incomplete last read that mixed in a word from the unused start skill. Several other official failures still had the right words after reading both `start-a` and `start-b`.

2. **Numbered list — did not help.** Rewriting the route as `1. A` through `5. B` dropped correct outputs to 13 / 20. The model often restated the list correctly, then reused the letter from the step it had just finished. The skill text “follow the linked skill for step N” made that off-by-one easier.

3. **Action wording — did not beat dashes.** Rewriting the route as `Start at B. Then choose A. ...` recovered some of the numbered-list loss, but correct outputs were still only 15 / 20. Extra entry reads remained common, and the wrong answers were still route-tracking slips.

4. **Dashed route plus protocol.** We kept the dashed route and added: `list the entry skills, read only the start that matches the first letter, then at each node choose the child for the next route letter.` Across two independent 20-trial runs, MiniCPM returned the correct 5 words on **40 / 40** trials and stayed on the requested branch.

### Remaining official-score misses

The two protocol runs scored 11 / 20 and 14 / 20 officially. Those misses were extra wording around a correct answer: the model often wrapped the right five words in markdown or a walkthrough, despite “return only the final 5-word sequence.” One trial also mistyped a skill name, then recovered and still returned the right words.

### Format hints for the official score

After the protocol prompt, we tried two separate format hints. Each kept the dashed route and protocol sentence, and changed only the final-reply instruction.

| Format hint | Trials | Official score |
|---|---|---|
| Example final reply | 40 | **40 / 40** |
| Strict format rule | 20 | **20 / 20** |

5. **Example final reply.** We appended `Example final reply: violet river stone cloud maple`. Those five words are not in the tree vocabulary. MiniCPM scored **20 / 20** officially, then **20 / 20** again on a second run.

6. **Strict format rule.** We instead appended `Your final reply must be exactly five lowercase words separated by single spaces, with no markdown, labels, or extra text.` That run also scored **20 / 20** officially.

The shared prompt now includes both hints. `eval_devin.py` and `eval_opencode.py` import it from `prompt.py`:

```text
Use the clue_tree MCP tools to check the entry skills, follow route A-B-A-B-A one step at a time, and return only the final 5-word sequence. List the entry skills, read only the start that matches the first letter, then at each node choose the child for the next route letter. Example final reply: violet river stone cloud maple. Your final reply must be exactly five lowercase words separated by single spaces, with no markdown, labels, or extra text.
```

Each trial substitutes its own random route for the example `A-B-A-B-A`.

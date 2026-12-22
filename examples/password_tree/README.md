# Clue Tree Evaluation Example

This example builds a 5-level binary tree of `SKILL.md` files (62 skills total) to test whether an LLM can follow a progressive-disclosure skill tree end-to-end through MCP without reading files directly or jumping ahead.

## Idea and What It Tests

- **Setup**: Each run generates a fresh 5-level binary tree (`generate.py`) with opaque, hash-derived names (`skill-<6-hex>`) across all 5 levels. Level-1 entry skills are exposed via `list_entry_skills` (returning `name` and `description`), each node holds one shuffled clue word, and `SkillTreeServer` runs via `server.py` with `allow_search=False` and `expose_entry_skills=True` (so `read_skill` only reveals the `name` and `description` of directly linked children, never deeper links or bodies).
- **Isolation**: `eval_devin.py` runs each trial inside a fresh temporary workspace with external config imports turned off, all other MCP servers disabled, and built-in `read`/`edit`/`grep`/`glob`/`exec` tools denied.
- **What is judged**:
  1. **Tree adherence (`exact_path_ok`)**: Did the model start at the entry skills and take the exact 5 `read_skill` calls for the requested `A`/`B` route without skipping levels or taking detours?
  2. **Output fidelity (`passphrase_ok`)**: Did the final non-empty line match all 5 clue words in exact traversal order?

# Results

The Devin runs below used **20 freshly generated trials** each (random 5-step `A`/`B` route and fresh seed per trial) with `eval_devin.py`. The OpenCode local-model runs follow after those.

## GPT 6 Luna No Thinking (Devin)

- **Baseline dashed prompt**: **12 / 20 passed** (60%). All 20 runs executed `list_entry_skills` followed by 5 sequential `read_skill` calls, and all 8 misses flipped step 2 on `AB...` or `BA...` routes (`ABABA → AABAA` ×3, `ABAAA → AABAA` ×2, `ABAAB → AABAB`, `BABBB → BBABB`, `ABABB → AAABB`).
- **Shared protocol + format hints**: **15 / 20 passed** (75%). All 5 misses flipped step 2 on `AB...` routes (`ABBAB → AABAB` ×2, `ABBBA → AABBA`, `ABABB → AAABB`, `ABBBB → AABBB`).
- **Final prompt (with step-1 rule + symmetric `A-B` / `B-A` examples)**: **19 / 20 passed** (95%). Zero step-2 flips (`3/3` `AB...` and `4/4` `BA...` passed); the single miss was `BBAAA → BBBAA` at step 3.

## GPT 6 Luna XHigh Thinking (Devin)

- **Baseline dashed prompt**: **18 / 20 passed** (90%). All 20 runs walked 5 steps cleanly; both misses occurred on `AABBA` routes walked as `AAABA`.
- **Shared protocol + format hints**: **18 / 20 passed** (90%). Both misses flipped step 2 on `AB...` routes (`ABAAA → AABAA`, `ABBBB → AABBB`).
- **Prompt iterations on `xhigh`**:
  - Adding the step-1 clarification with only an `A-B-...` example scored **20 / 20** then **19 / 20** (39 / 40; `5/5` `AB...` passed, 1 mirror miss on `BABAB → BBABA`).
  - Replacing the example with explicit 1st–5th step numbering scored **18 / 20** (`AABBA → AAABA`, `ABAAA → AABAA`).
  - **Symmetric `A-B` / `B-A` examples**: **60 / 60 passed** (100%) across three independent 20-trial runs (`20/20`, `20/20`, `20/20`), though the hardcoded `A-B` / `B-A` examples risked over-fitting the prompt.
- **More general visible-tracking approach (without `A-B`/`B-A` examples)**:
  - Asking the model to emit visible step markers (`[k/5: X]`) before each `read_skill` call and placing the final answer on the last line scored **18 / 20** (`ABAAA → AAAAA`, `ABAAB → AABAB`) with `start-a`/`start-b` entry names.
  - Adding an upfront instruction for the model to write out the 5 route letters numbered `1..5` alongside `list_entry_skills` plus `[k/5]` markers scored **20 / 20** and **19 / 20** (**20 / 20** right answer; 1 self-corrected hex typo `skill-8e6d6e → skill-8e6d2e`).
- **Uniform hex entry skills (`list_entry_skills` returning YAML summaries + `Step 1: choice A.`/`B.`)**:
  - Visible `[k/5: X]` markers alone: **19 / 20 passed** (`5/5` `AB...` passed; 1 miss on `AABAB → ABABA`).
  - Numbered `1..5` route table + `[k/5]` markers (current `prompt.py`): **20 / 20 passed**.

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

### After the Luna prompt changes

The later prompt and tree changes were aimed at raising Luna's score. MiniCPM was rerun on those setups. A temporary rollback to the earlier combined format-hint prompt still scored **20 / 20** on the same MiniCPM setup.

| Setup | Trials | Official score | Correct 5-word output |
|---|---|---|---|
| Step-1 rule + symmetric `A-B` / `B-A` examples | 20 | 12 / 20 | 12 / 20 |
| Current hex entries + numbered tracking | 20 | 14 / 20 | 16 / 20 |

7. **Step-1 rule and symmetric `A-B` / `B-A` examples.** After that prompt change, MiniCPM scored **12 / 20**. Every miss also returned the wrong 5 words. One trial never called the `clue_tree` tools. The other seven walked the wrong branch, often by reusing the letter of the step just finished. One trial restated `ABBBA` as `A-B-B-A`, and another treated the truncated `A-B-...` / `B-A-...` examples as a possible 4-letter route.

8. **Current hex entries and visible tracking.** On the current prompt and hex entry skills, MiniCPM scored **14 / 20** officially and returned the correct last-line 5 words on **16 / 20** trials. The two extra official misses returned the right words after also reading the unused hex entry skill. The four wrong answers were `BBBAA → BBBBB`, `AAAAB → AAAAA`, `BAAAA → BBAAA`, and `AABAA → AAAAA`. Those trials printed the wrong `[k/5]` markers and then walked the letters they had just emitted.

## Ternary-Bonsai-2.5-27B (OpenCode)

These runs used `eval_opencode.py` with the locally hosted Ternary-Bonsai-2.5-27B model and the current shared prompt. The runs passed `--model llamacpplocal/prism/Ternary-Bonsai-2.5-27B`.

On two independent 20-trial runs, the 27B model scored **20 / 20**, then **20 / 20** again (**40 / 40**). Every trial passed both the exact path and the 5-word answer.

The shared prompt now uses the upfront numbered route table, per-step `[k/5]` visible markers, and last-line answer formatting without any `A-B`/`B-A` route examples. `eval_devin.py` and `eval_opencode.py` import it from `prompt.py`:

```text
Use the clue_tree MCP tools to check the entry skills, follow route A-B-A-B-A one step at a time, and return the 5-word sequence. First call list_entry_skills and write out the 5 route letters numbered 1 through 5 from left to right. Read only the entry skill matching step 1, then at each node choose the child matching the next step number (2 through 5), writing a short marker like [2/5] before each read_skill call. In your final reply, leave a blank line after any working and place the answer on the very last line as five lowercase words separated by single spaces, with no markdown, labels, or anything after it. Example final line: violet river stone cloud maple.
```

Each trial substitutes its own random route for the example `A-B-A-B-A`.

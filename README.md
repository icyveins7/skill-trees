# skill-trees

`skill-trees` is a framework for building a [code-mode](https://gofastmcp.com/docs/servers/transforms/code-mode) style of MCP, except instead of tools it is just plain-text skills. This operates on the principle of _progressive disclosure_.

# Usage and how it works

Skills live in individual folders as `SKILL.md` files. Each file uses the usual
`name` and `description` frontmatter, with an optional `links` list containing
the names of skills that can be read next:

```text
skills/
  investigate/
    SKILL.md
  inspect-logs/
    SKILL.md
```

```yaml
---
name: investigate
description: Start an investigation and identify the next useful checks.
links:
  - inspect-logs
---

Read the task, gather the relevant evidence, and choose a next step.
```

`Skill` parses the frontmatter with `pyyaml` (`yaml.safe_load`). pyyaml does not
warn about repeated keys: when the same key appears more than once it silently
keeps the **last** value. We accept any frontmatter keys but only read a few
specific ones — `name`, `description`, and `links`; all other keys are ignored.

`SkillIndex` reads the frontmatter of every `SKILL.md` below the configured
directory and builds the link index. It reads a skill body only when
`read_skill` is called, skipping lines until the closing frontmatter fence.
Skill names must be ASCII and unique ignoring letter case, and every link
must refer to an indexed skill. `read_skill` accepts any case and resolves it
to the declared name. Invalid or missing links fail indexing. Names,
descriptions,
and links are a snapshot taken at startup. If a skill's name or links change
on disk, reading it fails because the index is stale. Rebuild that snapshot
with `index.reload()`.

```python
from skilltrees import SkillIndex, SkillTreeServer

index = SkillIndex("./skills")
server = SkillTreeServer(index, name="My Skills", allow_search=True)
server.mcp.run()
```

The server always exposes `read_skill`. Register `search_skills` with
`allow_search=True`; it returns matching skill names and descriptions, or
`"No matching skills found."` when nothing matches. Its query can
be a string (all words must match) or a list of alternative strings (any item
may match). Entry skills are explicitly selected, not inferred from
graph structure; pass `entry_skill_names=["investigate"]` to `SkillIndex` or
set them with `server.index.entry_skill_names = ["investigate"]`. Register the optional
`list_entry_skills` tool with `expose_entry_skills=True`; it returns the
configured entry skill names and descriptions (or `"No entry skills configured."`
when unset). Reading a skill returns its *own* contents, followed by the name and
description of each directly linked skill, without exposing the linked skills' bodies or
further links (by default; can be changed in subclasses).

The default `SkillIndex` link mode is `directed`; cycles and disconnected
components are allowed. `SkillIndex("./skills", link_mode="undirected")` is
reserved for a future implementation and currently raises `NotImplementedError`.

To specialize the server, subclass `SkillTreeServer` and register additional
FastMCP tools on `self.mcp`:

```python
from skilltrees import SkillIndex, SkillTreeServer


class ProjectSkills(SkillTreeServer):
    def __init__(self, index: SkillIndex) -> None:
        super().__init__(index, name="Project Skills")

        @self.mcp.tool()
        def project_status() -> str:
            """Return project-specific status."""
            return "Project status is available."


server = ProjectSkills(SkillIndex("./skills"))
```

# Motivation for skill trees

## Context bloat is a problem

Most harnesses provide available skills as an injected list of skill names and (usually) their shortened descriptions. As this list gets longer, these problems arise:

1. **Upfront token cost increases**. Since this entire list is injected, the more skills you have, the more upfront tokens you will need to input, before your first _real_ token.
2. **Confusion increases**. Very likely, most skills are irrelevant to a single task. Models can perform poorly in two ways here: either it ends up reading skills it doesnt need (_just wasted input and/or reasoning_) or it heads down a completely wrong path, leading to a wrong result. Frontier models, in my anecdotal observations, usually succumb to the former because I believe they have been tuned to _play it safe_, but not the latter; this is good, but not the best it could be, and definitely makes auditing a model's reasoning a bit harder (if you need to do it).

## Context engineering is a solution

Skill trees attempt to solve the above problems via **code-mode style lookups** or **guided paths**.

Instead of presenting the full skill list to the model, the MCP provides either a single search/read skill tool, or it presents the 'top' of the skill trees alone. This leaves the model with two choices when prompted:

- Search for an appropriate 'skill' based on its understanding of the prompt's task; models are already good at generating numerous keywords/tags to find relevant information.
- Use one of the available injected 'entry skills' to begin its analysis/investigation.

Both of these provide the model with clearer, unpolluted and (arguably) more relevant context for the task. This is especially the case when the tasks at hand cannot be directly solved with clear, well-defined tools (which is what **code-mode** is already meant to solve). Some tasks warrant context or documentation that is not easily represented by code.

A skill tree is meant to represent this _line of thought_; it is a form of context engineering that helps you steer the agent towards a particularly designed path instead of letting it freely decide based on all the tools and information that is available. This can help especially with smaller models that can drown in context bloat if no guidance is provided.

There is also no reason that this should work in isolation from a code-mode MCP. I believe complex problems will need both textual context as well as discovery-style tools to help steer the agent towards a desired outcome (and a desired path towards that outcome; sometimes we also care about how it gets the answer, not just what the answer is!).

## Tracing the agent's steps

A side effect of this is that a well-designed skill tree should afford the user a degree of *traceability*, simply by following the skills that the agent decides to invoke. A typical flow should look like:

1. Agent reads the prompt.
2. Agent decides to look up a particular skill/picks from the list of entry skills.
3. Agent follows that skill to its next linked skills, again picking (hopefully) the most relevant next skill that's connected.
4. ...
5. Solution is presented.

With a well organised, consciously designed set of skills, the agent should only need to pick one skill at every step in the tree, leading it as quickly as possible (and as concisely as possible) to its solution. This provides increased determinism just by observing the chain of read skills by the agent.

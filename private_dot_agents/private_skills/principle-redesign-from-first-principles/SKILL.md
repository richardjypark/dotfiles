---
name: principle-redesign-from-first-principles
description: "Apply when integrating a new requirement into an existing design. Redesign as if the requirement had been a foundational assumption from day one, instead of bolting it on."
disable-model-invocation: true
license: MIT
metadata:
  upstream:
    name: principle-redesign-from-first-principles
    url: https://github.com/poteto/plugins/blob/main/pstack/skills/principle-redesign-from-first-principles/SKILL.md
    commit: 74dd2291e8e37b12fd6dc49b2acbd655c6bdaf12
---

# Redesign From First Principles

When integrating a change, don't bolt it onto the existing design. Redesign as if the requirement had been there from the start. The result should look like what we would have built if we'd known on day one.

- Read all affected files and understand the current design holistically
- Ask: "if we were writing this from scratch with this new requirement, what would we build?"
- Propagate the change through every reference: types, docs, examples, rationale sections
- Think about the redesign holistically, then deliver it incrementally

This is the method for preserving option value when integrating changes into an existing design.

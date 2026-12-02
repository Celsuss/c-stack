---
name: record-architecture-decisions
description: "TRIGGER when: making or changing significant architectural decisions, proposing architecture, or creating, reviewing, or superseding an Architecture Decision Record (ADR). SKIP when: doing routine fixes, formatting, small refactors, or read-only investigation without an architectural recommendation. Record architectural choices, their rationale, alternatives, and consequences using the project's ADR conventions."
---

## When this applies

Use this skill while evaluating and implementing decisions with lasting effects
on system structure, quality attributes, or operational constraints. Examples
include service boundaries, data ownership and storage, communication patterns,
security architecture, deployment models, and dependencies that introduce
substantial coupling, migration cost, or operational responsibility. A new
dependency or infrastructure edit alone does not necessarily warrant an ADR.
Also use it for explicit ADR requests, including retrospective documentation.

## Workflow

1. Read project instructions and discover the relevant ADRs, indexes, and
   templates before choosing an approach. Follow the affected project's
   location, language, format, numbering, and acceptance process. Check whether
   an existing decision already covers the work; do not create a duplicate.
   Honor explicit instructions excluding documentation changes and report any
   resulting gap.
2. Identify the architectural choice and the evidence behind it. Distinguish
   constraints, observed facts, assumptions, and unresolved questions. If the
   work has no significant architectural choice, leave ADRs unchanged and
   briefly explain why in the completion report.
3. Draft or update the ADR during decision-making, alongside the implementation.
   Without an established convention, use `docs/adr/NNNN-short-title.md`, taking
   the next unused sequential number starting at `0001`, and the
   [ADR template](assets/adr-template.md). Use one record per coherent decision;
   separate independent choices when their rationale or lifecycle differs.
   Maintain an existing index when required by the project.
4. Explain the context, decision drivers, chosen approach, realistic alternatives,
   and why the choice fits the constraints. Include meaningful benefits, costs,
   risks, and operational or migration implications. Consider retaining the
   current approach where relevant. Do not invent alternatives, measurements,
   approvals, issue keys, or URLs to fill sections; identify unknowns explicitly.
5. Check the final ADR against the implementation or proposal. Verify numbering,
   status, dates, and links; remove template instructions and unused optional
   sections. Ensure the rationale explains why the decision was made rather
   than only describing the resulting code. In the completion report, link the
   ADR and identify pending acceptance or unresolved conflicts.

## Status, approval, and history

- Follow the project's status vocabulary. Otherwise use `Proposed`, `Accepted`,
  `Rejected`, `Deprecated`, and `Superseded` as appropriate. Start new proposals
  as `Proposed`; mark them `Accepted` only with evidence of acceptance under the
  project's rules. Implementation alone is not evidence of approval. A proposed
  ADR does not add an implementation approval gate beyond existing instructions.
- Record the actual date of writing. For retrospective ADRs, distinguish that
  date from the decision date, and mark the latter unknown when unverified.
  Keep inferred rationale distinct from documented historical reasoning.
- Surface conflicts with accepted ADRs before implementing a contradictory
  architectural choice. Propose a replacement and follow applicable approval
  requirements; do not silently treat the earlier decision as obsolete.
- Update proposed ADRs as the discussion evolves. Preserve accepted reasoning:
  a material reversal requires a new ADR linking to the old one. When the
  replacement is accepted, mark the old record `Superseded` and link back to the
  replacement. Do not supersede it merely because a replacement is proposed.
  Minor factual corrections can be made without rewriting decision history.
- Keep ADRs in repository files. Link related tickets, implementation, and
  decisions when verified; task trackers and commit messages are not substitutes
  for the record. Respect existing review, commit, push, and deployment rules.

## Applying the boundary

- Choosing a shared database versus storage owned by each service warrants an
  ADR explaining ownership, consistency, coupling, and operational tradeoffs.
- Fixing a retry condition within an already accepted communication pattern
  usually needs no new ADR. Changing delivery guarantees may warrant one.
- In a repository using `architecture/decisions/` and named identifiers, retain
  that convention instead of creating a parallel `docs/adr/` directory.
- Replacing an accepted synchronous integration with events calls for a new
  proposal linked to the existing ADR; preserve the existing status until the
  replacement is accepted.

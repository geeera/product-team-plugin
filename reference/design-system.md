# Foundation design system

Source: SPEC decisions 11, 12.

## Tokens (complete before the first feature)

- **Colour**: primitive palette → semantic roles (bg, surface, text, border, accent, success, warning, danger,
  focus) → component tokens only where needed. Light and **dark** themes from the start; contrast ≥ WCAG AA.
- **Type**: families, a modular scale, weights, line heights, letter-spacing.
- **Spacing** (4 px base), **radii**, **shadows / elevation**, **z-index layers**, **breakpoints**.
- **Motion**: durations (`instant`, `fast`, `base`, `slow`), easings (`standard`, `enter`, `exit`,
  `emphasised`), and choreography rules (stagger, enter/exit order, what may move). Every motion token has a
  `prefers-reduced-motion` fallback (opacity or none).

Components never use raw values. Lint for it where the stack allows (stylelint, eslint plugin, etc.).

## UI kit — kit-first for primitives

Atomic native elements on a headless library (Radix / Ark / React Aria / Headless UI or the stack's
equivalent): button, icon button, link, input, textarea, select, checkbox, radio, switch, label, field
(label + hint + error), icon, spinner, skeleton, tooltip, dialog, toast.

- Each primitive has a Storybook story: all variants, sizes, states (default, hover, focus-visible, active,
  disabled, loading, error), both themes, reduced motion.
- A feature that needs a missing primitive **adds it to the kit first** (own commit, own story).
- Composite domain components stay inside their feature until a second feature needs them, then move to
  shared.

## Wow

- At kickoff the owner gives 3–5 references → the `ui-designer` offers 2–3 visual directions → the owner picks one
  (recorded as a decision).
- 1–3 **signature moments** per product (e.g. onboarding reveal, the core action's success state), each built
  as an interactive prototype for approval before implementation.
- Every demo lists one wow proposal per shipped feature.
- Rich animation everywhere is rejected: noise, performance cost, accessibility harm.

## Live design (team-console #780)

A design for approval is a **live design** the owner opens on the console's design board, edits and sends back as
a revision, with screenshots beside it for GitHub and older viewers:

```
docs/design/<N>-<slug>/<round>/        round = v1, v2, … (one per design pass)
  design.json                          the live document (schema tc-design/v1)
  screens.json                         one entry per screenshot: file, title, device, theme, state, variant, picked
  <mac|phone|custom>-<NN>-<frame>-<light|dark>.png
```

- **The document uses only the contract.** Components, props, slots, icons and token names come from
  `node ${CLAUDE_PLUGIN_ROOT}/scripts/tc-design/tc-design.mjs registry`; never a raw colour, size or a component
  it does not list. One frame per screen state of the UX spec, `device` `mac` or `phone`, `themes` both unless a
  frame is theme-specific. Node ids are stable across rounds: a revision names nodes by id.
- **Checked before every commit**: `${CLAUDE_PLUGIN_ROOT}/scripts/design check <design.json>` must pass.
- **Screenshots are rendered, not drawn**: `${CLAUDE_PLUGIN_ROOT}/scripts/design shoot <design.json>` renders every
  frame through the console's renderer page (Playwright; Mac and phone; light and dark) and writes `screens.json`.
  Never hand-edit the PNGs or `screens.json` of a round that has a `design.json`. More than 38 shots is refused
  (the board lists 40 files per issue): give frames one theme or split the round.
- **A directions round** gives each direction's frames a `variant`. The owner's pick is recorded with
  `${CLAUDE_PLUGIN_ROOT}/scripts/design pick <N> <variant> --round <vK>` (`picked` in `design.json`, then
  `design shoot`); an older screenshot-only design keeps its screenshots and gets `picked: true` on that variant's
  `screens.json` entries instead.
- **Revisions** arrive as `design-revision` jobs (`skills/design-revision`): the owner's ops are replayed by the
  tool, the comments are made into a change by the designer, and the round is re-rendered in the design PR.
- Older designs (screenshots only, no `design.json`) stay as they are; a new round of the same issue starts live.

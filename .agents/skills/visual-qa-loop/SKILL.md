---
name: visual-qa-loop
description: Verify Royal Regent Nexus frontend appearance and interactions in a real browser, including changes driven by configuration. For quick checks, prefer the current client's built-in browser when available. Prefer Chrome DevTools MCP for deep debugging and formal technical QA of new modules or substantial redesigns. These larger changes also require independent design review and rework of material visual defects. Skip backend, documentation and workflow changes with no effect on appearance or interaction.
---

# Visual QA Loop

Follow [AGENTS.md](../../../AGENTS.md), [DESIGN.md](../../../DESIGN.md) §17, and the relevant [frontend workflow](../../../docs/frontend/WORKFLOWS.md). A review-only request does not authorize code changes.

## 1. Establish the actual test environment

- Read affected package scripts, route, acceptance criteria, account/factory context and design brief/reference. Reuse an appropriate local server after confirming source and port; use the existing loopback-bound dev command when authorized and necessary.
- Follow the [browser selection rules](../../../docs/frontend/WORKFLOWS.md#浏览器选择). Respect user and module requirements. For previews, annotations and local visual checks, prefer the current client's built-in browser when available. Prefer Chrome DevTools MCP for detailed diagnostics, emulation, isolated sessions and formal technical QA of new modules or substantial redesigns.
- If a tool fails, report the failure. Switch only when permitted and able to obtain the required evidence. State the switch, recheck version, origin, route, role, factory and state, and reuse only matching evidence. Mark blocked checks UNVERIFIED, including any that mandate an unavailable tool. Continue independent checks.
- Do not install tools, change global settings or broaden access for QA without authorization. Use Playwright CLI only on explicit user request. Keep existing automated tests and verify the rendered page separately.

## 2. Technical QA (DESIGN.md §17.1)

- Apply the [shared acceptance criteria](../../../docs/frontend/WORKFLOWS.md#浏览器验收与结束条件) with the selected browser's actual capabilities. The workflow includes separate Chrome DevTools MCP instructions. A quick preview alone cannot establish a technical pass.
- Open the real route, confirm the expected content and inspect unexpected blank regions. Keep the same page context through the journey and refresh element references after transitions. For concurrent roles or factories, verify session isolation and identity separately.
- Use the project breakpoint matrix and business desktop sizes for new or substantially redesigned ordinary pages. Check minimum width and fallback for fixed workspaces, affected widths for small fixes. Record actual content viewport dimensions and verify active emulation settings.
- Exercise changed interactions and a main journey. Check relevant loading, empty, error, permission, read-only and long-text states, keyboard and focus, contrast, scrolling, overlays and reduced motion or transparency. Inspect console and network results, distinguishing expected failures from unexplained errors. Mark inaccessible states or missing checks UNVERIFIED.
- Capture representative screenshots. Save only where authorized and permitted, or report inline evidence as unsaved when allowed. Never bypass a path restriction. Document defects, fix within scope and recheck the affected route, state, viewport and actions. Report technical results separately from design review.

## 3. Independent design review (DESIGN.md §17.2)

- Mandatory for new modules and substantial UI redesigns, separate from technical QA. Explicit design review requests follow the same visual rubric without requiring implementation. Review the real rendered page and main interaction against the brief/reference; a screenshot plus relevant actual interaction observation is evidence, not just code or DOM.
- The reviewer must not have implemented the change; use an available independent agent/session or user review. Supply route, tested state/viewport, screenshots, brief/reference and relevant source/diff when needed. Do not present implementer self-assessment as independent. If unavailable, mark design review UNVERIFIED.
- Assess composition and distinctiveness, visual craft/brand, density and efficiency, meaningful business visualization, interaction craft and overall product completion. Use DESIGN.md's rubric. Distinguish functional bugs from design findings. No pass merely because it runs, matches tokens or has no overflow. No arbitrary score or decoration count.
- Record each applicable dimension PASS / REWORK / UNVERIFIED, with actual visual/interaction evidence, specific region, reason and improvement direction (or justified N/A). A plain, mechanical template, weak hierarchy or visibly unfinished UI that misses the brief is a material design defect.
- If REWORK and implementation is authorized, redesign affected layout, hierarchy, components or interactions; do not mask structural issues with decoration. Reload, recheck same route/state/viewport and repeat independent review of affected findings. Reuse unchanged evidence. Continue until required checks pass or a concrete blocker prevents completion; do not impose fixed rounds. Technical pass + design REWORK/UNVERIFIED is not complete.

## 4. Evidence and boundaries

- Preserve real user records/production data. Use authorized test fixtures for mutating journeys. Keep QA artifacts in existing permitted local locations outside source commits unless explicitly requested; preserve historical evidence.
- Report changed files, actual commands/results, routes/states/viewports, screenshot paths or inline evidence, technical QA status, design review status, reviewer, findings and recheck result. Build/type/unit, browser, design and production/device acceptance establish different facts.
- If no browser ran, report browser QA unverified. If no independent reviewer, report design review unverified. Do not claim full completion when required gates are unresolved.

Defect record: `Type (technical/design) | Priority | Route/state/viewport | Evidence | Problem | Fix | Recheck`.

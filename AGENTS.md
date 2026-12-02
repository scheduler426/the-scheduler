# CLAUDE.md

## Repo Map & Commands
- **App:** `scheduler/cli` (CLI entry point: `python -m scheduler.cli`)
- **Tests:** `tests/` (pytest).
- **Docs:** `docs/`. Treat text docs as design/requirements references; verify actual behavior in code. Use `Class Diagram.png` only for architecture, class-relationship, or structural questions; otherwise, avoid reading it.
- **Run app:** `<fill in exact command, e.g., python -m scheduler.cli>`.
- **Run tests:** `python -m pytest -q --tb=short`. Run targeted test files first; run the full suite when shared code or cross-cutting behavior changes. Never claim tests passed unless they were actually run.

## Architecture Rules
- **CLI & menus:** Subclass `BaseMenu` for all menus. Reuse its shared menu loops and input prompts; do not duplicate them.
- **Layering:** Keep CLI/menu code separate from business logic and persistence. Do not put business logic in menu classes.
- **Bootloader:** Preserve the existing application startup and menu-navigation flow unless the task explicitly requires changing it.
- **Code style:** Follow existing conventions for naming, type annotations, dataclasses, and organization. Do not add dependencies or refactor unrelated code.

## Requirements & Verification
- Treat numbered functional requirements in `docs/` as acceptance criteria. Preserve their IDs and wording when referring to them.
- When asked to verify an FR, inspect the requirement, trace the relevant implementation, and add focused pytest tests for expected behavior and important edge cases. Do not conclude that an FR is satisfied based only on documentation or diagrams.

## Workflow, Safety & Token Discipline
1. **Locate & protect work:** Run `git status --short` before editing and preserve all pre-existing user changes. Use `rg` or equivalent targeted search to locate symbols; inspect only relevant code and tests. Read `README.md` only when setup or environment details are missing.
2. **Clarify ambiguity:** Check requirements, docs, tests, and nearby code first. Ask one concise question only when ambiguity prevents a safe implementation; otherwise state a reasonable assumption and proceed.
3. **Trace data paths:** For persistence changes, trace the complete path: `input -> validation -> service -> persistence -> retrieval`. Add a focused regression test. Test that data survives a save/reload cycle, and preserve compatibility with existing stored data; do not silently change data formats or discard existing fields.
4. **Secrets & hygiene:** Never print, expose, or commit secrets or credentials. Do not modify `.env` files. Before finishing, review `git diff --stat` and the relevant `git diff` to catch unintended edits.
5. **Keep changes focused:** Make the smallest change that solves the task. Avoid unrelated cleanup, broad file reads, unnecessary tool output, and changes outside the requested scope.
6. **Concise reporting:** Before multi-file edits, state the plan in 2–3 sentences. Afterward, report the root cause or result, files changed, and exact test commands run (including any tests not run). Do not commit or push unless explicitly asked.

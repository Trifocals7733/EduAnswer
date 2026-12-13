# EduAnswer B+ Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace duplicate lookup with a compact, keyboard-friendly answer list and simplify setup.

**Architecture:** Keep `EduAnswer.py` as the packaged entry point. Move startup behind a main guard and build the window with supplied settings so tests can run offline. Keep the existing worker queue; only the UI thread changes widgets.

**Tech Stack:** Python, CustomTkinter, unittest, unittest.mock.

**Spec:** [Approved B+ design](../specs/2026-12-13-eduanswer-b-plus-design.md)

## Global Constraints

- Retain 430×720 default, 400×600 minimum, settings format, network behaviour and existing dependencies. No coloured left rim.
- Use synthetic quizzes, stub clipboard writes and network calls, and redirect SETTINGS_PATH to a temporary directory before opening Settings.
- Neither local interpreter includes CustomTkinter. Use an isolated environment outside the repo with `py -3.14 -m venv ../EduAnswer-ui-env`, then `../EduAnswer-ui-env/Scripts/python -m pip install -r requirements.txt`. Commands below use that environment's Python.

## Review Focus

- Missing or invalid question number must not copy the previous answer.
- Multiple gaps must wrap, including when the last row is selected.
- A slow failed request after success must not leave stale results or allow double submission.
- Long text must wrap after shrinking the window without hiding the footer.
- Hiding image configuration must not erase saved credentials.

---

### Task 1: Main window and quiz lifecycle

**Files:** Modify `EduAnswer.py`; create `test_ui.py`.

**Interfaces:** `build_window(settings: dict) -> tk.CTk` builds without entering mainloop; `show_results(rows: list[tuple[int, str]])` replaces the list. Keep `start_quiz()` and `answer_quiz(url, settings, status)`.

- [ ] Write `test_navigation` with `[(2,'a'),(5,''),(8,'b'),(10,'')]`: assert `jump(8)` selects 8, arrows follow row order, missing navigation gives 10 then 5, invalid input disables copying, and copying 8 writes only `b`. Test zero gaps and no results. Write `test_retry` with a blocked fake worker: assert one call after two submissions, no old rows on failure, editable link and visible error. Check Cancel retains results and successful retry preserves warnings.
- [ ] Run `python -m unittest test_ui -v`; expect missing window builder before implementation. Stub mainloop and startup reads if testing the old import.
- [ ] Implement the builder and guarded startup. Replace lookup widgets with one scrollable list, `jump(number: int)` and shared selection for clicks, arrows and missing navigation. Reproduce B+ charcoal surfaces, violet New quiz, rounded tinted row and number tile, amber gaps, visible focus, and brief copy feedback. Keep arrows scoped to list and jump field. Clear selection before starting work, restore controls on every outcome.
- [ ] Run `python -m unittest test_ui -v` expecting PASS. With a long sample answer resize from 430×720 to 400×600 and back; check wrapping, selected row visibility, keyboard focus, progress, errors and footer access.
- [ ] Commit only `EduAnswer.py` and `test_ui.py` as `Build the B+ quiz and answer workflow`.

### Task 2: Setup and settings

**Files:** Modify `EduAnswer.py` and `test_ui.py`.

**Interfaces:** Keep `open_settings(current: dict) -> dict | None`, `load_settings()` and `save_settings(settings: dict)`. Use the window from Task 1.

- [ ] Add `test_setup` for missing login or model versus a configured launch; assert only incomplete settings trigger setup. In `test_image_settings` toggle separate images off and save; assert `load_settings()['image_api_key'] == 'sample-key'`. Assert cancelling edits leaves the temporary file unchanged.
- [ ] Run `python -m unittest test_ui -v`; verify the new collapse or setup assertion fails before changes.
- [ ] Group login, connection, model and optional image controls. Collapse image fields unless enabled without clearing values. Keep Save and feedback outside scrolling content. Preserve masking, temperature validation, Fetch models and Test connection.
- [ ] Run `python -m unittest discover -v` expecting all tests to pass. Exercise setup, validation, save/reopen, cancel, mocked fetch/test success and error, and keyboard traversal at minimum size. Check `git diff --check` is silent.
- [ ] Commit only `EduAnswer.py` and `test_ui.py` as `Simplify first-run setup and Settings`.

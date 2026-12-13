# EduAnswer B+

Keep EduAnswer narrow enough to sit beside a quiz. Make finding and copying the right answer the main task. Retain Python, CustomTkinter, current configuration, quiz processing and connection behaviour. No new services or dependencies.

## Approaches

A kept the URL visible for frequent switching but took space from answers. B folded it away and maximised reading space. The user chose B+: the same compact layout with a persistent action row for copying and finding missed questions. Keep the rounded tinted selection, never a coloured rim on the left.

## Main window

- Start at the current compact size, allow resizing and wrap long answers. Open with the link field and Get answers visible. After success, collapse the form behind New quiz. Cancel before submitting returns to the current list.
- On valid submission, clear old answers, selection and copy state. Show progress and prevent duplicate submissions. On failure keep the link editable, explain the error and allow retry. Preserve warnings on partial success. An empty result must not offer copy.
- Show the answer count and Jump to above one scrollable list. Use actual question numbers, not row offsets. Select the first result initially. Click to select, type a number to reveal it, or use Up/Down in the list or jump field. Never intercept arrows in other entries. An invalid jump must not silently copy another answer.
- Show the unanswered count in amber and jump to the next unanswered question, wrapping at the end. Disable when none remain. Copy answer includes the selected number in its label but copies only the answer text. Disable for missing answers and confirm a successful copy briefly.

## Setup and Settings

Keep automatic first-time setup. Group Educake login, model connection and model options. Keep Fetch models, Test connection, temperature and Save accessible. Collapse optional image settings unless configured separately. Preserve hidden values, masking, validation and existing save/cancel behaviour. Keep errors and Save visible in short windows.

## Visual direction and checks

Charcoal keeps the narrow companion quiet beside the browser. Violet distinguishes New quiz and the selected row, with a light number tile and heavier text so colour isn't the only cue. Use system UI type and aligned digits for scanning, thin neutral separators instead of individual cards, visible keyboard focus and compact spacing. No decorative edge strips. Energy 2, rhythm 1, motion 1.

Verify with sample data: long and missing answers, nonconsecutive numbers, keyboard navigation, clipboard, new quiz, failure after success, setup, settings persistence and resizing. Avoid real credentials and live quiz submissions in tests.

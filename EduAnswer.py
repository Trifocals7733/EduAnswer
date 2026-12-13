"""EduAnswer - OpenAI-compatible variant.

Logs into Educake with the student's own session, downloads a quiz, and asks
any OpenAI-compatible /chat/completions endpoint for the answers.
"""

import base64
import json
import tkinter
import queue
import sys
import threading
from pathlib import Path

import customtkinter as tk
import openai
from curl_cffi import requests

APP_TITLE = "EduAnswer"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
EDUCAKE_ORIGIN = "https://my.educake.co.uk"

EDUCAKE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0",
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-GB,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Origin": EDUCAKE_ORIGIN,
    "Referer": f"{EDUCAKE_ORIGIN}/student-login",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-origin",
    "Sec-CH-UA": '"Chromium";v="120", "Google Chrome";v="120"',
    "Sec-CH-UA-Mobile": "?0",
    "Sec-CH-UA-Platform": '"Linux"',
    "Connection": "keep-alive",
}

DEFAULT_SETTINGS = {
    "educake_username": "",
    "educake_password": "",
    "base_url": DEFAULT_BASE_URL,
    "api_key": "",
    "model": "",
    "temperature": "0.1",
    "image_base_url": "",
    "image_api_key": "",
    "image_model": "",
}


# ----------
# SETTINGS
# ----------

def app_dir() -> Path:
    # PyInstaller onefile unpacks into a temp dir; settings belong next to the exe.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


SETTINGS_PATH = app_dir() / "settings.json"


def load_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        settings.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
    except Exception:
        pass
    return settings


def save_settings(settings: dict) -> None:
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def connection_settings(settings: dict, for_images: bool) -> tuple[str, str, str]:
    """Base URL, key and model to use; image settings fall back to the text ones."""
    if for_images and settings["image_model"].strip():
        return (
            settings["image_base_url"].strip() or settings["base_url"],
            settings["image_api_key"].strip() or settings["api_key"],
            settings["image_model"].strip(),
        )
    return settings["base_url"], settings["api_key"], settings["model"]


# ----------
# AI CLIENT
# ----------

def make_client(base_url: str, api_key: str) -> openai.OpenAI:
    return openai.OpenAI(
        base_url=base_url.strip().rstrip("/"),
        api_key=api_key.strip() or "no-key",  # local servers often accept none
        timeout=90.0,
        max_retries=1,
    )


def describe_error(exc: Exception) -> str:
    # Order matters: APITimeoutError subclasses APIConnectionError.
    if isinstance(exc, openai.APITimeoutError):
        return "The AI server did not respond in time. Try again."
    if isinstance(exc, openai.AuthenticationError):
        return "The API key was rejected (401). Check the key in Settings."
    if isinstance(exc, openai.PermissionDeniedError):
        return "This key may not use that model (403)."
    if isinstance(exc, openai.NotFoundError):
        return "Model or endpoint not found (404). Check the model ID and base URL."
    if isinstance(exc, openai.RateLimitError):
        return "Rate limit reached (429). Wait a moment and try again."
    if isinstance(exc, openai.APIConnectionError):
        return "Could not reach the AI server. Check the base URL and your connection."
    if isinstance(exc, openai.APIStatusError):
        return f"The AI server returned HTTP {exc.status_code}."
    if isinstance(exc, ValueError):
        return "The model did not return usable JSON. Try again or pick another model."
    return f"Unexpected error: {type(exc).__name__}"


PROMPT = """You are a GCSE and A-Level tutor answering exam questions.

Return ONLY a JSON array, with no prose and no markdown:
[{{"id": "<the id you were given>", "answer": "<shortest correct answer>"}}]

Rules:
- Use the id you were given, unchanged, and answer every question exactly once.
- If "choices" is a list, answer with the exact text of the correct choice.
- If "choices" is null, give only the answer, never the reasoning.

Questions:
{questions}
"""


def chat(client: openai.OpenAI, model: str, temperature: str, content) -> str:
    kwargs = {"model": model, "messages": [{"role": "user", "content": content}]}
    if temperature.strip():
        kwargs["temperature"] = float(temperature)

    response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content or ""


def parse_answers(text: str) -> dict[str, str]:
    """Pull the JSON array out of a reply, tolerating code fences and chatty models."""
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        raise ValueError("No JSON array in the reply")

    answers = {}
    for item in json.loads(text[start:end + 1]):
        if not isinstance(item, dict):
            continue
        answer = item.get("answer")
        if answer is None:
            continue
        answer = str(answer).strip()
        if answer:
            answers[str(item.get("id", "")).strip()] = answer
    return answers


def question_payload(question: dict) -> dict:
    return {"id": question["id"], "question": question["text"], "choices": question["choices"]}


# ----------
# EDUCAKE
# ----------

class EducakeError(Exception):
    pass


def get_tokens(session, username: str, password: str) -> tuple[str, str]:
    """XSFR token from the login page, login POST, then the JWT from session-token."""
    payload = {
        "username": username,
        "password": password,
        "lastname": "",
        "userType": "student",
        "allowEmailForUsername": True,
    }
    headers = dict(EDUCAKE_HEADERS)

    try:
        session.get(f"{EDUCAKE_ORIGIN}/student-login", headers=headers)
        headers["X-XSRF-TOKEN"] = session.cookies.get_dict()["XSRF-TOKEN"]

        login = session.post(f"{EDUCAKE_ORIGIN}/login", headers=headers, json=payload)
        headers["X-XSRF-TOKEN"] = login.cookies.get_dict()["XSRF-TOKEN"]

        token = session.get(f"{EDUCAKE_ORIGIN}/session-token", headers=headers).json()["accessToken"]
    except Exception:
        raise EducakeError("Educake login failed. Check your username and password in Settings.")

    return headers["X-XSRF-TOKEN"], f"Bearer {token}"


def parse_quiz_id(url: str) -> str:
    for part in reversed(url.strip().split("?")[0].split("/")):
        if part.isdigit():
            return part
    raise EducakeError("That does not look like an Educake quiz URL.")


def fetch_questions(session, headers: dict, quiz_id: str) -> list[dict]:
    try:
        response = session.get(f"{EDUCAKE_ORIGIN}/api/student/quiz/{quiz_id}", headers=headers)
        response.raise_for_status()
        question_map = response.json()["attempt"][quiz_id]["questionMap"]
    except Exception:
        raise EducakeError("Could not read that quiz. Check the URL, or that you are enrolled in it.")

    questions = []
    for key, raw in question_map.items():
        questions.append({
            "id": str(key),
            "text": raw.get("question") or "",
            "choices": raw.get("choices"),
            "image": image_url(raw.get("image")),
        })
    return questions


def image_url(image) -> str | None:
    if isinstance(image, dict):
        image = image.get("url") or image.get("src") or image.get("path")
    if not isinstance(image, str) or not image.strip():
        return None
    image = image.strip()
    if image.startswith("http"):
        return image
    return f"{EDUCAKE_ORIGIN}/{image.lstrip('/')}"


def image_data_uri(session, url: str) -> str:
    # Images sit behind the Educake session, so download them ourselves.
    response = session.get(url, headers=EDUCAKE_HEADERS)
    response.raise_for_status()
    mime = response.headers.get("Content-Type", "image/png").split(";")[0]
    return f"data:{mime};base64,{base64.b64encode(response.content).decode()}"


# ----------
# QUIZ RUN
# ----------

def answer_quiz(url: str, settings: dict, status) -> tuple[list[tuple[int, str]], list[str]]:
    """Blocking worker. Returns (question number, answer text) pairs and warnings."""
    session = requests.Session(impersonate="chrome120")
    xsrf, jwt = get_tokens(session, settings["educake_username"], settings["educake_password"])
    headers = dict(EDUCAKE_HEADERS, **{"X-XSRF-TOKEN": xsrf, "Authorization": jwt})

    status("Reading the quiz...")
    quiz_id = parse_quiz_id(url)
    questions = fetch_questions(session, headers, quiz_id)
    if not questions:
        raise EducakeError("That quiz has no questions.")

    answers: dict[str, str] = {}
    warnings: list[str] = []
    text_questions = [q for q in questions if not q["image"]]
    image_questions = [q for q in questions if q["image"]]

    if text_questions:
        base_url, api_key, model = connection_settings(settings, False)
        status(f"Asking {model} about {len(text_questions)} question(s)...")
        payload = json.dumps([question_payload(q) for q in text_questions], ensure_ascii=False)
        answers.update(parse_answers(chat(make_client(base_url, api_key), model,
                                            settings["temperature"], PROMPT.format(questions=payload))))

    if image_questions:
        base_url, api_key, model = connection_settings(settings, True)
        status(f"Downloading {len(image_questions)} image(s) and asking {model}...")
        parts = [{
            "type": "text",
            "text": PROMPT.format(questions=json.dumps(
                [question_payload(q) for q in image_questions], ensure_ascii=False))
                    + "\nEach image is labelled with the id of the question it belongs to.",
        }]
        for question in image_questions:
            try:
                parts.append({"type": "text", "text": f"Image for question {question['id']}:"})
                parts.append({"type": "image_url",
                              "image_url": {"url": image_data_uri(session, question["image"])}})
            except Exception:
                continue  # a dead image must not sink the rest of the quiz

        try:
            answers.update(parse_answers(chat(make_client(base_url, api_key), model,
                                              settings["temperature"], parts)))
        except Exception as exc:
            warnings.append(f"Image questions failed: {describe_error(exc)}")

    return [(number, answers.get(q["id"], "")) for number, q in enumerate(questions, start=1)], warnings


# ----------
# UI
# ----------

BG, PANEL, FIELD = "#19191e", "#252130", "#141419"
TEXT, MUTED, ACCENT, AMBER = "#faf9ff", "#c1bfca", "#c7afff", "#eec384"
SELECTED, LINE = "#51406f", "#37353f"


def button(parent, text, command, *, primary=False, width=92):
    control = tk.CTkButton(
        parent, text=text, command=command, width=width, height=34, corner_radius=7,
        fg_color=ACCENT if primary else "#302e39", text_color="#281844" if primary else TEXT,
        hover_color="#dac7ff" if primary else "#423c50", border_width=1,
        border_color=ACCENT if primary else LINE, text_color_disabled="#9993a7",
    )
    # CTkButton forwards bind() to its mouse targets, not the focusable frame.
    tkinter.Frame.configure(control, takefocus=1)
    tkinter.Misc.bind(control, "<FocusIn>", lambda _: control.configure(border_color="white"))
    tkinter.Misc.bind(control, "<FocusOut>", lambda _: control.configure(border_color=ACCENT if primary else LINE))
    for key in ("<Return>", "<space>"):
        tkinter.Misc.bind(control, key, lambda _: control.invoke())
    return control


def field(parent, **options):
    entry = tk.CTkEntry(parent, height=34, fg_color=FIELD, border_width=1,
                        border_color="#65616f", text_color=TEXT, **options)
    entry.bind("<FocusIn>", lambda _: entry.configure(border_color=ACCENT))
    entry.bind("<FocusOut>", lambda _: entry.configure(border_color="#65616f"))
    return entry


class QuizWindow(tk.CTk):
    def __init__(self, settings):
        super().__init__(fg_color=BG)
        self.settings = settings
        self.running = False
        self.results = {}
        self.rows = {}
        self.selected = None
        self.copy_timer = None
        self.queue = queue.Queue()
        self.title(APP_TITLE)
        self.geometry("430x720")
        self.minsize(400, 600)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        header = tk.CTkFrame(self, fg_color=PANEL, corner_radius=0)
        header.grid(row=0, sticky="ew")
        mark = tkinter.Canvas(header, width=26, height=26, bg=PANEL, highlightthickness=0)
        mark.pack(side="left", padx=(16, 0))
        for y, end in ((5, 23), (13, 12), (21, 9)):
            mark.create_line(3, y, end, y, width=3, fill=ACCENT, capstyle="round")
        mark.create_line(14, 18, 17, 21, 24, 11, width=3, fill=ACCENT, capstyle="round")
        tk.CTkLabel(header, text=APP_TITLE, font=tk.CTkFont(size=20, weight="bold"),
                    text_color=TEXT).pack(side="left", padx=8, pady=16)
        self.new_button = button(header, "New quiz", self.toggle_form, primary=True)
        self.new_button.pack(side="left", expand=True, anchor="e")
        self.settings_button = button(header, "Settings", self.edit_settings, width=80)
        self.settings_button.pack(side="right", padx=(8, 16))

        self.form = tk.CTkFrame(self, fg_color="transparent")
        self.form.grid(row=1, sticky="ew", padx=16, pady=(16, 4))
        self.url_entry = field(self.form, placeholder_text="Paste an Educake quiz link")
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.url_entry.bind("<Return>", lambda _: self.start_quiz())
        self.start_button = button(self.form, "Get answers", self.start_quiz, primary=True, width=106)
        self.start_button.pack(side="right")
        self.status = tk.CTkLabel(self, text="", text_color=MUTED, wraplength=360,
                                  anchor="w", justify="left")
        self.status.grid(row=2, sticky="ew", padx=17, pady=4)

        self.nav = tk.CTkFrame(self, fg_color="transparent")
        self.nav.grid(row=3, sticky="ew", padx=16, pady=10)
        self.count = tk.CTkLabel(self.nav, text="", font=tk.CTkFont(size=17, weight="bold"))
        self.count.pack(side="left")
        self.number = tk.StringVar(self)
        self.jump_entry = field(self.nav, width=62, textvariable=self.number, justify="center")
        self.jump_entry.pack(side="right")
        tk.CTkLabel(self.nav, text="Jump to", text_color=MUTED).pack(side="right", padx=10)
        self.syncing_number = False
        self.number.trace_add("write", self.read_number)

        self.empty = tk.CTkFrame(self, fg_color="transparent")
        self.empty.grid(row=4, pady=(0, 68))
        tk.CTkLabel(self.empty, text="Open a quiz", text_color=TEXT,
                    font=tk.CTkFont(size=22, weight="bold")).pack()
        tk.CTkLabel(self.empty, text="Copy the link from Educake and paste it above.\nYour answers will appear here in question order.",
                    justify="center", text_color=MUTED).pack(pady=8)
        self.listing = tk.CTkScrollableFrame(self, fg_color=BG, corner_radius=0)
        self.listing.grid(row=4, sticky="nsew", padx=(12, 4))
        tkinter.Frame.configure(self.listing, takefocus=1)
        self.listing.bind("<Configure>", self.wrap_rows, add="+")
        self.listing.master.bind("<Configure>", lambda _: self.after_idle(self.reveal_selected), add="+")
        for widget in (self.jump_entry, self.listing):
            widget.bind("<Up>", lambda _: self.move(-1))
            widget.bind("<Down>", lambda _: self.move(1))
        self.listing.bind("<FocusIn>", lambda _: self.count.configure(text_color=ACCENT))
        self.listing.bind("<FocusOut>", lambda _: self.count.configure(text_color=TEXT))

        self.footer = tk.CTkFrame(self, fg_color="#232129", corner_radius=0)
        self.footer.grid(row=5, sticky="ew")
        self.missing_button = button(self.footer, "", self.next_missing, width=135)
        self.missing_button.configure(text_color=AMBER, fg_color="transparent", border_color=LINE)
        self.missing_button.pack(side="left", padx=12, pady=10)
        self.copy_button = button(self.footer, "Copy answer", self.copy_answer, width=145)
        self.copy_button.configure(text_color=ACCENT)
        self.copy_button.pack(side="right", padx=12)
        self.show_results([])
        self.url_entry.focus_set()
        self.after(50, self.pump_ui)

    def pump_ui(self):
        # Schedule first: Settings runs its own event loop while waiting for Save.
        self.after(50, self.pump_ui)
        while not self.queue.empty():
            self.queue.get_nowait()()

    def set_status(self, text):
        self.queue.put(lambda: self.status.configure(text=text))

    def edit_settings(self):
        new = open_settings(self, self.settings)
        if new:
            self.settings = new
            self.status.configure(text=f"Saved. Using {new['model']}.")

    def toggle_form(self):
        if self.form.winfo_manager():
            self.status.configure(text=self.previous_status)
            self.form.grid_remove()
            self.new_button.configure(text="New quiz")
        else:
            self.previous_status = self.status.cget("text")
            self.form.grid()
            self.new_button.configure(text="Cancel")
            self.url_entry.focus_set()
            self.url_entry.select_range(0, "end")

    def wrap_rows(self, event):
        width = max(120, int(event.width / self.listing._get_widget_scaling()) - 72)
        for _, _, label in self.rows.values():
            if label.cget("wraplength") != width:
                label.configure(wraplength=width)
        self.after_idle(self.reveal_selected)

    def show_results(self, rows: list[tuple[int, str]]):
        for frame, _, _ in self.rows.values():
            frame.destroy()
        self.rows.clear()
        self.selected = None
        self.results = dict(rows)
        self.missing = [n for n, value in rows if not value]
        self.count.configure(text=f"Answers  ·  {len(rows)}")
        self.missing_button.configure(text=f"{len(self.missing)} unanswered" if self.missing else "All answered",
                                      state="normal" if self.missing else "disabled")
        if rows:
            self.empty.grid_remove()
            self.listing.grid()
            self.nav.grid()
            self.footer.grid()
            self.form.grid_remove()
            self.new_button.configure(text="New quiz")
            self.new_button.pack(side="left", expand=True, anchor="e", before=self.settings_button)
        else:
            self.listing.grid_remove()
            self.nav.grid_remove()
            self.footer.grid_remove()
            if not self.running:
                self.empty.grid()
            self.form.grid()
            self.new_button.pack_forget()

        for n, answer in rows:
            row = tk.CTkFrame(self.listing, fg_color=BG, corner_radius=8, cursor="hand2")
            row.pack(fill="x", pady=1)
            number = tk.CTkLabel(row, text=f"{n:02}", text_color=MUTED, width=32,
                                 height=24, corner_radius=5, font=("Segoe UI", 13, "bold"))
            number.pack(side="left", padx=(8, 10), pady=9, anchor="n")
            label = tk.CTkLabel(row, text=answer or "Not answered", anchor="w", justify="left",
                                wraplength=300, font=("Segoe UI", 16), text_color=TEXT if answer else AMBER)
            label.pack(side="left", fill="x", expand=True, padx=(0, 12), pady=7)
            self.rows[n] = row, number, label
            for widget in (row, number, label):
                widget.bind("<Button-1>", lambda _, n=n: self.select_row(n))
        self.jump(next(iter(self.results), None))

    def select_row(self, n):
        self.listing.focus_set()
        self.jump(n, center=False)
        return "break"

    def read_number(self, *_):
        if self.syncing_number:
            return
        value = self.number.get()
        n = int(value) if value.isascii() and value.isdigit() and len(value) <= 9 else None
        self.jump(n, typed=True)

    def jump(self, number, *, typed=False, center=True):
        if self.copy_timer:
            self.after_cancel(self.copy_timer)
            self.copy_timer = None
        if self.selected is not None:
            row, tile, label = self.rows[self.selected]
            label.configure(font=("Segoe UI", 16))
            row.configure(fg_color=BG)
            tile.configure(fg_color="transparent", text_color=MUTED)
        self.selected = number if number in self.results else None
        if not typed:
            value = str(number) if number is not None else ""
            self.syncing_number = True
            self.number.set(value)
            self.syncing_number = False
        self.jump_entry.configure(text_color=AMBER if self.number.get() and not self.selected else TEXT)
        if self.selected is not None:
            row, tile, label = self.rows[number]
            label.configure(font=("Segoe UI", 16, "bold"))
            row.configure(fg_color=SELECTED)
            tile.configure(fg_color="#dac7ff", text_color="#31214f")
            if center:
                self.after_idle(self.reveal_selected)
        self.reset_copy()

    def reveal_selected(self):
        if self.selected is None:
            return
        row = self.rows[self.selected][0]
        canvas = self.listing.master
        top = row.winfo_y() - max(0, canvas.winfo_height() - row.winfo_height()) / 2
        canvas.yview_moveto(max(0, top) / max(1, self.listing.winfo_height()))

    def move(self, step):
        numbers = list(self.results)
        if numbers:
            index = numbers.index(self.selected) + step if self.selected is not None else 0
            self.jump(numbers[max(0, min(index, len(numbers) - 1))])
        return "break"

    def next_missing(self):
        self.jump(next((n for n in self.missing if n > (self.selected or 0)), self.missing[0]))

    def reset_copy(self):
        self.copy_timer = None
        available = bool(self.results.get(self.selected))
        self.copy_button.configure(text=f"Copy answer {self.selected}" if available else "No answer",
                                   state="normal" if available else "disabled")

    def copy_answer(self):
        answer = self.results.get(self.selected)
        if not answer:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(answer)
        except tkinter.TclError:
            self.status.configure(text="Clipboard unavailable. Try copying again.")
            return
        if self.copy_timer:
            self.after_cancel(self.copy_timer)
        self.copy_button.configure(text="Copied")
        self.copy_timer = self.after(1200, self.reset_copy)

    def start_quiz(self):
        if self.running:
            return
        url = self.url_entry.get().strip()
        try:
            parse_quiz_id(url)
        except EducakeError as exc:
            self.status.configure(text=str(exc))
            return
        if not self.settings["model"].strip():
            self.status.configure(text="Set up a model in Settings first.")
            return
        self.running = True
        self.empty.grid_remove()
        self.show_results([])
        self.status.configure(text="Connecting to Educake…")
        for control in (self.start_button, self.url_entry, self.settings_button):
            control.configure(state="disabled")

        def work():
            try:
                rows, warnings = answer_quiz(url, self.settings, self.set_status)
                message = " ".join(["Check answers for accuracy." if rows else "No answers returned.", *warnings])
            except Exception as exc:
                rows = []
                message = str(exc) if isinstance(exc, EducakeError) else describe_error(exc)
            self.queue.put(lambda: self.finish_quiz(rows, message))

        threading.Thread(target=work, daemon=True).start()

    def finish_quiz(self, rows, message):
        self.running = False
        for control in (self.start_button, self.url_entry, self.settings_button):
            control.configure(state="normal")
        self.status.configure(text=message)
        self.show_results(rows)
        if rows:
            self.jump_entry.focus_set()
            self.jump_entry.select_range(0, "end")
        else:
            self.url_entry.focus_set()


# ----------
# SETTINGS WINDOW
# ----------

def open_settings(root, current: dict) -> dict | None:
    window = tk.CTkToplevel(root, fg_color=BG)
    window.title("Settings")
    window.geometry("520x680")
    window.minsize(460, 420)
    window.transient(root)
    window.grab_set()
    window.bind("<Escape>", lambda _: window.destroy())
    saved = {}

    def ui(callback):
        # A connection check can finish after the dialog has closed.
        root.queue.put(lambda: callback() if window.winfo_exists() else None)

    footer = tk.CTkFrame(window, fg_color=PANEL, corner_radius=0)
    footer.pack(side="bottom", fill="x")
    message_label = tk.CTkLabel(footer, text="", text_color=TEXT, wraplength=415,
                                justify="left", anchor="w", height=1)
    message_label.pack(fill="x", padx=16, pady=(6, 0))
    save_button = button(footer, "Save", None, primary=True)
    save_button.pack(side="right", padx=(8, 16), pady=(4, 12))
    button(footer, "Cancel", window.destroy).pack(side="right", pady=(4, 12))

    content = tk.CTkScrollableFrame(window, fg_color=BG, corner_radius=0)
    content.pack(fill="both", expand=True, padx=(10, 2))
    section_font = tk.CTkFont(size=16, weight="bold")

    def section(text):
        tk.CTkLabel(content, text=text, font=section_font, text_color=ACCENT,
                    anchor="w").pack(fill="x", padx=8, pady=(14, 3))

    def reveal(frame):
        canvas = content.master
        y = frame.winfo_y()
        if y < canvas.canvasy(0) or y + frame.winfo_height() > canvas.canvasy(canvas.winfo_height()):
            canvas.yview_moveto(max(0, y - 50) / max(1, content.winfo_height()))

    def row(label, key, *, secret=False):
        frame = tk.CTkFrame(content, fg_color="transparent")
        frame.pack(fill="x", padx=8, pady=3)
        tk.CTkLabel(frame, text=label, width=116, anchor="w", text_color=TEXT).pack(side="left")
        if key == "model":
            widget = tk.CTkComboBox(frame, values=[], height=34, fg_color=FIELD, border_width=1,
                                    border_color="#65616f", button_color="#494258",
                                    button_hover_color=SELECTED, dropdown_fg_color=PANEL)
            widget.set(current[key])
        else:
            widget = field(frame, show="*" if secret else "")
            value = current[key]
            if key == "image_model" and not value:
                value = current.get("inactive_image_model", "")
            widget.insert(0, value)
        widget.pack(side="left", fill="x", expand=True)
        widget.bind("<FocusIn>", lambda _: reveal(frame))
        return widget

    def hint(text):
        tk.CTkLabel(content, text=text, font=("Segoe UI", 12), text_color=MUTED,
                    anchor="w", justify="left", wraplength=290).pack(fill="x", padx=(124, 8))

    section("Educake login")
    username_entry = row("Username", "educake_username")
    password_entry = row("Password", "educake_password", secret=True)

    section("Model connection")
    base_entry = row("Base URL", "base_url")
    key_entry = row("API key", "api_key", secret=True)
    hint("Leave blank if your server needs no key.")
    model_box = row("Model", "model")
    model_row = tk.CTkFrame(content, fg_color="transparent")
    model_row.pack(fill="x", padx=(124, 8), pady=4)
    fetch_button = button(model_row, "Fetch models", None, width=110)
    fetch_button.pack(side="left")
    test_button = button(model_row, "Test connection", None, width=126)
    test_button.pack(side="left", padx=8)
    for control in (fetch_button, test_button):
        tkinter.Misc.bind(control, "<FocusIn>", lambda _: reveal(model_row), add="+")

    section("Model options")
    temperature_entry = row("Temperature", "temperature")
    hint("Leave blank if your model rejects temperature.")
    separate_switch = tk.CTkSwitch(content, text="Use a separate connection for images",
                                   progress_color=SELECTED, button_color=ACCENT,
                                   button_hover_color="#dbcbff")
    separate_switch.pack(fill="x", padx=8, pady=12)
    tkinter.Frame.configure(separate_switch, takefocus=1)
    tkinter.Misc.bind(separate_switch, "<space>", lambda _: separate_switch.toggle())
    tkinter.Misc.bind(separate_switch, "<Return>", lambda _: separate_switch.toggle())

    def focus_switch(_):
        reveal(separate_switch)
        separate_switch.configure(text_color=ACCENT)

    tkinter.Misc.bind(separate_switch, "<FocusIn>", focus_switch)
    tkinter.Misc.bind(separate_switch, "<FocusOut>", lambda _: separate_switch.configure(text_color=TEXT))
    image_base = row("Image base URL", "image_base_url")
    image_key = row("Image API key", "image_api_key", secret=True)
    image_model = row("Image model", "image_model")
    image_rows = [image_base.master, image_key.master, image_model.master]

    def toggle_image_fields():
        for frame in image_rows:
            if separate_switch.get():
                frame.pack(fill="x", padx=8, pady=3)
            else:
                frame.pack_forget()
        if separate_switch.get():
            window.after_idle(lambda: content.master.yview_moveto(1))

    if current["image_model"].strip():
        separate_switch.select()
    else:
        toggle_image_fields()
    separate_switch.configure(command=toggle_image_fields)
    username_entry.focus_set()

    def report(text):
        ui(lambda: message_label.configure(text=text))

    def fetch_models():
        base_url, api_key = base_entry.get(), key_entry.get()
        if not base_url.strip():
            report("Enter a base URL first.")
            return
        report("Fetching models...")

        def work():
            try:
                names = sorted(m.id for m in make_client(base_url, api_key).models.list().data)
            except Exception as exc:
                report("Could not fetch models: " + describe_error(exc))
                return
            report(f"{len(names)} model(s) found.")

            def fill():
                model_box.configure(values=names)
                if names and not model_box.get().strip():
                    model_box.set(names[0])
            ui(fill)

        threading.Thread(target=work, daemon=True).start()

    def test_connection():
        base_url, api_key, model = base_entry.get(), key_entry.get(), model_box.get()
        if not (base_url.strip() and model.strip()):
            report("Enter a base URL and a model first.")
            return
        report("Testing...")

        def work():
            try:
                reply = chat(make_client(base_url, api_key), model, "",
                             "Reply with the single word: ok").strip()
                report("Connection works. Reply: " + (reply or "(empty)"))
            except Exception as exc:
                report("Test failed: " + describe_error(exc))

        threading.Thread(target=work, daemon=True).start()

    def save():
        new = {
            "educake_username": username_entry.get().strip(),
            "educake_password": password_entry.get(),
            "base_url": base_entry.get().strip(),
            "api_key": key_entry.get().strip(),
            "model": model_box.get().strip(),
            "temperature": temperature_entry.get().strip(),
            "image_base_url": image_base.get().strip(),
            "image_api_key": image_key.get().strip(),
            "image_model": image_model.get().strip() if separate_switch.get() else "",
        }
        if not separate_switch.get() and image_model.get().strip():
            new["inactive_image_model"] = image_model.get().strip()
        if not all([new["educake_username"], new["educake_password"], new["base_url"], new["model"]]):
            report("Educake username, password, base URL and model are required.")
            return
        try:
            if new["temperature"]:
                float(new["temperature"])
        except ValueError:
            report("Temperature must be a number, or empty.")
            return

        try:
            save_settings(new)
        except OSError:
            report("Could not save settings. Check the folder's write permissions.")
            return
        saved.update(new)
        window.destroy()

    fetch_button.configure(command=fetch_models)
    test_button.configure(command=test_connection)
    save_button.configure(command=save)

    window.protocol("WM_DELETE_WINDOW", window.destroy)
    root.wait_window(window)
    return saved or None


def build_window(settings: dict) -> QuizWindow:
    tk.set_appearance_mode("dark")
    window = QuizWindow(settings)
    if not (settings["educake_username"] and settings["educake_password"] and settings["model"]):
        window.after_idle(window.edit_settings)
    return window


if __name__ == "__main__":
    build_window(load_settings()).mainloop()

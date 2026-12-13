"""EduAnswer - OpenAI-compatible variant.

Logs into Educake with the student's own session, downloads a quiz, and asks
any OpenAI-compatible /chat/completions endpoint for the answers.
"""

import base64
import json
import os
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
[{"id": "<the id you were given>", "answer": "<shortest correct answer>"}]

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

root = tk.CTk()
root.geometry("430x720")
root.minsize(400, 600)
root.title(APP_TITLE)
root.grid_columnconfigure(0, weight=1)

settings = load_settings()
label_font = tk.CTkFont(size=12, weight="bold")

title_label = tk.CTkLabel(root, text="EduAnswer", font=tk.CTkFont(size=23, weight="bold"))
status_label = tk.CTkLabel(root, text="Paste an Educake quiz URL to start.", wraplength=390)
status_label.grid(row=1, column=0, padx=10, sticky="ew")

url_row = tk.CTkFrame(root, fg_color="transparent")
url_row.grid(row=2, column=0, padx=10, pady=8, sticky="ew")
url_row.grid_columnconfigure(0, weight=1)

url_entry = tk.CTkEntry(url_row, corner_radius=30, border_color="purple", border_width=2,
                        fg_color="gray20", placeholder_text="Paste the quiz URL")
url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))

start_button = tk.CTkButton(url_row, width=90, corner_radius=30, text="Confirm",
                            fg_color="gray22", border_color="purple", border_width=2,
                            hover_color="purple")
start_button.grid(row=0, column=1)

answers_box = tk.CTkScrollableFrame(root, width=390, corner_radius=12, fg_color="gray20",
                                    border_color="purple", border_width=2)
answers_box.grid(row=3, column=0, padx=10, pady=4, sticky="nsew")
root.grid_rowconfigure(3, weight=1)

search_row = tk.CTkFrame(root, fg_color="transparent")
search_row.grid(row=4, column=0, padx=10, pady=(6, 0), sticky="ew")
search_row.grid_columnconfigure(0, weight=1)

search_label = tk.CTkLabel(search_row, text="No quiz loaded yet.")
search_label.grid(row=0, column=0, sticky="w")
search_entry = tk.CTkEntry(search_row, width=70, corner_radius=30, border_color="purple",
                           border_width=1, placeholder_text="No.")
search_entry.grid(row=0, column=1)

search_answer = tk.CTkLabel(root, text="", corner_radius=12, fg_color="gray20",
                            border_color="purple", border_width=2, wraplength=380)
search_answer.grid(row=5, column=0, padx=10, pady=6, sticky="ew")
search_answer.grid_remove()

settings_button = tk.CTkButton(root, width=100, corner_radius=30, text="Settings",
                               fg_color="gray22", border_color="purple", border_width=2,
                               hover_color="purple")
settings_button.grid(row=6, column=0, padx=10, pady=(0, 10), sticky="e")

title_label.grid(row=0, column=0, pady=8)

results: dict[int, str] = {}


ui_queue: queue.Queue = queue.Queue()


def ui(callback):
    # Tk must be touched from the main thread only, so workers post callbacks here.
    ui_queue.put(callback)


def pump_ui():
    # Keep the timer alive first: windows opened with wait_window() run their own
    # event loop, and settings callbacks must still get through while they do.
    root.after(50, pump_ui)
    while True:
        try:
            ui_queue.get_nowait()()
        except queue.Empty:
            break


def set_status(text: str):
    ui(lambda: status_label.configure(text=text))


def show_results(rows: list[tuple[int, str]]):
    for child in answers_box.winfo_children():
        child.destroy()
    results.clear()

    for number, answer in rows:
        results[number] = answer
        frame = tk.CTkFrame(answers_box, corner_radius=12, fg_color="gray20",
                            border_color="purple", border_width=1)
        frame.pack(fill="x", pady=2)
        tk.CTkLabel(
            frame, text=f"Q{number}. {answer}" if answer else f"Q{number}. No answer received",
            anchor="w", justify="left", wraplength=340,
            text_color="white" if answer else "gray60",
        ).pack(fill="x", padx=12, pady=6)

    search_label.configure(text=f"{len(rows)} question(s) in this quiz. Search for question ")


def show_search_answer(text: str):
    search_answer.configure(text=text)
    search_answer.grid()


def search_answer_by_number(_event=None):
    try:
        number = int(search_entry.get())
    except ValueError:
        show_search_answer("Type a question number.")
        return
    show_search_answer(results.get(number) or f"Question {number} could not be found.")


search_entry.bind("<KeyRelease>", search_answer_by_number)


# ----------
# SETTINGS WINDOW
# ----------

def open_settings(current: dict) -> dict | None:
    window = tk.CTkToplevel(root)
    window.title("Settings")
    window.geometry("520x680")
    window.minsize(460, 420)
    window.transient(root)
    window.grab_set()

    saved: dict = {}

    content = tk.CTkScrollableFrame(window, fg_color="transparent")
    content.pack(fill="both", expand=True, padx=4, pady=(4, 0))

    def entry(**kwargs):
        return lambda parent: tk.CTkEntry(parent, fg_color="gray20", border_color="purple", **kwargs)

    def row(label, factory, value=""):
        # The widget must be created inside the frame, or pack stacks it in the window.
        frame = tk.CTkFrame(content, fg_color="transparent")
        frame.pack(fill="x", padx=8, pady=3)
        tk.CTkLabel(frame, text=label, width=110, anchor="w").pack(side="left")
        widget = factory(frame)
        widget.pack(side="left", fill="x", expand=True)
        if isinstance(widget, tk.CTkComboBox):
            widget.set(value)
        else:
            widget.insert(0, value)
        return widget

    def hint(text):
        tk.CTkLabel(content, text=text, font=tk.CTkFont(size=10), text_color="gray60",
                    anchor="w", wraplength=440).pack(fill="x", padx=(126, 8))

    def section(text):
        tk.CTkLabel(content, text=text, font=label_font, anchor="w").pack(fill="x", padx=8, pady=(12, 2))

    section("Educake login")
    username_entry = row("Username", entry(), current["educake_username"])
    password_entry = row("Password", entry(show="*"), current["educake_password"])

    section("AI connection")
    base_entry = row("Base URL", entry(), current["base_url"])
    key_entry = row("API key", entry(show="*"), current["api_key"])
    hint("Leave the key empty for local servers that need none.")

    model_box = row("Model", lambda parent: tk.CTkComboBox(
        parent, values=[], fg_color="gray20", border_color="purple",
        dropdown_fg_color="gray20"), current["model"])

    model_row = tk.CTkFrame(content, fg_color="transparent")
    model_row.pack(fill="x", padx=(126, 8), pady=(4, 4))
    fetch_button = tk.CTkButton(model_row, text="Fetch models", width=110, fg_color="gray22",
                                border_color="purple", border_width=2, hover_color="purple")
    fetch_button.pack(side="left")
    test_button = tk.CTkButton(model_row, text="Test connection", width=120, fg_color="gray22",
                               border_color="purple", border_width=2, hover_color="purple")
    test_button.pack(side="left", padx=6)

    temperature_entry = row("Temperature", entry(), current["temperature"])
    hint("Leave empty for models that reject the parameter.")

    section("Image questions")
    separate_switch = tk.CTkSwitch(content, text="Use a separate connection for images")
    separate_switch.pack(fill="x", padx=8, pady=4)

    image_base = row("Image base URL", entry(), current["image_base_url"])
    image_key = row("Image API key", entry(show="*"), current["image_api_key"])
    image_model = row("Image model", entry(), current["image_model"])
    image_rows = [image_base.master, image_key.master, image_model.master]

    def toggle_image_fields():
        for frame in image_rows:
            if separate_switch.get():
                frame.pack(fill="x", padx=8, pady=3)
            else:
                frame.pack_forget()

    separate_switch.configure(command=toggle_image_fields)
    if current["image_model"].strip():
        separate_switch.select()
    toggle_image_fields()

    footer = tk.CTkFrame(window, fg_color="transparent")
    footer.pack(fill="x", padx=12, pady=(4, 10))
    message_label = tk.CTkLabel(footer, text="", wraplength=470, justify="left")
    message_label.pack(fill="x")
    save_button = tk.CTkButton(footer, text="Save", fg_color="gray22", border_color="purple",
                               border_width=2, hover_color="purple")
    save_button.pack(pady=(6, 0))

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
        if not all([new["educake_username"], new["educake_password"], new["base_url"], new["model"]]):
            report("Educake username, password, base URL and model are required.")
            return
        try:
            if new["temperature"]:
                float(new["temperature"])
        except ValueError:
            report("Temperature must be a number, or empty.")
            return

        save_settings(new)
        saved.update(new)
        window.destroy()

    fetch_button.configure(command=fetch_models)
    test_button.configure(command=test_connection)
    save_button.configure(command=save)

    window.protocol("WM_DELETE_WINDOW", window.destroy)
    root.wait_window(window)
    return saved or None


# ----------
# MAIN WINDOW WIRING
# ----------

running = threading.Event()


def start_quiz():
    global settings
    if running.is_set():
        return
    url = url_entry.get().strip()
    if not url:
        set_status("Paste an Educake quiz URL first.")
        return
    if not settings["model"].strip():
        set_status("Set up a model in Settings first.")
        return

    running.set()
    start_button.configure(state="disabled")
    root.configure(cursor="watch")

    def work():
        try:
            rows, warnings = answer_quiz(url, settings, set_status)
        except EducakeError as exc:
            set_status(str(exc))
        except Exception as exc:
            set_status(describe_error(exc))
        else:
            ui(lambda: show_results(rows))
            message = "Done. Answers are not always correct - check them."
            set_status(" ".join([message] + warnings))
        finally:
            ui(lambda: (running.clear(), start_button.configure(state="normal"),
                        root.configure(cursor="")))

    threading.Thread(target=work, daemon=True).start()


def open_settings_clicked():
    global settings
    new = open_settings(settings)
    if new:
        settings = new
        set_status(f"Saved. Using {settings['model']}.")


start_button.configure(command=start_quiz)
settings_button.configure(command=open_settings_clicked)

if not (settings["educake_username"] and settings["educake_password"] and settings["model"]):
    ui(open_settings_clicked)

pump_ui()
root.protocol("WM_DELETE_WINDOW", lambda: (root.destroy(), os._exit(0)))
root.mainloop()

# EduAnswer

A Windows desktop app that reads an Educake quiz with your own student account and
asks **any OpenAI-compatible model** for the answers.

Fork of [kJustCoding/EduAnswer](https://github.com/kJustCoding/EduAnswer), rewritten
around `/chat/completions` instead of one hard-coded AI vendor: OpenAI, OpenRouter,
Groq, LM Studio, Ollama, vLLM or anything else that speaks the same protocol.

## What it does

1. Logs into Educake with the credentials you saved - XSRF token, login POST, then
   the session JWT.
2. Reads the quiz JSON for the ID in the URL you paste.
3. Sends every text question and its choices to the text model in one request and
   asks for a JSON array of `{"id", "answer"}`.
4. Downloads each question image through your own Educake session and sends the
   image data itself to the image model, so images behind the login still work.
5. Validates the reply and shows the answers in quiz order. Questions that come
   back missing or unparseable are marked instead of silently dropped.

Only the questions, the choices and the images are sent to the AI provider. Your
Educake password and session cookies never leave your machine.

## Install

**Prebuilt:** download `EduAnswer.exe` from the [latest release](../../releases/latest)
and run it. Windows 10 or 11, nothing else needed.

**From source:**

```
pip install -r requirements.txt
python EduAnswer.py
```

Python 3.12 or newer.

## Setup

The settings window opens on first start and from the **Settings** button later.

| Field | Notes |
| :--- | :--- |
| Educake username / password | Your normal Educake student login. |
| Base URL | The API root, e.g. `https://api.openai.com/v1` or `http://localhost:1234/v1`. |
| API key | Leave empty for local servers that don't check one. |
| Model | Type it, or press **Fetch models** to list what `GET /models` returns. |
| Temperature | `0.1` by default. Leave it empty for models that reject the parameter. |
| Separate connection for images | Off = the text model answers image questions too. On = the image model gets its own base URL, key and model ID. |

**Test connection** sends one short prompt to the model in the form and reports the
reply or the concrete error. Nothing is written to disk until you press **Save**.

### Quiz URLs

Paste the URL from your browser:

```
https://my.educake.co.uk/my-educake/quiz/196512757
```

A trailing `/true` is fine - only the numeric quiz ID is used.

## Settings file

Settings live in `settings.json` next to the script (or next to the exe):

```json
{
  "educake_username": "you@example.com",
  "educake_password": "plain text",
  "base_url": "https://api.openai.com/v1",
  "api_key": "sk-...",
  "model": "gpt-4.1-mini",
  "temperature": "0.1",
  "image_base_url": "",
  "image_api_key": "",
  "image_model": ""
}
```

> **Warning:** this is plain JSON. The Educake password and any API key in it are
> readable by anything that can open the file. Keep it off shared drives and out of
> version control - `.gitignore` already excludes it.

## Troubleshooting

| Message | Likely cause |
| :--- | :--- |
| The API key was rejected (401) | Key is wrong, expired, or belongs to another provider. |
| This key may not use that model (403) | The key lacks access to the model you picked. |
| Model or endpoint not found (404) | Model ID typo, or the base URL is missing `/v1`. |
| Rate limit reached (429) | Wait, or use a different key/provider. |
| The AI server did not respond in time | Slow server or a very large quiz - try again or split the quiz. |
| Could not reach the AI server | Wrong host/port, server not running, or no connection. |
| The model did not return usable JSON | Model too small or too chatty - pick another model. |
| Educake login failed | Check the username and password in Settings. |
| Could not read that quiz | Bad URL, or the account isn't enrolled in that quiz. |

## Build the executable

```
pip install -r requirements.txt pyinstaller
pyinstaller --onefile --noconsole --name EduAnswer --icon images/EduAnswerLogo.ico EduAnswer.py
```

The result is `dist/EduAnswer.exe`.
[`.github/workflows/build.yml`](.github/workflows/build.yml) runs the same command
on a Windows runner and uploads the exe as an artifact.

## Limitations

- Answers come from an AI model and are not always correct. Check them.
- Image questions only work if the chosen model accepts image input.
- Each group of questions goes out as a single request, so a server with a small
  context window fails the whole group instead of returning partial answers.
- No streaming and no cancel button; one quiz runs at a time.
- Windows only. The old Linux and macOS builds are gone.

## Disclaimers

This began as a learning project about HTTP sessions, XSRF tokens, JWTs and API
calls, and that is still the point. It changes nothing on Educake's servers: it
reads quiz data your own account can already access and asks an AI model about it.

What you do with the answers is your responsibility, not the authors'. Using it to
cheat on schoolwork is your call and your risk.

## License

GPL-3.0, inherited from the upstream project. See [LICENSE](LICENSE).

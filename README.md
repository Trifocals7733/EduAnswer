# EduAnswer

EduAnswer is a Windows app for reviewing Educake quizzes alongside your browser. Paste a quiz link to see suggested answers in question order, jump to a question, or find answers the model missed. EduAnswer doesn't submit anything to the quiz.

**[Download EduAnswer.exe for Windows x64](https://github.com/Trifocals7733/EduAnswer/releases/latest/download/EduAnswer.exe)** · [Release notes and SHA-256 checksum](https://github.com/Trifocals7733/EduAnswer/releases/latest) · [Windows build](https://github.com/Trifocals7733/EduAnswer/actions/workflows/build.yml)

You'll need your own Educake student account and access to a model that supports the OpenAI-compatible `/chat/completions` endpoint. A local server works too. Check your school's rules before sharing quiz content with a provider. Model answers can be wrong.

## First run

1. Save `EduAnswer.exe` in a private folder you can write to, then run it. The download includes Python. To update, close the app and replace the executable in the same folder.
2. In **Settings**, enter your Educake username and password. Choose a **Base URL** and enter the API key for that server. For OpenAI, use `https://api.openai.com/v1`. For LM Studio with its local server running, try `http://localhost:1234/v1`. Leave the key blank only if the server doesn't require one.
3. Click **Fetch models** or type a model ID. **Test connection** sends a short prompt to that model, not an Educake login request. Click **Save**.
4. Open a quiz in your browser, copy its address, paste it into EduAnswer and click **Get answers**. A link ending in `/quiz/123456/true` works too.

> **Privacy:** `settings.json` stores your password and API keys in plain text beside the executable or script. Don't share that file, include it in bug reports or put it in a synced folder. Educake receives your login. The configured model servers receive question IDs, text, choices and, where applicable, images. Use servers you trust. Hosted providers may charge for requests.

## Reviewing a quiz

<img src="images/answers.png" width="360" alt="EduAnswer with sample biology answers, question 4 selected and question 9 marked Not answered">

| To… | Use… |
| --- | --- |
| Find a question | Type its number in **Jump to** or click the row. |
| Move through answers | Press ↑ or ↓ while the list or **Jump to** has focus. |
| Copy the selected answer | Click **Copy answer**. The question number isn't copied. |
| Find a missing answer | Click the **unanswered** count. It wraps to the first gap after the last one. |
| Change quizzes | Click **New quiz**. **Cancel** returns to the list before you submit a new link. |

Only one quiz runs at a time. Starting a new request clears the old answers so you can't accidentally copy one after a failed request.

## Connection and answer problems

| Problem | What to check |
| --- | --- |
| Educake login or quiz access fails | Sign in with the same account in your browser and check that you can open the link. |
| **Fetch models** fails | Check the base URL and key. If the server doesn't expose `/models`, type the model ID manually. |
| 401, 403 or 404 from the model server | Check the key, model permissions and endpoint path. Many servers require `/v1` in the base URL. |
| The model rejects temperature | Clear **Temperature** in Settings to omit the parameter. |
| Image answers are missing | Choose a model that accepts images. Under **Model options**, enable a separate connection for images if needed. Blank image URL and key fields reuse the main connection's values. |
| Timeout or unusable JSON | Text questions and image questions are sent in separate batches. Check the model's context limit and whether it can return a JSON array. |

## Run from source

From the repository root in PowerShell, with Python 3.12 and Tk installed:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe EduAnswer.py
```

## Test and build on Windows

The tests open temporary windows and use sample data. They don't need an Educake account or model server.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --onefile --noconsole --name EduAnswer --collect-data customtkinter --icon images/EduAnswerLogo.ico EduAnswer.py
```

The executable is `dist/EduAnswer.exe`. The [GitHub Actions workflow](.github/workflows/build.yml) tests and packages Windows builds. Pushing an annotated `v*` tag also publishes the executable and its checksum, using the tag message as release notes.

To verify a download, run `Get-FileHash .\EduAnswer.exe -Algorithm SHA256` in PowerShell and compare the hash with `EduAnswer.exe.sha256` from the same release.

## License

Forked from [kJustCoding/EduAnswer](https://github.com/kJustCoding/EduAnswer). Licensed under [GPL-3.0](LICENSE).

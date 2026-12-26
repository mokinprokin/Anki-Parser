# ⚡ Anki Clipboard Agent (`anki_parser`)

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Managed by uv](https://img.shields.io/badge/managed%20by-uv-261230?style=flat-square&logo=astral&logoColor=white)](https://astral.sh/uv)
[![Anki](https://img.shields.io/badge/AnkiConnect-Integrated-007acc?style=flat-square)](https://apps.ankiweb.net/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg?style=flat-square)](LICENSE)

An autonomous background clipboard agent that parses LLM-generated vocabulary cards and adds them directly into your local **[Anki](https://apps.ankiweb.net/)** decks via [AnkiConnect](https://git.sr.ht/~foosoft/anki-connect).

**No UI. No manual file imports. Just copy (`Ctrl+C`) and confirm.**

---

## 🔄 How It Works

```markdown
[ AI Output (ChatGPT / Claude / LM Studio) ]
                  │
                  ▼ (User hits Ctrl + C)
       [ OS System Clipboard ]
                  │
                  ▼ (Detected)
    [ Anki Clipboard Agent (Background) ]
                  │
         ┌────────┴────────┐
         ▼                 ▼
[ Duplicate Cache ]   [ Deck Check & Match ]
(Skip Existing)       (Refresh + Suggest Typo Fix)
                  │
                  ▼
 [ Native Windows Toast Confirmation (Add / Dismiss) ]
```

1. Ask an AI to generate cards using the delimiter format below.
2. Copy the output with `Ctrl+C`.
3. The agent splits cards by their `===DECK: ...===` headers, skips duplicates, and validates each deck that has new cards.
4. If a deck name doesn't match an existing Anki deck, it refreshes the deck list and asks whether to use the closest match (`Yes` / `No`).
5. Confirm once (`Add` / `Dismiss`) to import all accepted cards into their respective decks, and the clipboard is cleared automatically.

---

## 🧠 LLM System Prompt Protocol

Format generated cards using these delimiters:

```markdown
===DECK: [Deck Name if specified, e.g. English]===
===FRONT===
[Definition, fill-in-the-blank examples, or collocations without the target word]
===BACK===
[Target word/phrase accompanied by phonetic transcription or translation]
===END===
```

📖 Full prompt rules and examples live in [`instruction.md`](instruction.md).

---

## 🛠️ Features

- **Multi-Deck Batches:** Supports multiple `===DECK: ...===` sections inside a single copied message, keeping each group of cards routed to its own deck in order.
- **Smart Deck Validation & Suggestions:** Checks deck names strictly against Anki (case-sensitive). If a deck isn't found, it automatically re-checks the latest deck list from Anki in case you just created it, then suggests the closest matching deck with a `Yes` / `No` prompt.
- **Partial Batch Control:** If you reject a suggested deck (`No`), only the cards for that deck are skipped — valid and accepted decks are still imported.
- **Built-in Duplicate Protection:** Tracks existing card backs in memory and skips duplicates automatically (and skips deck checks for sections containing only duplicates).
- **One-Time Import Confirmation:** After resolving any unknown decks, asks to confirm the import once (`Add` / `Dismiss`) and commits all remaining decks without repeated prompts.
- **Safe Startup Without Anki:** If Windows starts before Anki is opened, the agent shows a single notification and waits quietly in standby instead of crashing.
- **Background Diagnostics:** Logs events and any unexpected errors to `%LOCALAPPDATA%\AnkiParser\worker.log`, even when running silently with no console window.
- **Clean Text Pipeline:** Strips HTML tags and extra whitespace before saving and caching cards.
- **Native Windows Toasts & Audio:** Uses Windows 11 toast notifications with sound cues and confirmation buttons.

---

## 🪟 Windows Installer (Recommended)

A standalone installer (`dist\AnkiAgentSetup.exe`) is included so you can install the agent without installing Python or `uv`:

1. Run `dist\AnkiAgentSetup.exe`.
2. Choose the installation folder (defaults to `%LOCALAPPDATA%\Programs\Anki Agent`, no administrator rights required).
3. Tick **Allow Anki Agent to start automatically with Windows** if you want it added to Windows Startup.
4. Click **Install**. You can remove it anytime from **Windows Settings → Apps**.

To rebuild the installer from source (with `pyinstaller` installed in `.venv`):

```powershell
powershell -ExecutionPolicy Bypass -File installer\build.ps1
```

---

## 📋 Prerequisites

1. **Anki Desktop** (running when you import cards).
2. **AnkiConnect Add-on:**
   - Open Anki → Tools → Add-ons → Get Add-ons...
   - Enter code: `2055492159`
   - Restart Anki (runs on `http://127.0.0.1:8765`).

---

## ⚙️ Local Development & CLI Setup (Optional)

```powershell
# 1. Clone repository
git clone https://github.com/mokinprokin/AnkiParser.git
cd AnkiParser

# 2. Sync dependencies
uv sync

# 3. Run the background agent or register legacy Startup script
uv run python -m anki_parser.worker
uv run anki_parser
```

### Environment Configuration (`.env`)

You can override defaults with a `.env` file placed next to `AnkiClipboardAgent.exe`, in `%LOCALAPPDATA%\AnkiParser\.env`, or in `src\anki_parser\core\.env`:

```env
ANKI_CONNECT_URL=http://127.0.0.1:8765
DEFAULT_DECK=Default
REQUEST_TIMEOUT=5
```

---

## 📄 License

Distributed under the MIT License.

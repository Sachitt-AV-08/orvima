# Orvima

**Give your AI your computer. Keep the final say.**

Orvima lets Claude, Cursor or any other MCP app work in your browser, your apps and your phone. Ask once and it does the job. When a step looks risky, such as sending, paying or deleting, it stops and waits for you.

It is open source and runs on your own machine.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
[![Version 0.4.0](https://img.shields.io/badge/version-0.4.0-blue.svg)](pyproject.toml)
[![CI](https://github.com/Sachitt-AV-08/orvima/actions/workflows/ci.yml/badge.svg)](https://github.com/Sachitt-AV-08/orvima/actions/workflows/ci.yml)

## Three ways to use it

**Connect the AI you already have.** Orvima is an MCP server, so Claude, Cursor, VS Code and others can use its tools. See [Connect your AI app](#connect-your-ai-app).

**Talk to it in Orvima Chat.** One box with five modes: Chat, Device, 3D model, Image and Clip. Type, or press Call and speak. Previews open beside the conversation, and code opens in an [IDE](#the-ide) of its own. Try it at [orvima.in/chat](https://orvima.in/chat/), or point it at your own Orvima in Settings. With the voice extra installed, Call works on your own computer: Whisper listens, your AI model answers, and Orvima speaks. Answers are written and spoken as they come.

**Take it with you.** There is a [laptop app for Windows](#the-laptop-app-windows) and a [phone app for Android](#the-phone-app-android-early-preview).

## Quick start

```bash
# Windows (PowerShell)
irm https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.ps1 | iex

# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/Sachitt-AV-08/orvima/main/install.sh | sh
```

Then check it, and connect Claude Code:

```bash
orvima doctor
claude mcp add orvima -- orvima mcp
```

Try it with no browser, no internet and no keys:

```bash
orvima run "send a message to Acme support" --mode demo
```

To install from source:

```bash
git clone https://github.com/Sachitt-AV-08/orvima.git
cd orvima
python -m pip install -e ".[mcp]"
```

## What you can ask for

92 tools are there by default, and 110 with the voice extra. An AI picks the ones a job needs.

| Ask it to | Tools | What you need |
|---|---|---|
| **Use any website**: open, read, search, fill in, download, upload | 22 `browse_*` | Chrome, Edge or Brave |
| **Use your Android phone**: open apps, tap, type, read notifications | 19 `android_*` | A phone connected to your computer. Early preview |
| **Use apps on your PC**: open, read the window, click, type | 6 `desktop_*` | New. Tried on Windows 11 so far |
| **Show you things on your screen**: circle, underline, point, label, draw | 3 `screen_*` | Windows only. It never clicks |
| **Read pictures, scans and video** | 11 `vision_*` | [Tesseract](https://github.com/tesseract-ocr/tesseract). Runs offline |
| **Send and read messages**, or save a mail as a draft | 5 `whatsapp_*`, 3 `mail_*` | WhatsApp Desktop with [parley](https://github.com/Sachitt-AV-08/parley); your mail server settings |
| **Talk, listen and make calls** | 18 more `voice_*`, plus 2 for phone calls | The voice extra: `pip install -e ".[voice]"`. Group calls run in the browser, for up to 8 people. Calls to phone numbers need your own Twilio account, which charges you |
| **Ring your phone** when a job is done, with a report | `call_owner` | The phone app, linked to your Orvima |
| **Make 3D models, images and video** | 4 `media_*` | Forma for 3D. For images and two-second clips, an NVIDIA card with 6 GB or more: see [Pictures and clips](#pictures-and-clips) |
| **Find videos and music** | 2 `youtube_*`, 2 `music_*` | Internet |
| **Do maths and convert units** | 5 `math_*`, `unit_convert`, `science_constants` | Nothing |
| **Follow a reviewed recipe** (Errands) | 2 `goal_*` | Nothing |
| **Check how risky a step is** (Sentinel) | 3 `gate_*` | Nothing |

Every tool is described in [docs/api.md](docs/api.md).

### Pictures and clips

They are made on your own computer, with free models, and nothing is sent anywhere. Install PyTorch for your card, then the extra, then fetch the models once (about 4.5 GB):

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu128
pip install -e ".[image]"
orvima media setup
```

On an 8 GB laptop card a picture takes about half a minute and a clip about a minute. The models' own check for explicit pictures stays on.

### Show me how

Ask "Show me how to turn on battery saver" in Orvima Chat. Orvima opens the right page, circles the thing to press,
says it, and waits. You press it, and it shows you the next one. It never clicks or types for you while it shows.

- Windows only for now. Press Esc twice, or Stop on the sun, to end it.
- The AI you chose gets a picture of the window in front at each step, so close anything private first.

### The IDE

Open **IDE** in Orvima Chat. It holds several files in tabs, with colours and search. Ask for a change and you see what would be different, line by line, before you take it. Pages run in a preview beside the code.

### Nila, for meetings

Press **Meeting** in Orvima Chat. Nila listens through your microphone and keeps three lists that everyone can see: what was decided, what is to be done, and what is still open. Ask for a quote or a mail and Nila drafts it while you talk. Say "Nila, what have we decided?" and it answers aloud, or ask for ideas and it shows them as slides.

- Nothing is sent by voice. A draft goes out only when you press Send
- Speech becomes text on your computer (faster-whisper). The AI you chose reads that text. Nila's spoken words go to Microsoft's voice service
- It needs the voice extra and an AI key
- Nila can also go to online meetings by itself: paste a Google Meet, Teams or Zoom link, pick a time, or switch on your calendar. This needs your own [Vexa](https://github.com/Vexa-ai/vexa) server, a separate open program. Nila says in the chat that it is there and leaves when anyone writes "stop". It has been tested with a stand-in server, not yet in a real call
- This is a first version. It has been tested with recorded practice meetings, not yet with a room full of people, and it can't hear you while it is speaking

### The sun, and drawing on your screen

While Orvima works, its window can be away. A small sun at the bottom of the screen says what it is doing and when it needs your yes. Click it to come back. When a job opens an app, Orvima's own window falls into a small black hole there and becomes the sun.

- Ask "show me where to click" and Orvima circles it on your screen and says a line about it. You can draw too
- Press Windows + Alt + O in any program and Orvima comes up, ready to type. Press it again and it goes away
- On Android, add the Orvima button to the panel you pull down from the top. It opens the chat from any app. Hold Orvima's icon for a meeting with Nila
- The sun can never say yes for you. It takes you to the question
- Settings turns off the sun, the black hole and the movement, each by itself. If Windows is set to show no animation effects, nothing moves until you turn Movement on
- On Windows with the laptop app, and on Android with the phone app

### Your work

Press **Your work** in the side menu of Orvima Chat, on your own Orvima.

- **Regular:** jobs that run by themselves, like the weather at 8 each morning, and what they found
- **Done:** every job you gave Orvima, what it asked before acting, and what you answered. Say how long a job takes you by hand and it adds up the time you got back. It downloads as a sheet
- **Remembers:** what Orvima keeps in mind about you. Only you can add to it

It's kept on your computer. You can delete a line, clear the list or turn it off. Regular jobs run only while Orvima is open.

## How it knows when to stop

Sentinel checks each step before it happens. Reading a page or typing a word goes straight through. Sending, paying, deleting or running something waits for you.

- **It lives in code, not in the prompt.** A long chat can push your instructions out of an AI's memory. It cannot push out Sentinel.
- **It decides on your machine.** The default rules use no AI and no internet.
- **If it breaks, it says no.** A missing policy, a crash or a timeout holds the action.
- **A yes is only for that step.** Approving "place your order" does not approve "delete account", and an old approval expires.
- **Browser steps are checked afterwards.** Actions report whether the page really changed.

Sentinel follows rules, so it is wrong in both directions: it will hold some harmless clicks and can miss a risky one. It also only sees actions that go through Orvima. Do not use it for anything you cannot undo.

## The laptop app (Windows)

Orvima in a window of its own, with an icon by the clock. It needs no Python and no administrator, and it uses the Edge or Chrome you already have. Closing the window leaves it running, so standing jobs carry on. Quit is on the icon.

Download `Orvima-Setup` from the [latest release](https://github.com/Sachitt-AV-08/orvima/releases/latest) and open it. To build the installer yourself you need [Inno Setup](https://jrsoftware.org/isinfo.php):

```bash
pip install ".[app,mcp,voice,cache]" yt-dlp pyinstaller
python packaging/laptop/build.py
```

It is not signed, so Windows warns about an unknown publisher the first time. Other programs on your computer cannot use its server or give a yes: that takes a password made each time it starts, which only its window has.

3D models work straight away: the first one fetches [Forma](https://github.com/wrong-nebula/forma), a free 3D tool of half a megabyte. Pictures and clips need the [picture engine](#pictures-and-clips) in a Python on the same computer, which the app finds by itself.

To connect an AI app to it without Python, use `orvima-cli.exe` from its folder in place of `orvima` below.

## The phone app (Android, early preview)

The same look as the chat, with a short setup the first time. Add a free AI key, choose what it may use, and hear a test call. What works depends on what you allow:

| You allow | Orvima can |
|---|---|
| Nothing | Search YouTube, Google, Maps, Spotify and others, open apps, show the way, and open today's scores, weather and news |
| An AI key | Answer you, typed or spoken |
| The microphone | Hear you, in the chat and in a meeting with Nila on your linked computer |
| "See the screen and press things" | Do longer jobs in your apps, or circle what to press and let you press it. It asks before it sends, pays or deletes |
| Show over other apps, and share the screen each time it asks | Circle what to press in any app while you do the pressing. The AI you chose gets a picture at each step |

**Link it to your computer.** In Orvima on the computer, open Settings and press "Link my phone". On the phone, open the Phone tab, press "Link to my computer" and scan the code. Both have to be on the same network. Then:

- **From the phone, use the computer**: see its screen, press, scroll and type, or say "on my laptop, open the report". When a job there needs a yes, the question comes to the phone, and it takes a held press
- **From the computer, reach the phone**: it rings like a normal call when a job is done, and can ask you to open a page
- **The phone speaks with the computer's voice**, when the computer is on and near
- What goes between them is encrypted, and each side checks it is talking to the other. The code works once, for five minutes. Remove a phone at any time in the computer's Settings

**Good to know**

- **A clear voice in your language.** It speaks with the phone's own male voices, the same kind of voice in English, Hindi, Telugu,
  Kannada and Tamil. A deeper Studio voice (145 MB, English and Hindi) can be turned on in Settings. It starts a little later.
- **Some phones switch the screen permission off by themselves**, seconds after a job starts, to protect you from harmful apps. Orvima doesn't try to get round that. It tells you, and everything else in the table, and the link, goes on working
- Your AI key goes straight to the service it belongs to
- It is an early preview, `app-debug.apk` on the [latest release](https://github.com/Sachitt-AV-08/orvima/releases/latest), or built from source. It is not on Google Play. Google's rules don't allow AI apps to control the screen there

```bash
cd android-daemon
gradle assembleDebug      # needs the Android SDK and Java 17
```

What it uses from others is in [THIRD_PARTY.md](android-daemon/THIRD_PARTY.md).

## Connect your AI app

**Claude Desktop** (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows):

```json
{
  "mcpServers": {
    "orvima": {
      "command": "orvima",
      "args": ["mcp"],
      "type": "stdio"
    }
  }
}
```

**Claude Code:**

```bash
claude mcp add orvima -- orvima mcp
```

**Cursor** (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "orvima": {
      "command": "orvima",
      "args": ["mcp"],
      "type": "stdio"
    }
  }
}
```

**Copilot / VS Code** (`settings.json`):

```json
{
  "mcp": {
    "servers": {
      "orvima": {
        "command": "orvima",
        "args": ["mcp"],
        "type": "stdio"
      }
    }
  }
}
```

To run against the offline simulator instead of a real browser, add `"--mode", "demo"` to `args`.

## Approvals

How you start Orvima decides whether anything waits for you:

| Mode | Command | Gate status | Behaviour |
|------|---------|-------------|-----------|
| CLI unattended | `orvima run "goal"` | **none** (no gate constructed) | Every action runs without approval. No pauses, no gate. |
| AI app over MCP | `orvima mcp` | **on** | Only flagged actions wait for approval. Add `--watch` to get the approval page: see below. |
| API serve (Sentinel failed to load) | `orvima serve` | **degraded** (fail-closed) | Every action is refused until a human approves via the dashboard or `POST /api/approvals/{id}`. |
| API serve (normal) | `orvima serve` | **on** | Only flagged actions wait for approval; reads and safe actions proceed. Set `ORVIMA_API_TOKEN` to get the Approve buttons. |
| Explicit off | `ORVIMA_SENTINEL=off orvima serve` | **off** | Every action runs without approval. Deliberate escape hatch. |

**The approval page.** `orvima mcp --watch` makes a private link each time it starts and prints it:

```text
orvima: approve what Orvima asks about at http://127.0.0.1:8301/phone#token=...
```

Open it to see what is waiting and press Approve or Deny. Only a page opened with that link can say yes. Another program cannot, and Orvima's own browser tools refuse to open the page, so the AI cannot approve itself. When an AI app starts Orvima, the link is in that app's MCP log. To skip looking for it, set `ORVIMA_API_TOKEN` to a password of your own in the app's MCP settings, open `http://127.0.0.1:8301/phone` and enter it once. A second app gets a page on another port.

Keep the link to yourself, and out of the chat: anyone who has it can approve until that run ends.

Check the current mode at any time:

```bash
curl -s localhost:8301/api/gate/stats
# {"gate":"on","available":true,...}       <- judging is in force
# {"gate":"degraded","available":false,...} <- nothing is being judged, fail-closed
# {"gate":"off",...}                       <- deliberately unattended
```

If a session appears stuck, check `/api/gate/stats` first. A `degraded` gate means Sentinel failed to load - reinstall Orvima, or set `ORVIMA_SENTINEL=off` if you intentionally want no gate.

## CLI reference

```text
orvima [--browser {chrome,msedge,brave,chromium}] [--attach CDP_URL] [--headless] <command>
```

Run `orvima --help` to see every command. The main ones:

- `orvima demo` - offline tour.
- `orvima serve` - Orvima Chat in your browser at `http://127.0.0.1:8301`, with the control page at `/control` and the API.
- `orvima app` - the same chat in a window of its own (`pip install -e ".[app]"`).
- `orvima mcp` - stdio MCP server (`--mode {demo,real}`).
- `orvima run "goal"` - headless agent loop (`--mode`, `--max-steps`).
- `orvima keys add gemini` - save a free AI key (`gemini`, `nvidia`, `openrouter` or `kilo`), typed hidden. `orvima keys test` checks every model.
- `orvima crew "request"` - split a request into tasks and run them side by side (`--plan` only shows the split).
- `orvima every "weekdays 08:00" "request"` - a standing job. `orvima jobs` lists them and `orvima inbox` shows what they found.
- `orvima proxy --watch -- npx @playwright/mcp@latest` - put Orvima's stop in front of another MCP server. Tools it does not know wait for your yes.
- `orvima bench` - measure agent-loop task pass rate (no browser).
- `orvima doctor` - health check for browser, profile, port, LLM, MCP.

Global flags go before the command: `orvima --headless run "goal"`. `--headless` is CI/pod-friendly. `ORVIMA_ATTACH_TAB` names a single browser tab to avoid CDP handshake stalls on busy profiles.

## Several models, several tasks

With one or more keys saved, every run uses a pool of free models. Each step goes to the best one that is up and, when there is a screenshot, can see it. A model that is limited or down is rested and the step goes to another. One that is slow gets a rival, and the first answer is used. Keys are kept as plain text in `~/.orvima/keys`. On Gemini, use a project without billing: Google charges a project that has it. Free services may keep what you send them, so do not use them for private pages or screens.

`orvima crew` splits a request. Up to three lookups run at once, each in its own private browser that is signed in to nothing. Work on your screen, in your own browser or on your phone takes turns, because there is only one of each. A failed task stops only the tasks that need it. Everything goes through the same approvals as a single run, and it will not start with the gate off.

The same is available over HTTP: `POST /api/crew` with `{"goal": "..."}`, then `GET` or `DELETE /api/crew/{id}`, and `GET /api/models`.

## Use your own browser or your own model

Attach to a browser you already have running:

```bash
orvima --attach http://127.0.0.1:9222 mcp
```

`orvima serve` also has a control page at `http://127.0.0.1:8301/control` where you can watch the work live. With `ORVIMA_API_TOKEN` set, you can also pause it and approve steps.

For jobs Orvima runs by itself, save a free AI key with `orvima keys add gemini`, or use any OpenAI-compatible endpoint:

```bash
export ORVIMA_LLM_BASE=http://localhost:11434/v1   # Ollama, fully local
export ORVIMA_LLM_MODEL=llama3.1
```

## Quicker answers

Spoken sentences and the example questions can be kept for a while, so they come back at once. That is in memory, or in Redis:

```bash
pip install -e ".[cache]"
export ORVIMA_REDIS_URL=redis://localhost:6379/0
```

Your own questions are never kept there.

## What stays on your machine

Cookies, sessions and page contents stay on your computer, and Orvima only listens on `127.0.0.1` by default. The AI you connect still receives what it needs for the job, so choose a local model for anything private. Messages sent through orvima.in/chat go to Orvima's hosted server unless you point it at your own.

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
git clone https://github.com/Sachitt-AV-08/orvima.git
cd orvima
python -m pip install -e ".[dev,mcp]"

# Quality checks
ruff format .
ruff check .
pytest                                    # coverage gate: 75% line
```

- Python 3.10+ (3.11 preferred).
- Type hints and docstrings for public functions.
- New MCP tool: create it under `src/orvima/`, register in the module tool list, add tests in `tests/`, document in `docs/api.md`.

Report bugs and feature requests via GitHub Issues. Include reproduction steps, environment details (OS, Python, browser), and logs.

## License

MIT. Self-host it, fork it, run it on your own machines. See [LICENSE](LICENSE).

## Documentation

- [API Reference (MCP Tools)](docs/api.md)
- [Launch Announcements](docs/launch.md)
- [What changed](CHANGELOG.md)
- [Security Policy](SECURITY.md)
- [Disclaimer](DISCLAIMER.md)

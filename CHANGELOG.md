# Changelog

All notable changes to Orvima will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Skills. Orvima knows short, checked ways to do common jobs in Windows settings, folders, sheets, documents, browsers,
  screenshots, window layouts and web pages, and an AI is told one only when the job is about it. "Turn on dark mode" and
  "open my downloads" open the right page or folder at once, without asking an AI. Teach it your own by saying "learn how
  to fill in the leave form: open ..., then ...", or put a file in `~/.orvima/skills`. `orvima skills` lists them all.
  A skill never changes what asks you first
- Nila goes to online meetings by itself (Google Meet, Teams, Zoom) through your own Vexa server: from a link, at a time,
  or from your calendar. It tells the room first and leaves when anyone writes "stop"
- On Windows, Orvima clicks buttons by the name Windows gives them. When a window has enough names, steps are decided
  without a picture, which is faster, and the picture is always looked at before it says a job is done
- Small steps can be decided on your own graphics card, when Ollama has a fitting model and the card has room.
  Set `ORVIMA_LOCAL_BRAIN=off` to turn it off, or to a model's name to choose it
- A simple job is confirmed on your own computer, with nothing sent anywhere: Orvima reads back from Windows what each box
  holds and whether each switch is on. It does so only when it can account for every word of what you asked and every
  change in the window. Anything else is still judged from the picture
- The writing area of a word processor, the choices of a drop-down, replacing what a box holds and adding to it are all
  worked by name too, and read back the same way
- "Send "On my way" on WhatsApp to +91 …" is sent without any AI reading your chats: you are asked once, with the
  number and the words, and it is sent only when the box holds exactly those words for that number
- Google Calendar, Gmail, Drive and Tasks can be read without opening a browser, through Google's own `gwscli`, once you
  have signed in to it. They are read only when the job is about them, and what was read goes to the AI that does the
  job. Adding an event, a task or a mail draft asks you each time. Nothing can be sent, shared, changed or deleted
- Longer jobs get a second look before they are called done: an AI that is told only what you asked, what ran and what
  is on the screen. It can send the job back once. The idea is Google's Elephant-Goldfish Model
- Empty boxes are filled at once and without the keyboard, in the exact box the job is about. If you go to another
  window while a web form is being filled, the boxes that were next are still filled there, and nothing is pressed
- The window you have in front is left alone, and no AI is shown it, unless the job is about it. Orvima asks if it
  wants to work there all the same
- An app that the job names first is opened before any AI is asked, so nothing is pressed in the window you were in
- Orvima reads what an app shows of the work so far, such as the number in a calculator, plans up to eight steps at
  once, and presses the same button twice without your mouse
- `orvima live --voice` without a job listens for one, and opens the app you name while you are still talking. Nothing
  else is done before the sentence is over
- Orvima has a cursor of its own: a ring with an orange dot that flies to each button and says the step. Most named
  buttons are pressed without your mouse. It can be turned off with the other choices for the sun
- A job is no longer called done while a box it typed in is empty or holds something else
- Word processors and sheets: the page and the cells can be named, and your other windows are left alone
- Orvima learns from its own jobs which AI does well in which app, and asks that one first. The notes stay on this
  computer, hold nothing you typed, and can be read, deleted or turned off with `orvima learned`
- It also takes short lessons from them, such as which box to write in, and drops one that does not help
- Groq, Cloudflare, Inferway and Cohere can be added to the free services Orvima shares its work between
- When a planned set of steps has all worked, the picture is checked while the next step is still being worked out, so a
  finished job is confirmed sooner. An early yes counts only if the screen has not changed since
- The brain can search the web and read public pages and videos without a browser, through Agent Reach if you have it
- Kilo's `particle-1` as a second free model that can see, for when Google is at its limit

### Fixed
- The small model never types words that are not yours, and leaves a switch alone that is right already
- When two AI services went quiet at once, a step could wait 30 seconds. Others are now asked meanwhile
- A model that is gone from the free services was still asked first
- The safety check reads what a button is really called, not what the AI says it is called
- Items in an open menu are found by name, and a click in a menu is never judged by what lies behind it

## [0.4.0] - 2026-12-26

### Added
- Show me how: ask how to do something on your laptop and Orvima circles each thing to press, one step at a time. You press
- Faster calls and messages: answers are written and spoken as they come, and what was said can be kept for a while, in
  memory or in Redis with `ORVIMA_REDIS_URL`. Your own questions are never kept
- A new IDE in Orvima Chat: several files, tabs, search, and changes shown before you take them
- Movement in the chat and the phone app, which Settings turns off
- `orvima proxy --watch`: a page where you approve what the proxy holds. Before, nobody could
- The sun: when the laptop app's window is away, a small sun at the edge of the screen says what Orvima is doing, and
  when something needs your yes. Click it to come back. It can never say yes for you, and Settings turns it off
- A shortcut key: Windows + Alt + O calls the laptop app from any program, with the cursor in the message box, and
  sends it away again. It can be turned off in Settings, which also says when another program already uses it.
- The same on Android: a button for the pull-down panel opens the chat, ready to type, from any app, and holding
  Orvima's icon offers a question or a meeting with Nila.
- Link your phone to your computer from Settings with a QR code, on your own network. The phone can then see and steer
  the computer, give it jobs and answer what waits for a yes, and nothing else. Each phone can be removed at any time
- The phone app's side of that link: scan the code, then see and use your computer, or say "on my laptop, ...". The
  computer can ring the phone and ask it to open a page, also without the screen permission
- The phone app can circle what to press in any app without the screen permission: Android asks you to share the screen
- The black hole: when a job opens an app, Orvima's own window falls into a small one at the bottom of the screen and
  becomes the sun, on Windows and on Android. Settings turns it off, and it stays still where the system asks for less motion
- Drawing on the screen: Orvima can circle, underline, point at and label things anywhere on your screen, and say a line
  (`screen_point`, `screen_draw`, `screen_clear`). You can draw too, or open a whiteboard. Windows only
- Nila, a colleague for meetings: listens on your PC, keeps the notes, drafts the work, answers by name and shows ideas as
  slides. Nothing is sent until you press Send. Open it with Meeting in Orvima Chat
- Your work, in Orvima Chat on your own Orvima: a list of every job you gave it, what it asked before acting and what you
  answered, and the time you got back by your own numbers. It downloads as a sheet, and you can clear it or turn it off.
  It is kept on your computer only. Jobs from other AI apps and from meetings are not in it
- The same window sets up regular jobs, shows what they found, and shows what Orvima remembers about you
- A short setup the first time you open Orvima Chat: add a free AI key, choose the voice, try a first job
- The same setup in the phone app: an AI key, the permissions, its voice with a test call, and a practice question
- The phone app speaks with a deep voice of its own, made on the phone, once you fetch it (145 MB). Searching, opening apps
  and showing the way need no screen permission, and it does what you tell it by voice
- Orvima as a laptop app for Windows: its own window, an icon by the clock, and an installer that needs neither Python nor
  an administrator (`packaging/laptop`). Every action on its server needs a password made for that run
- `orvima serve` now opens Orvima Chat. The control page has moved from `/` to `/control`
- Free AI keys can be added, checked and removed in the chat's Settings
- 3D models, pictures and clips can be asked for in the chat, shown there and saved. For a 3D model, your AI writes it,
  looks at the result and corrects it
- `orvima crew "..."`: one request split into tasks that run side by side, on free models from Gemini, NVIDIA,
  OpenRouter and Kilo. `orvima keys add|list|test` saves and checks the keys.
- Desktop control: open apps, type, click, scroll and press keys, with approval before risky steps
- An action held for approval carries on once it is approved, in the window it was meant for or not at all
- Voice: hands-free call mode in the chat page

- `orvima live "..."`: a job on your PC that you can steer while it runs. Type or say a change and it changes course,
  dropping whatever it had decided before it heard you. Touch the mouse or keyboard and the PC is yours until you say
  go on. Esc twice stops it. Steps it is already sure of are done together
- `orvima every "weekdays 08:00" "..."`: standing jobs, with `orvima jobs` and `orvima inbox`. They only look unless
  you add `--mail` or `--browser`, and you hear from one only when it has something to tell
- `orvima remember` and `orvima forget`: what Orvima keeps in mind. Only you can add to it
- Routes for all of these under `/api/live`, `/api/standing`, `/api/inbox` and `/api/memory`

### Fixed
- The stop: button words in many more languages, drawings without words, buttons that changed after being read, the
  Delete key, script and `data:` addresses, phone addresses that call or message, and video addresses read as options
- The saved mail password is sent to your own mail server only, and is not shown with a question
- The phone app never says it did something it did not do, shows you how when you ask in any words, and says so when the
  phone itself switches its permission off in the middle of a job
- A yes always counts, also when it comes at once or the computer is slow to write it down
- A call from Orvima speaks as soon as you answer, and the report is no longer read aloud in the app as well
- Ask Orvima who made it, and it says A V Sachitt
- The phone app rings and vibrates for a call by itself. Some phones silence calls from apps that are not from a store
- The phone app needs only an AI key: it knows the service from it, says plainly what is missing, and never guesses an
  address. A key is no longer sent to Orvima's server. Linked to your computer, the phone speaks with Orvima's own voice
- A cancelled run stays cancelled when you ask for something new. One session does one thing at a time
- A cancel in the moment around a question could be lost. The run then waited on, and right after a yes the step still
  happened. Now a cancel always wins
- Chat says in plain words why the AI did not answer, instead of stopping without a word
- An AI has to ask before it turns on the microphone, and before it presses `#`, which deletes in Gmail
- The page where you answer another AI asks in plain words, has the glass look by day and night, and shows in its tab how many questions wait
- The control page and the small window show the whole message, address or amount before you say yes. The desktop pill
  opens that question instead of taking a yes for a name. All three have the glass look and plain words
- The phone's own stop knows the same words as the laptop's, and refuses a swipe that stays in place
- `orvima serve` starts after a plain install. A part it needs was not on the list
- A busy port, a second copy, no browser and no microphone are said in words, with what to do
- A model set with `ORVIMA_LLM_BASE` needs no key and is used before online ones, in chat, calls and meetings too
- `orvima proxy` works with servers that report progress, with npx on Windows and with every alphabet
- A PC that reconnects stays connected, and a guest cannot join under the name of your phone or PC
- `orvima.saas_api` no longer lets other websites or computers start browsers without `ORVIMA_API_TOKEN`
- Sound files and downloads never replace a file that is already there
- The phone app keeps "Answer", the open tab and typed text when it goes dark or is turned. It used to go back to "Do it"
- An AI working on your PC was sent the whole screen. It now gets the window in front and black for the rest, and
  never the window you talk to it from. When that cannot be told apart, it gets nothing
- "Open Notepad" could put new text into a note from before. It now starts an empty one
- Opened apps are brought to the front before anything is typed, also when they were already open behind the others
- Windows 11 Notepad received wrong letters. Where the text box can be read, each letter now waits for the one before,
  and the whole text is read back
- `orvima live` never started its first step when another program, or Git Bash, started it through a pipe
- Desktop clicks landed beside their target on scaled screens, and a missed click could be reported as sent
- The approval gate had gaps for desktop, phone and MCP actions
- Reading mail marked it as read
- Installers: work without Git, update an older install, and no longer report success after a failure

### Known limits
- Desktop control is new. On a real screen only opening an app and typing has been tried
- `orvima live` has typed one line into Notepad on one real PC, with a change halfway. `--voice` has been tested only
  with a pretend microphone
- Taking over with the mouse or keyboard, and Esc twice, work on Windows only. Elsewhere, Ctrl+C or `stop` in the
  terminal stops `orvima live`
- Standing jobs run only while an Orvima server is running
- Desktop jobs send pictures of the window they work in, with its tabs, to the AI service whose key you added.
  Working across two windows at once needs `ORVIMA_WHOLE_SCREEN=1`, which sends all of the screen

## [0.3.0] - 2026-10-26

### Added
- 60 MCP tools across 9 domains (Browse, Mail, WhatsApp, Voice, Media, Compute, Gate, Router, Vision)
- Sentinel probability score (0.0-1.0 calibrated approval likelihood) in GateResult
- Errands recipe-first routing in agent loop (cached plan replay before generative planning)
- Ollama planner fallback (independent AI assistant mode without cloud keys)
- Plan-aware gating: plan text flows through to Sentinel's risk escalation
- Voice personas: 5 (ultron, vision, crisp, calm, neutral), all male; SSML emotions via post-processing
- Vision module: 11 tools (OCR 92%+ conf, template match, faces, video frames/OCR/scene changes)
- Tesseract 5.5.3 + OpenCV 5.0.0 + Pillow vision stack
- Strong-request override (Jev-style user_requested) wired into agent loop
- Approval memory: exact previously-human-approved actions auto-approve
- Disclaimer.md + Security.md liability declarations
- Promo video: 35s master + 30s/15s/9:16 cuts + subtitles burned + VO mixed
- Branding guide (docs/branding.md), launch announcements (docs/launch.md)
- Starlette TestClient replaced with _SyncASGIClient shim (9 test files)
- Annotation tests expanded to all 60 tools
- W7/W9/W10-W20 audit warnings fixed

### Changed
- OCR confidence threshold 40 → 50 (92%+ on clean English text)
- Voice default persona: ultron → vision (BrianNeural male warm)
- Tool count: 49 → 60

## [0.2.0] - 2026-10-21

### Added
- 49 MCP tools across 8 categories (Browser, Mail, WhatsApp, Voice, Media, Compute, Science, Gate, Router)
- DOM-verified browser actions (`verified: true/false` in every response)
- Safety gates: automatic classification of destructive actions, human approval required, auto-expiry
- SaaS API: `/api/deploy` endpoint for on-demand browser sessions with CDP URLs
- MCP server with `--mode real` and `--browser chromium` support
- MCP server with `nest_asyncio` fix and running-loop fix
- Edge TTS voice tools with 3 styles and Ultron modulation (pitch -2.5st, reverb, metallic EQ)
- WhatsApp Web automation (send, read, media, contacts, groups)
- SMTP/IMAP mail tools with Brevo API fallback
- Self-hosted deployment support (Docker, Railway, VPS)

### Fixed
- MCP server async loop issues with `nest_asyncio.apply()`
- Browser launch race conditions
- Memory leaks in session management

### Security
- Safety gates enabled by default
- Destructive action classification (payments, deletes, form submits)
- Human approval required for destructive actions
- Auto-expiring approval requests
- No cloud dependencies by default

## [0.1.0] - 2026-10-15

### Added
- Initial MCP server implementation
- Basic browser tools (navigate, click, type, snapshot)
- Basic mail tools (SMTP/IMAP)
- Demo mode for testing
- Basic CLI interface

---

## Upgrade Guide

### From 0.1.x to 0.2.0

1. Update dependencies: `pip install -e . --upgrade`
2. Review new safety gate configuration
3. Update any custom tool integrations to handle `verified` field in responses
4. Configure environment variables for mail/WhatsApp/voice tools
## [0.2.1] - 2026-10-23

### Added
- vision_* module (11 tools): OCR + image recognition + video analysis, all local.
  - vision_ocr (multi-pass preprocessed + PSM auto-selection)
  - vision_ocr_region, vision_find_text, vision_describe, vision_match_template,
  vision_detect_faces (privacy-safe Haar-cascade)
  - vision_video_frames, vision_video_ocr, vision_video_scene_changes
  - vision_compare_ocr, vision_ocr_screenshot
- Local-first: Tesseract 5 + OpenCV, no network, no API keys. Tesseract
  binary auto-detected (env override ORVIMA_TESSERACT_PATH).
- Sentinel approval memory: exact actions previously approved by a human are
  auto-approved without re-prompting (risk=remembered); strong user requests
  can lift ask->allow but never block (jev-style user_requested).
- DISCLAIMER.md + liability section in SECURITY.md.
- Safety gate documented, fail-closed fallback preserved.

### Improved
- Sentinel integration: orvima.sentinel imports fixed (no longer requires
  top-level sentinel package; runs from bundled location).
- pyproject.toml adds opencv-python-headless, pytesseract, Pillow deps.
- All new tools carry full four-annotation hint sets.

## Unreleased

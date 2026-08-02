# Pigion Todo

Pigion is a private, voice-first todo assistant designed to run on a Raspberry Pi Zero 2 W named `pigion`. A desktop client transcribes locally with Whisper, and an iPhone Shortcut uses Apple Dictation. Only text is sent over Tailscale to the Pi. Gemini 2.5 Flash-Lite translates non-English input, interprets requests, and invokes tightly scoped todo tools.

## What is included

```text
iPhone (Dictation + Google Calendar sync) ─┐
                                           ├─ Tailscale ─> Pi FastAPI server ─> SQLite
Desktop (local Whisper + offline TTS) ─────┘                         │
                                                                    └─ Gemini API
```

- `src/pigion`: authenticated REST API, SQLite store, Gemini language normalization and todo agent
- `src/desktop_client`: microphone loop, local `faster-whisper` STT, and offline `pyttsx3` speech
- `iphone/SHORTCUT.md`: exact build recipe for the Siri-triggered **Todo** shortcut
- `deploy`: hardened systemd unit and Pi installer
- `tests`: storage, authentication, CRUD, and failure-path coverage

Supported assistant actions include adding, listing, editing, completing, cancelling, and deleting todos; checking the current local date or the weekday of a date; calculating date offsets and differences; interpreting relative deadlines; merging multiple todos into one scheduled block; explicitly allowing requested overlaps; synchronizing dated mutations to persistent Google Calendar events; prioritizing the list; and explaining a todo as practical steps. Before creating or merging a timed task, the assistant asks for the user's time estimate; all-day tasks do not require one. A request without an explicitly stated clock time becomes an all-day task, using today when no date was stated. The assistant resolves internal todo IDs by listing and matching tasks itself. Direct REST endpoints remain usable when Gemini is unavailable.

## 1. Install on `pigion`

Raspberry Pi OS Bookworm or newer and Python 3.11+ are recommended. On the Pi:

```bash
sudo apt update
sudo apt install -y git python3-venv openssl
git clone YOUR_GITHUB_URL
cd pigion-todo
sudo bash deploy/install-pi.sh
sudoedit /etc/pigion.env
```

Replace `GEMINI_API_KEY=REPLACE_ME` with a Gemini API key. The installer generates a random `PIGION_API_KEY`; copy that value to each client. Keep both keys private.

Then start and verify:

```bash
sudo systemctl start pigion
sudo systemctl status pigion --no-pager
curl http://127.0.0.1:8787/health
```

### Safe remote updates

Large commits declare their automatic modules and required user actions with the `!!!BEGIN UPDATE AUTO CHANGER!!!` commit-message format described in [deploy/UPDATE_COMMIT_FORMAT.md](deploy/UPDATE_COMMIT_FORMAT.md). On the remote server, update with:

```bash
cd /path/to/pigion-todo
# Only needed once when upgrading a deployment that predates the updater:
git pull --ff-only
sudo bash deploy/update-pigion.sh --plan-only
sudo bash deploy/update-pigion.sh
```

The updater fetches and fast-forwards to the configured upstream branch, backs up all persistent data plus `/etc/pigion.env` and any installed `.env`, deploys only recognized automatic modules, verifies that the service environment file did not change, restarts the service, and prints the remaining user actions. Backups are stored under `/var/backups/pigion/`. It never executes commit-message content or replaces the persistent database with repository content.

Use `--target COMMIT_OR_TAG` to stop at a specific forward revision. Use `--replay-commit COMMIT_OR_TAG` to keep the currently installed revision and re-run only that commit's declared `REPROCESS:` jobs. Reprocessing supports whitelisted subflags such as `google-calendar --from=current-date --status=all`; see the update-format document for the complete contract.

Update blocks can also declare `ADDENV: KEY = $input` or `ADDENV: KEY = default`. Before stopping the service, the updater interactively confirms each declared entry and atomically updates `/etc/pigion.env`; existing values are kept when the operator presses Enter. Sensitive inputs are not echoed.

The service stores data in `/var/lib/pigion/pigion.db`. Back up that file while the service is stopped, or use SQLite's backup command.

### Tailscale access

Install Tailscale on the Pi and clients, sign them into the same tailnet, and confirm that the Pi is named `pigion`:

```bash
tailscale status
tailscale ip -4
```

Use `http://pigion:8787` when MagicDNS works, or `http://<tailscale-ip>:8787`. Traffic between Tailscale devices is encrypted, but the service listens on every interface by default. Restrict port 8787 to `tailscale0` with your firewall, or change `PIGION_HOST` to the Pi's current Tailscale IP. Do not expose this HTTP service directly to the public internet.

To allow only your own tailnet identity, a Tailscale grant can additionally restrict TCP port 8787 on `pigion`. The API key is still required as defense in depth.

## 2. Desktop voice client

Linux needs PortAudio and a speech backend. For Debian/Ubuntu:

```bash
sudo apt install -y portaudio19-dev espeak-ng
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[desktop]'
mkdir -p ~/.config/pigion
cp config/desktop.example.json ~/.config/pigion/config.json
```

Edit `~/.config/pigion/config.json` with the Pi URL and generated API key, then run:

```bash
pigion-desktop
```

The first run downloads the configured Whisper model to the desktop. `base.en` is fast but English-only; set `whisper_model` to `base` for multilingual local transcription. Set `language` to a language code such as `sr` when known, or leave it `null` for automatic detection. The server separately checks and translates every request into English with Gemini.

Useful diagnostics:

```bash
pigion-desktop --text --no-tts
curl -H "X-Pigion-Key: YOUR_KEY" http://pigion:8787/api/v1/todos
```

Say “stop”, “quit”, “exit”, “goodbye”, or press Ctrl-C to leave the desktop loop.

## 3. iPhone / Siri

Follow [iphone/SHORTCUT.md](iphone/SHORTCUT.md). The resulting Shortcut starts with **“Hey Siri, Todo”**, repeatedly dictates locally, posts only recognized text, and speaks each response until you say “stop” or cancel it. The remote server mirrors timed todos to Google Calendar independently of the Shortcut.

### Google Calendar mirror

Pigion uses a service account so the remote server can synchronize without an interactive browser or a persistent iPhone process:

1. In Google Cloud, create or choose a project, enable the **Google Calendar API**, create a service account, and download a JSON key.
2. In Google Calendar, create or choose a Pigion calendar and share it with the service account's email address with permission to make changes to events.
3. Copy the JSON key to the server and restrict it to root and the Pigion service group:

   ```bash
   sudo install -o root -g pigion -m 0640 service-account.json /etc/pigion-google-calendar.json
   ```

4. Find the calendar ID under the calendar's **Settings → Integrate calendar**, then add these settings to `/etc/pigion.env`:

   ```text
   PIGION_GOOGLE_CALENDAR_ENABLED=true
   PIGION_GOOGLE_CALENDAR_ID=your-calendar-id
   PIGION_GOOGLE_CALENDAR_CREDENTIALS_FILE=/etc/pigion-google-calendar.json
   PIGION_GOOGLE_CALENDAR_SYNC_SECONDS=60
   ```

5. Restart Pigion. Install Google Calendar on the iPhone, sign in, make the shared calendar visible, and enable notifications.

Each mutation is placed in a durable SQLite synchronization queue. The server creates deterministic Google events for pending, dated todos and deletes those events when the todo is completed, cancelled, deleted, made undated, or moved into the past. Date-only requests become date-only Google Calendar events. Timed events use the user's duration estimate and explicitly request popup notifications 60 minutes before and at their start. Failed Google requests remain queued and are retried.

Apple documents that Dictation is processed on-device for many languages, but availability varies by language and region. If strict offline transcription matters, enable an on-device-supported Dictation language and verify it in airplane mode before relying on it.

## Codex skill

The repository includes `manage-pigion-todos`, a Codex skill for managing the list directly from a Codex conversation. Link or copy `skills/manage-pigion-todos` into `~/.codex/skills/`, then restart Codex so it is discovered. It reuses `~/.config/pigion/config.json` from the desktop setup, or the `PIGION_SERVER_URL` and `PIGION_API_KEY` environment variables.

Example prompts:

```text
Use $manage-pigion-todos to add “renew my passport” for next Friday.
What are my urgent Pigion todos?
Tell Pigion to complete the coffee task.
Break down my passport todo into practical steps.
```

The skill sends the natural-language request to Pigion's Gemini endpoint. It does not expose the API key to the model or modify SQLite directly.

## API

All `/api/v1/*` routes require the `X-Pigion-Key` header. `/health` is intentionally public and contains no todo data.

```bash
# Create
curl -X POST http://pigion:8787/api/v1/todos \
  -H "X-Pigion-Key: YOUR_KEY" -H "Content-Type: application/json" \
  -d '{"title":"Buy coffee","priority":"high","due_at":"2026-08-03T09:00:00+02:00","estimated_minutes":30}'

# Ask naturally
curl -X POST http://pigion:8787/api/v1/voice \
  -H "X-Pigion-Key: YOUR_KEY" -H "Content-Type: application/json" \
  -d '{"text":"Šta treba prvo da uradim?","session_id":"curl-demo","client":"curl"}'
```

Interactive API documentation is at `http://pigion:8787/docs`. Todo responses use ISO-8601 timestamps. The natural-language endpoint first returns a detected language and English translation internally, then runs the English request through the todo assistant. Its response includes those normalization fields for debugging:

```json
{
  "response": "Your urgent task is to buy coffee tomorrow morning.",
  "session_id": "curl-demo",
  "detected_language": "Serbian",
  "translated_text": "What should I do first?",
  "calendar_events": []
}
```

## Local development

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
# edit .env
pigion-server
```

Run checks with:

```bash
ruff check .
pytest
```

Never commit `.env`, `/etc/pigion.env`, desktop client config, API keys, or the SQLite database. The committed examples contain placeholders only.

## Design and safety notes

- Gemini does not receive audio, the API secret, or arbitrary database access. It can call only tightly scoped in-process todo and calendar functions.
- Timed tasks reject collisions by default. The assistant can bypass that guard only after the user explicitly requests or confirms an overlap. All-day tasks do not block timed slots.
- Google Calendar is an eventually consistent secondary mirror for dated todos. SQLite remains authoritative; a durable queue and deterministic event IDs make retries and update-time reprocessing safe.
- Destructive requests must resolve to a numeric todo ID; the prompt tells the assistant to clarify ambiguity.
- Session history is capped and stored locally. Generate a new desktop session automatically or change the iPhone UUID to reset context.
- SQLite WAL mode and a busy timeout make concurrent phone/desktop requests safe for this small single-user service.
- The Pi is only the API/database host. Local Whisper stays on the more capable desktop because it is impractical for a responsive loop on a Pi Zero 2 W.

## License

MIT

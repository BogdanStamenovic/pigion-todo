# Build the “Todo” iPhone Shortcut

This takes about three minutes. Building it in the Shortcuts app keeps the secret on the phone and produces an Apple-trusted shortcut. Third-party generated `.shortcut` files cannot be signed or safely imported without Apple's macOS-only signing command.

Before starting, connect the iPhone to the same Tailscale network as `pigion`. In **Settings → General → Keyboard**, enable Dictation. On supported languages, Apple Dictation runs on-device.

## Persistent Google Calendar alerts

The remote Pigion server mirrors timed todos directly through the Google Calendar API. The Shortcut does not need Calendar permission and does not remain active in the background. Install **Google Calendar** on the iPhone, sign in to the account that owns or can view the Pigion calendar, enable notifications, and make sure that calendar is visible. Server configuration is covered in the repository README.

Create a shortcut named **Todo**, then add these actions in order:

1. **Text** — enter a new UUID such as `iphone-550e8400-e29b-41d4-a716-446655440000`.
2. **Set Variable** — name it `SessionID`.
3. **Speak Text** — `Pigion is ready. What would you like to do?`
4. **Repeat** — set it to `999` times.
5. Inside Repeat, add **Dictate Text**. Set language to your usual language and “Stop Listening” to **After Pause**.
6. Add **If** — Dictated Text **is** `stop`.
7. Inside If, add **Stop This Shortcut**.
8. Add **Otherwise**.
9. Inside Otherwise, add **Dictionary** with three Text entries:
   - `text` → select the **Dictated Text** magic variable
   - `session_id` → select the `SessionID` variable
   - `client` → `iphone`
10. Add **Get Contents of URL**:
    - URL: `http://pigion:8787/api/v1/voice`
    - Method: `POST`
    - Headers: `X-Pigion-Key` → your `PIGION_API_KEY` value
    - Request Body: `JSON`, then select the **Dictionary** magic variable
11. Add **Get Dictionary Value** — key `response`, dictionary **Contents of URL**.
12. Add **Speak Text** — speak the Dictionary Value.
13. Close **End If**, then **End Repeat**.

Test it while the phone is unlocked. Then say **“Hey Siri, Todo”**. Say “stop” to end, or stop the shortcut from its progress UI. If `pigion` does not resolve on your phone, replace it with the Pi's Tailscale IP, visible from `tailscale ip -4` on the Pi.

## Request shape

The shortcut sends:

```json
{
  "text": "remind me to buy coffee tomorrow morning",
  "session_id": "iphone-your-fixed-uuid",
  "client": "iphone"
}
```

The fixed random session ID gives follow-up requests conversational context without sending any microphone audio off the iPhone. Change it if you want to clear that context.

Timed pending todos are mirrored by the server. Completing, cancelling, deleting, clearing the time, or rescheduling a todo removes or replaces its deterministic Google event. The API retains an empty `calendar_events` response field for compatibility with Shortcuts built from the previous instructions.

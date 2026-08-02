---
name: manage-pigion-todos
description: Manage the user's Pigion todo list through its natural-language Gemini endpoint. Use when the user asks Codex to add, list, prioritize, reschedule, edit, complete, cancel, delete, or explain todo tasks, reminders, deadlines, or next actions in Pigion.
---

# Manage Pigion Todos

Send the user's todo request as text to Pigion. Let the server's Gemini assistant translate non-English input, resolve intent, and invoke its restricted todo tools.

## Workflow

1. Preserve task names, deadlines, priorities, and other details from the user's request. Do not invent missing details.
2. For an explicit request, run:

   ```bash
   python3 <skill-directory>/scripts/pigion_request.py "<user request>"
   ```

3. Report the server's response concisely. Treat it as the source of truth for whether a mutation succeeded.
4. If Pigion asks a clarifying question, ask the user that question. Send their answer with the same session by running the script again.
5. Do not retry a mutating request automatically: a network timeout can occur after the server has already created or changed a todo. List the todos first if the outcome is uncertain.

## Configuration

The script resolves configuration in this order:

- `PIGION_SERVER_URL` and `PIGION_API_KEY` environment variables
- a JSON file selected by `PIGION_DESKTOP_CONFIG`
- `~/.config/pigion/config.json`

The JSON file uses the existing desktop client shape:

```json
{
  "server_url": "http://pigion:8787",
  "api_key": "the-PIGION_API_KEY-value"
}
```

Never print, request in chat, or commit the API key. If configuration is missing, tell the user which local file or environment variables to set.

## Safety

- Execute adds, edits, completions, cancellations, and deletions only when the user requests them.
- Send ambiguous destructive requests unchanged; Pigion is instructed to clarify rather than guess.
- Never bypass Pigion by modifying its SQLite database.
- Use `--dry-run` to inspect the URL and payload without sending a request when diagnosing configuration.


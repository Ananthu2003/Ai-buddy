# JARVIS Windows companion and AI backend

The companion now provides an OpenAI-compatible AI chat backend, persistent conversation history, user-managed long-term memories, and read-only PC status. It still does not open apps, search files, run commands, or listen for a wake word. The HTTP server binds to loopback by default and requires a bearer token for every API route except local health.

## Run

Requirements: Windows and Python 3.10 or newer. No third-party Python packages are needed.

From the project root:

```powershell
python -m unittest discover -s companion\tests -v
python -m companion.jarvis_companion
```

The HTTP service binds only to `127.0.0.1:8765`. On first start it creates a random bearer token at `%LOCALAPPDATA%\JARVIS\companion-token`. This token authorizes the mobile app and companion API; keep it private. Set `JARVIS_COMPANION_TOKEN` to a random value of at least 32 characters to provide a token through the process environment instead. Set `JARVIS_COMPANION_PORT` to change the port.

## Configure the LLM provider

The backend calls an OpenAI-compatible `/chat/completions` endpoint. The provider API key is read only by the backend process:

- `JARVIS_LLM_API_KEY` — required for real model responses. Configure it using Windows user/process environment settings; do not put it in `app.json`, `.env` committed to source control, mobile settings, or logs.
- `JARVIS_LLM_BASE_URL` — optional, defaults to `https://api.openai.com/v1`. Non-loopback providers must use HTTPS.
- `JARVIS_LLM_MODEL` — optional, defaults to `gpt-4o-mini`.
- `JARVIS_LLM_TIMEOUT_SECONDS` — optional, defaults to 25; allowed range 1–120.
- `JARVIS_DATABASE_PATH` — optional SQLite file path, defaults to `%LOCALAPPDATA%\JARVIS\conversations.sqlite3`.
- `JARVIS_CONVERSATION_RETENTION_DAYS` — optional, defaults to 30; allowed range 1–3650. Expired conversations are pruned on startup. Memories are not automatically expired.
- `JARVIS_COMPANION_ALLOWED_HOSTS` — optional comma-separated host allow-list for a trusted HTTPS reverse proxy. It does not change the loopback bind address.

To start the service with a key entered without echoing it to the terminal, use the same PowerShell window:

```powershell
$key = Read-Host "LLM provider API key" -AsSecureString
$env:JARVIS_LLM_API_KEY = [System.Net.NetworkCredential]::new("", $key).Password
try {
    python -m companion.jarvis_companion
}
finally {
    Remove-Item Env:JARVIS_LLM_API_KEY -ErrorAction SilentlyContinue
}
```

Set the optional model/base URL variables in that process before starting the service if needed. The key remains in the companion process environment while it runs; it is not saved by this command.

The server stores conversations and explicitly approved memories in SQLite. Chat history is pruned using the configured retention. Saved memories are in a separate table, are not inferred from conversation text, and are not sent to the model in this phase. Manage them in the mobile app's Settings. The database is not application-encrypted at rest; protect the Windows account/device and do not save sensitive information.

Without a provider key, the backend starts normally but returns an explicit `ai_not_configured` error instead of demo responses. Provider API keys are never returned by status endpoints or logged by the application.

Check service health:

```powershell
curl.exe http://127.0.0.1:8765/health
```

Read system status, replacing the placeholder with the token from the local token file:

```powershell
curl.exe -H "Authorization: Bearer <token>" http://127.0.0.1:8765/api/v1/system/status
```

Check AI configuration without exposing credentials:

```powershell
curl.exe -H "Authorization: Bearer <token>" http://127.0.0.1:8765/api/v1/ai/status
```

The companion also exposes authenticated chat (`POST /api/v1/chat`), conversation list/read/delete (`/api/v1/conversations`), and user-approved memory list/create/edit/delete (`/api/v1/memories`). Memory creation and edits require an explicit `confirmed: true` field. Chat requests are limited to 12 per minute; other API routes are also rate-limited.

The status response reports GPU and temperature telemetry as unavailable; it does not invent values. The token is never returned by the service. There are no CORS headers and no arbitrary-command endpoint.

## Connect a phone safely

The companion does **not** accept direct LAN or Internet connections. To connect a phone, keep it bound to loopback, terminate HTTPS at a trusted reverse proxy on the same PC, configure `JARVIS_COMPANION_ALLOWED_HOSTS` to the proxy's public hostname, and set the mobile app's backend URL to that HTTPS address. The proxy should forward requests to `http://127.0.0.1:8765` and preserve the original approved `Host` header and `Authorization` header. Configure firewall and proxy rules so port 8765 is not externally reachable. Never port-forward the unencrypted companion port.

After installation, enter that HTTPS URL and the contents of `%LOCALAPPDATA%\JARVIS\companion-token` in the mobile app's Settings. The app stores the token in Android Keystore or iOS Keychain. Device pairing, multiple-user accounts, and token rotation/revocation are not implemented yet.

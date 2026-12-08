# JARVIS development roadmap

JARVIS is being built incrementally. A feature is marked complete only after its stated checks pass; device and hardware behavior still needs testing on the target device.

## Current baseline

- **Mobile chat UI:** Implemented in the Expo Android/iOS app.
- **Push-to-talk and spoken replies:** Native speech-recognition and text-to-speech integrations are wired. Test them on physical devices; Expo Go does not include the speech-recognition native module.
- **AI conversations:** OpenAI-compatible provider, server-side API key, persistent conversation history, retryable app requests, and explicit backend connection configuration.
- **Conversation memory:** Separate, user-managed memory records with consent-required create/edit, view, and delete. Memories are not auto-extracted or sent to the model.
- **Windows companion:** Loopback-only authenticated AI, memory, conversation, and read-only system status APIs. See [companion/README.md](./companion/README.md).
- **Android APK:** The updated debug APK builds successfully and its v2 signature verifies. It has not yet been installed or tested on a physical Android device.

## Milestones

### 1. Windows companion: safe local foundation

- [x] Add an authenticated, read-only system status endpoint bound to loopback.
- [x] Report CPU, memory, and battery where Windows provides the data; explicitly mark GPU and temperature telemetry as unavailable.
- [x] Run automated companion tests, including a real Windows metrics read.
- [x] Build and signature-check a debug APK.
- [ ] Install the APK and verify voice input on a physical Android device.
- [ ] Add app launching and file search using explicit allowlists and bounded inputs.

### 2. AI core and conversation memory

- [x] Add a server-side, OpenAI-compatible LLM adapter with provider/model/base-URL configuration and no client-embedded credentials.
- [x] Persist conversations in SQLite with configurable retention and clear/delete controls.
- [x] Support follow-up turns, client cancellation, and a consistent JARVIS system prompt.
- [x] Test provider authentication failures, provider timeouts, network failures, idempotent retries, history, and memory privacy without live-provider tests.
- [x] Keep long-term memory separate and require explicit consent for every save/edit.
- [ ] Configure a real provider key and verify an opt-in live request; install/test the updated Android build on a physical device.

### 3. Safe planning and tool execution

- [ ] Add a typed tool registry; the model may request only registered tools.
- [ ] Require approval for sensitive actions, including deletion, sending messages, software installation, and security-setting changes.
- [ ] Track plans, steps, status, failures, stop requests, and verified results.
- [ ] Keep an auditable action history and provide an emergency stop.
- [ ] Never run model-generated shell or PowerShell text directly.

### 4. Android capabilities

- [ ] Connect chat to the AI core and securely pair with a Windows companion.
- [ ] Add Android-supported app intents, timers, reminders, web search, camera assistance, and notification access one permission-gated feature at a time.
- [ ] Improve speech settings and interruption controls; investigate wake-word behavior within Android background-execution and battery limits.

### 5. Windows automation

- [ ] Add app launching/closing and bounded file search.
- [ ] Add CPU/RAM/battery reporting, then evaluate GPU, temperature, audio, brightness, and notifications with explicit capability reporting.
- [ ] Add an approval-gated command catalog; do not expose an arbitrary shell endpoint.
- [ ] Add startup behavior only with an explicit opt-in and a visible way to disable it.
- [ ] Package the companion as a Windows app and test installation, updates, and uninstall.

### 6. Cross-device security and release

- [ ] Pair devices through a short-lived, user-approved pairing flow; use authenticated encrypted transport for non-loopback connections.
- [ ] Store keys in platform credential stores and support revocation.
- [ ] Test permission denial, network loss, malformed input, interruption, recovery, and sensitive-action approval.
- [ ] Build and test a release APK and Windows installer. iOS builds require macOS and Xcode.

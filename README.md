# JARVIS Mobile

A dark, mobile-first Expo app for a personal assistant on Android and iOS. The Android native project is generated from the Expo configuration in `app.json`.

## Requirements

- Node.js LTS.
- For Android builds: Android SDK Platform 37, Android Build-Tools 37, and NDK 27.1.12297006. A connected device or emulator is only needed to install and run the app.
- For iOS builds: macOS with Xcode.

## Install and run

1. Run `npm install` in this folder.
2. Run `npm run android` on Windows, Linux, or macOS with the Android SDK and a connected device or emulator. This syncs native configuration before building.
3. On macOS with Xcode, run `npm run ios`. This syncs native configuration before building.

The speech-recognition module includes native code, so voice input requires a development build and does not work in Expo Go. To build a debug APK without installing it on a device, first run `npx expo prebuild --platform android`, then run `cd android; .\gradlew.bat assembleDebug` in PowerShell. The APK is written to `android\app\build\outputs\apk\debug\app-debug.apk`.

## What works now

- Chat-style mobile interface with quick-action prompts.
- Configurable, server-backed chat with follow-up conversation history. The provider key stays on the backend, not in the app.
- Conversation history is stored in the backend SQLite database, with a default 30-day retention and in-app review/delete controls.
- Separate long-term memory records that are only saved after an explicit user confirmation and can be viewed, edited, and deleted. Memories are not automatically extracted from chats or sent to the model.
- Voice-to-text input using the phone's speech recognizer. The app requests permission and asks for on-device recognition; availability depends on the device's installed recognition service.
- Spoken playback of assistant replies.
- Backend URL and access token settings; access tokens are stored in Android Keystore or iOS Keychain.

## Connect the AI backend

1. Configure a provider in the [Windows companion](./companion/README.md) using the `JARVIS_LLM_API_KEY`, `JARVIS_LLM_MODEL`, and optionally `JARVIS_LLM_BASE_URL` server environment variables.
2. Start the companion with `python -m companion.jarvis_companion`. Its generated client access token is at `%LOCALAPPDATA%\JARVIS\companion-token`.
3. Use an HTTPS reverse proxy with a publicly trusted certificate if the phone is outside the Windows PC. The companion itself stays bound to loopback; never expose or port-forward its HTTP port directly.
4. In the app, open Settings and enter the HTTPS backend URL plus the companion access token. The token is saved in secure device storage. A server/provider key is never entered in the mobile app.

The backend sends chat messages and recent conversation turns to the configured LLM provider. Do not send sensitive information unless you trust that provider. Conversation history stays in the backend database until it expires or is deleted; long-term memories are separate and only saved by explicit request.

For emulator-only development, follow the HTTPS/loopback guidance in the companion setup guide. Remote phone access needs an HTTPS endpoint and a correctly configured `JARVIS_COMPANION_ALLOWED_HOSTS` allow-list.

## Still not connected

This phase does not implement AI tool calling, command execution, automatic memory extraction or model use of saved memories, voice wake-word listening, Android system actions, device pairing, or Windows automation beyond read-only metrics. No AI-generated commands are executed.

## Windows companion

The Windows companion provides authenticated AI, conversation, consent-gated memory, and read-only system-status endpoints, all bound to loopback by default. Run its tests and start it from the project root using the instructions in [companion/README.md](./companion/README.md). It does not execute commands.

See the phased implementation plan in [ROADMAP.md](./ROADMAP.md).

## Run with voice input

Voice input requires microphone and speech-recognition permission; on-device recognition availability depends on the OS and installed language pack. Rebuild the native app after changing its permissions or Expo plugin settings.

# Realtime transport

`/ws/cases` is an authenticated, origin-checked staff WebSocket that notifies connected care-team clients when a case is created or updated; it never sends PHI inside the notification. Clients refresh case data using authorized HTTP endpoints. It does **not** call or notify a phone number, email address, clinician, or emergency provider.

The mother's browser records microphone input with `MediaRecorder` for up to 30 seconds. On stop, the audio is sent to the authenticated FastAPI `/api/stt` route, which checks AI-support consent and session ownership before forwarding it to Sarvam Saaras v4 over HTTPS. The returned transcript is placed in the message field for review; it is not sent until the mother submits it. Audio is not stored by MaaSaathi. Sarvam is an external processor.

The browser receives a safety-screened response from the local Ollama model or independent safety engine. Replies are sent to Sarvam for text-to-speech and played automatically unless muted. Speech-to-text and text-to-speech both depend on Sarvam availability and valid credentials.

# Kiro mobile website

Served by the existing FastAPI app. No separate frontend build or dependencies.

- `/kiro/` — landing page
- `/kiro/#voice` — voice app
- `/kiro/#dashboard` — dashboard, inventory, udhaar and recent activity
- `/` — original debug website, unchanged

Start the backend normally and open `http://localhost:8000/kiro/`.
Phone microphone access requires HTTPS; an HTTP LAN IP is not a secure browser context.

The app imports the existing `/voice.js` audio client and `/audio.js` helpers.
`mic-worklet.js` imports the original audio worklet. All speech, routing, confirmations,
ledger logic and voice enrollment use the existing backend without modification.

The microphone starts only after a tap. Say “Kiro” to begin hands-free, or use
Hold to talk (Space on a keyboard) to bypass the wake word. Mute disables the
microphone track; End closes the connection and releases the microphone.

Dashboard records come from `/dashboard`, refresh after saved tool results and
poll every eight seconds while visible. The voice UI reads `/settings`, connects
to `/listen` and saves explicit voice enrollment through `/voice/enroll`.
Conversation transcripts remain in page memory; financial records stay in SQLite.
No example data is substituted for live dashboard values.

The optional web manifest supports standalone app display. There is deliberately
no offline caching of private accounts, and no service worker intercepts the debug site.

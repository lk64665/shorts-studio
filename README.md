# Shorts Studio — cloud edition

Hosted browser controls on Vercel, private durable queue on Supabase, and scheduled FFmpeg checks and YouTube jobs on standard GitHub Actions runners. No laptop process or always-on paid server is required.

## Deployment

- Vercel: serve `public` and `api/studio.js` using Node 24. Environment: `APP_URL`, `ADMIN_KEY`, `SESSION_KEY` (32 random bytes as hex), `BRIDGE_URL`, `BRIDGE_KEY`, `OWNER_EMAIL`, `WORKER_REPO`, `WORKER_REPO_ID`, `WORKER_OWNER_ID`.
- Supabase: apply `schema.sql`; deploy `bridge.ts` after replacing `__BRIDGE_SHA256__` with the SHA-256 of `BRIDGE_KEY`. The bridge authenticates every request itself. Tables have RLS and no grants to browser roles. Only the backend service role can access them. Never commit the actual bridge key.
- Seed `studio_settings` with a `config` row: `{folders:[],enabled:false,rights:false,privacy:"private",captions:true,kids:false,synthetic:false,hook:""}`.
- The owner opens the dashboard using their random access key. Google Web OAuth client credentials and refresh tokens are encrypted using AES-GCM before database storage. The backend checks the verified Google identity and connected channel. Optionally set a server-only `EXPECTED_CHANNEL_ID` for a single authorized YouTube channel. In that mode, an owner-authenticated dashboard session may connect a different Google account only when Google confirms that exact channel; without it, the configured owner email is required.
- The worker obtains GitHub OIDC tokens. The API verifies issuer, audience, immutable repository/owner IDs, main branch, scheduled/manual event, and exact workflow identity. No Google refresh token or backend key is stored in GitHub. Public source and logs contain no video bundles or private queue records.

## Workflow

Create a Google **Web application** OAuth client with the dashboard's exact callback URL. Enable YouTube Data API v3 and Drive API. Paste client JSON in the protected setup form, then Connect Google. If consent is in Testing, add your account as a test user; test refresh tokens may expire and require reconnecting.

Run the workflow manually once to index the selected folders. Test with private visibility, then enable automatic uploads. Five daily runs are scheduled at 09:07, 12:07, 15:07, 18:07 and 21:07 IST. GitHub can delay or drop schedule events. Public repository schedules can also be disabled after inactivity; monitor the last worker check-in.

Each run processes at most one file. The database enforces five reservations per India calendar day, even with manual runs or failures. A database lease prevents overlap. Unknown upload results block subsequent uploads until the owner checks YouTube and skips the uncertain job. It is never blindly uploaded again.

## Media behavior and limits

- Recursive Drive indexing checkpoints each page. Exact source checksum deduplication; downloaded SHA-256 prevents duplicate uploads. Re-encoded copies are not recognized as identical.
- Captions are text in the YouTube description, not hardcoded subtitles. With captions enabled, an operator-supplied caption takes precedence; otherwise the worker uses local Whisper to extract a short, labeled speech excerpt when one is available. For non-speech footage it uses the source title or a neutral gaming caption rather than inventing what happened. Recognition/translation can be wrong. No paid AI API.
- Eligible source bytes are sent unchanged. The worker never upscales, crops or re-encodes. YouTube may still transcode playback copies.
- Holds clips below 720 × 1280, non-vertical video, files without audible sound, invalid formats, and files over 180 seconds or 500 MB. Requires a compatible MP4 (H.264 and AAC). No archive extraction or Drive shortcut expansion.
- Media is downloaded to a temporary runner directory, removed after processing, and never uploaded as a public GitHub artifact. History contains links to the resulting YouTube videos.
- Audience and synthetic disclosure settings apply to the whole queue. Separate batches with different settings. Publishing rights and monetization eligibility remain the creator's responsibility.
- Free services are subject to provider limits; no paid resources are required. Supabase free projects may pause after inactivity. Public standard GitHub runners are free under GitHub's applicable usage rules. Do not enable paid upgrades to keep a strict zero-cost setup.

## Validation

`npm ci && node --test tests/*.test.js`

Tests cover token encryption/tampering, worker identity restrictions and session expiry. Run `python -m unittest discover -s worker -p "test_*.py"` to check original-media validation and captions. Validate SQL reservation behavior and denied anonymous database access against the deployment. Live Google upload testing requires the owner's OAuth consent.

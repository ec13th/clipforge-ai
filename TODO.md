# TODO - ClipForge AI fixes + Instagram upload integration

## Step 1: Add robust parsing for boolean settings
- Update `sanitize_settings()` in `app.py` to correctly interpret FormData booleans (true/false/on/1).

## Step 2: Improve AI JSON parsing stability
- Add JSON extraction + retry per chunk (2 attempts).
- Validate that parsed output items contain expected fields.

## Step 3: Make timestamp matching less brittle
- Add a fallback matcher if start/end tokens fail.
- (Goal: fewer skipped clips; no API/UI changes.)

## Step 4: Integrate real Instagram clip upload
- Add dependency: `instagrapi`.
- Extend `scheduler_loop()` instagram branch to:
  - login using `IG_USERNAME` and `IG_PASSWORD` from env
  - call `clip_upload()` (or closest equivalent supported by instagrapi)
  - update `scheduled_posts.status` to `completed` only on success; `failed` on exceptions.

## Step 5: Install and run validation
- Install new dependency.
- Run `python -m py_compile app.py`.

## Step 6: Smoke test
- Start server, schedule a generated clip for Instagram, verify status transitions.


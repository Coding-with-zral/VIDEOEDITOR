# VIDEOEDITOR security and CI review – 2026-12-29

Source baseline: Coding-with-zral/VIDEOEDITOR main
`71c5d6fb8e1a2a1cfb429f478f5110c46d66480c`.

## Scope and changes

- Worker checks a strong owner-only bearer secret before starting or accessing its container; GET /health is a cheap gateway readiness response (not a report on live container health). Python API independently checks the same secret before protected routes are processed. Missing/short token yields 503, invalid/missing authentication yields 401 when configured.
- Set VIDEO_EDITOR_TOKEN as a securely managed Worker runtime secret and pass it through the container environment. For local development, set it in the local environment; never place it in Git, an image, client JavaScript or chat. Use a cryptographically random value of at least 32 characters. Actual secret provisioning and live container behavior have NOT been performed or verified.
- Body checks, 50 MiB maximum upload, 90-second media duration, 1920px maximum width/height; media is probed and checked for allowed local input formats. FFmpeg calls have subprocess deadlines. Per-process concurrent processing is limited. Random server filenames and contained output paths remove filename injection and directory traversal; files may still be retained on container storage.
- Generated thumbnails, clips, voice files and scene images now return output-relative paths for authenticated download. Existing server-local uploads are not touched; no multi-user isolation is claimed.
- Python lint/format errors, missing lazy Whisper import, type-check error, outdated FastAPI/Pydantic/multipart pins, and missing npm lockfile were addressed. CI workflow is explicitly check-only; no Wrangler deploy, Docker image build/push, registry login, remote health request or Cloudflare credentials.
- Actual local tests: Python 3.12, Node 24, installed CI requirement set, npm ci --ignore-scripts, tsc --noEmit, Ruff lint/format checks, four pytest cases including generated synthetic MP4 upload, thumbnail generation and authenticated nested download; all passed.
- No full Whisper model download/inference, full Docker image build, production endpoint access, external paid services, live data or Cloudflare deployment occurred. Dependency warnings from the host's unrelated packages and Starlette TestClient deprecation were observed; these were not test failures. The draft’s original hosted CI check completed successfully (run 52509852341).
- Residual work before release: verify token propagation in isolated local container or approved disposable test; resource/storage quotas and a retention policy (do not delete existing uploads automatically); full dependency/scanner review including Whisper/Torch and transitive dependencies; end-to-end all processors. Restrict previews and maintain non-production commands that do not publish containers.
- Cloudflare dashboard showed disconnected Git account referencing old kevin-10x/VIDEOEDITOR, non-production builds enabled, both deploy and version commands `npx wrangler deploy`. This review is now an open draft PR only (#1). Do not reconnect or publish before checking preview/branch control and safe commands.

## Local check commands
```sh
npm ci --ignore-scripts
npm run verify:preview
python -m pip install -r python-test-requirements.txt
ruff check app tests
ruff format --check app tests
python -m pytest -q
```

Apply the enclosed changes to an isolated review branch at the specified source hash; never merge or deploy automatically.

## Local runtime follow-up – 2027-01-02

- The synthetic Uvicorn loopback test exercises unconfigured and wrong-token
  failures, authenticated multipart upload, thumbnails, manual and automatic
  clipping, scene/highlight detection, voice enhancement and protected output
  downloads. It checks that rejected media creates no residual upload file.
  It does not invoke or download Whisper.
- Fixed the FFmpeg voice noise-floor sign/range and de-esser output mode
  after the real HTTP test reproduced a 500. A caller's highlight threshold
  is now scoped to that call instead of mutating global settings and silently
  affecting later automatic clips. Also corrected finalized highlight records
  (previously stored max_score but then sorted by missing score), verified
  automatic clipping after a custom threshold, and capped highlight end times
  to media duration.
- The JavaScript gateway contract executes the exact TypeScript entry point
  with a synthetic Durable Object boundary: checks that missing/invalid auth
  and invalid/oversized body lengths never acquire a container, and checks
  bearer forwarding, declared token environment configuration and no-store
  protected responses. This is not actual Cloudflare Container emulation.
- The existing Docker Compose development port is now loopback-only and its
  upload/output mounts match the application's existing filesystem paths.
  Dockerfile directory creation follows the same paths. These changes are
  not a migration and have not been applied to an existing volume.
- `npm run verify:preview` (also `npm run build`) is strictly check-only.
  For any future approved Cloudflare reconnect, disable non-production
  deployments first and verify both dashboard commands; use this command
  for check-only nonproduction builds, never `npx wrangler deploy`.
  The current dashboard was not changed. This command intentionally creates
  no Worker version or image and may not satisfy a hosted deployment pipeline
  expecting one: stop rather than substitute a publishing command.
- Actual Docker/Cloudflare Container build, live token propagation, runtime
  binding and full Whisper/Torch verification remain release blockers.
  The synthetic token is randomly generated and never persisted or logged.

# Andaaz Se | Phase 1

Run these PowerShell commands from backend. Python 3.10+ and FFmpeg with
FFprobe are sufficient. No application settings or cloud credentials are needed.
The module checks AI/.tools for ffmpeg.exe and ffprobe.exe first, then PATH.
For a fresh Windows installation run `winget install --id Gyan.FFmpeg -e`,
reopen PowerShell and check `ffmpeg -version` and `ffprobe -version`.
Alternatively unpack both executables from a Windows essentials build
(https://www.gyan.dev/ffmpeg/builds/) into AI/.tools.

```powershell
python -m unittest discover -s AI/tests -p test_media_processing.py -v
python -m AI.test_media
python -m AI.test_media "C:\recordings\recipe.webm"
python -m AI.media_intelligence.processor "C:\recordings\recipe.mp4" --output AI/output --chunk-seconds 600
```

The no-argument demo creates a 2.4-second synthetic tone video once.
The processor prints JSON and exits with 0 for success or 1 for failure.
Use `from AI.media_intelligence.processor import process_media` in Python.
Call `process_media(path, output_dir, max_bytes=512*1024**2, chunk_seconds=600)`.
Join output_dir from the result with each ordered chunks[].file.
Each run gets a unique folder. Keep or remove successful outputs yourself.
Partial output is kept in a temporary directory and cleaned up on normal
exceptions. A hard process kill can leave temporary files.

## Scope and limits

- Local MP4, WebM, WAV, M4A and MP3 with a known positive duration.
  Files over 512 MiB are rejected by default. Each subprocess has 600 seconds.
- The first audio track becomes mono signed 16-bit PCM WAV at 16 kHz.
  Use 1 to 600 seconds per chunk. Allow about 1.92 MB per minute of audio.
  Chunk offsets count decoded samples from zero, ignoring timestamp gaps.
- FFprobe checks the container family and streams. MP4 and M4A share
  a demuxer. FFmpeg decodes video to a null sink and fails on reported
  errors. Silent videos return no_audio before decoding. Some damaged
  files still decode successfully. Use trusted local media and output paths.
- Tests generate fixtures with FFmpeg. The standalone module does not
  change API routes, workers or storage.

## Phase 2 | Local files with Groq Whisper

Run from backend using a Python environment with the existing requirements.txt
dependencies. The backend loader reads backend/.env and process variables.
Only the offline tests simulate HTTP. The live command sends audio to Groq
and prints transcript JSON to stdout. Use recordings authorized for sharing.

```powershell
# Offline tests, including the local recipe dataset when available
python -m pytest -q AI/tests
# Live transcription of a trusted local file
python -m AI.transcribe "C:\recordings\recipe.webm"
```

Supply one original recording or WAV per invocation. Phase 1 checks the
container and streams. The backend prepares temporary FLAC chunks directly
from the source, using the smaller of the audio and Groq byte limits.
Configured tool paths take precedence. Bare tool names fall back to AI/.tools
when unavailable on PATH. Muted videos return no_audio without contacting Groq.
Check warnings and missing_intervals for partial audio. Timestamps refer to
the input recording. The local command does not write transcript files or
create S3 jobs.

## Phase 3 | Local frames and photographs

Install the backend and AI requirements, including Pillow, and use Python
3.10+ from the backend directory. Run `python -m AI.validate_frames` to
reproduce the six-video evaluation using the extracted recipe dataset.
The command retains a new report, private JSON manifests, JPEG contact
sheets and frame directories under Git-ignored AI/output.

```python
from AI.media_intelligence.frame_extractor import extract_frames
from AI.media_intelligence.image_processor import process_photo

job = extract_frames("clip.webm", interval=5, max_frames=12, max_dimension=768)
try:
    internal = job.as_internal_result()
    # All local consumers must finish reading the files before cleanup.
finally:
    job.cleanup()

with process_photo("photo.png") as photo:
    internal_photo = photo.as_internal_result()
    # Use this photo within the context.
```

The job owns only its unique AI/output/frames-* directory. For asynchronous
work, retain the job until the last consumer completes, then call cleanup().
Job objects have no automatic destructor. Abandoned jobs and retained
validation runs consume disk space. Failed processing removes partial files.

The internal version 1.0 frames list contains only frame_id, timestamp_seconds
and image_path per entry. Paths, diagnostics and manifests are private.
Never serialize these paths or raw tool errors in a public API response.
No upload endpoint or external provider is involved.

MP4 and WebM use configured FFprobe and FFmpeg tools. A reduced-resolution
decode measures visual changes. Sampling spans the decoded timeline with
approximately five-second spacing. The configured visual scene threshold
can be overridden with scene_threshold. Up to twice the frame budget is
encoded as candidates. Only adjacent, effectively identical RGB images are
discarded as duplicates. Remaining slots favor temporal coverage and cuts.
The full scan takes time proportional to the video length and retains
per-frame metadata in memory. The backend duration and size limits apply.
Output times use decoded PTS multiplied by the stream time base minus
container start. Missing PTS yields a null time. Scene scores are visual
differences only and may miss subtle cooking changes.

Independent JPG, JPEG and PNG photos use the configured image limits.
The processor verifies and decodes the image, applies EXIF orientation,
fits within the requested dimensions without enlarging it, composites
transparency on white and writes a fresh metadata-free RGB JPEG.
Photo timestamps are always null. Input files are never modified.

## Phase 4 | Read-only private S3 media

**Deployment is blocked on authenticated ownership.** The existing presign
endpoint creates a UUID key with a signed filename and size. Neither those
fields nor recipe registration establish the caller's ownership. The current
backend has no verified principal-to-upload lookup. S3Media() therefore
denies access without touching AWS. Do not expose this module as a route.

The future backend must authenticate the principal and bind each asset ID
to that principal at upload time. The trusted resolver takes the principal
ID and opaque asset ID, rechecks current access, and returns None on denial
or an OwnedUpload containing asset_id, owner_id, key, content_type, size
and the quoted ETag of the authorized upload. These values must come from
trusted server records. Never build this record from a request, an arbitrary
S3 key, a URL, filename metadata or an unverified registration.

```python
from AI.media_intelligence.s3_media import S3Media, RetrievalError

# Illustrative backend call after a trusted resolver is available.
adapter = S3Media(resolve_owned=lookup_owned_upload)
try:
    with adapter.open(authenticated_user.id, asset_id) as local:
        # Pass local to one authorized consumer. Finish all reads here.
        consume_local_media(local)
except RetrievalError as exc:
    safe_error = exc.as_dict()
```

The consumer may choose local.audio() for Phase 1 WAVs, local.frames()
for video frames or a prepared photograph, or local.transcribe() for a
separately approved Groq submission. Opening a media object never invokes
Groq. Local paths, manifests, processing results and exceptions stay
internal. Only use the sanitized retrieval error at the client boundary.
Do not start background work that outlives the context. On exit, the owner
closes frame jobs and removes the private working directory and WAVs.
Original S3 media is never deleted. Existing local processing remains independent.

Use a dedicated non-root IAM profile for the configured backend. The adapter
checks the named profile's STS caller identity for an IAM user or assumed
role before using the existing S3 service. It requires matching bucket and
prefix settings and accepts only backend UUID keys for MP4, WebM, MP3,
M4A, WAV, JPEG and PNG. It performs one conditional GET with IfMatch,
checks the signed declaration when present, validates the stream length
and decodes locally. No listing, presigned download link or write is needed.
The original upload URL TTL applies only to PUT. The shared SDK controls
connection retries and initial socket timing. The adapter checks its
download deadline before and after reads and sets the remaining socket timeout.
Storage estimates for derived files are conservative preflight checks plus
postchecks, not filesystem quotas. Use one consumer at a time per context.

Run `python -m pytest -q AI/tests/test_s3_media.py` from backend for offline
tests. The existing tests/s3_integration.py script uploads and deletes a
fixture, so it is outside this read-only workflow.


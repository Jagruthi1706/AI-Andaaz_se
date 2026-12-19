"""Opt-in real AWS + Groq test for the running Andaaz Se transcription API.

This file is intentionally not named ``test_*.py`` and is never run by pytest.
It uploads only UUID-named test objects under the configured private uploads/
prefix. A terminal job is cleaned up; an object is retained if the worker may
still be reading it.
"""

from __future__ import annotations

import argparse
import math
import mimetypes
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
from urllib.parse import urljoin
from uuid import uuid4

# Permit direct execution as ``python tests/transcription_integration.py`` from
# the backend directory without requiring installation as a Python package.
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

import boto3
import httpx
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound

from app.core.config import Settings, get_settings


def _safe_aws_code(error: Exception) -> str:
    if isinstance(error, ClientError):
        return str(error.response.get("Error", {}).get("Code", "AWSClientError"))
    return type(error).__name__


def _safe_api_code(response: httpx.Response) -> str:
    try:
        body = response.json()
        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, dict) and isinstance(detail.get("code"), str):
            return detail["code"]
    except (ValueError, TypeError):
        pass
    return f"HTTP_{response.status_code}"


def _verify_aws(settings: Settings):
    try:
        session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
        session.client("sts").get_caller_identity()
        s3 = session.client("s3", region_name=settings.aws_region)
        location = s3.get_bucket_location(Bucket=settings.s3_bucket).get("LocationConstraint")
        actual_region = location or "us-east-1"
    except (BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound) as error:
        print(f"FAIL AWS identity or bucket-region check ({_safe_aws_code(error)})")
        return None

    if actual_region != settings.aws_region:
        print(f"FAIL bucket region mismatch (configured={settings.aws_region}, actual={actual_region})")
        return None
    if settings.s3_upload_prefix.rstrip("/") + "/" != "uploads/":
        print("FAIL configured upload prefix is not uploads/")
        return None
    print(f"PASS AWS identity verified with profile {settings.aws_profile}")
    print(f"PASS bucket region verified: {actual_region}")
    return s3


def _generate_english_fixture(destination: Path) -> None:
    if platform.system() != "Windows":
        raise RuntimeError("synthetic speech generation requires Windows PowerShell; supply --audio instead")
    path_literal = str(destination).replace("'", "''")
    command = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName System.Speech; "
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$synth.SetOutputToWaveFile('{path_literal}'); "
        "$synth.Speak('This is a short synthetic English audio test. Please say the word recipe and pause.'); "
        "$synth.Dispose()"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
        shell=False,
    )
    if result.returncode != 0 or not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError("Windows speech synthesis was unavailable; supply a short audio file with --audio")


def _audio_details(path: Path, settings: Settings) -> tuple[str, str]:
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("audio fixture is missing or empty")
    content_type = mimetypes.guess_type(path.name)[0]
    if not content_type or content_type not in settings.allowed_content_types or not content_type.startswith("audio/"):
        raise ValueError("audio fixture must use an allowed audio MIME type (for example WAV, MP3, or M4A)")
    suffix = path.suffix.lower()
    if not suffix:
        raise ValueError("audio fixture must have a recognized file extension")
    return content_type, suffix


def _delete_owned_object(s3, settings: Settings, key: str) -> bool:
    try:
        s3.delete_object(Bucket=settings.s3_bucket, Key=key)
        print("PASS temporary S3 test object deleted")
        return True
    except (BotoCoreError, ClientError) as error:
        print(f"FAIL cleanup for temporary object ({_safe_aws_code(error)}); key={key}")
        return False


def _verify_transcript(body: dict, expected_model: str) -> tuple[bool, str]:
    transcript = body.get("transcript")
    if not isinstance(transcript, dict):
        return False, "transcript_missing"
    if not isinstance(transcript.get("text"), str) or not transcript["text"].strip():
        return False, "transcript_empty"
    segments = transcript.get("segments")
    if not isinstance(segments, list) or not segments:
        return False, "timestamped_segments_missing"
    for segment in segments:
        if not isinstance(segment, dict):
            return False, "malformed_segment"
        start = segment.get("start_seconds")
        end = segment.get("end_seconds")
        if (
            isinstance(start, bool)
            or isinstance(end, bool)
            or not isinstance(start, (int, float))
            or not isinstance(end, (int, float))
            or start < 0
            or not math.isfinite(float(start))
            or not math.isfinite(float(end))
            or end < start
            or not isinstance(segment.get("text"), str)
            or not segment["text"].strip()
        ):
            return False, "malformed_segment_timestamps"
    if transcript.get("provider") != "groq":
        return False, "provider_metadata_mismatch"
    if transcript.get("model") != expected_model:
        return False, "model_metadata_mismatch"
    processing_info = transcript.get("processing_info")
    if not isinstance(processing_info, dict):
        return False, "processing_metadata_missing"
    if processing_info.get("timestamp_source") != "provider_segments":
        return False, "provider_timestamps_missing"
    if not isinstance(transcript.get("detected_languages"), list):
        return False, "language_metadata_malformed"
    return True, "verified"


def _run_invalid_media_case(s3, client: httpx.Client, settings: Settings) -> bool:
    key = f"uploads/integration/invalid-{uuid4().hex}.bin"
    upload_attempted = False
    safe_to_delete = True
    passed = False
    cleanup_ok = True
    try:
        upload_attempted = True
        s3.put_object(
            Bucket=settings.s3_bucket,
            Key=key,
            Body=b"not an audio or video recording",
            ContentType="application/octet-stream",
        )
        safe_to_delete = False
        response = client.post(
            urljoin(str(client.base_url), f"{settings.api_prefix}/transcriptions"),
            json={"s3_key": key, "language_hint": "auto"},
        )
        if response.status_code == 415 and _safe_api_code(response) == "unsupported_media_type":
            safe_to_delete = True
            passed = True
            print("PASS unsupported media was rejected by the transcription API")
        else:
            print(f"FAIL unsupported media case returned {_safe_api_code(response)}")
            safe_to_delete = 400 <= response.status_code < 500
    except (BotoCoreError, ClientError) as error:
        print(f"FAIL invalid-media fixture storage ({_safe_aws_code(error)})")
    except httpx.RequestError as error:
        safe_to_delete = False
        print(f"FAIL invalid-media API request ({type(error).__name__})")
    finally:
        if upload_attempted and safe_to_delete:
            cleanup_ok = _delete_owned_object(s3, settings, key)
        elif upload_attempted:
            print(f"CLEANUP DEFERRED: temporary object may still be in use; key={key}")
    return passed and cleanup_ok


def _run_transcription_case(
    s3,
    client: httpx.Client,
    settings: Settings,
    audio_path: Path,
    scenario: str,
    overall_timeout: int,
    poll_interval: float,
) -> bool:
    try:
        content_type, suffix = _audio_details(audio_path, settings)
    except (OSError, ValueError) as error:
        print(f"FAIL local audio fixture ({type(error).__name__})")
        return False
    key = f"uploads/integration/transcription-{uuid4().hex}{suffix}"
    upload_attempted = False
    request_started = False
    terminal = False
    passed = False
    cleanup_ok = True
    safe_to_delete = True
    response = None
    try:
        with audio_path.open("rb") as audio_file:
            upload_attempted = True
            s3.put_object(
                Bucket=settings.s3_bucket,
                Key=key,
                Body=audio_file,
                ContentType=content_type,
            )
        print(f"PASS {scenario} fixture uploaded to private uploads/ object")

        request_started = True
        safe_to_delete = False
        response = client.post(
            urljoin(str(client.base_url), f"{settings.api_prefix}/transcriptions"),
            headers={"Idempotency-Key": f"integration-{uuid4().hex}"},
            json={"s3_key": key, "language_hint": "auto"},
        )
        if response.status_code not in (200, 202):
            terminal = 400 <= response.status_code < 500
            safe_to_delete = terminal
            print(f"FAIL transcription request rejected ({_safe_api_code(response)})")
        else:
            try:
                accepted = response.json()
                transcription_id = accepted.get("transcription_id")
                status_url = accepted.get("status_url")
                accepted_key = accepted.get("s3_key")
            except (ValueError, AttributeError):
                print("FAIL transcription API returned an invalid acceptance response")
            else:
                if not isinstance(transcription_id, str) or not isinstance(status_url, str) or accepted_key != key:
                    print("FAIL transcription API acceptance response is incomplete or mismatched")
                else:
                    print("PASS transcription job accepted by the API")
                    deadline = time.monotonic() + overall_timeout
                    polling_failed = False
                    while time.monotonic() < deadline:
                        try:
                            status_response = client.get(urljoin(str(client.base_url), status_url))
                        except httpx.RequestError as error:
                            print(f"FAIL status polling request ({type(error).__name__})")
                            polling_failed = True
                            break
                        if status_response.status_code != 200:
                            print(f"FAIL status polling returned HTTP_{status_response.status_code}")
                            polling_failed = True
                            break
                        try:
                            job = status_response.json()
                        except ValueError:
                            print("FAIL status endpoint returned invalid JSON")
                            polling_failed = True
                            break
                        state = job.get("status") if isinstance(job, dict) else None
                        if state in ("completed", "failed"):
                            terminal = True
                            if state == "failed":
                                error_code = job.get("error_code") if isinstance(job.get("error_code"), str) else "unknown_error"
                                print(f"FAIL worker marked job failed ({error_code})")
                                break
                            verified, reason = _verify_transcript(job, settings.groq_transcription_model)
                            if not verified:
                                print(f"FAIL completed job verification ({reason})")
                                break
                            transcript = job["transcript"]
                            print("PASS persisted original transcript, nonempty timestamped segments, and Groq metadata verified")
                            language_count = len(transcript["detected_languages"])
                            print(f"PASS scenario={scenario}; detected_language_count={language_count}; segment_count={len(transcript['segments'])}")
                            passed = True
                            break
                        if state not in ("pending", "processing"):
                            print("FAIL job returned an unknown processing status")
                            polling_failed = True
                            break
                        time.sleep(poll_interval)
                    else:
                        print(f"FAIL transcription did not reach a terminal state within {overall_timeout} seconds")
                    if polling_failed and not terminal:
                        print("Check the running API/worker and review its safe job status before retrying.")
    except (BotoCoreError, ClientError) as error:
        print(f"FAIL S3 integration request ({_safe_aws_code(error)})")
    except httpx.RequestError as error:
        print(f"FAIL transcription API request ({type(error).__name__})")
        request_started = True
        safe_to_delete = False
    except (OSError, ValueError) as error:
        print(f"FAIL local audio fixture ({type(error).__name__})")
    finally:
        if upload_attempted:
            # A terminal job no longer reads the source. Before acceptance, delete
            # only on a definite client-side rejection; transport failures are ambiguous.
            can_delete = terminal or safe_to_delete
            if can_delete:
                cleanup_ok = _delete_owned_object(s3, settings, key)
            else:
                print(f"CLEANUP DEFERRED: job may still be using this test object; key={key}")
        if not passed and not terminal and request_started:
            print("Check the running API/worker and review its safe job status before retrying.")
    return passed and cleanup_ok


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Opt-in real AWS and Groq transcription integration check")
    parser.add_argument("--base-url", default=os.getenv("ANDAAZ_API_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--scenario", choices=("english", "telugu", "mixed"), default="english")
    parser.add_argument("--audio", type=Path, help="Existing short audio fixture; Telugu/mixed runs require this")
    parser.add_argument("--overall-timeout-seconds", type=int, default=600)
    parser.add_argument("--poll-interval-seconds", type=float, default=2.0)
    parser.add_argument("--skip-invalid-media-check", action="store_true")
    parser.add_argument(
        "--confirm-consented-audio",
        action="store_true",
        help="Required when --audio points to a human recording sent to Groq",
    )
    parser.add_argument(
        "--confirm-external-processing",
        action="store_true",
        help="Required to upload audio to AWS and submit it to the hosted Groq provider",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if not args.confirm_external_processing:
        print("FAIL opt-in required: pass --confirm-external-processing to upload and transcribe")
        return 2
    if args.audio and not args.confirm_consented_audio:
        print("FAIL consent confirmation required for a supplied recording; pass --confirm-consented-audio")
        return 2
    if args.scenario in {"telugu", "mixed"} and not args.audio:
        print(f"FAIL scenario={args.scenario} requires a suitable consented recording via --audio")
        return 2
    if args.overall_timeout_seconds <= 0 or args.poll_interval_seconds <= 0:
        print("FAIL timeout and polling interval must be positive")
        return 2

    settings = get_settings()
    if not settings.groq_api_key:
        print("FAIL GROQ_API_KEY is not configured for this environment")
        return 2
    s3 = _verify_aws(settings)
    if s3 is None:
        return 2

    generated_directory = None
    fixture = args.audio
    if fixture is None:
        generated_directory = tempfile.TemporaryDirectory(prefix="andaaz-se-integration-")
        fixture = Path(generated_directory.name) / "synthetic-english.wav"
        try:
            _generate_english_fixture(fixture)
            print("PASS short synthetic English speech fixture generated")
        except (OSError, subprocess.SubprocessError, RuntimeError) as error:
            print(f"FAIL synthetic English fixture generation ({type(error).__name__})")
            generated_directory.cleanup()
            return 2

    test_succeeded = False
    try:
        timeout = httpx.Timeout(connect=5.0, read=20.0, write=30.0, pool=5.0)
        with httpx.Client(base_url=args.base_url.rstrip("/") + "/", timeout=timeout) as client:
            # Check the local API before creating any S3 test object.
            try:
                health = client.get(f"{settings.api_prefix}/health")
            except httpx.RequestError as error:
                print(f"FAIL local API unavailable ({type(error).__name__}); start the backend first")
                return 2
            if health.status_code != 200:
                print(f"FAIL local API health check returned HTTP_{health.status_code}")
                return 2
            print("PASS local API health check")

            test_succeeded = _run_transcription_case(
                s3,
                client,
                settings,
                fixture,
                args.scenario,
                args.overall_timeout_seconds,
                args.poll_interval_seconds,
            )
            invalid_succeeded = True
            if not args.skip_invalid_media_check:
                invalid_succeeded = _run_invalid_media_case(s3, client, settings)
            test_succeeded = test_succeeded and invalid_succeeded
    finally:
        if generated_directory is not None:
            generated_directory.cleanup()

    if test_succeeded:
        print("PASS real end-to-end transcription integration")
        return 0
    print("FAIL real end-to-end transcription integration")
    return 1


if __name__ == "__main__":
    sys.exit(main())


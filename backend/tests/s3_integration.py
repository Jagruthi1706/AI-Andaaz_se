"""Opt-in real S3 upload integration check.

Run from PowerShell with the command documented in the repository README or the
assistant response that provides this script.

This script uploads only a generated one-pixel JPEG under uploads/ and removes
that exact object after checking its content type and metadata.
"""

from __future__ import annotations

import base64
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4
import xml.etree.ElementTree as ET

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, ProfileNotFound

# Make `app` importable regardless of the shell's current directory.
BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.services.s3 import get_s3_service  # noqa: E402

AWS_PROFILE = "andaaz-se-dev"
AWS_REGION = "ap-south-2"
EXPECTED_BUCKET = "andaaz-se-media-202-993039275209-ap-south-2-an"
CONTENT_TYPE = "image/jpeg"

# Base64-encoded valid 1x1 JPEG, written to a temporary file for the PUT.
JPEG_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////"
    "//////////////////////////////////////////////////////////////////////////////////////////////2wBDAf//////////////////////////////////////////////////////////////////////////////////////"
    "//////////////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAAAAAAAAAAAAAAAAb/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/8QAFQEBAQAAAAAAAAAAAAAAAAAAAAX/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIRAxEAPwCdABmX/9k="
)


def fail(message: str) -> int:
    print(f"FAIL: {message}")
    return 1


def error_code(error: BaseException) -> str:
    if isinstance(error, ClientError):
        return str(error.response.get("Error", {}).get("Code", "UnknownClientError"))
    if isinstance(error, urllib.error.HTTPError):
        try:
            root = ET.fromstring(error.read())
            code = root.findtext("Code")
            if code:
                return code
        except ET.ParseError:
            pass
        return f"HTTP{error.code}"
    return type(error).__name__


def main() -> int:
    settings = get_settings()
    if settings.aws_profile != AWS_PROFILE:
        return fail(f"backend config selects profile {settings.aws_profile!r}; expected {AWS_PROFILE!r}")
    if settings.aws_region != AWS_REGION or settings.s3_bucket != EXPECTED_BUCKET:
        return fail("backend bucket or region configuration does not match the integration target")
    if not settings.s3_upload_prefix.rstrip("/") + "/" == "uploads/":
        return fail("backend upload prefix must be uploads/")

    try:
        session = boto3.Session(profile_name=AWS_PROFILE, region_name=AWS_REGION)
        sts = session.client("sts", region_name=AWS_REGION)
        sts.get_caller_identity()
        print("PASS: AWS identity verified for the configured profile")

        verifier = session.client("s3", region_name=AWS_REGION)
        location = verifier.get_bucket_location(Bucket=EXPECTED_BUCKET).get("LocationConstraint")
        bucket_region = location or "us-east-1"
        if bucket_region != AWS_REGION:
            return fail(f"bucket region is {bucket_region}; expected {AWS_REGION}")
        print(f"PASS: bucket region verified ({bucket_region})")

        # Force construction through the same cached S3 service used by the app.
        service = get_s3_service()
        nonce = uuid4().hex
        filename = f"andaaz-se-integration-{nonce}.jpg"
        size_bytes = len(JPEG_BYTES)
        key, upload_url, metadata_headers = service.create_presigned_upload(
            filename=filename,
            content_type=CONTENT_TYPE,
            size_bytes=size_bytes,
        )
        required_headers = {"Content-Type": CONTENT_TYPE, **metadata_headers}
        if not key.startswith("uploads/"):
            return fail("backend generated an object key outside uploads/")
        if required_headers.get("x-amz-meta-declared-size") != str(size_bytes):
            return fail("backend returned an unexpected declared-size header")
        if required_headers.get("x-amz-meta-original-filename") != filename:
            return fail("backend returned an unexpected original-filename header")
        print("PASS: backend generated a presigned PUT and all required signed headers")

        put_succeeded = False
        cleanup_succeeded = False
        try:
            with tempfile.TemporaryDirectory(prefix="andaaz-se-s3-test-") as temp_dir:
                jpeg_path = Path(temp_dir) / filename
                jpeg_path.write_bytes(JPEG_BYTES)
                request = urllib.request.Request(
                    upload_url,
                    data=jpeg_path.read_bytes(),
                    headers=required_headers,
                    method="PUT",
                )
                try:
                    with urllib.request.urlopen(request, timeout=60) as response:
                        if response.status not in (200, 201, 204):
                            return fail(f"S3 PUT returned HTTP {response.status}")
                except urllib.error.HTTPError as exc:
                    return fail(f"S3 PUT rejected the request ({error_code(exc)})")
                except (urllib.error.URLError, TimeoutError) as exc:
                    return fail(f"S3 PUT failed ({type(exc).__name__})")
                put_succeeded = True
                print("PASS: generated JPEG uploaded with every required header")

            head = verifier.head_object(Bucket=EXPECTED_BUCKET, Key=key)
            expected_metadata = {
                "declared-size": str(size_bytes),
                "original-filename": filename,
            }
            if head.get("ContentLength") != size_bytes:
                raise RuntimeError("verified object size does not match the generated JPEG")
            if head.get("ContentType") != CONTENT_TYPE:
                raise RuntimeError("verified object Content-Type does not match")
            if head.get("Metadata") != expected_metadata:
                raise RuntimeError("verified object metadata does not match the signed request")
            print("PASS: object exists under uploads/ and Content-Type and metadata match")
        finally:
            # After a successful PUT, this exact unpredictable key is ours. If PUT
            # failed, only clean up if HEAD proves the nonce metadata matches.
            owned = put_succeeded
            if not owned:
                try:
                    existing = verifier.head_object(Bucket=EXPECTED_BUCKET, Key=key)
                    owned = (
                        existing.get("Metadata", {}).get("original-filename") == filename
                        and existing.get("Metadata", {}).get("declared-size") == str(size_bytes)
                    )
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                        print(f"FAIL: could not safely determine cleanup ownership ({error_code(exc)})")
            if owned:
                try:
                    verifier.delete_object(Bucket=EXPECTED_BUCKET, Key=key)
                    cleanup_succeeded = True
                    print("PASS: temporary integration object deleted")
                except (BotoCoreError, ClientError) as exc:
                    print(f"FAIL: temporary object cleanup failed ({error_code(exc)})")
            else:
                cleanup_succeeded = True

        if not put_succeeded or not cleanup_succeeded:
            return 1
        print("PASS: real S3 upload integration test completed")
        return 0
    except (NoCredentialsError, ProfileNotFound) as exc:
        return fail(f"AWS profile/credentials unavailable ({error_code(exc)}); no upload was attempted")
    except ClientError as exc:
        return fail(f"AWS request failed ({error_code(exc)}); no presigned URL or credentials displayed")
    except BotoCoreError as exc:
        return fail(f"AWS SDK request failed ({error_code(exc)})")
    except Exception as exc:
        return fail(f"integration check failed ({type(exc).__name__})")


if __name__ == "__main__":
    raise SystemExit(main())

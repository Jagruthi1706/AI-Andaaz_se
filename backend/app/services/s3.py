from functools import lru_cache
from pathlib import PurePath
from uuid import uuid4

import boto3
from botocore.config import Config

from app.core.config import get_settings


class S3Service:
    """Small S3 adapter; credentials are resolved by the AWS SDK credential chain."""

    def __init__(self, client, bucket: str, prefix: str, ttl_seconds: int) -> None:
        self.client = client
        self.bucket = bucket
        self.prefix = prefix.rstrip("/") + "/"
        self.ttl_seconds = ttl_seconds

    def create_presigned_upload(
        self, filename: str, content_type: str, size_bytes: int
    ) -> tuple[str, str, dict[str, str]]:
        # The original name is metadata only. A generated UUID prevents path traversal
        # and collisions, and every key is rooted in the IAM-authorized prefix.
        suffix = PurePath(filename.replace("\\", "/")).suffix.lower()[:16]
        key = f"{self.prefix}{uuid4().hex}{suffix}"
        metadata_headers = {
            "x-amz-meta-declared-size": str(size_bytes),
            "x-amz-meta-original-filename": filename,
        }
        url = self.client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ContentType": content_type,
                "Metadata": {
                    "declared-size": metadata_headers["x-amz-meta-declared-size"],
                    "original-filename": metadata_headers["x-amz-meta-original-filename"],
                },
            },
            ExpiresIn=self.ttl_seconds,
            HttpMethod="PUT",
        )
        return key, url, metadata_headers


@lru_cache
def get_s3_service() -> S3Service:
    settings = get_settings()
    session = boto3.Session(profile_name=settings.aws_profile, region_name=settings.aws_region)
    client = session.client(
        "s3",
        endpoint_url=f"https://s3.{settings.aws_region}.amazonaws.com",
        config=Config(
            region_name=settings.aws_region,
            signature_version="s3v4",
            s3={"addressing_style": "virtual"},
        ),
    )
    return S3Service(client, settings.s3_bucket, settings.s3_upload_prefix, settings.presigned_url_ttl_seconds)

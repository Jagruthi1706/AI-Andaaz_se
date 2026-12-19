from io import BytesIO
import json
from pathlib import Path
import subprocess

import pytest
from botocore.exceptions import ClientError

from app.core.config import Settings
from app.services.audio_preparation import AudioPreparationError
from app.services.media import MediaProcessingService, MediaValidationError


class FakeS3:
    def __init__(self, body=b"synthetic-media", content_type="audio/wav", reported_size=None):
        self.body = body
        self.content_type = content_type
        self.reported_size = len(body) if reported_size is None else reported_size
        self.head_calls = []
        self.get_calls = []

    def head_object(self, **kwargs):
        self.head_calls.append(kwargs)
        return {"ContentType": self.content_type, "ContentLength": self.reported_size}

    def get_object(self, **kwargs):
        self.get_calls.append(kwargs)
        return {"Body": BytesIO(self.body)}


def make_service(s3, tmp_path, **overrides):
    settings = Settings(
        s3_bucket="test-bucket",
        max_upload_size_bytes=100,
        media_max_temp_bytes=200,
        media_max_duration_seconds=10,
        transcription_db_path=str(tmp_path / "jobs.sqlite3"),
        **overrides,
    )
    return MediaProcessingService(s3, settings)


def test_inspect_checks_prefix_head_metadata_and_actual_limits(tmp_path):
    s3 = FakeS3(content_type="audio/wav")
    service = make_service(s3, tmp_path)
    info = service.inspect_object("uploads/test-object")
    assert info.content_type == "audio/wav"
    assert info.size_bytes == len(s3.body)
    assert s3.head_calls == [{"Bucket": "test-bucket", "Key": "uploads/test-object"}]


@pytest.mark.parametrize("key", ["other/file.mp3", "uploads/../private.mp3", "uploads//empty.mp3"])
def test_rejects_invalid_keys_before_s3_access(tmp_path, key):
    s3 = FakeS3()
    with pytest.raises(MediaValidationError) as exc_info:
        make_service(s3, tmp_path).inspect_object(key)
    assert exc_info.value.code == "invalid_s3_key"
    assert s3.head_calls == []


def test_rejects_missing_and_non_media_objects(tmp_path):
    s3 = FakeS3(content_type="image/jpeg")
    service = make_service(s3, tmp_path)
    with pytest.raises(MediaValidationError) as exc_info:
        service.inspect_object("uploads/picture.jpg")
    assert exc_info.value.status_code == 415

    s3.head_object = lambda **kwargs: (_ for _ in ()).throw(
        ClientError({"Error": {"Code": "NoSuchKey", "Message": "missing"}}, "HeadObject")
    )
    with pytest.raises(MediaValidationError) as missing:
        service.inspect_object("uploads/missing.mp3")
    assert missing.value.status_code == 404


def test_rejects_actual_object_size_over_limit(tmp_path):
    s3 = FakeS3(reported_size=101)
    with pytest.raises(MediaValidationError) as exc_info:
        make_service(s3, tmp_path).inspect_object("uploads/large.wav")
    assert exc_info.value.code == "media_too_large"
    assert exc_info.value.status_code == 413


def test_audio_is_downloaded_to_random_temp_path_and_cleaned(tmp_path, monkeypatch):
    s3 = FakeS3(body=b"WAVE-data")
    service = make_service(s3, tmp_path)
    probe_json = json.dumps({"format": {"duration": "4.25"}, "streams": [{"codec_type": "audio"}]})
    def fake_run(command, **kwargs):
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout=probe_json, stderr="")
        Path(command[-1]).write_bytes(b"normalized-flac")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr("app.services.media.subprocess.run", fake_run)

    with service.prepare_media("uploads/audio.wav") as prepared:
        audio_path = prepared.audio_path
        local_path = prepared.local_media_path
        temp_dir = audio_path.parent
        assert audio_path != local_path
        assert audio_path.read_bytes() == b"normalized-flac"
        assert prepared.audio_chunks[0].path == audio_path
        assert prepared.sample_rate == 16000
        assert prepared.channels == 1
        assert prepared.audio_encoding == "flac"
        assert prepared.duration_seconds == 4.25
        assert prepared.has_video is False
        assert audio_path.name.startswith("normalized-")
        assert local_path.name.startswith("source-")
    assert not temp_dir.exists()
    assert local_path != audio_path
    assert s3.get_calls == [{"Bucket": "test-bucket", "Key": "uploads/audio.wav"}]


def test_video_audio_is_extracted_without_mutating_source_and_cleaned(tmp_path, monkeypatch):
    source_bytes = b"synthetic-video"
    s3 = FakeS3(body=source_bytes, content_type="video/mp4")
    service = make_service(s3, tmp_path)
    probe_json = json.dumps(
        {"format": {"duration": "8"}, "streams": [{"codec_type": "video"}, {"codec_type": "audio"}]}
    )
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout=probe_json, stderr="")
        assert "-map" in command
        assert command[command.index("-map") + 1] == "0:a:0"
        assert "-vn" in command
        Path(command[-1]).write_bytes(b"synthetic-flac")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr("app.services.media.subprocess.run", fake_run)
    with service.prepare_media("uploads/video.mp4") as prepared:
        local_source = prepared.local_media_path
        extracted = prepared.audio_path
        temp_dir = extracted.parent
        assert prepared.has_video is True
        assert extracted != local_source
        assert extracted.suffix == ".flac"
        assert extracted.read_bytes() == b"synthetic-flac"
        assert local_source.read_bytes() == source_bytes
    assert not temp_dir.exists()
    assert s3.body == source_bytes
    assert len(commands) == 3  # source probe, normalization, normalized-duration probe


def test_rejects_media_without_audio_or_duration_over_limit(tmp_path, monkeypatch):
    s3 = FakeS3(content_type="video/mp4")
    service = make_service(s3, tmp_path)
    no_audio = json.dumps({"format": {"duration": "1"}, "streams": [{"codec_type": "video"}]})
    monkeypatch.setattr(
        "app.services.media.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, stdout=no_audio, stderr=""),
    )
    with pytest.raises(MediaValidationError) as no_audio_error:
        with service.prepare_media("uploads/no-audio.mp4"):
            pass
    assert no_audio_error.value.code == "no_audio_stream"

    s3.content_type = "audio/wav"
    too_long = json.dumps({"format": {"duration": "11"}, "streams": [{"codec_type": "audio"}]})
    monkeypatch.setattr(
        "app.services.media.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, stdout=too_long, stderr=""),
    )
    with pytest.raises(MediaValidationError) as long_error:
        with service.prepare_media("uploads/long.wav"):
            pass
    assert long_error.value.code == "media_too_long"


def test_rejects_stored_audio_type_that_contains_video_stream(tmp_path, monkeypatch):
    s3 = FakeS3(content_type="audio/wav")
    service = make_service(s3, tmp_path)
    probe = json.dumps(
        {"format": {"duration": "1"}, "streams": [{"codec_type": "audio"}, {"codec_type": "video"}]}
    )
    monkeypatch.setattr(
        "app.services.media.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, stdout=probe, stderr=""),
    )
    with pytest.raises(MediaValidationError) as exc_info:
        with service.prepare_media("uploads/mislabeled.wav"):
            pass
    assert exc_info.value.code == "media_type_mismatch"


def test_missing_ffprobe_is_reported_safely(tmp_path, monkeypatch):
    s3 = FakeS3()
    service = make_service(s3, tmp_path)

    def missing_tool(*args, **kwargs):
        raise FileNotFoundError("private diagnostic")

    monkeypatch.setattr("app.services.media.subprocess.run", missing_tool)
    with pytest.raises(MediaValidationError) as exc_info:
        with service.prepare_media("uploads/audio.wav"):
            pass
    assert exc_info.value.code == "media_tools_unavailable"
    assert "private diagnostic" not in exc_info.value.message


def test_download_size_mismatch_fails_and_temp_directory_is_cleaned(tmp_path, monkeypatch):
    s3 = FakeS3(body=b"bytes", content_type="audio/wav", reported_size=4)
    service = make_service(s3, tmp_path)
    monkeypatch.setattr("app.services.media.tempfile.tempdir", str(tmp_path))
    with pytest.raises(MediaValidationError) as exc_info:
        with service.prepare_media("uploads/truncated.wav"):
            pass
    assert exc_info.value.code == "media_size_mismatch"
    assert not list(tmp_path.glob("andaaz-se-media-*"))


def test_normalization_timeout_cleans_media_temp_directory(tmp_path, monkeypatch):
    s3 = FakeS3(content_type="audio/wav")
    service = make_service(s3, tmp_path)
    monkeypatch.setattr("app.services.media.tempfile.tempdir", str(tmp_path))
    probe_json = json.dumps({"format": {"duration": "4"}, "streams": [{"codec_type": "audio"}]})
    calls = 0

    def fail_normalization(command, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return subprocess.CompletedProcess(command, 0, stdout=probe_json, stderr="")
        raise subprocess.TimeoutExpired(command, kwargs["timeout"], stderr="private diagnostic")

    monkeypatch.setattr("app.services.media.subprocess.run", fail_normalization)
    with pytest.raises(AudioPreparationError) as exc_info:
        with service.prepare_media("uploads/normalization-timeout.wav"):
            pass
    assert exc_info.value.code == "audio_preparation_timeout"
    assert "private diagnostic" not in exc_info.value.message
    assert not list(tmp_path.glob("andaaz-se-media-*"))
def test_probe_timeout_is_reported_without_raw_tool_output(tmp_path, monkeypatch):
    s3 = FakeS3()
    service = make_service(s3, tmp_path)

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"], stderr="sensitive diagnostic")

    monkeypatch.setattr("app.services.media.subprocess.run", timeout)
    with pytest.raises(MediaValidationError) as exc_info:
        with service.prepare_media("uploads/audio.wav"):
            pass
    assert exc_info.value.code == "media_processing_timeout"
    assert "sensitive diagnostic" not in exc_info.value.message

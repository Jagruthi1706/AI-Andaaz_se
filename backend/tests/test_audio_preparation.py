import subprocess

from pathlib import Path

import pytest

from app.core.config import Settings
from app.services.audio_preparation import AudioPreparationError, AudioPreparationService


def make_settings(tmp_path, **overrides):
    values = {
        "transcription_db_path": str(tmp_path / "jobs.sqlite3"),
        "media_max_temp_bytes": 1024,
        "audio_chunk_max_bytes": 100,
        "audio_chunk_max_duration_seconds": 3,
        "audio_chunk_overlap_seconds": 1.0,
        "audio_preparation_timeout_seconds": 30,
        "ffprobe_binary": "ffprobe",
    }
    values.update(overrides)
    return Settings(**values)


def install_fake_ffmpeg(monkeypatch, chunk_encoder=None, duration=2.5):
    commands = []

    def fake_run(command, **kwargs):
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout=str(duration), stderr="")
        commands.append(command)
        assert kwargs["shell"] is False
        assert "-ac" in command and command[command.index("-ac") + 1] == "1"
        assert "-ar" in command and command[command.index("-ar") + 1] == "16000"
        assert command[command.index("-c:a") + 1] == "flac"
        output_path = Path(command[-1])
        if "-ss" in command:
            if chunk_encoder:
                chunk_encoder(command, output_path)
            else:
                output_path.write_bytes(b"chunk-data")
        else:
            output_path.write_bytes(b"normalized-audio")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr("app.services.audio_preparation.subprocess.run", fake_run)
    return commands


def test_normalizes_audio_and_returns_provider_ready_short_chunk(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"synthetic-source")
    commands = install_fake_ffmpeg(monkeypatch)
    prepared = AudioPreparationService(make_settings(tmp_path)).prepare(source, 2.5, tmp_path)

    assert prepared.normalized_path.is_file()
    assert prepared.normalized_path.suffix == ".flac"
    assert prepared.sample_rate == 16000
    assert prepared.channels == 1
    assert prepared.encoding == "flac"
    assert len(prepared.chunks) == 1
    assert prepared.chunks[0].path == prepared.normalized_path
    assert prepared.chunks[0].start_seconds == 0
    assert prepared.chunks[0].end_seconds == 2.5
    assert prepared.chunks[0].overlap_before_seconds == 0
    assert len(commands) == 1  # no redundant segmentation pass for a short recording


def test_long_audio_chunks_preserve_order_offsets_and_overlap(tmp_path, monkeypatch):
    source = tmp_path / "long.wav"
    source.write_bytes(b"synthetic-source")
    commands = install_fake_ffmpeg(monkeypatch, duration=7)
    prepared = AudioPreparationService(make_settings(tmp_path)).prepare(source, 7, tmp_path)

    chunks = prepared.chunks
    assert [chunk.index for chunk in chunks] == [1, 2, 3]
    assert [(chunk.start_seconds, chunk.end_seconds) for chunk in chunks] == [
        (0.0, 3.0),
        (2.0, 5.0),
        (4.0, 7.0),
    ]
    assert [chunk.overlap_before_seconds for chunk in chunks] == [0.0, 1.0, 1.0]
    assert all(chunk.path.is_file() and chunk.size_bytes == chunk.path.stat().st_size for chunk in chunks)
    assert len(commands) == 4  # one normalization plus three ordered chunks


def test_oversized_encoded_chunk_is_split_further(tmp_path, monkeypatch):
    source = tmp_path / "dense.wav"
    source.write_bytes(b"source")

    def size_by_duration(command, output_path):
        length = float(command[command.index("-t") + 1])
        output_path.write_bytes(b"x" * (10 if length > 3 else 4))

    install_fake_ffmpeg(monkeypatch, size_by_duration, duration=4)
    settings = make_settings(tmp_path, audio_chunk_max_bytes=8, audio_chunk_max_duration_seconds=10)
    prepared = AudioPreparationService(settings).prepare(source, 4, tmp_path)

    assert [(chunk.start_seconds, chunk.end_seconds) for chunk in prepared.chunks] == [
        (0.0, 2.5),
        (1.5, 4.0),
    ]
    assert [chunk.overlap_before_seconds for chunk in prepared.chunks] == [0.0, 1.0]
    assert all(chunk.size_bytes < 8 for chunk in prepared.chunks)


def test_rejects_empty_audio(tmp_path):
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    with pytest.raises(AudioPreparationError) as exc_info:
        AudioPreparationService(make_settings(tmp_path)).prepare(empty, 1, tmp_path)
    assert exc_info.value.code == "invalid_audio"


def test_ffmpeg_failure_is_sanitized(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")

    def fail(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 1, stdout="", stderr="private diagnostic")

    monkeypatch.setattr("app.services.audio_preparation.subprocess.run", fail)
    with pytest.raises(AudioPreparationError) as exc_info:
        AudioPreparationService(make_settings(tmp_path)).prepare(source, 2, tmp_path)
    assert exc_info.value.code == "audio_normalization_failed"
    assert "private diagnostic" not in exc_info.value.message


def test_partial_ffmpeg_decode_reports_unreadable_tail_without_fabricating_audio(tmp_path, monkeypatch):
    source = tmp_path / "truncated.wav"
    source.write_bytes(b"damaged-source")
    calls = []

    def partially_decode(command, **kwargs):
        calls.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout="1.75", stderr="")
        Path(command[-1]).write_bytes(b"recoverable-audio")
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="private decoder diagnostic")

    monkeypatch.setattr("app.services.audio_preparation.subprocess.run", partially_decode)
    prepared = AudioPreparationService(make_settings(tmp_path)).prepare(source, 2.5, tmp_path)

    assert prepared.duration_seconds == 1.75
    assert prepared.missing_intervals == ((1.75, 2.5),)
    assert "partially_readable_audio" in prepared.warnings
    assert "audio_tail_unreadable" in prepared.warnings
    assert prepared.chunks[0].end_seconds == 1.75
    assert "private decoder diagnostic" not in str(prepared.warnings)


def test_ffmpeg_timeout_is_bounded(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")

    def timeout(*args, **kwargs):
        assert kwargs["timeout"] > 0
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"], stderr="sensitive output")

    monkeypatch.setattr("app.services.audio_preparation.subprocess.run", timeout)
    with pytest.raises(AudioPreparationError) as exc_info:
        AudioPreparationService(make_settings(tmp_path)).prepare(source, 2, tmp_path)
    assert exc_info.value.code == "audio_preparation_timeout"
    assert "sensitive output" not in exc_info.value.message


def test_invalid_duration_is_rejected(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")
    monkeypatch.setattr(
        "app.services.audio_preparation.subprocess.run",
        lambda *args, **kwargs: pytest.fail("FFmpeg must not run for invalid duration"),
    )
    with pytest.raises(AudioPreparationError) as exc_info:
        AudioPreparationService(make_settings(tmp_path)).prepare(source, 0, tmp_path)
    assert exc_info.value.code == "invalid_audio_duration"

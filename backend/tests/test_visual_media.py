from io import BytesIO
import json
from pathlib import Path
import subprocess

import pytest
from PIL import Image

from app.core.config import Settings
from app.services.media import MediaObjectInfo
from app.services.visual_media import (
    ImageProcessingService,
    VideoFrameExtractionService,
    VisualMediaError,
)


class FakeS3Client:
    def get_object(self, **kwargs):
        return {"Body": BytesIO(b"source-image")}


class FakeS3:
    client = FakeS3Client()


class FakeMediaService:
    def inspect_object(self, _key):
        return MediaObjectInfo("uploads/cook.mp4", "video/mp4", 12)

    def _download_to_file(self, _source, destination):
        destination.write_bytes(b"video")

    def _probe(self, _path):
        return {
            "format": {"duration": "21.0"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 640, "height": 480, "r_frame_rate": "30/1"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        }


def _write_jpeg(path, color=(120, 80, 40)):
    Image.new("RGB", (96, 64), color).save(path, format="JPEG")


def test_image_validation_and_prepared_file_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.visual_media.get_s3_service", lambda: FakeS3())
    settings = Settings(image_max_size_bytes=1000, image_max_pixels=100000, visual_frame_max_dimension=512)

    def fake_run(command, **kwargs):
        if command[0] == settings.ffprobe_binary:
            stdout = json.dumps({"streams": [{"codec_name": "mjpeg", "width": 320, "height": 240}]})
        else:
            Path(command[-1]).write_bytes(b"small-jpeg")
            stdout = ""
        return subprocess.CompletedProcess(command, 0, stdout, "")

    monkeypatch.setattr("app.services.visual_media.subprocess.run", fake_run)
    service = ImageProcessingService(settings)
    with service.prepare_image({
        "object_key": "uploads/dish.jpg", "content_type": "image/jpeg", "size_bytes": len(b"source-image")
    }) as prepared:
        path = prepared.path
        assert prepared.width == 320 and prepared.height == 240
        assert path.is_file()
    assert not path.exists()


def test_image_dimension_cap_rejects_before_decode(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.visual_media.get_s3_service", lambda: FakeS3())
    settings = Settings(image_max_dimension=100, image_max_pixels=100000)

    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command, 0, json.dumps({"streams": [{"codec_name": "mjpeg", "width": 200, "height": 100}]}), ""
        )

    monkeypatch.setattr("app.services.visual_media.subprocess.run", fake_run)
    service = ImageProcessingService(settings)
    with pytest.raises(VisualMediaError) as error:
        with service.prepare_image({
            "object_key": "uploads/large.jpg", "content_type": "image/jpeg", "size_bytes": len(b"source-image")
        }):
            pass
    assert error.value.code == "image_dimensions_too_large"


def test_video_extracts_periodic_scene_and_key_frames_with_timestamps(tmp_path, monkeypatch):
    settings = Settings(visual_frame_interval_seconds=10, visual_max_frames_per_video=6)
    timestamps_by_method = {"fps=": "0.000000", "scene": "5.000000", "pict_type": "10.000000"}
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        filter_value = command[command.index("-vf") + 1]
        if "fps=" in filter_value:
            method, timestamp, content = "periodic", timestamps_by_method["fps="], b"periodic"
        elif "scene" in filter_value:
            method, timestamp, content = "scene_change", timestamps_by_method["scene"], b"scene"
        else:
            method, timestamp, content = "key_frame", timestamps_by_method["pict_type"], b"keyframe"
        output_pattern = Path(command[-1])
        output_path = output_pattern.with_name(output_pattern.name.replace("%05d", "00001"))
        _write_jpeg(output_path, {
            "periodic": (120, 80, 40),
            "scene_change": (20, 160, 70),
            "key_frame": (40, 50, 210),
        }[method])
        return subprocess.CompletedProcess(command, 0, "", f"[Parsed_showinfo] pts_time:{timestamp}\n")

    monkeypatch.setattr("app.services.visual_media.subprocess.run", fake_run)
    service = VideoFrameExtractionService(settings, FakeMediaService())
    with service.prepare_video("uploads/cook.mp4") as prepared:
        frame_paths = [frame.path for frame in prepared.frames]
        assert prepared.has_audio is True
        assert prepared.duration_seconds == 21
        assert [frame.timestamp_seconds for frame in prepared.frames] == [0, 5, 10]
        assert {frame.extraction_method for frame in prepared.frames} == {"periodic", "scene_change", "key_frame"}
    assert len(calls) == 3
    assert all(command[command.index("-fps_mode") + 1] == "vfr" for command in calls)
    assert all("-vsync" not in command for command in calls)
    assert all(not path.exists() for path in frame_paths)


def test_nearly_identical_frames_at_same_time_are_deduplicated(tmp_path, monkeypatch):
    settings = Settings(visual_max_frames_per_video=6)

    def fake_run(command, **kwargs):
        output_pattern = Path(command[-1])
        output = output_pattern.with_name(output_pattern.name.replace("%05d", "00001"))
        _write_jpeg(output)
        return subprocess.CompletedProcess(command, 0, "", "[x] pts_time:1.000000")

    monkeypatch.setattr("app.services.visual_media.subprocess.run", fake_run)
    service = VideoFrameExtractionService(settings, FakeMediaService())
    with service.prepare_video("uploads/cook.mp4") as prepared:
        assert len(prepared.frames) == 1
        path = prepared.frames[0].path
    assert not path.exists()


def test_simple_periodic_fallback_recovers_readable_frame_after_filtered_passes_fail(monkeypatch):
    settings = Settings(visual_frame_interval_seconds=10, visual_max_frames_per_video=6)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        filter_graph = command[command.index("-vf") + 1]
        if "mpdecimate" in filter_graph:
            return subprocess.CompletedProcess(command, 1, "", "Invalid data found while processing input")
        output = Path(command[-1]).with_name(Path(command[-1]).name.replace("%05d", "00001"))
        _write_jpeg(output)
        return subprocess.CompletedProcess(command, 0, "", "[showinfo] pts_time:2.000000")

    monkeypatch.setattr("app.services.visual_media.subprocess.run", fake_run)
    service = VideoFrameExtractionService(settings, FakeMediaService())
    with service.prepare_video("uploads/cook.mp4") as prepared:
        assert len(prepared.frames) == 1
        assert prepared.frames[0].extraction_method == "fallback_periodic"
        assert prepared.frames[0].timestamp_seconds == 2.0
        assert all("-map" in command and "0:v:0" in command for command in calls)
        frame_path = prepared.frames[0].path
    assert len(calls) == 4
    assert all(command[command.index("-fps_mode") + 1] == "vfr" for command in calls)
    assert all("-vsync" not in command for command in calls)
    assert not frame_path.exists()


def test_all_frame_passes_failure_retains_safe_concise_diagnostics(monkeypatch):
    settings = Settings(visual_frame_interval_seconds=10, visual_max_frames_per_video=6)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(
            command, 1, "", "Error opening input file C:\\private\\secret.mp4: Invalid data"
        )

    monkeypatch.setattr("app.services.visual_media.subprocess.run", fake_run)
    service = VideoFrameExtractionService(settings, FakeMediaService())
    with pytest.raises(VisualMediaError) as raised:
        with service.prepare_video("uploads/cook.mp4"):
            pytest.fail("No frames should be yielded")
    assert raised.value.code == "no_video_frames"
    assert len(raised.value.diagnostics) == 4
    assert all(command[command.index("-fps_mode") + 1] == "vfr" for command in calls)
    assert all("-vsync" not in command for command in calls)
    assert all(any(name in item for name in ("periodic", "scene_change", "key_frame", "fallback_periodic")) for item in raised.value.diagnostics)
    assert all("secret.mp4" not in item and "C:\\private" not in item for item in raised.value.diagnostics)

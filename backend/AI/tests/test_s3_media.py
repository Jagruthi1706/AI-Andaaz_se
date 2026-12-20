from dataclasses import replace
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from unittest.mock import Mock, patch
import wave

from botocore.exceptions import ClientError, ProfileNotFound
from PIL import Image

from app.core.config import Settings
from AI.media_intelligence import s3_media as s3
from AI.media_intelligence.media_validator import run
from AI.media_intelligence.s3_media import _storage as configured_storage


class RetrievalTests(unittest.TestCase):
    def patched(self, name, **kwargs):
        p = patch.object(s3, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def setUp(self):
        self.cfg = Settings()
        self.config = self.patched("get_settings", return_value=self.cfg)
        self.storage = self.patched("_storage")
        self.client = self.storage.return_value
        self.resolve = Mock()
        self.adapter = s3.S3Media(self.resolve)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        data = BytesIO()
        with wave.open(data, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            w.writeframes(bytes(32000))
        self.fixture(data.getvalue(), "audio/wav", "wav")

    def fixture(self, data, mime, ext):
        self.upload = s3.OwnedUpload("item", "alice", "uploads/" + "a"*32 + "." + ext,
                                     mime, len(data), '"etag"')
        self.resolve.return_value = self.upload
        self.body = BytesIO(data)
        self.response = dict(Body=self.body, ContentLength=len(data), ContentType=mime,
                             ETag=self.upload.etag, Metadata={"original-filename": "../../escape",
                             "declared-size": str(len(data))})
        self.client.get_object.return_value = self.response

    def fails(self, code, user="alice", asset="item"):
        with self.assertRaises(s3.RetrievalError) as raised:
            with self.adapter.open(user, asset):
                self.fail("Unexpected access")
        self.assertEqual(raised.exception.code, code)
        self.assertNotIn("PRIVATE", str(raised.exception.as_dict()))

    def test_deny_before_aws(self):
        with self.assertRaises(s3.RetrievalError):
            with s3.S3Media().open("alice", "item"):
                self.fail()
        for user, asset in [("bob","item"), ("","item"), ("alice","other"),
                            ("alice","https://example.com"), ("alice","uploads/anything")]:
            self.fails("access_denied", user, asset)
        self.resolve.side_effect = RuntimeError("PRIVATE")
        self.fails("authorization_unavailable")
        self.storage.assert_not_called()

    def test_bad_key(self):
        for key in ["public/file.wav", "uploads/../file.wav", "uploads/user/file.wav",
                    "uploads/escape\\file.wav", "https://example.com/file.wav"]:
            self.resolve.return_value = replace(self.upload, key=key)
            self.fails("access_denied")
        self.storage.assert_not_called()

    def test_success_audio(self):
        start = perf_counter()
        with self.adapter.open("alice", "item") as media:
            print("mock audio retrieval and validation ms", round(1000*(perf_counter()-start), 2))
            path = media.path
            self.assertEqual(path.name, "source.wav")
            self.assertTrue(self.body.closed)
            self.client.get_object.assert_called_once_with(Bucket=self.cfg.s3_bucket,
                                                            Key=self.upload.key, IfMatch=self.upload.etag)
            wav = Path(media.audio()["output_dir"]) / "audio_000000.wav"
            self.assertTrue(wav.is_file())
            with patch.object(s3, "transcribe_file", return_value={"ok": True}) as whisper:
                self.assertTrue(media.transcribe()["ok"])
                self.assertEqual(whisper.call_args.args[0], path)
                self.assertLess(whisper.call_args.kwargs["temp_budget"], self.cfg.media_max_temp_bytes)
        self.assertFalse(path.parent.exists())
        self.assertFalse(wav.exists())
        self.client.delete_object.assert_not_called()

    def test_video_and_cleanup_on_consumer_failure(self):
        source = Path(self.tmp.name)/"muted.mp4"
        run("ffmpeg", "-f", "lavfi", "-i", "testsrc2=s=96x64:r=5:d=1", str(source))
        self.fixture(source.read_bytes(), "video/mp4", "mp4")
        with self.assertRaisesRegex(RuntimeError, "consumer"):
            with self.adapter.open("alice", "item") as media:
                self.assertFalse(media.metadata["has_audio"])
                frame = Path(media.frames()["frames"][0]["image_path"])
                self.assertTrue(frame.is_file())
                raise RuntimeError("consumer")
        self.assertFalse(frame.parent.exists())
        self.assertFalse(media.path.exists())
        self.assertTrue(source.is_file())

    def test_photo(self):
        data = BytesIO()
        Image.new("RGB", (64, 24)).save(data, "PNG")
        self.fixture(data.getvalue(), "image/png", "png")
        with self.adapter.open("alice", "item") as media:
            frame = media.frames()["frames"][0]
            self.assertIsNone(frame["timestamp_seconds"])
            self.assertTrue(Path(frame["image_path"]).is_file())
        self.assertFalse(Path(frame["image_path"]).exists())

    def test_s3_failures(self):
        for aws, code in [("NoSuchKey","not_found"), ("AccessDenied","access_denied"),
                          ("ExpiredToken","expired"), ("PreconditionFailed","changed")]:
            self.client.get_object.side_effect = ClientError(
                {"Error":{"Code":aws, "Message":"PRIVATE"}}, "GetObject")
            self.fails(code)

    def test_timeout(self):
        self.body.read = Mock(side_effect=TimeoutError("PRIVATE"))
        self.fails("timeout")
        self.assertTrue(self.body.closed)

    def test_interrupted_and_excess_bytes(self):
        for data in (b"x", bytes(self.upload.size+1)):
            self.response["Body"] = BytesIO(data)
            with patch.object(s3, "TemporaryDirectory",
                              side_effect=lambda **kw: TemporaryDirectory(dir=self.tmp.name, **kw)):
                self.fails("interrupted")
            self.assertFalse(list(Path(self.tmp.name).iterdir()))

    def test_changed(self):
        self.response["ETag"] = '"different"'
        self.fails("changed")
        self.assertTrue(self.body.closed)

    def test_limits_and_configuration(self):
        for values, code in [({"max_upload_size_bytes":1},"oversized"),
                             ({"media_max_temp_bytes":1},"storage"), ({"aws_profile":""},"configuration")]:
            self.config.return_value = replace(self.cfg, **values)
            self.fails(code)
        self.storage.assert_not_called()

    def test_unavailable_profile(self):
        self.storage.side_effect = ProfileNotFound(profile="PRIVATE")
        self.fails("credentials")

    def test_reject_root(self):
        with patch.object(s3.boto3, "Session") as session, patch.object(s3, "get_s3_service") as svc:
            session.return_value.client.return_value.get_caller_identity.return_value = {
                "Arn":"arn:aws:iam::123456789012:root"}
            with self.assertRaises(s3.RetrievalError):
                configured_storage(self.cfg)
            svc.assert_not_called()

    def test_configured_client_and_bucket_binding(self):
        with patch.object(s3.boto3, "Session") as session, patch.object(s3, "get_s3_service") as svc:
            session.return_value.client.return_value.get_caller_identity.return_value = {
                "Arn":"arn:aws:sts::123456789012:assumed-role/dev/test"}
            svc.return_value.bucket = self.cfg.s3_bucket
            svc.return_value.prefix = self.cfg.s3_upload_prefix
            self.assertIs(configured_storage(self.cfg), svc.return_value.client)
            session.assert_called_once_with(profile_name=self.cfg.aws_profile, region_name=self.cfg.aws_region)
            svc.return_value.bucket = "wrong-bucket"
            with self.assertRaises(s3.RetrievalError):
                configured_storage(self.cfg)

    def test_missing_and_wildcard_etags(self):
        for etag in ("", "*", " * ", '"x", "y"'):
            self.resolve.return_value = replace(self.upload, etag=etag)
            self.fails("access_denied")
        self.storage.assert_not_called()

    def test_slow_download_deadline(self):
        with patch.object(s3, "monotonic", side_effect=[0, 0, self.cfg.media_download_timeout_seconds+1]):
            self.fails("timeout")
        self.assertTrue(self.body.closed)

    def test_budget_includes_source(self):
        self.config.return_value = replace(self.cfg, media_max_temp_bytes=self.upload.size)
        with self.adapter.open("alice", "item") as media:
            with self.assertRaises(s3.RetrievalError) as error:
                media.audio()
            self.assertEqual(error.exception.code, "storage")

    def test_invalid_media(self):
        self.fixture(b"broken", "video/mp4", "mp4")
        self.fails("invalid")
        self.fixture(b"broken", "text/plain", "txt")
        self.fails("unsupported")

    def test_disk_space(self):
        with patch.object(s3.shutil, "disk_usage", return_value=Mock(free=0)):
            self.fails("storage")
        self.storage.assert_not_called()

    def test_duration(self):
        self.config.return_value = replace(self.cfg, media_max_duration_seconds=1)
        with patch.object(s3, "inspect_media", return_value={"duration_seconds":2}):
            self.fails("duration")


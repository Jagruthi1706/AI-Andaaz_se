# AI media handover

From the repository's backend directory, use a Python 3.12 virtual environment. Install FFmpeg and FFprobe on PATH. On Windows the media tools also look in AI/.tools. Keep local executables and credentials out of Git.

```powershell
python -m pip install -r requirements.txt -r AI/requirements.txt
python -m pytest -q AI/tests
python -m AI.test_media
```

The demo uses a synthetic 2.4-second navy video with a 440 Hz tone. Use it to check decoding and chunk creation. It contains no speech. Compare the result with [tone.json](output/examples/tone.json). The run directory is replaced with a placeholder and codec details can vary by installation.

## Integration points

- Call AI.media_intelligence.processor.process_media for local audio or video. Check ok before joining output_dir and each chunks entry's file. On failure read error.code and error.message. The caller owns successful output cleanup.
- Use AI.transcribe and whisper_provider for transcription. Review [speech quality](QUALITY.md) before sending authorized audio to a provider. Use synthetic or approved inputs only.
- normalize_transcript preserves raw text and adds matching and review fields. See [the synthetic example](output/examples/normalization.json) and [normalization notes](NORMALIZATION.md).
- Frame extraction and photo preparation are separate operations. See [the module guide](README.md) for validation scripts and the read-only S3 adapter. Verify upload ownership before retrieval and consume temporary files inside their context.
- These modules expose separate interfaces. No single worker in this folder orchestrates all stages. Coordinate API and data contract changes with the backend team.

See [validation results](output/examples/validation.md) for coverage and live-service limitations. Keep recordings, local reports, working directories and dataset paths private.

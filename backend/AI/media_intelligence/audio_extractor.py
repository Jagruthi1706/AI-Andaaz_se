import wave

from .media_validator import MediaError, input_args, run


def extract(path, folder, chunk_seconds, has_video):
    # Decode video to a null sink to check integrity without saving frames.
    video_check = ["-map", "0:V", "-f", "null", "-"] if has_video else []
    run("ffmpeg", "-nostdin", "-xerror", "-err_detect", "explode",
        *input_args(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000",
        "-af", "aresample=16000,asetnsamples=n=1600:p=0,asetpts=N/SR/TB",
        "-c:a", "pcm_s16le", "-map_metadata", "-1", "-f", "segment",
        "-segment_time", str(chunk_seconds), "-reset_timestamps", "1",
        "-segment_format", "wav", str(folder / "audio_%06d.wav"),
        *video_check)
    chunks = []
    offset = 0
    for file in sorted(folder.glob("*.wav")):
        with wave.open(str(file)) as wav:
            frames = wav.getnframes()
            if (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) != (1, 16000, 2) or not frames:
                raise MediaError("invalid_output", "Invalid or empty WAV.")
            wav.setpos(frames - 1)
            if len(wav.readframes(1)) != 2:
                raise MediaError("invalid_output", "Incomplete WAV.")
        chunks.append(dict(file=file.name, start_seconds=offset / 16000,
                           duration_seconds=frames / 16000))
        offset += frames
    if not chunks:
        raise MediaError("invalid_media", "No audio samples decoded.")
    return chunks, offset / 16000


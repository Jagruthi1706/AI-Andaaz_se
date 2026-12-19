import { useEffect, useRef, useState } from 'react';
import type {
  MediaAsset,
  MediaType,
  RecordingLanguage,
  RecipeCategory,
} from '../types/recipe';

export interface PreserveSubmissionPayload {
  title: string;
  familyMember: string;
  region: string;
  familyStory: string;
  category: RecipeCategory;
  recordingLanguage: RecordingLanguage;
  otherLanguageDetail?: string;
  notes: string;
  mediaTypes: MediaType[];
  mediaAssets: MediaAsset[];
  mediaFiles: Array<{
    assetId: string;
    name: string;
    mimeType: string;
    file: File | Blob;
  }>;
}

interface PreserveRecipeViewProps {
  onGenerate: (payload: PreserveSubmissionPayload) => Promise<void> | void;
  onSaveDraft: (payload: PreserveSubmissionPayload) => void;
  onCancel: () => void;
}

const LANGUAGES: RecordingLanguage[] = ['Telugu', 'English', 'Telugu + English', 'Other'];

const CATEGORIES: RecipeCategory[] = [
  'Mains',
  'Breakfast',
  'Sweets',
  'Beverages',
  'Seasonal',
  'Sides',
];

const AUDIO_EXT_RE = /\.(mp3|wav|m4a)$/i;
const AUDIO_MIME_ALLOWED = [
  'audio/mpeg',
  'audio/mp3',
  'audio/wav',
  'audio/x-wav',
  'audio/mp4',
  'audio/x-m4a',
  'audio/m4a',
  'audio/aac',
];

const VIDEO_EXT_RE = /\.(mp4|mov|webm)$/i;
const VIDEO_MIME_ALLOWED = ['video/mp4', 'video/quicktime', 'video/webm'];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDuration(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

const BACKEND_IMAGE_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif']);
const BACKEND_AUDIO_TYPES = new Set(['audio/mpeg', 'audio/mp4', 'audio/wav', 'audio/x-wav', 'audio/aac', 'audio/ogg', 'audio/webm']);
const BACKEND_VIDEO_TYPES = new Set(['video/mp4', 'video/quicktime', 'video/webm', 'video/x-matroska']);

function normalizedContentType(file: File | Blob, mediaType: MediaType): string {
  const declared = file.type.split(';', 1)[0].trim().toLowerCase();
  const extension = 'name' in file ? file.name.split('.').pop()?.toLowerCase() : undefined;
  const byExtension: Record<string, string> = {
    mp3: 'audio/mpeg', wav: 'audio/wav', m4a: 'audio/mp4', aac: 'audio/aac', ogg: 'audio/ogg', webm: mediaType === 'audio' ? 'audio/webm' : 'video/webm',
    mp4: mediaType === 'video' ? 'video/mp4' : 'audio/mp4', mov: 'video/quicktime', mkv: 'video/x-matroska',
    jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp', heic: 'image/heic', heif: 'image/heif',
  };
  const aliases: Record<string, string> = {
    'audio/mp3': 'audio/mpeg', 'audio/x-m4a': 'audio/mp4', 'audio/m4a': 'audio/mp4', 'image/jpg': 'image/jpeg',
  };
  const normalized = aliases[declared] || declared;
  const allowed = mediaType === 'audio' ? BACKEND_AUDIO_TYPES : mediaType === 'video' ? BACKEND_VIDEO_TYPES : BACKEND_IMAGE_TYPES;
  if (allowed.has(normalized)) return normalized;
  if (declared && declared !== 'application/octet-stream') {
    throw new Error(`The selected ${mediaType} file has an unsupported media type (${declared}).`);
  }
  const fallback = extension ? byExtension[extension] : undefined;
  if (fallback && allowed.has(fallback)) return fallback;
  throw new Error(`The selected ${mediaType} file has an unsupported media type (${declared || 'unknown'}).`);
}

function mediaAssetId(prefix: string): string {
  const randomId = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${randomId}`;
}

function isValidAudioFile(file: File): boolean {
  return AUDIO_EXT_RE.test(file.name) || AUDIO_MIME_ALLOWED.includes(file.type);
}

function isValidVideoFile(file: File): boolean {
  return VIDEO_EXT_RE.test(file.name) || VIDEO_MIME_ALLOWED.includes(file.type);
}

export function PreserveRecipeView({
  onGenerate,
  onSaveDraft,
  onCancel,
}: PreserveRecipeViewProps) {
  // Stage 1: Recipe details
  const [title, setTitle] = useState('');
  const [familyMember, setFamilyMember] = useState('');
  const [region, setRegion] = useState('');
  const [familyStory, setFamilyStory] = useState('');
  const [category, setCategory] = useState<RecipeCategory>('Mains');
  const [recordingLanguage, setRecordingLanguage] = useState<RecordingLanguage | ''>('');
  const [otherLanguageDetail, setOtherLanguageDetail] = useState('');
  const [notes, setNotes] = useState('');

  // Section A: Browser Audio Recording
  const [recordingStatus, setRecordingStatus] = useState<
    'idle' | 'recording' | 'paused' | 'recorded'
  >('idle');
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [recordingError, setRecordingError] = useState('');
  const [recordedBlob, setRecordedBlob] = useState<Blob | null>(null);
  const [recordedUrl, setRecordedUrl] = useState<string>('');
  const [supportsPause, setSupportsPause] = useState(true);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);
  const recordingSecondsRef = useRef(0);
  const isSubmittingRef = useRef(false);

  // Section B: Uploaded Existing Audio
  const [uploadedAudio, setUploadedAudio] = useState<{
    file: File;
    previewUrl: string;
  } | null>(null);
  const [audioUploadError, setAudioUploadError] = useState('');
  const [audioDragActive, setAudioDragActive] = useState(false);

  // Section C: Uploaded Cooking Video
  const [uploadedVideo, setUploadedVideo] = useState<{
    file: File;
    previewUrl: string;
  } | null>(null);
  const [videoUploadError, setVideoUploadError] = useState('');
  const [videoDragActive, setVideoDragActive] = useState(false);

  // Section D: Uploaded Photographs
  const [uploadedPhotos, setUploadedPhotos] = useState<
    Array<{ id: string; file: File; previewUrl: string }>
  >([]);
  const [photoUploadError, setPhotoUploadError] = useState('');
  const [photoDragActive, setPhotoDragActive] = useState(false);

  const replacePhotoInputRef = useRef<HTMLInputElement | null>(null);
  const replacePhotoTargetIdRef = useRef<string | null>(null);

  // Validation & Submission Guard
  const [formError, setFormError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Cleanup microphone stream and timers on unmount
  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
      if (mediaStreamRef.current) {
        mediaStreamRef.current.getTracks().forEach((t) => t.stop());
      }
    };
  }, []);

  const stopTimer = () => {
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  const startTimer = () => {
    stopTimer();
    timerRef.current = window.setInterval(() => {
      recordingSecondsRef.current += 1;
      setRecordingSeconds(recordingSecondsRef.current);
    }, 1000);
  };

  const handleStartRecording = async () => {
    setRecordingError('');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setRecordingError(
        'Microphone recording is not supported in this browser. You can upload an existing audio file below instead.'
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;

      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      chunksRef.current = [];
      setSupportsPause(typeof recorder.pause === 'function' && typeof recorder.resume === 'function');

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          chunksRef.current.push(event.data);
        }
      };

      recorder.onstop = () => {
        const mimeType = recorder.mimeType || 'audio/webm';
        const blob = new Blob(chunksRef.current, { type: mimeType });
        const elapsed = recordingSecondsRef.current;
        stopTimer();
        if (mediaStreamRef.current) {
          mediaStreamRef.current.getTracks().forEach((t) => t.stop());
          mediaStreamRef.current = null;
        }

        if (elapsed < 1 || blob.size < 1024) {
          setRecordedBlob(null);
          setRecordedUrl((prev) => {
            if (prev) URL.revokeObjectURL(prev);
            return '';
          });
          recordingSecondsRef.current = 0;
          setRecordingSeconds(0);
          setRecordingStatus('idle');
          setRecordingError(
            'No meaningful audio was captured. Please record for at least 1 second and try again.'
          );
          return;
        }

        setRecordedBlob(blob);
        setRecordedUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return URL.createObjectURL(blob);
        });
        setRecordingStatus('recorded');
      };

      recorder.start();
      recordingSecondsRef.current = 0;
      setRecordingSeconds(0);
      setRecordingStatus('recording');
      startTimer();
    } catch (err) {
      const message =
        err instanceof DOMException && err.name === 'NotAllowedError'
          ? 'Microphone permission was denied. Please allow microphone access in your browser settings, or upload an audio file instead.'
          : 'Unable to access the microphone right now. You can upload an existing audio file instead.';
      setRecordingError(message);
    }
  };

  const handlePauseRecording = () => {
    const recorder = mediaRecorderRef.current;
    if (!recorder || recorder.state !== 'recording' || typeof recorder.pause !== 'function') return;
    recorder.pause();
    stopTimer();
    setRecordingStatus('paused');
  };

  const handleResumeRecording = () => {
    const recorder = mediaRecorderRef.current;
    if (!recorder || recorder.state !== 'paused' || typeof recorder.resume !== 'function') return;
    recorder.resume();
    startTimer();
    setRecordingStatus('recording');
  };

  const handleStopRecording = () => {
    const recorder = mediaRecorderRef.current;
    if (!recorder || (recorder.state !== 'recording' && recorder.state !== 'paused')) return;
    recorder.stop();
  };

  const handleDeleteRecording = () => {
    stopTimer();
    if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    setRecordedUrl('');
    setRecordedBlob(null);
    recordingSecondsRef.current = 0;
    setRecordingSeconds(0);
    setRecordingStatus('idle');
    setRecordingError('');
  };

  // Section B handlers
  const acceptAudioFile = (file?: File | null) => {
    if (!file) return;
    if (!isValidAudioFile(file)) {
      setAudioUploadError('Unsupported audio format. Please choose an MP3, WAV, or M4A file.');
      return;
    }
    setAudioUploadError('');
    setUploadedAudio((prev) => {
      if (prev) URL.revokeObjectURL(prev.previewUrl);
      return { file, previewUrl: URL.createObjectURL(file) };
    });
  };

  const removeUploadedAudio = () => {
    setUploadedAudio((prev) => {
      if (prev) URL.revokeObjectURL(prev.previewUrl);
      return null;
    });
    setAudioUploadError('');
  };

  // Section C handlers
  const acceptVideoFile = (file?: File | null) => {
    if (!file) return;
    if (!isValidVideoFile(file)) {
      setVideoUploadError('Unsupported video format. Please choose an MP4, MOV, or WEBM file.');
      return;
    }
    setVideoUploadError('');
    setUploadedVideo((prev) => {
      if (prev) URL.revokeObjectURL(prev.previewUrl);
      return { file, previewUrl: URL.createObjectURL(file) };
    });
  };

  const removeUploadedVideo = () => {
    setUploadedVideo((prev) => {
      if (prev) URL.revokeObjectURL(prev.previewUrl);
      return null;
    });
    setVideoUploadError('');
  };

  // Section D handlers
  const acceptPhotoFiles = (files: File[]) => {
    if (files.length === 0) return;
    const valid = files.filter((file) => {
      try {
        normalizedContentType(file, 'photos');
        return true;
      } catch {
        return false;
      }
    });
    const existing = new Set(uploadedPhotos.map((photo) => fileIdentity(photo.file)));
    const unique = valid.filter((file) => {
      const identity = fileIdentity(file);
      if (existing.has(identity)) return false;
      existing.add(identity);
      return true;
    });
    const errors: string[] = [];
    if (valid.length < files.length) errors.push('Some selected images use a format the backend does not accept.');
    if (unique.length < valid.length) errors.push('Duplicate image selections were ignored.');
    setPhotoUploadError(errors.join(' '));
    const newEntries = unique.map((file) => ({
      id: mediaAssetId('photo'),
      file,
      previewUrl: URL.createObjectURL(file),
    }));
    setUploadedPhotos((prev) => [...prev, ...newEntries]);
  };

  function fileIdentity(file: File): string {
    return [file.name, file.size, file.lastModified, file.type].join('\u0000');
  }

  const removePhoto = (id: string) => {
    setUploadedPhotos((prev) => {
      const target = prev.find((p) => p.id === id);
      if (target) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((p) => p.id !== id);
    });
  };

  const triggerReplacePhoto = (id: string) => {
    replacePhotoTargetIdRef.current = id;
    replacePhotoInputRef.current?.click();
  };

  const handleReplacePhotoSelected = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    const targetId = replacePhotoTargetIdRef.current;
    e.target.value = '';
    if (!file || !targetId) return;
    if (!file.type.startsWith('image/')) {
      setPhotoUploadError('Please select a valid image file to replace the photograph.');
      return;
    }
    setPhotoUploadError('');
    setUploadedPhotos((prev) =>
      prev.map((p) => {
        if (p.id !== targetId) return p;
        URL.revokeObjectURL(p.previewUrl);
        return { ...p, file, previewUrl: URL.createObjectURL(file) };
      })
    );
  };

  const hasAudio = Boolean(recordedBlob || uploadedAudio);
  const hasVideo = Boolean(uploadedVideo);
  const hasPhotos = uploadedPhotos.length > 0;
  const hasAnyMedia = hasAudio || hasVideo || hasPhotos;

  const mediaTypes: MediaType[] = [
    ...(hasAudio ? (['audio'] as MediaType[]) : []),
    ...(hasVideo ? (['video'] as MediaType[]) : []),
    ...(hasPhotos ? (['photos'] as MediaType[]) : []),
  ];

  const detailsComplete = Boolean(title.trim() && recordingLanguage);

  const buildPayload = async (): Promise<PreserveSubmissionPayload> => {
    const assets: MediaAsset[] = [];
    const mediaFiles: PreserveSubmissionPayload['mediaFiles'] = [];

    if (recordedBlob && recordedUrl) {
      const mimeType = normalizedContentType(recordedBlob, 'audio');
      const extension = mimeType === 'audio/ogg' ? 'ogg' : mimeType === 'audio/wav' || mimeType === 'audio/x-wav' ? 'wav' : mimeType === 'audio/mpeg' ? 'mp3' : mimeType === 'audio/mp4' ? 'm4a' : mimeType === 'audio/aac' ? 'aac' : 'webm';
      const assetId = mediaAssetId('rec');
      const filename = `recorded-memory.${extension}`;
      assets.push({
        id: assetId,
        type: 'audio',
        name: 'Recorded voice memory',
        originalFilename: filename,
        mimeType,
        sizeBytes: recordedBlob.size,
        previewUrl: recordedUrl,
        recorded: true,
        durationSeconds: recordingSeconds,
      });
      mediaFiles.push({ assetId, name: filename, mimeType, file: recordedBlob });
    }

    if (uploadedAudio) {
      const mimeType = normalizedContentType(uploadedAudio.file, 'audio');
      const assetId = mediaAssetId('aud');
      assets.push({
        id: assetId,
        type: 'audio',
        name: uploadedAudio.file.name,
        originalFilename: uploadedAudio.file.name,
        mimeType,
        sizeBytes: uploadedAudio.file.size,
        previewUrl: uploadedAudio.previewUrl,
      });
      mediaFiles.push({ assetId, name: uploadedAudio.file.name, mimeType, file: uploadedAudio.file });
    }

    if (uploadedVideo) {
      const mimeType = normalizedContentType(uploadedVideo.file, 'video');
      const assetId = mediaAssetId('vid');
      assets.push({
        id: assetId,
        type: 'video',
        name: uploadedVideo.file.name,
        originalFilename: uploadedVideo.file.name,
        mimeType,
        sizeBytes: uploadedVideo.file.size,
        previewUrl: uploadedVideo.previewUrl,
      });
      mediaFiles.push({ assetId, name: uploadedVideo.file.name, mimeType, file: uploadedVideo.file });
    }

    for (const photo of uploadedPhotos) {
      const mimeType = normalizedContentType(photo.file, 'photos');
      assets.push({
        id: photo.id,
        type: 'photos',
        name: photo.file.name,
        originalFilename: photo.file.name,
        mimeType,
        sizeBytes: photo.file.size,
        previewUrl: photo.previewUrl,
      });
      mediaFiles.push({ assetId: photo.id, name: photo.file.name, mimeType, file: photo.file });
    }

    const seenFiles = new Set<string>();
    const uniqueMediaFiles = mediaFiles.filter((selection) => {
      const identity = selection.file instanceof File
        ? fileIdentity(selection.file)
        : `${selection.name}\u0000${selection.file.size}\u0000${selection.mimeType}`;
      if (seenFiles.has(identity)) return false;
      seenFiles.add(identity);
      return true;
    });
    const includedAssetIds = new Set(uniqueMediaFiles.map((selection) => selection.assetId));

    return {
      title: title.trim(),
      familyMember: familyMember.trim(),
      region: region.trim(),
      familyStory: familyStory.trim(),
      category,
      recordingLanguage: (recordingLanguage || 'Telugu + English') as RecordingLanguage,
      otherLanguageDetail: otherLanguageDetail.trim() || undefined,
      notes: notes.trim(),
      mediaTypes,
      mediaAssets: assets.filter((asset) => includedAssetIds.has(asset.id)),
      mediaFiles: uniqueMediaFiles,
    };
  };

  const handleGenerateClick = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSubmittingRef.current || isSubmitting) return;

    if (!title.trim()) {
      setFormError('Please enter a recipe name before continuing.');
      return;
    }
    if (!recordingLanguage) {
      setFormError('Please select the recording language.');
      return;
    }
    if (!hasAnyMedia) {
      setFormError(
        'Please capture or upload at least one memory source (audio recording, audio file, cooking video, or photograph) before generating your recipe.'
      );
      return;
    }

    setFormError('');
    isSubmittingRef.current = true;
    setIsSubmitting(true);
    try {
      const payload = await buildPayload();
      await onGenerate(payload);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Unable to prepare the selected media.');
    } finally {
      isSubmittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  const handleSaveDraftClick = async () => {
    if (isSubmittingRef.current || isSubmitting) return;
    if (!title.trim()) {
      setFormError('Please enter a recipe name to save a draft.');
      return;
    }
    setFormError('');
    isSubmittingRef.current = true;
    setIsSubmitting(true);
    try {
      const payload = await buildPayload();
      onSaveDraft(payload);
    } finally {
      isSubmittingRef.current = false;
      setIsSubmitting(false);
    }
  };

  return (
    <main className="flex-1">
      {/* Intro & 3-Stage Indicator */}
      <section className="bg-soft-white border-b border-outline py-section-sm">
        <div className="max-w-[1000px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-lg">
          <div className="flex flex-col gap-gutter-sm max-w-2xl">
            <div className="flex items-center gap-gutter-sm">
              <span className="w-8 h-px bg-muted-sage shrink-0" aria-hidden="true" />
              <span className="font-label text-label-sm uppercase text-sage-text">
                Preserve a Family Recipe
              </span>
            </div>
            <h1 className="font-display text-display-lg-mobile lg:text-headline-lg text-charcoal text-balance">
              Capture the memory as it lives.
            </h1>
            <p className="font-body text-body-md text-muted-charcoal text-pretty">
              You don&apos;t need everything. Even a single recording can preserve a family recipe.
            </p>
          </div>

          {/* Exact 3-Stage Indicator */}
          <ol
            aria-label="Recipe preservation stages"
            className="grid grid-cols-1 sm:grid-cols-3 gap-gutter-sm pt-gutter-md border-t border-outline"
          >
            <li
              className={`rounded-sm border px-gutter-md py-3 flex items-center gap-gutter-sm ${
                detailsComplete
                  ? 'border-muted-sage/60 bg-stone-grey/35 text-sage-text'
                  : 'border-forest-green bg-forest-green text-on-forest'
              }`}
            >
              <span className="font-label text-label-sm tabular-nums">01</span>
              <span className="font-label text-label-md">Recipe details</span>
            </li>
            <li
              className={`rounded-sm border px-gutter-md py-3 flex items-center gap-gutter-sm ${
                detailsComplete && !hasAnyMedia
                  ? 'border-forest-green bg-forest-green text-on-forest'
                  : hasAnyMedia
                    ? 'border-muted-sage/60 bg-stone-grey/35 text-sage-text'
                    : 'border-outline bg-soft-white text-muted-charcoal'
              }`}
            >
              <span className="font-label text-label-sm tabular-nums">02</span>
              <span className="font-label text-label-md">Capture memories</span>
            </li>
            <li className="rounded-sm border border-outline bg-soft-white text-muted-charcoal px-gutter-md py-3 flex items-center gap-gutter-sm">
              <span className="font-label text-label-sm tabular-nums">03</span>
              <span className="font-label text-label-md">Review and preserve</span>
            </li>
          </ol>
        </div>
      </section>

      {/* Main Form */}
      <section className="bg-stone-grey py-section-sm lg:py-section-md">
        <form
          noValidate
          onSubmit={handleGenerateClick}
          className="max-w-[1000px] mx-auto px-page-margin lg:px-gutter-2xl flex flex-col gap-gutter-xl"
        >
          {/* Stage 01: Recipe Details */}
          <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl lg:p-gutter-2xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-lg">
            <div className="flex flex-col gap-1 pb-gutter-md border-b border-outline">
              <span className="font-label text-label-sm uppercase text-sage-text tabular-nums">
                01 · Recipe Details
              </span>
              <h2 className="font-headline text-headline-sm text-charcoal">
                Tell us about this family dish
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-gutter-lg">
              <label className="flex flex-col gap-1.5 sm:col-span-2">
                <span className="font-label text-label-md text-charcoal">
                  Recipe name <span className="text-burnt-copper-hover">*</span>
                </span>
                <input
                  type="text"
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g., Amma's Pesarattu & Ginger Chutney"
                  className="px-3.5 py-2.5 rounded-sm bg-soft-white border border-outline-strong font-body text-body-md text-charcoal placeholder:text-muted-charcoal/70 focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
                />
              </label>

              <label className="flex flex-col gap-1.5">
                <span className="font-label text-label-md text-charcoal">
                  Who taught you this <span className="text-muted-charcoal">(optional)</span>
                </span>
                <input
                  type="text"
                  value={familyMember}
                  onChange={(e) => setFamilyMember(e.target.value)}
                  placeholder="e.g., Amma, Nani, Aaji"
                  className="px-3.5 py-2.5 rounded-sm bg-soft-white border border-outline-strong font-body text-body-md text-charcoal placeholder:text-muted-charcoal/70 focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
                />
              </label>

              <label className="flex flex-col gap-1.5">
                <span className="font-label text-label-md text-charcoal">
                  Category <span className="text-muted-charcoal">(optional)</span>
                </span>
                <select
                  value={category}
                  onChange={(e) => setCategory(e.target.value as RecipeCategory)}
                  className="px-3.5 py-2.5 rounded-sm bg-soft-white border border-outline-strong font-body text-body-md text-charcoal focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
                >
                  {CATEGORIES.map((cat) => (
                    <option key={cat} value={cat}>
                      {cat}
                    </option>
                  ))}
                </select>
              </label>

              <div className="flex flex-col gap-2 sm:col-span-2">
                <span className="font-label text-label-md text-charcoal">
                  Recording language <span className="text-burnt-copper-hover">*</span>
                </span>
                <div
                  role="group"
                  aria-label="Recording language"
                  className="flex flex-wrap gap-gutter-sm"
                >
                  {LANGUAGES.map((lang) => {
                    const active = recordingLanguage === lang;
                    return (
                      <button
                        key={lang}
                        type="button"
                        onClick={() => setRecordingLanguage(lang)}
                        aria-pressed={active}
                        className={`px-4 py-2 rounded-sm border font-label text-label-sm transition-colors whitespace-nowrap cursor-pointer ${
                          active
                            ? 'bg-forest-green border-forest-green text-on-forest'
                            : 'bg-stone-grey/40 border-outline-strong text-charcoal hover:bg-stone-grey'
                        }`}
                      >
                        {lang}
                      </button>
                    );
                  })}
                </div>
                {recordingLanguage === 'Other' && (
                  <input
                    type="text"
                    value={otherLanguageDetail}
                    onChange={(e) => setOtherLanguageDetail(e.target.value)}
                    placeholder="Specify language (e.g., Hindi + English, Marathi, Tamil)"
                    className="mt-1 px-3.5 py-2 rounded-sm bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal placeholder:text-muted-charcoal/70 focus:outline-none focus:border-forest-green"
                  />
                )}
              </div>

              <label className="flex flex-col gap-1.5 sm:col-span-2">
                <span className="font-label text-label-md text-charcoal">
                  Recipe story <span className="text-muted-charcoal">(optional)</span>
                </span>
                <textarea
                  rows={2}
                  value={familyStory}
                  onChange={(e) => setFamilyStory(e.target.value)}
                  placeholder="When was this dish usually cooked? Any memory you'd like to keep beside it?"
                  className="px-3.5 py-2.5 rounded-sm bg-soft-white border border-outline-strong font-body text-body-md text-charcoal placeholder:text-muted-charcoal/70 focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
                />
              </label>

              <label className="flex flex-col gap-1.5 sm:col-span-2">
                <span className="font-label text-label-md text-charcoal">
                  Spoken notes or transcript <span className="text-muted-charcoal">(optional)</span>
                </span>
                <textarea
                  rows={3}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Optional written transcript or expressions such as 'konchem ghee' or 'andaaz se'."
                  className="px-3.5 py-2.5 rounded-sm bg-soft-white border border-outline-strong font-body text-body-sm text-charcoal placeholder:text-muted-charcoal/70 focus:outline-none focus:ring-2 focus:ring-forest-green/40 focus:border-forest-green"
                />
              </label>
            </div>
          </div>

          {/* Stage 02: Capture Memories (A, B, C, D) */}
          <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-xl lg:p-gutter-2xl shadow-[0_8px_24px_-6px_rgba(40,43,40,0.06)] flex flex-col gap-gutter-xl">
            <div className="flex flex-col gap-1 pb-gutter-md border-b border-outline">
              <span className="font-label text-label-sm uppercase text-sage-text tabular-nums">
                02 · Capture Memories
              </span>
              <h2 className="font-headline text-headline-sm text-charcoal">
                Add any one memory source — or combine them
              </h2>
              <p className="font-body text-body-sm text-muted-charcoal">
                You don&apos;t need everything. Even a single recording can preserve a family recipe.
              </p>
            </div>

            {/* A. Record Audio */}
            <div className="rounded-md border border-outline bg-stone-grey/25 p-gutter-lg flex flex-col gap-gutter-md">
              <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                <div className="flex items-center gap-gutter-sm">
                  <div className="w-9 h-9 rounded-sm bg-soft-white border border-outline-strong text-forest-green flex items-center justify-center shrink-0">
                    <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                      mic
                    </span>
                  </div>
                  <div>
                    <h3 className="font-label text-label-lg text-charcoal">A. Record Audio</h3>
                    <p className="font-body text-body-sm text-muted-charcoal">
                      Record directly using your microphone.
                    </p>
                  </div>
                </div>
                <span className="font-label text-label-sm text-muted-charcoal tabular-nums">
                  {recordingStatus === 'recording' && 'Recording · '}
                  {recordingStatus === 'paused' && 'Paused · '}
                  {recordingStatus === 'recorded' && 'Saved in browser · '}
                  {formatDuration(recordingSeconds)}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-gutter-sm">
                {recordingStatus === 'idle' && (
                  <button
                    type="button"
                    onClick={() => void handleStartRecording()}
                    className="inline-flex items-center gap-2 px-4 py-2 rounded-sm bg-forest-green text-on-forest font-label text-label-sm hover:bg-forest-green-hover transition-colors whitespace-nowrap cursor-pointer"
                  >
                    <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                      mic
                    </span>
                    <span>Start Recording</span>
                  </button>
                )}

                {recordingStatus === 'recording' && (
                  <>
                    {supportsPause && (
                      <button
                        type="button"
                        onClick={handlePauseRecording}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
                      >
                        <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                          pause
                        </span>
                        <span>Pause</span>
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={handleStopRecording}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-primary text-on-primary font-label text-label-sm hover:bg-primary-hover transition-colors whitespace-nowrap cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                        stop
                      </span>
                      <span>Stop</span>
                    </button>
                  </>
                )}

                {recordingStatus === 'paused' && (
                  <>
                    <button
                      type="button"
                      onClick={handleResumeRecording}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-forest-green text-on-forest font-label text-label-sm hover:bg-forest-green-hover transition-colors whitespace-nowrap cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                        play_arrow
                      </span>
                      <span>Resume</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleStopRecording}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-sm bg-primary text-on-primary font-label text-label-sm hover:bg-primary-hover transition-colors whitespace-nowrap cursor-pointer"
                    >
                      <span className="material-symbols-outlined text-[16px]" aria-hidden="true">
                        stop
                      </span>
                      <span>Stop</span>
                    </button>
                  </>
                )}

                {recordingStatus === 'recorded' && (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        handleDeleteRecording();
                        void handleStartRecording();
                      }}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-sm hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
                    >
                      <span>Re-record</span>
                    </button>
                    <button
                      type="button"
                      onClick={handleDeleteRecording}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-sm text-burnt-copper-hover font-label text-label-sm hover:bg-burnt-copper/10 transition-colors whitespace-nowrap cursor-pointer"
                    >
                      <span>Delete Recording</span>
                    </button>
                  </>
                )}
              </div>

              {recordedUrl && (
                <audio controls src={recordedUrl} className="w-full" aria-label="Recorded audio preview" />
              )}

              {recordingError && (
                <p role="alert" className="font-body text-body-sm text-burnt-copper-hover">
                  {recordingError}
                </p>
              )}
            </div>

            {/* B. Upload Existing Audio */}
            <div className="rounded-md border border-outline bg-stone-grey/25 p-gutter-lg flex flex-col gap-gutter-md">
              <div className="flex items-center gap-gutter-sm">
                <div className="w-9 h-9 rounded-sm bg-soft-white border border-outline-strong text-sage-text flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    audio_file
                  </span>
                </div>
                <div>
                  <h3 className="font-label text-label-lg text-charcoal">
                    B. Upload Existing Audio
                  </h3>
                  <p className="font-body text-body-sm text-muted-charcoal">
                    Supports MP3, WAV, and M4A files.
                  </p>
                </div>
              </div>

              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setAudioDragActive(true);
                }}
                onDragLeave={() => setAudioDragActive(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setAudioDragActive(false);
                  acceptAudioFile(e.dataTransfer.files?.[0]);
                }}
                className={`flex flex-col items-center justify-center gap-1 p-gutter-lg rounded-sm border border-dashed text-center transition-colors cursor-pointer ${
                  audioDragActive
                    ? 'border-forest-green bg-forest-green/5'
                    : 'border-outline-strong bg-soft-white hover:bg-stone-grey/35'
                }`}
              >
                <span className="font-label text-label-sm text-charcoal">
                  {uploadedAudio ? 'Replace audio file' : 'Drop an audio file here or click to browse'}
                </span>
                <span className="font-body text-body-sm text-muted-charcoal">MP3, WAV, M4A</span>
                <input
                  type="file"
                  accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4,audio/x-m4a"
                  onChange={(e) => {
                    acceptAudioFile(e.target.files?.[0]);
                    e.target.value = '';
                  }}
                  className="sr-only"
                />
              </label>

              {uploadedAudio && (
                <div className="rounded-sm border border-outline bg-soft-white p-gutter-md flex flex-col gap-gutter-sm">
                  <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                    <span className="font-label text-label-sm text-charcoal truncate">
                      {uploadedAudio.file.name} ·{' '}
                      <span className="text-muted-charcoal tabular-nums">
                        {formatBytes(uploadedAudio.file.size)}
                      </span>
                    </span>
                    <button
                      type="button"
                      onClick={removeUploadedAudio}
                      className="font-label text-label-sm text-burnt-copper-hover hover:underline cursor-pointer"
                    >
                      Remove
                    </button>
                  </div>
                  <audio
                    controls
                    src={uploadedAudio.previewUrl}
                    className="w-full"
                    aria-label="Uploaded audio preview"
                  />
                </div>
              )}

              {audioUploadError && (
                <p role="alert" className="font-body text-body-sm text-burnt-copper-hover">
                  {audioUploadError}
                </p>
              )}
            </div>

            {/* C. Upload Cooking Video */}
            <div className="rounded-md border border-outline bg-stone-grey/25 p-gutter-lg flex flex-col gap-gutter-md">
              <div className="flex items-center gap-gutter-sm">
                <div className="w-9 h-9 rounded-sm bg-soft-white border border-outline-strong text-forest-green flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    videocam
                  </span>
                </div>
                <div>
                  <h3 className="font-label text-label-lg text-charcoal">
                    C. Upload Cooking Video
                  </h3>
                  <p className="font-body text-body-sm text-muted-charcoal">
                    Supports MP4, MOV, and WEBM video files.
                  </p>
                </div>
              </div>

              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setVideoDragActive(true);
                }}
                onDragLeave={() => setVideoDragActive(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setVideoDragActive(false);
                  acceptVideoFile(e.dataTransfer.files?.[0]);
                }}
                className={`flex flex-col items-center justify-center gap-1 p-gutter-lg rounded-sm border border-dashed text-center transition-colors cursor-pointer ${
                  videoDragActive
                    ? 'border-forest-green bg-forest-green/5'
                    : 'border-outline-strong bg-soft-white hover:bg-stone-grey/35'
                }`}
              >
                <span className="font-label text-label-sm text-charcoal">
                  {uploadedVideo ? 'Replace cooking video' : 'Drop a video file here or click to browse'}
                </span>
                <span className="font-body text-body-sm text-muted-charcoal">MP4, MOV, WEBM</span>
                <input
                  type="file"
                  accept=".mp4,.mov,.webm,video/mp4,video/quicktime,video/webm"
                  onChange={(e) => {
                    acceptVideoFile(e.target.files?.[0]);
                    e.target.value = '';
                  }}
                  className="sr-only"
                />
              </label>

              {uploadedVideo && (
                <div className="rounded-sm border border-outline bg-soft-white p-gutter-md flex flex-col gap-gutter-sm">
                  <div className="flex flex-wrap items-center justify-between gap-gutter-sm">
                    <span className="font-label text-label-sm text-charcoal truncate">
                      {uploadedVideo.file.name} ·{' '}
                      <span className="text-muted-charcoal tabular-nums">
                        {formatBytes(uploadedVideo.file.size)}
                      </span>
                    </span>
                    <button
                      type="button"
                      onClick={removeUploadedVideo}
                      className="font-label text-label-sm text-burnt-copper-hover hover:underline cursor-pointer"
                    >
                      Remove
                    </button>
                  </div>
                  <video
                    controls
                    src={uploadedVideo.previewUrl}
                    className="w-full max-h-72 rounded-sm bg-charcoal"
                    aria-label="Uploaded cooking video preview"
                  />
                </div>
              )}

              {videoUploadError && (
                <p role="alert" className="font-body text-body-sm text-burnt-copper-hover">
                  {videoUploadError}
                </p>
              )}
            </div>

            {/* D. Upload Photographs */}
            <div className="rounded-md border border-outline bg-stone-grey/25 p-gutter-lg flex flex-col gap-gutter-md">
              <div className="flex items-center gap-gutter-sm">
                <div className="w-9 h-9 rounded-sm bg-soft-white border border-outline-strong text-burnt-copper-hover flex items-center justify-center shrink-0">
                  <span className="material-symbols-outlined text-[18px]" aria-hidden="true">
                    photo_camera
                  </span>
                </div>
                <div>
                  <h3 className="font-label text-label-lg text-charcoal">
                    D. Upload Photographs
                  </h3>
                  <p className="font-body text-body-sm text-muted-charcoal">
                    Add handwritten recipe pages, ingredients, or finished dish photos.
                  </p>
                </div>
              </div>

              <label
                onDragOver={(e) => {
                  e.preventDefault();
                  setPhotoDragActive(true);
                }}
                onDragLeave={() => setPhotoDragActive(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setPhotoDragActive(false);
                  acceptPhotoFiles(Array.from(e.dataTransfer.files || []));
                }}
                className={`flex flex-col items-center justify-center gap-1 p-gutter-lg rounded-sm border border-dashed text-center transition-colors cursor-pointer ${
                  photoDragActive
                    ? 'border-forest-green bg-forest-green/5'
                    : 'border-outline-strong bg-soft-white hover:bg-stone-grey/35'
                }`}
              >
                <span className="font-label text-label-sm text-charcoal">
                  {uploadedPhotos.length > 0
                    ? 'Add more photographs'
                    : 'Drop photographs here or click to browse'}
                </span>
                <span className="font-body text-body-sm text-muted-charcoal">
                  Multiple images supported
                </span>
                <input
                  type="file"
                  multiple
                  accept="image/*"
                  onChange={(e) => {
                    acceptPhotoFiles(Array.from(e.target.files || []));
                    e.target.value = '';
                  }}
                  className="sr-only"
                />
              </label>

              <input
                ref={replacePhotoInputRef}
                type="file"
                accept="image/*"
                onChange={handleReplacePhotoSelected}
                className="sr-only"
              />

              {uploadedPhotos.length > 0 && (
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-gutter-sm">
                  {uploadedPhotos.map((photo) => (
                    <div
                      key={photo.id}
                      className="rounded-sm border border-outline-strong bg-soft-white overflow-hidden flex flex-col"
                    >
                      <img
                        src={photo.previewUrl}
                        alt={photo.file.name}
                        className="w-full aspect-square object-cover"
                      />
                      <div className="p-2 flex items-center justify-between gap-1 font-label text-label-sm">
                        <button
                          type="button"
                          onClick={() => triggerReplacePhoto(photo.id)}
                          className="text-forest-green hover:underline cursor-pointer"
                        >
                          Replace
                        </button>
                        <button
                          type="button"
                          onClick={() => removePhoto(photo.id)}
                          className="text-burnt-copper-hover hover:underline cursor-pointer"
                        >
                          Remove
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {photoUploadError && (
                <p role="alert" className="font-body text-body-sm text-burnt-copper-hover">
                  {photoUploadError}
                </p>
              )}
            </div>

            <p className="font-body text-body-sm text-muted-charcoal italic">
              Note: Selected recordings, videos, and photographs preview locally in your browser.
              Cloud upload occurs only when connected to a backend processing service.
            </p>
          </div>

          {formError && (
            <div
              role="alert"
              className="rounded-sm border border-burnt-copper bg-soft-white px-gutter-lg py-gutter-md font-body text-body-sm text-burnt-copper-hover"
            >
              {formError}
            </div>
          )}

          {/* Action Bar */}
          <div className="bg-soft-white border border-outline-strong rounded-lg p-gutter-lg flex flex-col sm:flex-row sm:items-center justify-between gap-gutter-md">
            <button
              type="button"
              onClick={onCancel}
              className="px-gutter-lg py-3 rounded-sm border border-outline-strong text-charcoal font-label text-label-lg hover:bg-stone-grey transition-colors whitespace-nowrap cursor-pointer"
            >
              Cancel
            </button>

            <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-gutter-sm">
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => void handleSaveDraftClick()}
                className="px-gutter-lg py-3 rounded-sm border border-outline-strong bg-soft-white text-charcoal font-label text-label-lg hover:bg-stone-grey disabled:opacity-60 transition-colors whitespace-nowrap cursor-pointer"
              >
                Save as Draft
              </button>

              <button
                type="submit"
                disabled={isSubmitting}
                className="px-gutter-xl py-3 rounded-sm bg-primary text-on-primary font-label text-label-lg hover:bg-primary-hover disabled:opacity-60 transition-colors whitespace-nowrap cursor-pointer"
              >
                {isSubmitting ? 'Preparing memories...' : 'Generate My Recipe'}
              </button>
            </div>
          </div>
        </form>
      </section>
    </main>
  );
}

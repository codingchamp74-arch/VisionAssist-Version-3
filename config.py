"""
config.py — VisionAssist v3 developer tuning.

Everything here is a constant you might tune while developing. User choices
(profiles, bindings, phrases, quick actions, hand/face calibration) live in
data/visionassist_config.json and are edited inside the app.
"""

from __future__ import annotations

# ── Camera ─────────────────────────────────────────────────────────────
CAMERA_INDEX = 0            # 0 = default webcam, 1 = external camera
CAMERA_WIDTH = 640
CAMERA_HEIGHT = 480
CAMERA_WARMUP_FRAMES = 3    # frames discarded after opening (sensor settles)
CAMERA_RECONNECT_SEC = 2.0  # reopen webcam after this many seconds of failed reads
MIRROR_CAMERA = True        # selfie view. Face detection always reads the raw frame.

# ── Hand tracking (MediaPipe HandLandmarker) ───────────────────────────
HAND_MODEL_PATH = "models/hand_landmarker.task"
HAND_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)
MAX_HANDS = 1
MIN_DETECTION_CONFIDENCE = 0.72
MIN_TRACKING_CONFIDENCE = 0.65
MIN_PRESENCE_CONFIDENCE = 0.65

# ── Hand-gesture stability ─────────────────────────────────────────────
HOLD_FRAMES = 10                # consecutive steady frames a pose must hold (~0.35–0.5s)
COOLDOWN_SEC = 1.6              # gap before the same gesture may fire again
HAND_GLOBAL_COOLDOWN_SEC = 0.55 # gap after ANY hand action so relaxing won't misfire
HAND_CONSENSUS_FRAMES = 2       # identical frames before entering the hold gate
HAND_EDGE_MARGIN = 0.05         # ignore half-cropped hands right against frame edges
REPEAT_SEC = 0.16               # volume gestures re-fire this often while held
MAX_UNKNOWN_SKIP = 2            # ambiguous frames tolerated before the hold resets

# ── Face expressions (MediaPipe FaceLandmarker blendshapes) ────────────
FACE_MODEL_PATH = "models/face_landmarker.task"
FACE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/1/face_landmarker.task"
)
FACE_MIN_CONFIDENCE = 0.62
FACE_CALIBRATION_SEC = 2.5      # how long "Calibrate neutral face" samples for
FACE_CALIBRATION_MIN_FRAMES = 10
FACE_EMA_ALPHA = 0.42           # blendshape temporal smoothing (lower = smoother)
FACE_BLINK_SUPPRESS_SEC = 0.30  # ignore single-eye trailing edge right after a blink
FACE_SPEECH_LEVEL = 0.08        # mic level above which mouth/smile pause while talking

# ── Voice commands (offline Vosk recogniser) ───────────────────────────
VOICE_MODEL_DIR = "models/vosk-model-small-en-us-0.15"
VOICE_MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
VOICE_MODEL_MIRRORS = (
    "https://alphacephei.com/kaldi/models/vosk-model-small-en-us-0.15.zip",
    "https://huggingface.co/rhasspy/vosk-models/resolve/main/en/vosk-model-small-en-us-0.15.zip",
)
# SHA-256 of the official 41 MB archive; also validates mirror downloads.
VOICE_MODEL_SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
VOICE_MODEL_MIN_BYTES = 20_000_000
VOICE_SAMPLE_RATE = 16000
VOICE_BLOCK_MS = 100            # audio block size: sets meter refresh and recogniser feed rate
VOICE_COOLDOWN_SEC = 0.8        # the same command is ignored again within this window
VOICE_FINAL_SETTLE_SEC = 0.65   # additional quiet time after Vosk's sentence endpoint
VOICE_MIN_WORD_CONFIDENCE = 0.80
VOICE_MAX_UTTERANCE_SEC = 20.0  # discard rather than execute a fragment of a long speech turn

# ── App behaviour ──────────────────────────────────────────────────────
UI_REFRESH_MS = 33              # ~30 UI updates per second, only when something changed
AUTO_PROFILE_POLL_SEC = 2.0
MAX_SLIDES = 6
ACTIVITY_LIMIT = 300            # newest activity entries kept in memory

WINDOW_TITLE = "VisionAssist — Hands-Free Desktop Control"
WINDOW_SIZE = "1280x820"

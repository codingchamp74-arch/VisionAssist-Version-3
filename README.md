# VisionAssist v3 — Hands, Face & Voice → Your Computer

A Python desktop app. Your webcam reads **hand gestures** and **facial
expressions**, your microphone hears **offline voice commands**, and each one
drives a real target: media keys, window shortcuts, volume, slides, or an app
you registered. Camera frames and speech never leave your computer.

## Run it

**Windows:** install Python 3.9–3.14 (tick *Add python.exe to PATH*), then
double-click **`RUN.bat`**, or run:

```bash
git clone https://github.com/codingchamp74-arch/VisionAssist
python -m pip install -r requirements.txt
python main.py
```

The window opens at once and the hand model (7.5 MB) downloads in the
background. For voice, open **Bindings → Voice → Download model** (about 40 MB,
once) or press **Start listening** and it downloads first. If the download is
blocked, get `vosk-model-small-en-us-0.15.zip` from the official Vosk site and
use **Import ZIP…**.

## Screens

- **Home** — camera, mode and profile, listening, the last action, and nine quick-action tiles.
- **Bindings** — what each hand gesture, expression and phrase does. Tabs for Hands, Face and Voice.
- **Activity** — every action with its source; filter, export to CSV, clear.
- **Settings** — preview mode, auto profile switching, quick-action tiles, apps and websites, export / import / reset.

## Inputs

**Hands** (Control mode): hold a pose for about a third of a second. Default
media profile: open palm → play/pause, fist → stop, thumbs up → next, pointing
→ previous, peace → mute, three/four fingers → volume.

**Face**: hold an expression briefly. Default: left wink → previous track, right
wink → next track, smile → play/pause, open mouth → mute, raised brows → volume
up. Winks are your own left and right eyes. Run **Calibrate neutral face** once
(Bindings → Face) so a resting smile or raised brows are ignored.

**Voice**: turn listening on (`V`) and say a phrase from the library. A phrase
must match exactly, so “next” never triggers “next slide”. Fast mode acts while
you are still speaking; the wake word option requires “Vision …” first. Use
**Try a phrase** to see what a phrase would do without running it.

## Preview mode

Settings → *Preview mode* (or `D`). Everything runs and appears in Activity, but
nothing is sent to your computer. Home shows a banner while it is on. Use it to
practise a new setup.

## Shortcuts

`1`–`4` screens · `C` `L` `P` control, launch, pause · `N` `B` profiles ·
`S` camera · `V` listening · `D` preview · `Ctrl+,` settings · `F1` guide · `Q` quit.
Shortcuts never fire while you type in a box.

## Files

- `data/visionassist_config.json` — created on first run and edited in the app. An unreadable file is moved aside and defaults are restored.
- `config.py` — developer tuning (thresholds, frame size, timings, model URLs).
- `models/` — downloaded models (gitignored).

## Project layout

| File | Role |
| --- | --- |
| `main.py` | App shell, events, config saving, voice flow |
| `config.py` | Developer tuning constants |
| `src/vision_worker.py` | Camera + hand + face tracking on one thread |
| `src/brain.py` | Modes, profiles, preview mode, voice de-duplication |
| `src/os_actions.py` | The only module that sends keys (allow-listed) |
| `src/face_gestures.py` | Expression scoring, calibration, hold gate |
| `src/voice_commands.py` | Phrase matching, fast partial matching |
| `src/voice_listener.py` | Offline speech thread, cached Vosk model |
| `src/app_config.py` | Defaults, merging, validation, export / import |
| `src/ui/` | Home · Bindings · Activity · Settings |
| `tests/` | Pure logic, worker, GUI, real photos, real speech |

## Tests

```bash
python -m pytest tests -v                  # Windows / macOS
xvfb-run -a python -m pytest tests -v      # Linux (GUI tests need a display)
```

The real-photo and real-speech tests run only when the models are downloaded; they skip otherwise. A green run with skips means those tests did not execute.

## Limitations

- **Windows only** for sending keys and detecting the foreground app
  (ctypes `SendInput`).
- Gesture and expression accuracy depends on lighting and webcam quality.
- Wink detection is relative to *your* left/right eye after calibration —
  run **Calibrate neutral face** once.
- Auto-profile switching uses the foreground executable name; it only works
  for apps you have listed in Settings → Auto Profile.
- Voice phrases match exactly by design, so you must say the full phrase
  from the library.
- **Not a safety device.** Do not rely on it for navigation, driving, or
  emergencies — it is an input tool only.

## Privacy
- Camera frames and face landmarks are processed **on this computer**.
- Speech uses an **offline Vosk model** — no audio is uploaded.
- The camera and microphone start only when you turn them on.
- Model downloads (7.5 MB + 40 MB) are the only network traffic, one time.

## Changelog
### v3.0 (current)
- Facial expression control (winks, smile, open mouth, raised brows) with calibration
- Offline voice commands (Vosk) with wake word and fast mode
- Bindings UI for hands / face / voice
- Activity log with CSV export
- Preview mode (practice without sending keys)
- Quick-action tiles, app/website launcher, import/export config

### v2.0
- 10 gestures, 5 profiles, window-management profile
- ctypes key delivery, auto-profile switching, always-on-top overlay

### v1.0
- 5 gestures, media/presentation/launch profiles

## Troubleshooting

| Problem | Fix |
| ------- | --- |
| Camera unavailable | Close other apps using the webcam; check Windows camera privacy; try `CAMERA_INDEX = 1` in `config.py`. |
| Hand or face model fails | Connect once; the status line on Home shows the download and any error. |
| Voice model fails | Read the message on Bindings → Voice, then Retry or use **Import ZIP…**. |
| A gesture fires by accident | Calibrate neutral face, or lengthen *Hold time* / lower *Sensitivity* on Bindings → Face. |
| Actions do nothing | Start the target app first; check that preview mode is off (banner on Home). |

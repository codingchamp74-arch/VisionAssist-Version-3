/*
 * Web preview — documentation page for the VisionAssist v3 Python desktop app.
 * The real desktop assistant runs locally via `python main.py` (or RUN.bat).
 */

const WORKFLOWS = [
  {
    name: "Media & Music",
    target: "Spotify · YouTube · VLC",
    summary: "Play/pause, skip tracks, mute, and adjust system volume without touching your keyboard.",
    cues: ["Open palm → Play / Pause", "Thumbs up → Next track", "3 / 4 fingers → Volume", "Left / right wink → Prev / Next"],
  },
  {
    name: "Presentations",
    target: "PowerPoint · LibreOffice · Browser",
    summary: "Run talks and demos from across the room with steady gestures or short voice phrases.",
    cues: ["Open palm → Start slideshow", "Thumbs up / pointing → Next / Prev", "Peace → Black screen", "Fist → Exit slideshow"],
  },
  {
    name: "Window Desk",
    target: "Explorer · VS Code · Desktop",
    summary: "Snap windows side-by-side, maximize, switch apps, show desktop, and snip screenshots.",
    cues: ["Open palm / fist → Max / Min", "Point / thumb → Snap left / right", "Horns → Snip screenshot", "Call me → Switch window"],
  },
  {
    name: "App Launcher",
    target: "Registered apps & websites",
    summary: "Open allow-listed executables or websites with one held gesture or by saying “open <app>”.",
    cues: ["Register Chrome → say “open chrome”", "Assign unique launch gestures", "Safe allow-list — no arbitrary shell"],
  },
];

const SAFEGUARDS = [
  {
    title: "Calibrated Hand Stability",
    accent: "text-emerald-300",
    points: [
      "Filters low-confidence shadows, distant background hands, and half-cropped edge frames",
      "Stillness gate blocks waving or reaching across the webcam from firing actions",
      "Strict / Balanced / Responsive presets plus per-gesture enable switches",
    ],
  },
  {
    title: "Blink-Safe Face Expressions",
    accent: "text-violet-300",
    points: [
      "2.5s guided neutral-face calibration with live preview (auto-skips mid-scan blinks)",
      "Post-blink suppression & symmetry checks ignore normal blinking, smirks, and looking down",
      "Automatically pauses mouth/smile triggers while you are speaking a voice command",
    ],
  },
  {
    title: "Complete-Phrase Offline Voice",
    accent: "text-amber-300",
    points: [
      "Runs 100% locally via Vosk — no cloud uploads, optional “Vision, …” wake word",
      "Partial speech is caption-only; waits for complete phrase settlement and confidence ≥ 0.80",
      "Blocks bare fragments (“up”, “down”), unknown words, and negated phrases (“do not open chrome”)",
    ],
  },
];

export default function App() {
  return (
    <div className="min-h-screen bg-[#0b0e15] font-sans text-[#edf2fa] antialiased">
      {/* Top nav bar */}
      <nav className="border-b border-[#252f44] bg-[#0f1420]/90 backdrop-blur">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-3">
            <span className="flex h-8 w-8 items-center justify-center rounded-full border-2 border-[#38bdf8]">
              <span className="h-2.5 w-2.5 rounded-full bg-[#38bdf8]" />
            </span>
            <div>
              <p className="text-sm font-bold leading-none text-white">VisionAssist</p>
              <p className="mt-0.5 text-[11px] text-[#697791]">Hands-Free OS Control · v3</p>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="rounded-md border border-[#252f44] bg-[#141a27] px-2.5 py-1 font-mono text-[11px] text-[#9aa7bf]">
              Python Desktop App
            </span>
            <span className="rounded-md bg-emerald-400/15 px-2.5 py-1 font-mono text-[11px] text-emerald-300">
              100% Local · Offline
            </span>
          </div>
        </div>
      </nav>

      {/* Hero with firm work purpose */}
      <header className="border-b border-[#252f44] bg-gradient-to-b from-[#141a27] to-[#0b0e15]">
        <div className="mx-auto max-w-5xl px-6 py-16">
          <p className="font-mono text-[11px] uppercase tracking-[0.22em] text-[#38bdf8]">
            Purpose-built assistive desktop workstation
          </p>
          <h1 className="mt-3 max-w-3xl text-4xl font-bold tracking-tight text-white sm:text-5xl">
            Control your computer <span className="text-[#38bdf8]">hands-free</span> with webcam gestures &amp; offline voice.
          </h1>
          <p className="mt-4 max-w-2xl text-base leading-relaxed text-[#9aa7bf]">
            VisionAssist v3 translates deliberate hand poses, calibrated facial expressions, and
            complete spoken phrases into real Windows media keys, slide controls, window layouts,
            and registered app launches — privately on your own hardware.
          </p>

          <div className="mt-8 grid gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-[#252f44] bg-[#0f1420] p-4 font-mono text-xs leading-7 text-[#edf2fa]">
              <p className="text-[10px] uppercase tracking-widest text-[#697791]">Launch on Windows (Python 3.9–3.14)</p>
              <p className="mt-1"><span className="text-[#697791]">$</span> python -m pip install -r requirements.txt</p>
              <p><span className="text-[#697791]">$</span> python main.py <span className="text-[#697791]"># or double-click RUN.bat</span></p>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {[
                ["4 Workflows", "Media, Slides, Windows, Apps"],
                ["Zero Cloud", "Video & voice stay on device"],
                ["Safe Preview", "Press D to test without OS keys"],
                ["Live Calibrate", "Video right next to meters"],
              ].map(([title, sub]) => (
                <div key={title} className="rounded-xl border border-[#252f44] bg-[#141a27] p-3.5">
                  <p className="text-sm font-semibold text-white">{title}</p>
                  <p className="mt-0.5 text-xs text-[#697791]">{sub}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      </header>

      {/* Workflows */}
      <section className="mx-auto max-w-5xl px-6 py-14">
        <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-[#38bdf8]">Work workflows</p>
        <h2 className="mt-1.5 text-2xl font-bold text-white">Pick what you are doing — auto-switches per app</h2>
        <div className="mt-6 grid gap-4 sm:grid-cols-2">
          {WORKFLOWS.map((wf) => (
            <article key={wf.name} className="rounded-xl border border-[#252f44] bg-[#141a27] p-5">
              <div className="flex items-baseline justify-between gap-2">
                <h3 className="text-base font-semibold text-white">{wf.name}</h3>
                <span className="font-mono text-[10px] text-[#697791]">{wf.target}</span>
              </div>
              <p className="mt-2 text-sm text-[#9aa7bf]">{wf.summary}</p>
              <ul className="mt-4 space-y-1.5 border-t border-[#252f44] pt-3 font-mono text-xs text-[#edf2fa]/90">
                {wf.cues.map((cue) => (
                  <li key={cue} className="flex items-center gap-2">
                    <span className="h-1.5 w-1.5 rounded-full bg-[#38bdf8]" />
                    {cue}
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      </section>

      {/* Calibration & False-Trigger Protection */}
      <section className="border-y border-[#252f44] bg-[#0f1420]/70">
        <div className="mx-auto max-w-5xl px-6 py-14">
          <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-emerald-300">Precision &amp; safety</p>
          <h2 className="mt-1.5 text-2xl font-bold text-white">Built to ignore accidental movement, blinks &amp; background talk</h2>
          <div className="mt-6 grid gap-4 md:grid-cols-3">
            {SAFEGUARDS.map((item) => (
              <div key={item.title} className="rounded-xl border border-[#252f44] bg-[#141a27] p-5">
                <h3 className={`text-sm font-semibold ${item.accent}`}>{item.title}</h3>
                <ul className="mt-3 space-y-2 text-xs leading-relaxed text-[#9aa7bf]">
                  {item.points.map((pt) => (
                    <li key={pt}>• {pt}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Four desktop screens */}
      <section className="mx-auto max-w-5xl px-6 py-14">
        <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-[#38bdf8]">Simple navigation</p>
        <h2 className="mt-1.5 text-2xl font-bold text-white">Four focused desktop screens</h2>
        <div className="mt-6 grid gap-3 sm:grid-cols-4">
          {[
            ["1 · Workspace", "Live aspect-fit camera, Input Dock toggles (Hands/Face/Voice), workflow picker & Active Cues."],
            ["2 · Controls", "Live camera next to hand presets, guided neutral-face calibration & offline voice library."],
            ["3 · Activity", "Filterable timeline of triggered OS commands with CSV export."],
            ["4 · Settings", "Tabbed General switches, Apps & Sites launcher list & optional Quick Pad."],
          ].map(([title, desc]) => (
            <div key={title} className="rounded-xl border border-[#252f44] bg-[#141a27] p-4">
              <p className="font-mono text-xs font-semibold text-white">{title}</p>
              <p className="mt-2 text-xs leading-relaxed text-[#9aa7bf]">{desc}</p>
            </div>
          ))}
        </div>
      </section>

      <footer className="border-t border-[#252f44] py-8 text-center font-mono text-[11px] text-[#697791]">
        VisionAssist v3 · Hands-Free Desktop Control · Local MediaPipe + Offline Vosk · Run main.py
      </footer>
    </div>
  );
}

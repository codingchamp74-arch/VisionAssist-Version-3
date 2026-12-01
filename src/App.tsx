/*
 * Web preview — landing page for the VisionAssist v3 PYTHON desktop app.
 * The real application is main.py (Tkinter/customtkinter + OpenCV + MediaPipe
 * + Vosk). This page only documents it so `npm run build` has something to serve.
 */

const HANDS = [
  ["🖐", "Open Palm", "Play / pause"],
  ["✊", "Fist", "Stop"],
  ["👍", "Thumbs Up", "Next track"],
  ["☝", "Pointing", "Previous track"],
  ["✌", "Peace", "Mute"],
  ["3️⃣", "Three fingers", "Volume up"],
  ["4️⃣", "Four fingers", "Volume down"],
  ["🤘", "Horns", "Screenshot"],
];

const FACES = [
  ["😉", "Left wink", "Previous track · Snap left · Prev slide"],
  ["😜", "Right wink", "Next track · Snap right · Next slide"],
  ["😄", "Smile", "Play / pause · Switch window · Start show"],
  ["😮", "Open mouth", "Mute · Show desktop · End show"],
  ["🤨", "Raise brows", "Volume up · Maximise · Black screen"],
];

const VOICE = [
  "“play” · “pause” · “next track” · “previous track”",
  "“volume up” · “volume down” · “mute”",
  "“show desktop” · “switch window” · “snap left / right”",
  "“screenshot” · “undo” · “zoom in / out”",
  "“next slide” · “start presentation” · “black screen”",
];

function Section({ eyebrow, title, children }: { eyebrow: string; title: string; children: React.ReactNode }) {
  return (
    <section className="mx-auto w-full max-w-5xl px-5 py-10">
      <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-cyan-300">{eyebrow}</p>
      <h2 className="mt-2 text-2xl font-bold text-white sm:text-3xl">{title}</h2>
      <div className="mt-6">{children}</div>
    </section>
  );
}

export default function App() {
  return (
    <div className="min-h-screen bg-[#090b10] font-sans text-slate-200 antialiased">
      {/* hero */}
      <header className="border-b border-white/10 bg-gradient-to-b from-cyan-500/10 to-transparent">
        <div className="mx-auto max-w-5xl px-5 pb-12 pt-14">
          <p className="font-mono text-[11px] uppercase tracking-[0.25em] text-cyan-300">
            Python desktop app · no browser needed
          </p>
          <h1 className="mt-3 text-4xl font-extrabold leading-tight text-white sm:text-6xl">
            VisionAssist <span className="text-cyan-300">v3</span>
          </h1>
          <p className="mt-4 max-w-2xl text-base leading-relaxed text-slate-400 sm:text-lg">
            Hands, face and voice — driving your <span className="text-white">real OS</span>:
            media keys, window chords, volume and your registered apps. Offline
            vision and speech; nothing leaves your computer.
          </p>
          <div className="mt-8 rounded-2xl border border-white/10 bg-black/50 p-4 font-mono text-sm leading-7 text-slate-300">
            <p><span className="text-slate-500">$</span> python -m pip install -r requirements.txt</p>
            <p><span className="text-slate-500">$</span> python main.py <span className="text-slate-500">— or double-click RUN.bat</span></p>
          </div>
          <div className="mt-4 flex flex-wrap gap-2 text-xs">
            {["10 hand gestures", "5 face gestures", "22 voice commands", "3 modes", "5 profiles"].map((t) => (
              <span key={t} className="rounded-full border border-cyan-400/30 bg-cyan-400/10 px-3 py-1 text-cyan-200">
                {t}
              </span>
            ))}
          </div>
        </div>
      </header>

      {/* hands */}
      <Section eyebrow="Input 01 · Webcam" title="Hand gestures">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {HANDS.map(([emoji, name, action]) => (
            <div key={name} className="rounded-2xl border border-white/10 bg-white/[0.03] p-4">
              <p className="text-2xl">{emoji}</p>
              <p className="mt-2 text-sm font-semibold text-white">{name}</p>
              <p className="text-xs text-slate-400">{action}</p>
            </div>
          ))}
        </div>
      </Section>

      {/* face */}
      <Section eyebrow="Input 02 · Webcam" title="Face gestures">
        <div className="overflow-hidden rounded-2xl border border-white/10">
          {FACES.map(([emoji, name, actions], i) => (
            <div
              key={name}
              className={`flex items-center gap-4 px-4 py-3 ${i % 2 ? "bg-white/[0.02]" : ""}`}
            >
              <span className="text-2xl">{emoji}</span>
              <span className="w-28 shrink-0 text-sm font-semibold text-white">{name}</span>
              <span className="font-mono text-xs text-cyan-200">{actions}</span>
            </div>
          ))}
        </div>
        <p className="mt-3 font-mono text-[11px] leading-relaxed text-slate-500">
          LEFT / RIGHT ALWAYS MEAN YOUR OWN EYES — DETECTION RUNS ON THE UNMIRRORED FRAME.
        </p>
      </Section>

      {/* voice */}
      <Section eyebrow="Input 03 · Microphone · offline" title="Offline voice commands">
        <ul className="grid gap-2 sm:grid-cols-2">
          {VOICE.map((v) => (
            <li key={v} className="rounded-xl border border-amber-300/20 bg-amber-300/5 px-4 py-3 font-mono text-xs text-amber-100">
              {v}
            </li>
          ))}
        </ul>
        <p className="mt-3 text-sm text-slate-400">
          Exact-phrase matching with an optional “Vision, …” wake word. The Vosk model
          downloads once (≈40 MB) from the Voice page.
        </p>
      </Section>

      {/* run */}
      <Section eyebrow="Get started" title="Run it on Windows">
        <ol className="grid gap-3 text-sm leading-relaxed text-slate-300 sm:grid-cols-3">
          {[
            ["1 · Install Python", "Python 3.9–3.14, 64-bit. Tick “Add python.exe to PATH”."],
            ["2 · Install packages", "python -m pip install -r requirements.txt"],
            ["3 · Launch", "python main.py — camera starts automatically. Press Q to quit."],
          ].map(([t, d]) => (
            <li key={t} className="rounded-2xl border border-white/10 bg-white/[0.03] p-4">
              <p className="font-semibold text-white">{t}</p>
              <p className="mt-1 text-slate-400">{d}</p>
            </li>
          ))}
        </ol>
      </Section>

      <footer className="border-t border-white/10 py-8 text-center font-mono text-[11px] text-slate-500">
        VisionAssist v3 · hands + face + voice → real OS · Python desktop app
      </footer>
    </div>
  );
}

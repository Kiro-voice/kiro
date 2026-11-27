import { useState } from "react";
import { api, getToken, setToken } from "../api";
import { LANG_LABEL } from "../audio/lang";
import { loadThreshold, loadVoiceprint, saveThreshold, saveVoiceprint, VoiceAccumulator } from "../audio/voiceprint";
import { applySnapshot, setState, toast, useStore } from "../store";
import type { Lang } from "../types";
import { voice } from "../voice/controller";

const PHRASES = ["Kiro, bees packet Parle-G aaye", "Gupta ji ka udhaar kitna hai", "Do kilo cheeni, sau rupaye"];

function Enrollment() {
  const [step, setStep] = useState(0);
  const [recording, setRecording] = useState(false);
  const [acc] = useState(() => new VoiceAccumulator());
  const [enrolled, setEnrolled] = useState(() => !!loadVoiceprint());
  const [thr, setThr] = useState(loadThreshold());

  const record = async () => {
    try {
      if (!voice.started) await voice.start();
    } catch {
      return;
    }
    const engine = voice.engine;
    if (!engine) return;
    setRecording(true);
    const seg = await engine.captureFor(3500);
    setRecording(false);
    if (!seg?.voice || seg.voice.frames < 20) {
      toast("Awaaz saaf nahi aayi, phir boliye", "warn");
      return;
    }
    acc.addPrint(seg.voice);
    const next = step + 1;
    setStep(next);
    if (next >= PHRASES.length) {
      const vp = acc.result();
      if (vp) {
        saveVoiceprint(vp);
        voice.setVoiceprint(vp);
        setEnrolled(true);
        toast("Aapki awaaz yaad ho gayi ✓", "info");
      }
    }
  };

  return (
    <div className="field">
      <label>🎙️ Dukaandaar ki awaaz {enrolled ? "(yaad hai ✓)" : "(nahi li)"}</label>
      <div className="enroll-steps">
        {PHRASES.map((_, i) => (
          <span key={i} className={i < step ? "done" : ""} />
        ))}
      </div>
      {step < PHRASES.length ? (
        <>
          <div className="phrase">“{PHRASES[step]}”</div>
          <button className="secondary" disabled={recording} onClick={() => void record()}>
            {recording ? "🔴 Boliye… (3 sec)" : `▶ Line ${step + 1}/${PHRASES.length} record karo`}
          </button>
        </>
      ) : (
        <div className="phrase">Ho gaya ✓</div>
      )}
      {enrolled && (
        <button
          className="secondary"
          onClick={() => {
            saveVoiceprint(null);
            voice.setVoiceprint(null);
            setEnrolled(false);
            setStep(0);
          }}
        >
          Awaaz hatao / dobara lo
        </button>
      )}
      <label>Awaaz match kitna sakht ({thr.toFixed(2)})</label>
      <input
        type="range"
        min={0.6}
        max={0.97}
        step={0.01}
        value={thr}
        onChange={(e) => {
          const v = parseFloat(e.target.value);
          setThr(v);
          saveThreshold(v);
          voice.setVoiceprint(loadVoiceprint(), v);
        }}
      />
    </div>
  );
}

export function SettingsSheet({ onClose }: { onClose: () => void }) {
  const config = useStore((s) => s.config);
  const shop = useStore((s) => s.snap?.shop);
  const [token, setTok] = useState(getToken());
  const [sens, setSens] = useState(voice.settings.sensitivity);
  const [always, setAlways] = useState(voice.settings.alwaysListen);

  const setLang = async (language: Lang) => {
    try {
      applySnapshot(await api.putShop({ language }));
      voice.onLanguageChanged();
    } catch {
      toast("Bhasha nahi badli", "error");
    }
  };

  return (
    <div className="scrim" onClick={onClose}>
      <div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Settings">
        <div className="sheet-head">
          <h2>⚙️ Settings</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Band karo">
            ✕
          </button>
        </div>

        <div className="field">
          <label>🗣️ Dukaan ki bhasha</label>
          <div className="chips">
            {(config?.languages ?? (["hinglish", "hindi", "english", "tamil", "bengali"] as Lang[])).map((l) => (
              <button key={l} className={`chip${shop?.language === l ? " on" : ""}`} onClick={() => void setLang(l)}>
                {LANG_LABEL[l]}
              </button>
            ))}
          </div>
        </div>

        <Enrollment />

        <div className="field">
          <label>👂 “Kiro” sunne ke liye hamesha mic khula</label>
          <div className="chips">
            <button
              className={`chip${always ? " on" : ""}`}
              onClick={() => {
                setAlways(true);
                voice.updateSettings({ alwaysListen: true });
              }}
            >
              Haan
            </button>
            <button
              className={`chip${!always ? " on" : ""}`}
              onClick={() => {
                setAlways(false);
                voice.updateSettings({ alwaysListen: false });
              }}
            >
              Nahi, sirf button
            </button>
          </div>
        </div>

        <div className="field">
          <label>🔊 Mic sensitivity (shor zyada ho to kam karo): {Math.round(sens * 100)}%</label>
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={sens}
            onChange={(e) => {
              const v = parseFloat(e.target.value);
              setSens(v);
              voice.updateSettings({ sensitivity: v });
            }}
          />
        </div>

        <div className="field">
          <label>🔑 Shop token</label>
          <input value={token} onChange={(e) => setTok(e.target.value)} autoComplete="off" />
          <button
            className="secondary"
            onClick={() => {
              setToken(token);
              setState({ unauthorized: false });
              window.location.reload();
            }}
          >
            Save
          </button>
        </div>

        <div style={{ color: "var(--muted)", fontSize: 14 }}>
          STT: {config?.stt_provider ?? "?"} · TTS: {config?.tts_provider ?? "?"} · LLM: {config?.llm ? "on" : "off"}
        </div>
        <button className="secondary" onClick={() => setState({ keypadOpen: true })}>
          🔢 Button se likho
        </button>
      </div>
    </div>
  );
}

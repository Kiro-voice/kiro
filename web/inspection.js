import React, { useEffect, useRef, useState } from "https://esm.sh/react@18.3.1";
import htm from "https://esm.sh/htm@3.1.1";
import { decodeAudio, pcmToWav } from "./audio.js";

const html = htm.bind(React.createElement);
const LIMIT = 5;

export function useInspection(captureAudio, ttsModel) {
  const [clips, setClips] = useState([]);
  const [selectedId, setSelectedId] = useState("");
  const records = useRef([]);
  const ids = useRef([]), urls = useRef(new Set()), speech = useRef(new Map());
  const url = (blob) => { const value = URL.createObjectURL(blob); urls.current.add(value); return value; };

  useEffect(() => () => { for (const value of urls.current) URL.revokeObjectURL(value); }, []);

  function update(id, stage, change) {
    const clip = records.current.find((item) => item.id === id) || { id, stages: {} };
    const next = { ...clip, stages: { ...clip.stages, [stage]: change(clip.stages[stage] || {}) } };
    records.current = [...records.current.filter((item) => item.id !== id), next].sort((a, b) => a.id - b.id).slice(-LIMIT);
    const active = new Set(records.current.flatMap((item) => Object.values(item.stages).flatMap((value) => Object.values(value.audio || {}))));
    for (const value of urls.current) if (!active.has(value)) { URL.revokeObjectURL(value); urls.current.delete(value); }
    setClips(records.current);
  }

  function finish(id, interrupted = false) {
    const pending = speech.current.get(id);
    speech.current.delete(id);
    if (!ids.current.includes(id)) return;
    let output;
    if (pending?.length) {
      const bytes = new Uint8Array(pending.length);
      let offset = 0;
      for (const chunk of pending.chunks) { bytes.set(chunk, offset); offset += chunk.length; }
      output = url(pcmToWav(bytes, pending.rate));
    }
    update(id, "voice", (old) => ({ ...old, state: "done", model: old.model || ttsModel || "Speech synthesis",
      result: { ...old.result, interrupted: !!old.result?.interrupted || interrupted, ...(pending ? { sample_rate: pending.rate, preview_truncated: pending.truncated } : {}) },
      audio: output ? { output } : old.audio }));
  }

  function receive(event) {
    const id = event.clip_id;
    if (!id) return;
    if (event.type === "inspection" && !ids.current.includes(id)) {
      ids.current.push(id);
      while (ids.current.length > LIMIT) speech.current.delete(ids.current.shift());
    }
    if (!ids.current.includes(id)) return;
    if (event.type === "inspection") {
      const audio = Object.fromEntries(Object.entries(event.audio || {}).map(([key, value]) => [key, url(new Blob([decodeAudio(value)], { type: "audio/wav" }))]));
      update(id, event.stage, () => ({ model: event.model, state: event.state, result: event.result, elapsed_ms: event.elapsed_ms, audio }));
    } else if (event.type === "route") {
      update(id, "router", () => ({ state: "done", model: event.model, elapsed_ms: event.elapsed_ms,
        result: { specialists: event.specialists, primary: event.primary, probabilities: event.probabilities, uncertain: event.uncertain,
          followup: event.followup, resumed: event.resumed, prism_specialists: event.prism_specialists,
          input_tokens: event.input_tokens } }));
    } else if (event.type === "specialist") {
      update(id, "agent", (old) => ({ ...old, state: "active", model: event.model || old.model, result: { ...old.result,
        specialists: [...(old.result?.specialists || []), { name: event.name, tools: event.tools }] } }));
    } else if (event.type === "model_response") {
      update(id, "agent", (old) => ({ ...old, result: { ...old.result,
        model_proposals: [...(old.result?.model_proposals || []), { specialist: event.specialist,
          text: event.text, tool_calls: event.tool_calls, invalid_tool_calls: event.invalid_tool_calls }] } }));
    } else if (event.type === "transaction") {
      update(id, "router", () => ({ state: "done", model: "Python", result: { action: "confirmation / undo; no LLM" } }));
      update(id, "agent", (old) => ({ ...old, state: "done", model: "Python", result: { ...old.result,
        transactions: [...(old.result?.transactions || []), event] } }));
    } else if (event.type === "validation") {
      update(id, "agent", (old) => ({ ...old, result: { ...old.result,
        validations: [...(old.result?.validations || []), event] } }));
    } else if (event.type === "usage") {
      update(id, "agent", (old) => ({ ...old, result: { ...old.result,
        usage: [...(old.result?.usage || []), { specialist: event.specialist, model: event.model,
          input_tokens: event.input_tokens, output_tokens: event.output_tokens }] } }));
    } else if (event.type === "turn") {
      update(id, "agent", () => ({ state: "active", model: "Kiro agent", result: { input_text: event.text } }));
    } else if (event.type === "model") {
      update(id, "agent", (old) => ({ ...old, model: event.model,
        result: { ...old.result, models_reported: [...new Set([...(old.result?.models_reported || []), event.model])] } }));
    } else if (event.type === "tool") {
      let result;
      try { result = JSON.parse(event.result); } catch { result = event.result; }
      update(id, "agent", (old) => ({ ...old, result: { ...old.result, tools: [...(old.result?.tools || []),
        { name: event.name, specialist: event.specialist, arguments: event.arguments, result }] } }));
    } else if (event.type === "reply") {
      if (!event.instant) update(id, "agent", (old) => ({ ...old, result: { ...old.result, reply_text: [old.result?.reply_text, event.text].filter(Boolean).join(" ") } }));
      update(id, "voice", (old) => ({ ...old, state: "active", model: ttsModel || "Speech synthesis",
        result: { ...old.result, sentences: [...(old.result?.sentences || []), { text: event.text, instant: !!event.instant }] } }));
    } else if (event.type === "audio") {
      if (!captureAudio) return;
      const pending = speech.current.get(id) || { chunks: [], length: 0, rate: event.sample_rate, truncated: false };
      const chunk = decodeAudio(event.audio);
      if (pending.rate === event.sample_rate && pending.length + chunk.length <= pending.rate * 2 * 60) {
        pending.chunks.push(chunk); pending.length += chunk.length;
      } else pending.truncated = true;
      speech.current.set(id, pending);
    } else if (event.type === "reply_end") {
      update(id, "agent", (old) => ({ ...old, state: old.state === "fail" ? "fail" : "done" }));
      finish(id);
    } else if (event.type === "log" && event.stage === "error") {
      update(id, "agent", (old) => ({ ...old, state: "fail", result: { ...old.result, error: event.message } }));
    }
  }

  function reset() {
    speech.current.clear(); ids.current = []; records.current = [];
    for (const value of urls.current) URL.revokeObjectURL(value);
    urls.current.clear(); setClips([]); setSelectedId("");
  }
  function finishAudio() { for (const id of [...speech.current.keys()]) finish(id, true); }
  const selected = clips.find((clip) => String(clip.id) === selectedId) || clips.at(-1);
  return { clips, selected, selectedId, setSelectedId, receive, reset, finishAudio };
}

export function StepInspection({ clip, stage, onPreview }) {
  const result = clip?.stages[stage];
  if (!clip) return null;
  return html`<details class="step-inspection">
    <summary>${result ? "Audio & model output" : "Not run for this speech clip"}</summary>
    ${result && html`<div class="inspection-model">${result.model}${result.elapsed_ms !== undefined ? ` · ${result.elapsed_ms.toFixed(1)} ms` : ""}</div>
      ${Object.entries(result.audio || {}).map(([name, source]) => html`<label class="audio-preview" key=${source}>
        ${name === "input" ? "Input audio" : "Output audio"}
        <audio key=${source} controls preload="none" src=${source} onPlay=${(event) => {
          document.querySelectorAll("audio").forEach((player) => { if (player !== event.currentTarget) player.pause(); });
          onPreview();
        }}></audio>
      </label>`)}
      <pre class="json">${JSON.stringify(result.result, null, 2)}</pre>`}
  </details>`;
}

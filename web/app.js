import { VoiceConnection } from '/voice.js';
import { pcmToWav } from '/audio.js';

const paths = {
  wave: '<path d="M4 10v4m4-8v12m4-15v18m4-15v12m4-8v4"/>',
  home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  mic: '<rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8"/>',
  muted: '<path d="m3 3 18 18M9 9v3a3 3 0 0 0 5 2M9 5a3 3 0 0 1 6 0v5M5 10v2a7 7 0 0 0 12 5m2-7v2M12 19v3m-4 0h8"/>',
  phone: '<path d="M4 15c4-4 12-4 16 0l1 4-5 1-1-4H9l-1 4-5-1z"/>',
  chat: '<path d="M21 11a8 8 0 0 1-8 8H7l-4 3V11a9 9 0 0 1 18 0Z"/><path d="M7 10h10M7 14h6"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  circleCheck: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z"/><path d="m8 12 3 3 5-6"/>',
  bag: '<path d="M5 8h14l2 13H3zM8 8V6a4 4 0 0 1 8 0v2"/>',
  people: '<circle cx="9" cy="7" r="3"/><path d="M3 21v-3a6 6 0 0 1 12 0v3m2-17a3 3 0 0 1 0 6m2 4a5 5 0 0 1 2 4v3"/>',
  box: '<path d="m12 3 9 5v9l-9 5-9-5V8zM3 8l9 5 9-5M12 13v9M7.5 5.5l9 5"/>',
  cash: '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="12" cy="12" r="3"/><path d="M6 12h0m12 0h0"/>',
  wallet: '<path d="M20 8V5H6a3 3 0 0 0 0 6h15v9H6a3 3 0 0 1-3-3V8m18 6h-5v3h5"/>',
  receipt: '<path d="M5 3h14v19l-3-2-4 2-4-2-3 2zM8 7h8M8 11h8M8 15h4"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.5 7a8 8 0 0 1 13-1L20 8M4 16l1.5 2a8 8 0 0 0 13-1"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  globe: '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  hand: '<path d="M8 13V6a2 2 0 0 1 4 0v6-8a2 2 0 0 1 4 0v9-6a2 2 0 0 1 4 0v10a5 5 0 0 1-5 5h-3a6 6 0 0 1-5-3l-4-6a2 2 0 0 1 3-2l2 2Z"/>',
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.wave}</svg>`;
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const money = value => new Intl.NumberFormat('en-IN', {style:'currency',currency:'INR',minimumFractionDigits:Number.isInteger(Number(value))?0:2,maximumFractionDigits:2}).format(Number(value) || 0);
const count = value => new Intl.NumberFormat('en-IN', {maximumFractionDigits:2}).format(Number(value) || 0);
const main = document.querySelector('#main');
const state = { page:'home', settings:null, settingsError:'', data:null, dataError:'', tab:'today', search:'',
  voice:null, connecting:false, connected:false, paused:false, speaking:false, thinking:false, holding:false,
  transcriptOpen:false, messages:[], pending:'', error:'', hearing:'', synced:null,
  awake:false, voiceHeard:false, windowEndsAt:null }; // awake: no "Kiro" needed until windowEndsAt
let startGeneration = 0, refreshTimer, toastTimer, dashboardRequest, dashboardAbort, windowTimer;

function fillIcons(root = document) {
  root.querySelectorAll('[data-icon]').forEach(element => { element.innerHTML = icon(element.dataset.icon); });
}
function toast(text) {
  const element = document.querySelector('#toast');
  element.textContent = text; element.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { element.hidden = true; }, 5000);
}
async function getJSON(path, options = {}) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (options.signal?.aborted) abort();
  options.signal?.addEventListener('abort', abort, {once:true});
  const timeout = setTimeout(abort, 12000);
  try {
    const response = await fetch(path, {cache:'no-store', ...options, signal:controller.signal});
    if (!response.ok) throw new Error(`Could not load ${path === '/dashboard' ? 'your shop' : 'voice settings'} (${response.status}).`);
    return await response.json();
  } catch (error) {
    if (error.name === 'AbortError' && !options.signal?.aborted) throw new Error('The connection timed out. Please retry.');
    throw error;
  } finally {
    clearTimeout(timeout); options.signal?.removeEventListener('abort', abort);
  }
}
async function settings() {
  try { state.settings = await getJSON('/settings'); state.settingsError = ''; }
  catch { state.settingsError = 'Cannot connect to Kiro. Check that the server is running, then retry.'; }
  if (state.page === 'voice') renderVoiceState();
}
function wave() { return '<div class="orb-wave" aria-hidden="true">' + '<i></i>'.repeat(7) + '</div>'; }
function home() {
  main.innerHTML = `
    <section class="hero">
      <div class="hero-copy"><div class="eyebrow">For the shop that never stops</div>
        <h1>Your shop.<br>Your voice.<br><em>All accounted for.</em></h1>
        <p class="hero-hindi" lang="hi">बोलिए, हिसाब हो जाएगा।</p>
        <p class="hero-description">Keep your hands on the counter.<br>Let Kiro take care of the accounts.<br>Sales, udhaar, stock — just say it.</p>
        <div class="hero-actions"><a class="button dark" href="#voice">${icon('wave')} Talk to Kiro</a><a class="button ghost" href="#dashboard">See your shop ${icon('grid')}</a></div>
        <p class="hero-footnote">${icon('globe')} Speak your language. Mix it up. Be yourself.</p>
      </div>
      <div class="hero-scene" aria-label="An example of recording a sale by voice">
        <span class="scene-caption">A LITTLE LESS WORK. A LOT MORE FLOW.</span><div class="scene-glow"></div><span class="little-star" aria-hidden="true">✳</span>
        <div class="hero-orb">${wave()}</div>
        <div class="speech-note"><small>JUST SAY SOMETHING LIKE</small>“Kiro, do Maggi cash beche.”</div>
        <div class="receipt-note"><div class="receipt-heading">${icon('circleCheck')} A simple sale, neatly recorded.</div><div class="receipt-line"><span>Maggi × 2</span><span>₹30</span></div><div class="receipt-line total"><span>Total · Cash</span><span>₹30</span></div><small>Illustrative example · uses your shop’s prices</small></div>
        <span class="scene-footer"><i></i> MADE FOR REAL SHOP CONVERSATIONS</span>
      </div>
    </section>
    <div class="language-strip"><small>ONE SHOP. MANY LANGUAGES.</small><span>हिन्दी</span><span>English</span><span>ಕನ್ನಡ</span><span>தமிழ்</span><span>বাংলা</span><span>And all your in-betweens.</span></div>
    <section class="section-wrap intro-section"><div class="section-heading"><h2>A busy counter.<br>A quieter mind.</h2><p>No notebook to find. No spreadsheet to fill. Just a conversation that keeps your shop in order.</p></div>
      <div class="feature-grid"><article class="feature-card"><div class="feature-icon">${icon('bag')}</div><h3>Sell it. Say it. Done.</h3><p>Tell Kiro what you sold. Your sales and stock stay together, without stopping the queue.</p></article>
      <article class="feature-card"><div class="feature-icon">${icon('people')}</div><h3>Keep udhaar clear.</h3><p>Who owes what? Who paid you back? Ask Kiro, and keep your customer accounts in one place.</p></article>
      <article class="feature-card"><div class="feature-icon">${icon('shield')}</div><h3>A second check, when it counts.</h3><p>Unusual amounts or tricky payments? Kiro reads the details back before saving them.</p></article></div>
    </section>
    <section class="section-wrap"><div class="closing-banner"><div><h2>Less bahi-khata. More baat-cheet.</h2><span class="closing-hindi" lang="hi">बही-खाता कम, बात-चीत ज़्यादा।</span><p>Your next entry is just a conversation away.</p></div><a class="button dark" href="#voice">${icon('mic')} Let’s talk</a></div></section>
    <footer class="site-footer"><span>kiro. &nbsp; हर मोहल्ले की दुकान के लिए · Built for every neighbourhood kirana.</span><a href="/dev/" target="_blank" rel="noopener">Developer console</a></footer>`;
}
function voice() {
  main.innerHTML = `<section class="voice-view" data-state="idle" aria-label="Talk to Kiro">
    <div class="voice-top"><div class="voice-top-left"><span class="tiny-badge">${icon('globe')} Your language. Your pace.</span></div><button class="text-link" data-action="setup" id="setup-label">Set up my voice</button></div>
    <div class="voice-center"><p class="eyebrow"><span lang="hi">आपकी दुकान की आवाज़</span> · Your shop’s voice</p><h1 class="voice-heading" id="voice-heading">Let’s talk shop.</h1><p class="voice-subtitle" id="voice-subtitle">A sale, a payment, a quick question.<br>Just tell Kiro what’s on your mind.</p>
      <div class="orb-container"><div class="orb-halo"></div><div class="voice-orb">${wave()}</div></div>
      <div class="voice-status" role="status"><span class="status-dot"></span><span id="voice-status">Ready when you are</span><span class="window-bar" id="window-bar" hidden><b></b></span></div>
      <p class="voice-last" id="voice-last"></p>
      <div class="suggestions" id="voice-suggestions"><span class="suggestion">“Do Maggi cash beche”</span><span class="suggestion">“Aaj kitni bikri hui?”</span></div>
    </div>
    <div class="voice-alert" id="voice-alert" role="status"></div>
    <div class="voice-actions"><button class="button dark voice-start" id="start-voice" data-action="start">${icon('wave')} <span>Start a conversation</span></button>
      <div class="call-controls" id="call-controls" hidden>
        <button class="call-control" data-action="mute" id="mute-button" aria-label="Mute microphone" aria-pressed="false"><span>${icon('mic')}</span><span id="mute-label">Mute</span></button>
        <button class="call-control" id="hold-button" aria-label="Hold to talk without saying Kiro"><span>${icon('hand')}</span><span>Hold to talk</span></button>
        <button class="call-control" data-action="transcript" aria-label="Show conversation" id="transcript-button" aria-expanded="false"><span>${icon('chat')}</span><span>Transcript</span></button>
        <button class="call-control end" data-action="stop" aria-label="End conversation"><span>${icon('phone')}</span><span>End</span></button>
      </div><p class="voice-tip" id="voice-tip">Your microphone is off until you start.</p>
    </div>
    <aside class="transcript-panel" id="transcript-panel" aria-label="Conversation transcript" hidden><div class="panel-title"><h2>Your conversation</h2><button class="icon-button" data-action="transcript" aria-label="Close transcript">${icon('close')}</button></div><div class="messages" id="messages" aria-live="polite" aria-relevant="additions text"></div><p class="transcript-foot">Only this session’s conversation is shown here. Saved accounts stay in Your shop.</p></aside>
  </section>`;
  const hold = document.querySelector('#hold-button');
  hold.addEventListener('pointerdown', event => {
    if (event.button !== 0 || !state.connected || state.paused) return;
    event.preventDefault(); hold.setPointerCapture(event.pointerId); holdTalk(true);
  });
  for (const type of ['pointerup','pointercancel','lostpointercapture']) hold.addEventListener(type, () => holdTalk(false));
  renderVoiceState(); renderMessages();
}
function renderVoiceState() {
  document.body.classList.toggle('is-connected', state.connected);
  document.querySelector('#header-cta-label').textContent = state.connected ? 'Conversation on' : 'Open Kiro';
  if (state.page !== 'voice') return;
  const mode = state.paused ? 'paused' : state.speaking ? 'speaking' : state.thinking ? 'thinking'
    : state.connected ? (state.awake || state.holding ? 'listening' : 'waiting') : 'idle';
  document.querySelector('.voice-view').dataset.state = mode;
  const heading = {idle:'Let’s talk shop.', waiting:'Say “Kiro” to begin.', listening:state.holding ? 'Go ahead. I’m here.' : 'I’m listening.', thinking:'A moment for the details.', speaking:'Here’s what I have.', paused:'Take your time.'};
  const seconds = state.settings?.listen_until_silence_seconds;
  const subtitle = {idle:'A sale, a payment, a quick question.\nJust tell Kiro what’s on your mind.', waiting:'Kiro is waiting to hear its name.\nOr hold the talk button — no wake word needed.', listening:state.holding ? 'Let go when you’ve finished speaking.' : `Just talk, no need to say “Kiro”.\n${seconds ? `After ${seconds} seconds of quiet, say “Kiro” again.` : 'Kiro keeps listening until you end the conversation.'}`, thinking:'Checking your shop’s records and keeping things in order.', speaking:'You can say “Kiro” to interrupt,\nor hold the talk button to jump in.', paused:'Your microphone is muted. Unmute whenever you’re ready.'};
  document.querySelector('#voice-heading').textContent = heading[mode];
  document.querySelector('#voice-subtitle').innerHTML = subtitle[mode].split('\n').map(esc).join('<br>');
  document.querySelector('#voice-status').textContent = state.connecting ? 'Connecting your microphone…' : {idle:'Ready when you are',waiting:'Waiting for “Kiro”',listening:state.holding?'Listening to you':windowLabel(),thinking:'Working on it',speaking:'Kiro is speaking',paused:'Microphone muted'}[mode];
  renderWindowBar(mode);
  const start = document.querySelector('#start-voice'); start.hidden = state.connected; start.disabled = state.connecting;
  start.querySelector('span').textContent = state.connecting ? 'Connecting…' : 'Start a conversation';
  document.querySelector('#call-controls').hidden = !state.connected;
  document.querySelector('#voice-suggestions').hidden = state.connected || state.messages.length > 0;
  document.querySelector('#voice-tip').textContent = state.connected ? 'Keep this screen open while you talk. Hold Space on a keyboard.' : 'Your microphone is off until you start.';
  const mute = document.querySelector('#mute-button');
  mute.classList.toggle('pressed', state.paused); mute.setAttribute('aria-pressed', String(state.paused));
  mute.setAttribute('aria-label', state.paused ? 'Unmute microphone' : 'Mute microphone');
  mute.firstElementChild.innerHTML = icon(state.paused ? 'muted' : 'mic');
  document.querySelector('#mute-label').textContent = state.paused ? 'Unmute' : 'Mute';
  document.querySelector('#hold-button').classList.toggle('holding', state.holding);
  document.querySelector('#hold-button').disabled = state.paused;
  document.querySelector('#transcript-button').setAttribute('aria-expanded', String(state.transcriptOpen));
  document.querySelector('#transcript-panel').hidden = !state.transcriptOpen;
  const last = state.messages.at(-1);
  document.querySelector('#voice-last').textContent = state.hearing || last?.text || '';
  document.querySelector('#setup-label').textContent = state.settings?.voice_enrolled ? 'My voice is set up' : 'Set up my voice';
  const alert = document.querySelector('#voice-alert');
  const error = state.error || state.settingsError;
  alert.className = 'voice-alert' + (error ? ' show error' : state.pending ? ' show pending' : '');
  alert.textContent = error || (state.pending ? `${state.pending} Say “haan” to confirm, or tell Kiro what to change.` : '');
}
function renderMessages() {
  const container = document.querySelector('#messages');
  if (!container) return;
  const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 100;
  container.innerHTML = state.messages.length ? state.messages.map(message => `<article class="message ${message.who}${message.ignored ? ' ignored' : ''}"><small>${message.who === 'you' ? 'You' : 'Kiro'}${message.ignored ? ' · Not meant for Kiro, no reply' : ''}</small><p>${esc(message.text)}</p></article>`).join('') : '<p class="transcript-empty">Your conversation will appear here as you speak. A simple cash sale doesn’t need a customer name.</p>';
  if (nearBottom) container.scrollTop = container.scrollHeight;
}
// The listening window: after "Kiro" (or a reply) no wake word is needed until this many seconds pass.
// Speech holds it open while it's heard but doesn't restart the count; the page mirrors the server's events.
function restartWindow() {
  const seconds = state.settings?.listen_until_silence_seconds;
  state.windowEndsAt = seconds ? Date.now() + seconds * 1000 : null;
}
function windowLabel() {
  if (state.voiceHeard) return 'Listening · hearing you';
  if (!state.windowEndsAt) return 'Listening · no “Kiro” needed';
  const left = Math.ceil((state.windowEndsAt - Date.now()) / 1000);
  return left > 0 ? `Listening · no “Kiro” needed for ${left}s` : 'Listening'; // the window stays open until you stop
}
function renderWindowBar(mode) {
  const bar = document.querySelector('#window-bar');
  if (!bar) return;
  const seconds = state.settings?.listen_until_silence_seconds;
  const counting = mode === 'listening' && !state.holding && !state.voiceHeard && state.windowEndsAt && seconds;
  bar.hidden = !counting;
  if (counting) bar.firstElementChild.style.width = `${Math.max(0, (state.windowEndsAt - Date.now()) / (seconds * 10))}%`;
}
function holdTalk(holding) {
  if (holding === state.holding || !state.voice || !state.connected || (holding && state.paused)) return;
  state.holding = holding; state.voice.talk(holding); renderVoiceState();
}
function handleEvent(event) {
  if (event.type === 'wake') { state.awake = true; restartWindow(); }
  if (event.type === 'log' && event.stage === 'window') {
    if (event.message.startsWith('closed')) { state.awake = false; state.windowEndsAt = null; }
    // the count starts at "Kiro" or when kiro's reply ends; other speech only holds the window open while it's heard
    else if (event.message.startsWith('opened') || event.message.startsWith('open after')) { state.awake = true; restartWindow(); }
  }
  if (event.type === 'log' && event.stage === 'silence model') state.voiceHeard = event.message === 'voice detected';
  if (event.type === 'transcript') { state.hearing = event.text; }
  if (event.type === 'turn') {
    state.messages.push({who:'you',text:event.text}); state.messages = state.messages.slice(-100);
    state.hearing = ''; state.thinking = true; state.error = '';
    for (const message of state.messages) message.open = false;
  }
  if (event.type === 'reply' && !event.instant) {
    state.thinking = false;
    const last = state.messages.at(-1);
    if (last?.who === 'kiro' && last.open) last.text += ' ' + event.text;
    else state.messages.push({who:'kiro',text:event.text,open:true});
  }
  if (event.type === 'reply_end' || event.type === 'interrupt') {
    state.thinking = false; state.messages.forEach(message => { message.open = false; });
    // no reply at all: kiro decided the owner was talking to someone else
    if (event.type === 'reply_end' && state.messages.at(-1)?.who === 'you') state.messages.at(-1).ignored = true;
  }
  if (event.type === 'tool' || event.type === 'transaction') {
    let result;
    try { result = typeof event.result === 'string' ? JSON.parse(event.result) : event.result; } catch { result = null; }
    if (['no_pending_draft','stale_draft','draft_inactive'].includes(result?.reason)) state.pending = '';
    if (result?.status === 'pending_confirmation') state.pending = result.readback || result.question || 'An entry is waiting for confirmation.';
    if (['saved','undone','deferred','cancelled'].includes(result?.status)) {
      state.pending = ''; clearTimeout(refreshTimer); refreshTimer = setTimeout(() => refreshDashboard(), 450);
    }
  }
  if (event.type === 'log' && event.stage === 'error') {
    state.error = 'Kiro couldn’t finish that request. Please try again. The developer console has the details.';
    console.error('Kiro:', event.message); state.thinking = false;
  }
  // Audio packets and verbose model logs should not redraw the interface.
  if (['transcript','turn','reply','reply_end','interrupt','tool','transaction','wake'].includes(event.type) || (event.type === 'log' && ['error','window','silence model'].includes(event.stage))) {
    renderVoiceState(); renderMessages();
  }
}
async function startVoice() {
  if (state.connecting || state.connected) return;
  if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
    state.error = 'Microphone access needs HTTPS or localhost. On your phone, open Kiro through an HTTPS address.';
    renderVoiceState(); return;
  }
  state.connecting = true; state.error = ''; renderVoiceState();
  const generation = ++startGeneration;
  if (!state.settings) await settings();
  if (generation !== startGeneration) return;
  if (!state.settings?.voice_ready) {
    state.connecting = false;
    state.error = state.settingsError || 'Voice isn’t ready on this server yet. Check the developer console for missing keys or models.';
    renderVoiceState(); return;
  }
  const connection = new VoiceConnection({
    onEvent:handleEvent,
    onLevel:level => { document.documentElement.style.setProperty('--volume', state.paused ? 0 : level); },
    onSpeaking:speaking => { state.speaking = speaking; renderVoiceState(); },
    onBrowserLog:() => {},
    onClose:() => {
      if (state.voice !== connection) return;
      stopVoice(); state.error = 'The connection ended. Start again when you’re ready.'; renderVoiceState();
    },
  });
  state.voice = connection;
  try {
    await connection.start(state.settings.noise_suppression, false);
    if (generation !== startGeneration) { connection.stop(); return; }
    await Promise.all([connection.mic.resume(), connection.player.resume()]);
    const opened = () => {
      if (generation !== startGeneration) { connection.stop(); return; }
      state.connecting = false; state.connected = true; state.paused = false; renderVoiceState();
    };
    if (connection.socket.readyState === WebSocket.OPEN) opened();
    else if (connection.socket.readyState === WebSocket.CONNECTING) connection.socket.addEventListener('open', opened, {once:true});
    else throw new Error('Connection failed');
  } catch (error) {
    if (generation !== startGeneration) return;
    stopVoice();
    state.error = error.name === 'NotAllowedError' ? 'Microphone permission is blocked. Allow microphone access in your browser, then try again.' :
      error.name === 'NotFoundError' ? 'No microphone was found. Connect one and try again.' : 'Could not start the microphone. Check your connection and try again.';
    renderVoiceState();
  }
}
function stopVoice() {
  ++startGeneration;
  if (state.holding) state.voice?.talk(false);
  state.voice?.stop(); state.voice = null;
  state.connected = false; state.connecting = false; state.paused = false; state.holding = false; state.speaking = false; state.thinking = false;
  state.awake = false; state.voiceHeard = false; state.windowEndsAt = null;
  document.documentElement.style.setProperty('--volume', 0); renderVoiceState();
}
function muteVoice() {
  if (!state.voice) return;
  if (state.holding) holdTalk(false);
  state.paused = !state.paused;
  state.voice.stream?.getAudioTracks().forEach(track => { track.enabled = !state.paused; });
  renderVoiceState();
}
function empty(title, detail = '', name = 'receipt') { return `<div class="empty-state">${icon(name)}<p>${esc(title)}</p>${detail ? `<p>${esc(detail)}</p>` : ''}</div>`; }
function tag(value, label = value) { return `<span class="tag ${['cash','upi','udhaar','green','orange','purple','red'].includes(value) ? value : ''}">${esc(label)}</span>`; }
function dashboard() {
  main.innerHTML = `<section class="dashboard-view"><div class="dash-heading"><div><p class="eyebrow dash-date"><span lang="hi">आज का हिसाब</span> · ${esc(new Intl.DateTimeFormat('en-IN',{weekday:'long',day:'numeric',month:'long',timeZone:'Asia/Kolkata'}).format(new Date()))}</p><h1>Your shop, at a glance.</h1></div><div class="dash-actions"><button class="refresh-button" data-action="refresh" aria-label="Refresh shop data">${icon('refresh')}</button><a class="button dark small" href="#voice">${icon('wave')} <span class="desktop-text">Talk to Kiro</span><span class="mobile-text">Talk</span></a></div></div>
    <div class="dashboard-tabs" role="tablist" aria-label="Shop records">${[['today','Overview'],['inventory','Inventory'],['udhaar','Udhaar'],['activity','Activity']].map(([key,label]) => `<button role="tab" id="tab-${key}" aria-controls="dashboard-body" aria-selected="${state.tab === key}" tabindex="${state.tab === key ? 0 : -1}" data-tab="${key}" class="${state.tab === key ? 'active' : ''}">${label}</button>`).join('')}</div>
    <div id="dashboard-body" role="tabpanel" aria-labelledby="tab-${state.tab}"></div><p class="sync-note" id="sync-note"></p></section>`;
  renderDashboard(); refreshDashboard();
}
async function refreshDashboard() {
  if (dashboardRequest) return dashboardRequest;
  dashboardAbort = new AbortController();
  dashboardRequest = (async () => {
    try { state.data = await getJSON('/dashboard', {signal:dashboardAbort.signal}); state.dataError = ''; state.synced = new Date(); }
    catch (error) { if (error.name !== 'AbortError') state.dataError = 'Couldn’t refresh your shop. Check your connection and try again.'; }
    finally { dashboardRequest = null; if (state.page === 'dashboard') renderDashboard(); }
  })();
  return dashboardRequest;
}
function salesCard(data) {
  const sales = data.sales || [];
  return `<section class="data-card"><div class="card-heading"><h2>Today’s sales</h2><span class="tag">${sales.length} item ${sales.length === 1 ? 'entry' : 'entries'}</span></div>${sales.length ? `<div class="table-scroll"><table class="sales-table"><thead><tr><th>Item</th><th class="optional-column">Time</th><th>Payment</th><th>Amount</th></tr></thead><tbody>${sales.slice(0,30).map(sale => `<tr><td class="product-title">${esc(sale.item_en || sale.item)}<small>${count(sale.quantity)} ${esc(sale.unit)}${sale.customer ? ' · ' + esc(sale.customer) : ''}</small></td><td class="optional-column">${esc(sale.time)}</td><td>${tag(sale.payment_mode, sale.payment_mode === 'upi' ? 'UPI' : sale.payment_mode === 'split' ? 'Split' : sale.payment_mode === 'udhaar' ? 'Udhaar' : 'Cash')}${sale.udhaar_amount && sale.payment_mode !== 'udhaar' ? ' ' + tag('udhaar','+ Udhaar') : ''}</td><td>${money(sale.total)}</td></tr>`).join('')}</tbody></table></div>` : empty('A fresh page for today.', 'Record your first sale with Kiro and it will appear here.')}</section>`;
}
function metric(label, value, detail, name) { return `<article class="metric"><div class="metric-label">${icon(name)} ${label}</div><strong class="metric-value">${value}</strong><small>${detail}</small></article>`; }
function overview(data) {
  const today = data.today || {}, total = Number(today.sales_total) || 0;
  const cash = Number(today.cash) || 0, upi = Number(today.upi) || 0, credit = Number(today.udhaar) || 0;
  const paymentTotal = cash + upi + credit;
  const cashEnd = paymentTotal ? cash / paymentTotal * 100 : 0;
  const upiEnd = paymentTotal ? (cash + upi) / paymentTotal * 100 : 0;
  const low = (data.items || []).filter(item => item.low);
  const waiting = (data.waiting || []).filter(draft => !draft.expired && draft.status === 'pending');
  const accounts = data.accounts || [];
  const loops = data.memory?.open_loops?.filter(loop => loop.status === 'open') || [];
  return `${waiting.length ? `<section class="attention-card"><h3>${waiting.length} ${waiting.length === 1 ? 'entry needs' : 'entries need'} your attention</h3><p>${esc(waiting[0].readback)}</p><small>Open the voice screen and ask Kiro to repeat the pending entry. It has not been saved to the ledger.</small></section>` : ''}
    <div class="metric-grid">${metric('Today’s sales',money(total),`${count(today.sales_count)} item entries today`,'bag')}${metric('Received from sales',money(cash+upi),'Cash + UPI · excludes old udhaar repayments','wallet')}${metric('Outstanding udhaar',money(data.udhaar_pending),`${count(data.customers_owing)} customers with balances`,'people')}${metric('Today’s expenses',money(data.expenses_today),'Recorded shop expenses','receipt')}</div>
    <div class="dash-grid"><section class="data-card"><div class="card-heading"><h2>A little clarity on every rupee.</h2><span class="tag">Today</span></div><div class="breakdown"><div class="donut" style="background:${paymentTotal ? `conic-gradient(#5b9a4a 0% ${cashEnd}%,#3f63b8 ${cashEnd}% ${upiEnd}%,#ec8a2a ${upiEnd}% 100%)` : '#f1e3c8'}" role="img" aria-label="Sales breakdown: cash ${esc(money(cash))}, UPI ${esc(money(upi))}, udhaar ${esc(money(credit))}"><div><strong>${money(total)}</strong><small>total sales</small></div></div><div class="breakdown-legend">${[['Cash',cash,'#5b9a4a'],['UPI',upi,'#3f63b8'],['Udhaar',credit,'#ec8a2a']].map(([label,value,color]) => `<div><span><i style="--swatch:${color}"></i>${label}</span><b>${money(value)}</b></div>`).join('')}</div></div></section>
      <section class="data-card"><div class="card-heading"><h2>Time to restock</h2><button class="text-link" data-tab="inventory">View inventory</button></div>${low.length ? low.slice(0,3).map(item => `<div class="item-row"><div class="item-avatar">${icon('box')}</div><div class="item-description"><b>${esc(item.name_en || item.name)}</b><small>${count(item.stock)} ${esc(item.unit)} remaining</small></div>${tag('orange','Running low')}</div>`).join('') : empty('Your shelves look good.', 'No items below their low-stock limit.', 'box')}</section></div>
    ${salesCard(data)}
    <div class="dash-grid standalone-footer"><section class="data-card"><div class="card-heading"><h2>Who owes what</h2><button class="text-link" data-tab="udhaar">View khata</button></div>${accounts.length ? accounts.slice(0,3).map(account => `<div class="item-row"><div class="item-avatar">${esc(account.name.slice(0,1))}</div><div class="item-description"><b>${esc(account.name)}</b><small>Outstanding balance</small></div><span class="item-amount">${money(account.owes)}</span></div>`).join('') : empty('All settled up.', 'No outstanding customer balances.', 'people')}</section>
      <section class="data-card"><div class="card-heading"><h2>Things to remember</h2><span class="tag">${loops.length} open</span></div>${loops.length ? loops.slice(0,3).map(loop => `<div class="item-row"><div class="item-avatar">${icon('clock')}</div><div class="item-description"><b>${esc(loop.subject)}</b><small>${esc(loop.text)}</small></div></div>`).join('') : empty('One less thing on your mind.', 'Ask Kiro to remember something for your shop.', 'clock')}</section></div>`;
}
function inventory(data) {
  const query = state.search.trim().toLocaleLowerCase();
  const items = (data.items || []).filter(item => `${item.name} ${item.name_en}`.toLocaleLowerCase().includes(query));
  return `<p class="view-description">Your current stock and selling prices. Tell Kiro about sales and incoming deliveries to keep this up to date.</p>${search('Find an item…')}
    <section class="data-card"><div class="card-heading"><h2>Your shelves</h2><span class="tag">${items.length} products</span></div>${items.length ? `<div class="table-scroll"><table class="sales-table"><thead><tr><th>Product</th><th>In stock</th><th class="optional-column">Status</th><th>Price / unit</th></tr></thead><tbody>${items.map(item => `<tr><td class="product-title">${esc(item.name_en)}<small>${esc(item.name)} · ${esc(item.unit)}</small></td><td>${count(item.stock)}${item.low ? ' ' + tag('orange','Low') : ''}</td><td class="optional-column">${tag(item.low?'orange':'green',item.low?'Restock soon':'In stock')}</td><td>${money(item.price)}</td></tr>`).join('')}</tbody></table></div>` : empty(query ? 'No items match that search.' : 'Your inventory is empty.', 'Add an item by talking to Kiro.', 'box')}</section>`;
}
function search(placeholder) { return `<label class="search-field">${icon('search')}<input id="shop-search" type="search" autocomplete="off" placeholder="${placeholder}" aria-label="${placeholder}" value="${esc(state.search)}"></label>`; }
function udhaar(data) {
  const query = state.search.trim().toLocaleLowerCase();
  const accounts = (data.accounts || []).filter(account => account.name.toLocaleLowerCase().includes(query));
  return `<p class="view-description">Customer accounts for udhaar and repayments. Ordinary cash and UPI sales don’t need a customer name.</p>${search('Find a customer…')}
    <section class="data-card"><div class="card-heading"><h2>Customer khata</h2><span class="tag purple">${money(data.udhaar_pending)} total due</span></div>${accounts.length ? accounts.map(account => `<div class="item-row"><div class="item-avatar">${esc(account.name.slice(0,1))}</div><div class="item-description"><b>${esc(account.name)}</b><small>Outstanding udhaar</small></div><div class="item-amount">${money(account.owes)}<small>to collect</small></div></div>`).join('') : empty(query?'No customers match that search.':'All settled up.','No outstanding balances to show.','people')}</section>
    <section class="data-card standalone-footer"><div class="card-heading"><h2>Recent khata entries</h2></div>${data.ledger?.length ? data.ledger.slice(0,20).map(entry => `<div class="item-row"><div class="item-avatar">${icon(entry.kind==='paid'?'wallet':'people')}</div><div class="item-description"><b>${esc(entry.customer)}</b><small>${esc(entry.time)} · ${entry.kind==='paid'?'Repaid':'Credit given'}</small></div><div class="item-amount">${money(entry.amount)}<small>${money(entry.balance_after)} balance after</small></div></div>`).join('') : empty('No khata entries yet.','Record credit or a repayment by voice.','people')}</section>`;
}
function activity(data) {
  const journal = [...(data.waiting || []), ...(data.journal || [])];
  const labels = {pending:'Needs confirmation',parked:'For later',committed:'Saved',undone:'Undone',cancelled:'Cancelled',expired:'Expired',stale:'Needs a new readback',superseded:'Replaced'};
  return `<p class="view-description">What’s saved, what’s waiting, and what’s been undone. Pending entries do not affect your shop’s totals.</p><section class="data-card"><div class="card-heading"><h2>Your activity</h2><span class="tag">Recent records</span></div>${journal.length ? journal.map(entry => `<div class="item-row"><div class="item-avatar">${icon(entry.status === 'committed'?'check':'clock')}</div><div class="item-description"><b>${esc(entry.readback)}</b><small>${esc(entry.time)}</small></div>${tag(entry.expired&&entry.status==='pending'?'orange':entry.status==='committed'?'green':entry.status==='pending'?'purple':'', entry.expired&&entry.status==='pending'?'Expired':labels[entry.status]||entry.status)}</div>`).join('') : empty('Your day starts here.','Entries you record with Kiro will appear here.','clock')}</section>
    <div class="dash-grid standalone-footer"><section class="data-card"><div class="card-heading"><h2>Recent expenses</h2></div>${data.expenses?.length ? data.expenses.slice(0,8).map(entry => `<div class="item-row"><div class="item-description"><b>${esc(entry.description)}</b><small>${esc(entry.time)} · ${esc(entry.payment_mode)}</small></div><span class="item-amount">${money(entry.amount)}</span></div>`).join('') : empty('No expenses recorded.','Tell Kiro about shop expenses as they happen.','receipt')}</section>
    <section class="data-card"><div class="card-heading"><h2>Recent deliveries</h2></div>${data.deliveries?.length ? data.deliveries.slice(0,8).map(entry => `<div class="item-row"><div class="item-description"><b>${esc(entry.item_en || entry.item)}</b><small>${esc(entry.time)}</small></div><span class="item-amount">+${count(entry.quantity)} ${esc(entry.unit)}</span></div>`).join('') : empty('No deliveries recorded.','Tell Kiro when new stock arrives.','box')}</section></div>`;
}
function renderDashboard() {
  if (state.page !== 'dashboard') return;
  const container = document.querySelector('#dashboard-body');
  const active = document.activeElement?.id === 'shop-search';
  const selection = active ? document.activeElement.selectionStart : null;
  document.querySelectorAll('[role=tab]').forEach(tab => {
    tab.classList.toggle('active',tab.dataset.tab === state.tab);
    tab.setAttribute('aria-selected',String(tab.dataset.tab === state.tab));
    tab.tabIndex = tab.dataset.tab === state.tab ? 0 : -1;
  });
  container.setAttribute('aria-labelledby', `tab-${state.tab}`);
  const error = state.dataError ? `<div class="notice-error" role="alert">${esc(state.dataError)} <button class="text-link" data-action="refresh">Try again</button></div>` : '';
  container.innerHTML = error + (state.data ? ({today:overview,inventory,udhaar,activity}[state.tab])(state.data) : state.dataError ? '' : '<div class="skeleton" role="status" aria-label="Loading shop data"></div><div class="skeleton"></div>');
  document.querySelector('#sync-note').innerHTML = state.synced ? `${icon('refresh')} ${state.dataError ? 'Showing last loaded records · ' : 'Updates automatically · '}Last refreshed ${esc(state.synced.toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'}))}` : '';
  if (active) { const field = document.querySelector('#shop-search'); field?.focus({preventScroll:true}); try { field?.setSelectionRange(selection,selection); } catch {} }
}
function route() {
  const page = location.hash.slice(1).split('?')[0] || 'home';
  if (!['home','voice','dashboard'].includes(page)) { location.hash = 'home'; return; }
  if (state.holding) holdTalk(false);
  state.page = page; state.transcriptOpen = false; document.body.dataset.page = page;
  document.title = {home:'Kiro — Your shop. Your voice.',voice:'Talk to Kiro',dashboard:'Your shop — Kiro'}[page];
  document.querySelectorAll('[data-nav]').forEach(link => {
    if (link.dataset.nav === page) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current');
  });
  ({home,voice,dashboard}[page])(); renderVoiceState(); window.scrollTo(0,0);
}
document.querySelector('.skip-link').addEventListener('click', event => { event.preventDefault(); main.focus(); });
main.addEventListener('input', event => { if (event.target.id === 'shop-search') { state.search = event.target.value; renderDashboard(); } });
document.addEventListener('click', event => {
  const tab = event.target.closest('[data-tab]');
  if (tab) { state.tab = tab.dataset.tab; state.search = ''; renderDashboard(); return; }
  const action = event.target.closest('[data-action]')?.dataset.action;
  if (!action) return;
  if (action === 'start') startVoice();
  if (action === 'stop') stopVoice();
  if (action === 'mute') muteVoice();
  if (action === 'transcript') { state.transcriptOpen = !state.transcriptOpen; renderVoiceState(); renderMessages(); if (state.transcriptOpen) document.querySelector('#transcript-panel .icon-button')?.focus(); else document.querySelector('#transcript-button')?.focus(); }
  if (action === 'refresh') { settings(); refreshDashboard(); }
  if (action === 'setup') openSetup();
});
document.addEventListener('keydown', event => {
  if (event.target.closest('[role=tablist]') && ['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) {
    event.preventDefault(); const tabs = [...document.querySelectorAll('[role=tab]')]; const current = tabs.indexOf(document.activeElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length-1 : (current + (event.key === 'ArrowRight'?1:-1) + tabs.length) % tabs.length;
    tabs[next].click(); tabs[next].focus(); return;
  }
  if (event.key === 'Escape' && state.transcriptOpen) { state.transcriptOpen = false; renderVoiceState(); document.querySelector('#transcript-button')?.focus(); }
  // The call buttons keep focus after a tap; Space there means talk, not a second press of Mute.
  const typing = event.target.closest('a,input,select,textarea,dialog') || (event.target.closest('button') && !event.target.closest('.call-control'));
  if (event.code === 'Space' && !event.repeat && state.page === 'voice' && state.connected && !typing) { event.preventDefault(); holdTalk(true); }
});
document.addEventListener('keyup', event => { if (event.code === 'Space' && state.holding) { event.preventDefault(); holdTalk(false); } });
window.addEventListener('blur', () => holdTalk(false));
window.addEventListener('pagehide', () => { stopVoice(); cancelSetup(); dashboardAbort?.abort(); });
window.addEventListener('hashchange', route);
document.addEventListener('visibilitychange', () => { if (!document.hidden && state.page === 'dashboard') refreshDashboard(); if (document.hidden && state.holding) holdTalk(false); });
setInterval(() => { if (state.page === 'dashboard' && !document.hidden) refreshDashboard(); },8000);
// ticks the "no Kiro needed for 12s" count; the window itself is the server's
windowTimer = setInterval(() => { if (state.page === 'voice' && state.awake && state.windowEndsAt) renderVoiceState(); }, 250);

// Voice setup uses the existing /voice/enroll PCM endpoint. It never creates a ledger entry.
const prompts = {
  'हिन्दी':'मेरा नाम … है। मैं अपनी दुकान का हिसाब बोलकर रखता हूँ। आज दो पैकेट बिस्कुट बेचे। शर्मा जी ने सौ रुपये वापस दिए। आज की बिक्री और बचे हुए सामान का हिसाब दिखाओ।',
  'English':'My name is … and I run a small shop. Today I sold two packets of biscuits. A customer paid back one hundred rupees. Please check today’s sales and tell me what to restock.',
  'ಕನ್ನಡ':'ನನ್ನ ಹೆಸರು … . ನಾನು ಒಂದು ಚಿಕ್ಕ ಅಂಗಡಿ ನಡೆಸುತ್ತೇನೆ. ಇಂದು ಎರಡು ಬಿಸ್ಕತ್ ಪ್ಯಾಕೆಟ್ ಮಾರಿದ್ದೇನೆ. ಇಂದಿನ ಮಾರಾಟ ಮತ್ತು ಬಾಕಿ ಹಣದ ಲೆಕ್ಕ ತೋರಿಸು.',
  'தமிழ்':'என் பெயர் … . நான் ஒரு சிறிய கடை நடத்துகிறேன். இன்று இரண்டு பிஸ்கட் பாக்கெட்டுகள் விற்றேன். இன்றைய விற்பனையையும் பாக்கித் தொகையையும் சொல்லுங்கள்.',
  'বাংলা':'আমার নাম …। আমি একটি ছোট দোকান চালাই। আজ আমি দুই প্যাকেট বিস্কুট বিক্রি করেছি। আজকের বিক্রি আর বাকি টাকার হিসাব দেখাও।',
};
let recording = null, setupGeneration = 0, setupTimer, setupTick, previewURL, setupPCM;
function setupBase() {
  return `<div class="dialog-top"><h2 id="setup-title">A voice that’s yours.</h2><button class="icon-button" data-setup="close" aria-label="Close voice setup">${icon('close')}</button></div><p>Help Kiro pick your voice out of a busy shop. Speak naturally for about ${state.settings?.enrollment_seconds || 20} seconds in a quiet place, with no music or other voices.</p><label class="eyebrow" for="setup-language">A little help getting started</label><select id="setup-language">${Object.keys(prompts).map(language=>`<option>${language}</option>`).join('')}</select><div class="reading-prompt" id="reading-prompt">${prompts['हिन्दी']}</div><p>Read this, then add a few sentences of your own. You can mix languages. Aim for at least ${state.settings?.enrollment_min_speech_seconds || 6} seconds of clear speech.</p><div class="recording-progress" hidden><span style="width:0%"></span></div><p id="setup-status" role="status"></p><audio id="setup-preview" controls hidden></audio><div class="dialog-actions"><button class="button dark" id="record-setup" data-setup="record">${icon('mic')} Start recording</button><button class="button purple" id="save-setup" data-setup="save" hidden>Save my voice</button></div><p style="font-size:11px;margin-top:16px;margin-bottom:0">Voice setup doesn’t create a sale or change your accounts.</p>`;
}
function openSetup() {
  stopVoice(); cancelSetup(); const dialog = document.querySelector('#setup-dialog');
  dialog.innerHTML = setupBase(); dialog.showModal();
}
function cancelSetup() {
  ++setupGeneration; clearTimeout(setupTimer); clearInterval(setupTick);
  recording?.stream?.getTracks().forEach(track => track.stop());
  if (recording?.context && recording.context.state !== 'closed') recording.context.close();
  recording = null; setupPCM = null;
  if (previewURL) URL.revokeObjectURL(previewURL); previewURL = null;
}
async function recordSetup() {
  cancelSetup(); const generation = setupGeneration;
  const button = document.querySelector('#record-setup'); const status = document.querySelector('#setup-status');
  button.disabled = true; status.className = ''; status.textContent = 'Opening your microphone…';
  document.querySelector('#save-setup').hidden = true; document.querySelector('#setup-preview').hidden = true;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Microphone access needs HTTPS or localhost.');
    const stream = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1,noiseSuppression:false,autoGainControl:false,echoCancellation:true}});
    if (generation !== setupGeneration) { stream.getTracks().forEach(track => track.stop()); return; }
    recording = {stream,chunks:[],length:0,context:new AudioContext({sampleRate:16000})};
    const current = recording;
    await current.context.resume(); await current.context.audioWorklet.addModule('/mic-worklet.js');
    if (generation !== setupGeneration) return;
    const capture = new AudioWorkletNode(current.context,'mic-capture');
    const gain = current.context.createGain(); gain.gain.value = 0;
    current.context.createMediaStreamSource(stream).connect(capture); capture.connect(gain); gain.connect(current.context.destination);
    capture.port.onmessage = ({data}) => { if (recording === current) { current.chunks.push(data); current.length += data.length; } };
    button.disabled = false; button.dataset.setup = 'finish'; button.textContent = 'Finish recording';
    document.querySelector('#setup-language').disabled = true;
    const seconds = state.settings?.enrollment_seconds || 20, started = Date.now();
    document.querySelector('.recording-progress').hidden = false;
    const tick = () => { const elapsed = Math.min(seconds,Math.floor((Date.now()-started)/1000)); status.textContent = `Recording your voice… ${elapsed} / ${seconds}s`; document.querySelector('.recording-progress span').style.width = `${elapsed/seconds*100}%`; };
    tick(); setupTick = setInterval(tick,250); setupTimer = setTimeout(finishSetup, seconds*1000);
  } catch (error) {
    if (generation !== setupGeneration) return;
    cancelSetup(); status.className = 'setup-error'; status.textContent = error.name === 'NotAllowedError' ? 'Allow microphone access in your browser, then try again.' : error.message;
    button.disabled = false; button.textContent = 'Try recording again'; button.dataset.setup = 'record';
  }
}
async function finishSetup() {
  clearTimeout(setupTimer); clearInterval(setupTick);
  if (!recording) return;
  const current = recording; recording = null; const generation = setupGeneration;
  current.stream.getTracks().forEach(track => track.stop());
  const rate = current.context.sampleRate;
  await current.context.close();
  let samples = new Float32Array(current.length), offset = 0;
  for (const chunk of current.chunks) { samples.set(chunk,offset); offset += chunk.length; }
  if (rate !== 16000 && samples.length) {
    const offline = new OfflineAudioContext(1,Math.ceil(samples.length*16000/rate),16000);
    const buffer = offline.createBuffer(1,samples.length,rate); buffer.copyToChannel(samples,0);
    const source = offline.createBufferSource(); source.buffer = buffer; source.connect(offline.destination); source.start();
    samples = (await offline.startRendering()).getChannelData(0);
  }
  if (generation !== setupGeneration) return;
  setupPCM = Int16Array.from(samples,sample=>Math.round(Math.max(-1,Math.min(1,sample))*32767));
  previewURL = URL.createObjectURL(pcmToWav(setupPCM,16000));
  const preview = document.querySelector('#setup-preview'); preview.src = previewURL; preview.hidden = false;
  document.querySelector('#setup-status').textContent = 'Have a listen. If that sounds like you, save your voice.';
  document.querySelector('#setup-language').disabled = false;
  const button = document.querySelector('#record-setup'); button.textContent = 'Record again'; button.dataset.setup = 'record';
  document.querySelector('#save-setup').hidden = false;
}
async function saveSetup() {
  if (!setupPCM) return;
  const dialog = document.querySelector('#setup-dialog'), status = document.querySelector('#setup-status');
  dialog.querySelectorAll('button').forEach(button => { button.disabled = true; });
  status.className = ''; status.textContent = 'Saving your voice…';
  try {
    const response = await fetch('/voice/enroll',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:setupPCM.buffer});
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || 'Could not save your voice. Please try again.');
    await settings(); dialog.close(); cancelSetup(); toast('Your voice is set up. You’re ready to talk.');
  } catch (error) { status.className = 'setup-error'; status.textContent = error.message; }
  finally { dialog.querySelectorAll('button').forEach(button => { button.disabled = false; }); }
}
const setupDialog = document.querySelector('#setup-dialog');
setupDialog.addEventListener('cancel', event => { if (setupDialog.querySelector('#save-setup')?.disabled) event.preventDefault(); else cancelSetup(); });
setupDialog.addEventListener('close', cancelSetup);
setupDialog.addEventListener('change',event=>{if(event.target.id==='setup-language')document.querySelector('#reading-prompt').textContent=prompts[event.target.value];});
setupDialog.addEventListener('click',event=>{
  const action = event.target.closest('[data-setup]')?.dataset.setup;
  if (action === 'close') { setupDialog.close(); cancelSetup(); }
  if (action === 'record') recordSetup();
  if (action === 'finish') finishSetup();
  if (action === 'save') saveSetup();
});
fillIcons(); route(); settings();

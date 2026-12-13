// Home-page pitch: a strip of slides, one page per scroll, swipe or key, moved by a spring.
// Voice, dashboard and the AI backend stay independent of this presentation.
// One slide per judging criterion, in its order: problem & market, edge & adoption, technical depth, risks.
const chapters = ['The problem', 'Market & adoption', 'Go-to-market', 'Meet Kiro', 'Why Kiro wins', 'How it works', 'Speed', 'Risks'];
let rememberedSlide = 0;
// The recorded demo (Google Drive): the button opens it in a new tab.
const DEMO_VIDEO_URL = 'https://drive.google.com/file/d/1dYwWB3azltmbSrondhRu5E9eA-d89-Z9/view?usp=sharing';

// The deck opens on the problem, before Kiro is introduced.
function problemSlide() {
  const icon = (paths) => `<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
  const juggling = [
    ['Customers', '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>'],
    ['Stock', '<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/>'],
    ['Sales', '<path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z"/><path d="M8 8h8M8 12h8M8 16h5"/>'],
    ['Udhaar', '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="M9 7h7M9 11h5"/>'],
    ['Cash', '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 12h.01M18 12h.01"/>'],
  ];
  const costs = [
    ['Loss in money', 'Udhaar that’s forgotten never comes back.', '<path d="M22 17 13.5 8.5l-5 5L2 7"/><path d="M16 17h6v-6"/>'],
    ['Loss in trust', 'A wrong balance means arguing with a loyal customer.', '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/><path d="m12 13-1-1 2-2-3-3 2-2"/>'],
    ['Wrong calculation in cash flow', 'Sales, stock and the cash drawer never match.', '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M8 6h8"/><path d="M8 11h.01M12 11h.01M16 11h.01M8 15h.01M12 15h.01M8 19h.01M12 19h.01"/><path d="M16 15v4"/>'],
  ];
  return `<section class="pitch-slide pitch-pain" aria-labelledby="pitch-pain-title">
      <div class="pitch-slide-body"><div class="pitch-pain-grid">
        <div class="pitch-pain-who"><p class="pitch-kicker">The problem</p>
          <h2 id="pitch-pain-title">The queue won’t wait<br>for bookkeeping.</h2>
          <span class="pitch-card-label">Who faces this</span>
          <p class="pitch-pain-text">Kirana shop owners and their helpers, who have to manage catering to customers, managing stock, sale records, udhaar balances, everything themselves.</p>
          <ul class="pitch-pain-juggle" aria-label="What they handle at once">${juggling.map(([name, paths]) => `<li>${icon(paths)}<span>${name}</span></li>`).join('')}</ul>
          <p class="pitch-pain-callout">Nothing to support them in this fast and chaotic environment.</p>
        </div><div class="pitch-pain-costs"><span class="pitch-card-label">This causes</span>
          ${costs.map(([title, line, paths]) => `<article><div class="pitch-pain-icon">${icon(paths)}</div><div><h3>${title}</h3><p>${line}</p></div></article>`).join('')}
        </div>
      </div></div>
    </section>`;
}

function slides() {
  return [
    `<section class="pitch-slide pitch-problem" aria-labelledby="pitch-problem-title">
      <div class="pitch-slide-body"><div class="pitch-market-inner"><p class="pitch-kicker">Market &amp; adoption potential</p>
        <h2 id="pitch-problem-title">Millions of shops.<br>Books kept from memory.</h2>
        <ol class="pitch-market-steps">
          <li><b>13–14M</b><p>kirana stores in India</p><small>Redseer, March 2026 estimate</small></li>
          <li><b>85–90%</b><p>of mass grocery retail still runs through traditional trade: kiranas and neighbourhood shops</p><small>Redseer, March 2026</small></li>
          <li><b>80%</b><p>of kiranas assumed to have UPI, so about 10.4–11.2M shops already use technology. 94% of small merchants have adopted UPI.</p><small>Govt. study of 2,199 small merchants in 15 states, 2025 · 80% is our assumption</small></li>
          <li><b>26%</b><p>of owners find learning new tools hard. Voice removes that barrier.</p><small>Flourish &amp; 60 Decibels survey of 200 kirana owners, 2022</small></li>
          <li><b>1 in 7</b><p>small businesses joined Khatabook within about 2–3 years of launch: 10M monthly merchants of 6.3–7.3 crore</p><small>Company figure, Business Standard · NSS 2015–16, govt. survey 2023–24</small></li>
          <li class="pitch-market-target"><b>1 lakh+</b><p><strong>Our target:</strong> 1% of digitised shops in the next 2–3 years, about 15 times more conservative than Khatabook.</p><small>Our estimate</small></li>
        </ol>
      </div></div>
    </section>`,
    `<section class="pitch-slide pitch-gtm" aria-labelledby="pitch-gtm-title">
      <div class="pitch-slide-body"><div class="pitch-gtm-inner"><p class="pitch-kicker">Go-to-market plan</p>
        <div class="pitch-gtm-grid"><div class="pitch-gtm-hook">
          <h2 id="pitch-gtm-title">But who cares?</h2>
          <p>People don’t switch from something that works for them every day. A busy kirana owner won’t start talking to a new app just because it exists, and will keep going with the flow.</p>
          <p class="pitch-gtm-turn">So we don’t start with small shops.</p>
        </div><ol class="pitch-gtm-steps">
          <li><span class="pitch-card-label">Phase 1</span><h3>Start with organised stores</h3>
            <p>Supermarkets and organised stores already log every sale, on a keyboard. Kiro takes over part of that work for 1–2 hours a day.</p></li>
          <li><span class="pitch-card-label">Phase 2</span><h3>Prove it in parallel</h3>
            <p>They type a sale and say it too, so their own records check Kiro’s accuracy. We learn what’s easy, what they want and what’s missing, then connect Kiro to their system so they can just speak.</p></li>
          <li><span class="pitch-card-label">Phase 3</span><h3>Spread to kiranas, by word of mouth</h3>
            <p>Shop owners hear that the big stores in their locality use it, and try it too. By then the product is refined in real stores, so they’re far more likely to stay.</p></li>
        </ol></div>
      </div></div>
    </section>`,
    `<section class="pitch-slide pitch-demo pitch-meet" aria-labelledby="pitch-demo-title">
      <div class="pitch-slide-body">
        <div class="pitch-demo-grid"><div class="pitch-demo-copy"><p class="pitch-kicker">Meet Kiro</p>
          <h2 id="pitch-demo-title">Your shop.<br>Your voice.<br><em>Kiro keeps all the accounts.</em></h2>
          <div class="pitch-capabilities"><p><b>Owner’s voice</b><span>Recognises the owner’s voice, so no one else can add entries.</span></p><p><b>Easy to use</b><span>Understands when it’s being talked to, and when it isn’t.</span></p><p><b>Answers on the spot</b><span>Fetches everything about stock, sales and udhaar.</span></p><p><b>Sales &amp; stock</b><span>Record sales, deliveries and restock queries.</span></p><p><b>Udhaar &amp; payments</b><span>Track credit, repayments and live balances.</span></p></div>
          <div class="pitch-demo-actions">${DEMO_VIDEO_URL
            ? `<a class="button dark" href="${DEMO_VIDEO_URL}" target="_blank" rel="noopener">▶ Watch the recorded demo</a>`
            : '<span class="button dark" aria-disabled="true" title="Add the video link in web/pitch.js">▶ Recorded demo · link coming</span>'}<a class="button ghost" href="#voice">Try it live</a></div>
        </div><div class="pitch-conversation" aria-label="Illustrative Kiro conversation, not a saved entry">
          <div class="pitch-demo-meta"><span class="pitch-live-mark"></span> A CONVERSATION AT THE COUNTER <small>Illustrative</small></div>
          <div class="pitch-chat you"><span>Shopkeeper</span><p lang="hi">“Kiro, do Maggi cash beche.”</p></div>
          <div class="pitch-chat kiro"><span>Kiro</span><p lang="hi">“दो मैगी, 30 रुपये नकद में लिख दिए।”</p></div>
          <div class="pitch-receipt"><div><span>Maggi × 2</span><b>₹30</b></div><div><span>Payment</span><b>Cash · no customer name needed</b></div><div><span>Stock</span><b>Updated with the sale</b></div></div>
          <div class="pitch-mixed"><span>YOUR WORDS, YOUR WAY</span><p><span lang="hi">हिन्दी</span> + English + <span lang="kn">ಕನ್ನಡ</span> + <span lang="bn">বাংলা</span></p></div>
        </div></div>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-edge" aria-labelledby="pitch-edge-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Competitive edge &amp; adoption</p>
        <h2 id="pitch-edge-title">Built for a busy counter,<br>not a quiet desk.</h2>
        <div class="pitch-edge-grid"><div>
          <p class="pitch-card-label">What shops use today</p>
          <div class="pitch-capabilities">
            <p><b>Notebook</b><span>No totals, no balances, easy to lose, and filled in later.</span></p>
            <p><b>Ledger apps</b><span>Khatabook, OkCredit and similar: type the amount, pick the customer, tap save.</span></p>
            <p><b>Billing software</b><span>Vyapar and similar: made for a desk, a keyboard and a printer.</span></p>
          </div>
          <div class="pitch-edge-why"><span class="pitch-card-label">Why voice wins</span>
            <p>Hands stay on the customer. No screens to learn, no typing: just say it, in Hindi, English or a mix of Indian languages.</p></div>
        </div><ol class="pitch-usps">
          <li><h3>Say “Kiro” once</h3><p>It keeps listening for 15 s after each reply, so follow-ups don’t need the name again.</p></li>
          <li><h3>Waits for you to finish</h3><p>A turn model hears whether a sentence sounds finished. A pause to think isn’t cut off.</p></li>
          <li><h3>Ignores talk not meant for it</h3><p>Customers, helpers, phone calls, explaining Kiro to a friend: silence, not an entry. 70 of 77 such turns ignored in a replay of our sessions.</p></li>
          <li><h3>Only the owner’s voice counts</h3><p>The owner’s voice is isolated and checked, so a customer or helper nearby can’t add sales or udhaar.</p></li>
          <li><h3>Works in a noisy shop</h3><p>TV, traffic, music and chatter are cleaned up on the shop’s own CPU before any speech is read.</p></li>
          <li class="pitch-usp-moat"><h3>Our moat</h3><p>The hard part is the counter, not the ledger: hearing only the owner in noise, knowing when they’ve finished, staying quiet for side talk, and never writing a wrong number.</p></li>
        </ol></div>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-arch" aria-labelledby="pitch-arch-title">
      <div class="pitch-slide-body"><div class="pitch-arch-inner"><p class="pitch-kicker">Technical depth · Architecture</p>
        <h2 id="pitch-arch-title">AI understands. <em>Code keeps the books.</em></h2>
        <div class="pitch-layers">
          <article><span class="pitch-card-label">1 · On the shop’s device</span><h3>Five small open models, light enough for a mobile</h3>
            <ul><li>Noise cleanup, owner voice isolation and an owner check</li><li>Speech detection, and a turn model that hears when a sentence is finished</li><li>No GPU needed: built to run on the shopkeeper’s phone</li></ul>
            <small>GTCRN · VoxLock · CAM++ · Silero · indic-smart-turn</small></article>
          <article><span class="pitch-card-label">2 · Understanding</span><h3>One routing call, then specialist agents</h3>
            <ul><li>Mixed Indian-language speech to text</li><li>One call reads each turn in context: which agent, a yes or no, undo, or not for Kiro</li><li>Five agents (sales, stock, reports, memory, chat), each holding only its own tools</li></ul>
            <small>Saaras v4 · Prism · Sarvam 105B</small></article>
          <article><span class="pitch-card-label">3 · The books</span><h3>Plain code, the only thing that writes</h3>
            <ul><li>Every amount checked in whole paise against the owner’s own words</li><li>One transaction per entry: saved completely or not at all, and never twice</li><li>Risky entries wait for the owner’s yes; every request lands in a journal</li></ul>
            <small>Python validation · SQLite · audit journal</small></article>
        </div>
      </div></div>
    </section>`,
    `<section class="pitch-slide pitch-speed" aria-labelledby="pitch-speed-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Technical depth · Speed, measured on real turns</p>
        <h2 id="pitch-speed-title">Kiro answers about <em>1.4 s</em> after you stop talking.</h2>
        <div class="pitch-timeline" aria-label="1.4 seconds: 0.9 seconds of waiting to be sure you've finished, then 0.5 seconds of work">
          <div class="pitch-timeline-bar"><div class="pitch-timeline-wait" style="--share:64%"><b>0.9 s · Making sure you’ve finished</b><span>A deliberate pause, so Kiro doesn’t cut you off mid-sentence.</span></div><div class="pitch-timeline-answer" style="--share:36%"><b>0.5 s · The work</b><span>Understand, decide, start speaking.</span></div></div>
        </div>
        <div class="pitch-speed-facts">
          <article><strong>130<span>ms</span></strong><p>for one Prism call to read the turn: which specialist, a yes or no, undo, or talk not for Kiro.</p></article>
          <article><strong>93<span>ms</span></strong><p>for the voice to start: replies stream as they’re written.</p></article>
          <article><strong>6<span>ms</span></strong><p>for code to save once the owner agrees. No model ever writes to the books.</p></article>
        </div>
        <div class="pitch-models"><p class="pitch-card-label">Small models, on the shop’s own CPU · time per 100 ms of audio</p>
          <div><b>3.7 ms</b><span>GTCRN noise cleanup</span></div><div><b>42 ms</b><span>VoxLock owner voice</span></div><div><b>0.3 ms</b><span>Silero speech detection</span></div><div><b>80 ms</b><span>Turn model, per decision</span></div><div><b>18 ms</b><span>CAM++ owner check, per clip</span></div>
        </div>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-dependencies" aria-labelledby="pitch-dependencies-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Risks &amp; challenges</p>
        <h2 id="pitch-dependencies-title">What could go wrong, and how we handle it.</h2>
        <div class="pitch-safety-strip pitch-risks">
          <p><b>A misheard word</b><span>Checks before every write, read-backs, undo, and a stock count instead of negative stock.</span></p>
          <p><b>Someone else speaks</b><span>Only the owner’s voice is kept; talk meant for others gets no reply.</span></p>
          <p><b>A noisy shop</b><span>Noise cleanup on the device; the owner’s voice isolated once enrolled.</span></p>
          <p><b>One cloud provider</b><span>Every layer is swappable; the agent already falls back through a ranked list of models.</span></p>
        </div>
        <p class="pitch-provider-note"><b>API cost</b> at Sarvam’s list prices. Any layer can switch to its fallback for the best price and quality.</p>
        <div class="pitch-dependency-scroll"><table class="pitch-dependency-table pitch-cost-table"><thead><tr><th>Layer</th><th>Running today</th><th>List price (excl. GST)</th><th>Fallbacks</th><th>What we preserve</th></tr></thead><tbody>
          <tr><th scope="row">Routing</th><td>Sarvam Prism</td><td>₹4 per 1M input tokens</td><td><a href="https://www.jev-llm.com/use-cases/category/llm-routing/" target="_blank" rel="noopener">Jev</a> or a local intent classifier.</td><td>Route to the right specialist, with scoped tools.</td></tr>
          <tr><th scope="row">LLM</th><td>sarvam-105b-conversations</td><td>₹10 in, ₹25 out per 1M tokens</td><td>Groq-hosted open models; other tool-capable APIs or self-hosted LLMs.</td><td>Python validates writes. Balances come from the ledger.</td></tr>
          <tr><th scope="row">Speech to text</th><td>Sarvam saaras:v4 · codemix</td><td>₹0.49 per minute of audio</td><td><a href="https://huggingface.co/openai/whisper-large-v3" target="_blank" rel="noopener">Whisper via Groq / self-hosting</a>; <a href="https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support" target="_blank" rel="noopener">Azure Speech</a>.</td><td>Test mixed languages, accents and numbers before switching.</td></tr>
          <tr><th scope="row">Text to speech</th><td>Sarvam bulbul:v4-flash</td><td>₹2 per 1,000 characters</td><td><a href="https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd" target="_blank" rel="noopener">Google Chirp 3 HD</a>; <a href="https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support" target="_blank" rel="noopener">Azure Speech</a>.</td><td>Natural multilingual replies, with streaming and latency checks.</td></tr>
        </tbody></table></div>
        <div class="pitch-unknowns">
          <article><span class="pitch-card-label">Consent</span><b>The mic hears customers too</b><p>No audio is stored, only the owner’s voice is kept, and talk not meant for Kiro gets no reply.</p></article>
          <article><span class="pitch-card-label">What we don’t know yet</span><b>Accuracy in real shops</b><p>Tested on our own sessions and public speech datasets, not yet on real counters, accents and dialects.</p></article>
          <article><span class="pitch-card-label">What we don’t know yet</span><b>Real usage and cost per shop</b><p>How many requests a shop makes, and how much talk gets transcribed, decide the real monthly cost.</p></article>
        </div>
      </div>
    </section>`,
  ];
}

export function mountPitch(main) {
  main.innerHTML = `<div class="pitch-scroll" style="--pitch-count:${chapters.length}"><div class="pitch-stage"><div class="pitch-track"></div><footer class="pitch-controls"><div class="pitch-caption"><span class="pitch-position" aria-live="polite">01 / ${String(chapters.length).padStart(2,'0')}</span><span class="pitch-chapter">${chapters[0]}</span></div><nav class="pitch-dots" aria-label="Pitch slides">${chapters.map((chapter,index) => `<button type="button" data-pitch-slide="${index}" aria-label="${chapter}" aria-current="${index===0?'step':'false'}"><span></span></button>`).join('')}</nav><div class="pitch-buttons"><span class="pitch-scroll-hint">Scroll to explore</span><button type="button" data-pitch-back>Back</button><button type="button" data-pitch-next>Next</button></div></footer></div></div>`;
  const root = main.querySelector('.pitch-scroll');
  const stage = root.querySelector('.pitch-stage');
  const track = root.querySelector('.pitch-track');
  track.insertAdjacentHTML('beforeend', problemSlide() + slides().join(''));
  const panels = [...track.children];
  const last = chapters.length - 1;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const header = document.querySelector('.site-header');
  let index = -1, width = 0;

  // The strip sits at `position` (in slides) and a spring pulls it to `goal`: a little settle at the end, and
  // a gesture can take over mid-flight. While a finger or a scroll is still deciding, the strip leans toward it.
  let position = 0, velocity = 0, goal = 0, frame = 0, previous = 0;
  const STIFFNESS = 210, DAMPING = 25;  // slightly under critical damping: lands with a soft settle

  function measure() {
    const headerHeight = header.getBoundingClientRect().height;
    root.style.setProperty('--pitch-header', `${headerHeight}px`);
    document.documentElement.style.setProperty('--pitch-header', `${headerHeight}px`);
    width = stage.clientWidth;
    render();
  }
  function render() {
    track.style.transform = `translate3d(${-position * width}px,0,0)`;
  }
  function select(active) {
    if (index === active) return;
    index = active; rememberedSlide = active;
    root.querySelector('.pitch-position').textContent = `${String(active+1).padStart(2,'0')} / ${String(chapters.length).padStart(2,'0')}`;
    root.querySelector('.pitch-chapter').textContent = chapters[active];
    root.querySelector('[data-pitch-back]').disabled = active === 0;
    root.querySelector('[data-pitch-next]').disabled = active === last;
    root.querySelectorAll('[data-pitch-slide]').forEach((button, number) => button.setAttribute('aria-current', number === active ? 'step' : 'false'));
    panels.forEach((panel, number) => { panel.inert = number !== active; panel.setAttribute('aria-hidden', String(number !== active)); });
  }
  function animate(now) {
    const dt = Math.min(0.032, (now - previous) / 1000 || 0.016);
    previous = now;
    velocity += (STIFFNESS * (goal - position) - DAMPING * velocity) * dt;
    position += velocity * dt;
    if (Math.abs(goal - position) < 0.0004 && Math.abs(velocity) < 0.002) { position = goal; velocity = 0; frame = 0; render(); return; }
    render();
    frame = requestAnimationFrame(animate);
  }
  function settle(to) {
    goal = to;
    if (reduced.matches) { position = to; velocity = 0; render(); return; }
    if (!frame) { previous = performance.now(); frame = requestAnimationFrame(animate); }
  }
  function goTo(number) {
    const next = Math.max(0, Math.min(last, number));
    select(next);
    settle(next);
  }
  // A pull the strip follows before deciding; past the first or last slide it resists, like a rubber band.
  function lean(amount) {
    const edge = (index === 0 && amount < 0) || (index === last && amount > 0);
    cancelAnimationFrame(frame); frame = 0; velocity = 0;
    position = index + (edge ? amount * 0.25 : amount);
    render();
  }

  // Wheel and trackpad: one gesture turns one page. A mouse wheel spin and a trackpad flick with its momentum
  // tail both arrive as a stream of events; the next page needs a pause or a clearly new swipe.
  const WHEEL_TURN = 45;           // px of scrolling that commits to the next page
  let pull = 0, locked = false, lockedAt = 0, lastWheel = 0, lastSize = 0, wheelTimer;  // locked: 'turned' or 'scrolled'
  function scrollsInside(element, dx, dy) {
    for (let node = element; node && node !== stage; node = node.parentElement) {
      const style = getComputedStyle(node);
      if (dy && /(auto|scroll)/.test(style.overflowY) && node.scrollHeight > node.clientHeight + 1
          && (dy > 0 ? node.scrollTop + node.clientHeight < node.scrollHeight - 1 : node.scrollTop > 0)) return true;
      if (dx && /(auto|scroll)/.test(style.overflowX) && node.scrollWidth > node.clientWidth + 1
          && (dx > 0 ? node.scrollLeft + node.clientWidth < node.scrollWidth - 1 : node.scrollLeft > 0)) return true;
    }
    return false;
  }
  function wheel(event) {
    if (event.ctrlKey) return;  // pinch zoom
    const scale = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? stage.clientHeight : 1;
    const horizontal = Math.abs(event.deltaX) > Math.abs(event.deltaY);
    const delta = (horizontal ? event.deltaX : event.deltaY) * scale;
    const now = performance.now(), gap = now - lastWheel, size = Math.abs(delta);
    lastWheel = now;
    // momentum only slows down: a pause, or a swipe that speeds up again, starts a new gesture
    const fresh = gap > 220 || (now - lockedAt > 450 && size > 20 && size > lastSize * 1.8);
    lastSize = size;
    if (locked === 'turned' && !fresh) { event.preventDefault(); return; }  // the rest of a gesture that turned a page
    if (scrollsInside(event.target, horizontal ? delta : 0, horizontal ? 0 : delta)) {
      locked = 'scrolled'; lockedAt = now; pull = 0;  // this gesture scrolls the slide; it doesn't turn it
      return;
    }
    event.preventDefault();
    if (locked && !fresh) return;
    locked = false;
    lastSize = size;
    pull += delta;
    clearTimeout(wheelTimer);
    if (Math.abs(pull) >= WHEEL_TURN) {
      const direction = Math.sign(pull);
      pull = 0; locked = 'turned'; lockedAt = now;
      goTo(index + direction);
      if (index + direction < 0 || index + direction > last) settle(index);  // at either end: just spring back
      return;
    }
    lean((pull / WHEEL_TURN) * 0.06);
    wheelTimer = setTimeout(() => { pull = 0; settle(index); }, 180);  // let go before the threshold: spring back
  }

  // Touch: the strip follows the finger (up/down or left/right). A flick or a fifth of the way commits one page.
  let touch = null;
  function touchStart(event) {
    if (event.touches.length !== 1) { touch = null; return; }
    const point = event.touches[0];
    touch = {x: point.clientX, y: point.clientY, time: performance.now(), axis: null, target: event.target, last: 0};
  }
  function touchMove(event) {
    if (!touch) return;
    const point = event.touches[0];
    const dx = touch.x - point.clientX, dy = touch.y - point.clientY;
    if (!touch.axis) {
      if (Math.hypot(dx, dy) < 8) return;
      touch.axis = Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
      if (scrollsInside(touch.target, touch.axis === 'x' ? dx : 0, touch.axis === 'y' ? dy : 0)) { touch = null; return; }
    }
    event.preventDefault();
    const distance = touch.axis === 'x' ? dx : dy, size = touch.axis === 'x' ? stage.clientWidth : stage.clientHeight;
    touch.last = distance;
    lean(Math.max(-1, Math.min(1, distance / size)));
  }
  function touchEnd() {
    if (!touch || !touch.axis) { touch = null; return; }
    const size = touch.axis === 'x' ? stage.clientWidth : stage.clientHeight;
    const speed = touch.last / Math.max(1, performance.now() - touch.time);  // px per ms
    const direction = Math.abs(touch.last) / size > 0.2 || Math.abs(speed) > 0.45 ? Math.sign(touch.last) : 0;
    touch = null;
    goTo(index + direction);
  }

  function click(event) {
    const dot = event.target.closest('[data-pitch-slide]');
    if (dot) goTo(Number(dot.dataset.pitchSlide));
    else if (event.target.closest('[data-pitch-back]')) goTo(index-1);
    else if (event.target.closest('[data-pitch-next]')) goTo(index+1);
  }
  function keys(event) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.target.closest('input,select,textarea,dialog,a,button,[contenteditable=true]')) return;
    const direction = {ArrowRight:1, ArrowDown:1, PageDown:1, ' ':1, ArrowLeft:-1, ArrowUp:-1, PageUp:-1}[event.key];
    if (direction !== undefined) { event.preventDefault(); goTo(index + direction); }
    else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); goTo(event.key === 'Home' ? 0 : last); }
  }
  const resize = new ResizeObserver(measure);
  root.addEventListener('click', click);
  stage.addEventListener('wheel', wheel, {passive:false});
  stage.addEventListener('touchstart', touchStart, {passive:true});
  stage.addEventListener('touchmove', touchMove, {passive:false});
  stage.addEventListener('touchend', touchEnd);
  stage.addEventListener('touchcancel', touchEnd);
  window.addEventListener('keydown', keys);
  resize.observe(stage); resize.observe(header);
  position = goal = rememberedSlide;  // back on Home: the slide you left, without sliding there again
  select(rememberedSlide); measure();
  return () => {
    clearTimeout(wheelTimer); cancelAnimationFrame(frame); resize.disconnect();
    root.removeEventListener('click', click);
    window.removeEventListener('keydown', keys);
  };
}

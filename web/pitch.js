// Home-page pitch: a strip of slides, one page per scroll, swipe or key, moved by a spring.
// Voice, dashboard and the AI backend stay independent of this presentation.
const chapters = ['Meet Kiro', 'The problem', 'At the counter', 'The demo', 'How it works', 'Speed', 'Dependencies'];
const taglines = [
  {lang:'hi', text:'बोलिए, हिसाब हो जाएगा।'},
  {lang:'kn', text:'ಮಾತನಾಡಿ, ಲೆಕ್ಕ ಆಗುತ್ತದೆ.'},
  {lang:'bn', text:'বলুন, হিসাব হয়ে যাবে।'},
];
let rememberedSlide = 0;
// The recorded demo on YouTube: paste its link here. Until then the button says the video is coming.
const DEMO_VIDEO_URL = '';

function slides() {
  return [
    `<section class="pitch-slide pitch-problem" aria-labelledby="pitch-problem-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">The problem</p>
        <h2 id="pitch-problem-title">Millions of shops.<br>Too much left to memory.</h2>
        <div class="pitch-stats">
          <article><strong class="pitch-stat-range">13–14<span>M</span></strong><p>estimated kirana stores across India. A huge neighbourhood economy, built around the counter.</p><a href="https://redseer.com/digests/rethinking-fmcg-market-in-indias-hybrid-retail-economy/" target="_blank" rel="noopener">Redseer · March 2026 estimate</a></article>
          <article><strong class="pitch-stat-range">85–90<span>%</span></strong><p>of mass grocery retail is still driven by traditional trade. Small shops remain central to everyday buying.</p><a href="https://redseer.com/digests/rethinking-fmcg-market-in-indias-hybrid-retail-economy/" target="_blank" rel="noopener">Redseer · March 2026 analysis</a></article>
          <article><strong>57<span>%</span></strong><p>of urban internet users prefer regional-language content. Digital tools should speak their language.</p><a href="https://2025.indiadigitalsummit.in/wp-content/uploads/2025/01/Led-by-Surge-in-Indic-Language-Adoption.pdf" target="_blank" rel="noopener">IAMAI–Kantar · 2024 data, published Jan 2025</a></article>
        </div>
        <p class="pitch-footnote">Source dates and populations are shown. The language statistic is about urban internet users, not a survey of kirana owners.</p>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-counter" aria-labelledby="pitch-counter-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Who has it, where and how often</p>
        <h2 id="pitch-counter-title">At the counter.<br>Dozens of times a day.</h2>
        <div class="pitch-counter-grid"><div class="pitch-context">
          <div><h3>Who</h3><p>Kirana owners and their helpers.</p></div>
          <div><h3>Where</h3><p>Small towns. City neighbourhoods. A busy shop counter.</p></div>
          <div><h3>How often</h3><p>Every sale, every delivery, every customer buying on credit.</p></div>
          <p class="pitch-counter-line">The queue won’t wait for bookkeeping.</p>
        </div><div class="pitch-consequences">
          <article><span class="pitch-card-label">The missed sale</span><h3>“I’ll write it down later.”</h3><p>Another customer arrives. The sale is forgotten. The day’s accounts stop adding up.</p></article>
          <article><span class="pitch-card-label">The missing record</span><h3>Udhaar becomes an argument.</h3><p>Who paid? How much is left? A memory or a missing notebook entry isn’t enough.</p></article>
        </div></div>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-demo" aria-labelledby="pitch-demo-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Meet Kiro · Live demo</p>
        <h2 id="pitch-demo-title">Just say what happened. Kiro keeps the books.</h2>
        <div class="pitch-demo-grid"><div class="pitch-demo-copy">
          <p class="pitch-lead">Sales, stock and customer accounts, handled by voice while you serve the next customer.</p>
          <div class="pitch-capabilities"><p><b>Sales &amp; stock</b><span>Record sales, deliveries and restock queries.</span></p><p><b>Udhaar &amp; payments</b><span>Track credit, repayments and live balances.</span></p><p><b>Shop memory</b><span>Keep shop facts and unresolved questions.</span></p></div>
          <div class="pitch-demo-actions">${DEMO_VIDEO_URL
            ? `<a class="button dark" href="${DEMO_VIDEO_URL}" target="_blank" rel="noopener">▶ Watch the recorded demo</a>`
            : '<span class="button dark" aria-disabled="true" title="Add the YouTube link in web/pitch.js">▶ Recorded demo · link coming</span>'}<a class="button ghost" href="#voice">Try it live</a></div>
          <p class="pitch-footnote">The recording walks through the developer console, step by step. Try it live runs on this same backend.</p>
        </div><div class="pitch-conversation" aria-label="Illustrative Kiro conversation, not a saved entry">
          <div class="pitch-demo-meta"><span class="pitch-live-mark"></span> A CONVERSATION AT THE COUNTER <small>Illustrative</small></div>
          <div class="pitch-chat you"><span>Shopkeeper</span><p lang="hi">“Kiro, do Maggi cash beche.”</p></div>
          <div class="pitch-chat kiro"><span>Kiro</span><p lang="hi">“दो मैगी, 30 रुपये नकद में लिख दिए।”</p></div>
          <div class="pitch-receipt"><div><span>Maggi × 2</span><b>₹30</b></div><div><span>Payment</span><b>Cash · no customer name needed</b></div><div><span>Stock</span><b>Updated with the sale</b></div></div>
          <div class="pitch-mixed"><span>YOUR WORDS, YOUR WAY</span><p><span lang="hi">हिन्दी</span> + English + <span lang="kn">ಕನ್ನಡ</span> + <span lang="bn">বাংলা</span></p></div>
        </div></div>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-safety" aria-labelledby="pitch-safety-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">How it works · Only the right things reach the books</p>
        <h2 id="pitch-safety-title">From your words to the books, checked.</h2>
        <ol class="pitch-gates">
          <li><span class="pitch-gate-number">1</span><h3>Was it meant for Kiro?</h3><p>The owner’s voice is isolated and checked. Talk to a customer gets silence, not an entry; off-topic questions get a fixed reply with no model.</p><small>VoxLock · CAM++ · wake word · listening window</small></li>
          <li><span class="pitch-gate-number">2</span><h3>Understand the words</h3><p>Mixed-language speech becomes text. Prism routes it to specialists that hold only their own tools: reports can’t write, memory can’t touch the ledger.</p><small>Saaras v4 · Prism · Sarvam 105B</small></li>
          <li><span class="pitch-gate-number">3</span><h3>Does it add up?</h3><p>Python checks every write: amounts in paise, payments that cover the bill, amounts quoted from the owner’s words, known customers and items.</p><small>Validation before any write</small></li>
          <li><span class="pitch-gate-number">4</span><h3>Did the owner agree?</h3><p>Big amounts, large quantities, split payments, discounts and new customers are read back. They save only after a “haan”, within 10 minutes.</p><small>Read-back · confirm · expire</small></li>
          <li class="pitch-gate-result"><span class="pitch-gate-number">5</span><h3>Speak &amp; show</h3><p>Kiro replies aloud. The dashboard reflects saved sales, stock and customer balances.</p><small>Bulbul v4-flash · SQLite</small></li>
        </ol>
        <div class="pitch-safety-strip">
          <p><b>All or nothing.</b><span>One bill is one SQLite transaction.</span></p>
          <p><b>Never twice.</b><span>A retried request can’t save again.</span></p>
          <p><b>Undo.</b><span>The last automatic save, within 2 minutes.</span></p>
          <p><b>No invented numbers.</b><span>A reply claiming a save it didn’t make, or a translation that changes a number, is replaced.</span></p>
        </div>
        <p class="pitch-footnote">The checks catch wrong or missing details; they can’t make speech recognition perfect. That’s why anything risky is read back before it saves.</p>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-speed" aria-labelledby="pitch-speed-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Speed · Measured on real turns</p>
        <h2 id="pitch-speed-title">Kiro answers about <em>1.4 s</em> after you stop talking.</h2>
        <div class="pitch-timeline" aria-label="1.4 seconds: 0.9 seconds of waiting to be sure you've finished, then 0.5 seconds of work">
          <div class="pitch-timeline-bar"><div class="pitch-timeline-wait" style="--share:64%"><b>0.9 s · Making sure you’ve finished</b><span>A deliberate pause, so Kiro doesn’t cut you off mid-sentence.</span></div><div class="pitch-timeline-answer" style="--share:36%"><b>0.5 s · The work</b><span>Understand, decide, start speaking.</span></div></div>
        </div>
        <div class="pitch-speed-facts">
          <article><strong>130<span>ms</span></strong><p>to pick the right specialist: one Prism call for every request.</p></article>
          <article><strong>93<span>ms</span></strong><p>for the voice to start: replies stream as they’re written.</p></article>
          <article><strong>6<span>ms</span></strong><p>to confirm or undo: “हाँ”, “नहीं”, “लास्ट एंट्री हटा दो” need no model.</p></article>
        </div>
        <div class="pitch-models"><p class="pitch-card-label">Small models, on the shop’s own CPU · time per 100 ms of audio</p>
          <div><b>3.7 ms</b><span>GTCRN noise cleanup</span></div><div><b>42 ms</b><span>VoxLock owner voice</span></div><div><b>0.3 ms</b><span>Silero speech detection</span></div><div><b>80 ms</b><span>Turn model, per decision</span></div><div><b>18 ms</b><span>CAM++ owner check, per clip</span></div>
        </div>
      </div>
    </section>`,
    `<section class="pitch-slide pitch-dependencies" aria-labelledby="pitch-dependencies-title">
      <div class="pitch-slide-body"><p class="pitch-kicker">Current MVP stack · Alternative paths</p>
        <h2 id="pitch-dependencies-title">Sarvam helped us ship. The provider choices can evolve.</h2>
        <p class="pitch-provider-note">The MVP uses Sarvam for convenience. Our ledger checks, tools and shop records stay in Kiro.</p>
        <div class="pitch-dependency-scroll"><table class="pitch-dependency-table"><thead><tr><th>Layer</th><th>Running today</th><th>Alternatives to evaluate</th><th>What we preserve</th></tr></thead><tbody>
          <tr><th scope="row">Routing</th><td>Sarvam Prism</td><td><a href="https://www.jev-llm.com/use-cases/category/llm-routing/" target="_blank" rel="noopener">Jev</a> or a local intent classifier.</td><td>Route to the right specialist, with scoped tools.</td></tr>
          <tr><th scope="row">LLM</th><td>sarvam-105b-conversations</td><td>Groq-hosted open models; other tool-capable APIs or self-hosted LLMs.</td><td>Python validates writes. Balances come from the ledger.</td></tr>
          <tr><th scope="row">Speech to text</th><td>Sarvam saaras:v4 · codemix</td><td><a href="https://huggingface.co/openai/whisper-large-v3" target="_blank" rel="noopener">Whisper via Groq / self-hosting</a>; <a href="https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support" target="_blank" rel="noopener">Azure Speech</a>.</td><td>Test mixed languages, accents and numbers before switching.</td></tr>
          <tr><th scope="row">Text to speech</th><td>Sarvam bulbul:v4-flash</td><td><a href="https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd" target="_blank" rel="noopener">Google Chirp 3 HD</a>; <a href="https://learn.microsoft.com/en-us/azure/ai-services/speech-service/language-support" target="_blank" rel="noopener">Azure Speech</a>.</td><td>Natural multilingual replies, with streaming and latency checks.</td></tr>
        </tbody></table></div>
        <div class="pitch-next"><div class="pitch-next-head"><p class="pitch-card-label">What’s next</p><a class="button dark small" href="#voice">Back to the live demo</a></div>
          <ol>
            <li><b>Answer during the pause.</b><span>Start understanding the sentence during the 0.9 s wait. If you don’t continue, the reply comes about half a second sooner. Nothing saves until the turn really ends.</span></li>
            <li><b>Stronger guardrails.</b><span>Catch more talk meant for customers (9 of 14 go silent in our test today) and double-check spoken amounts before the read-back.</span></li>
            <li><b>Longer compound requests.</b><span>Four or five instructions at once can get mixed up today. Split them into separate tasks first, then handle each one.</span></li>
          </ol>
        </div>
      </div>
    </section>`,
  ];
}

export function mountPitch(main) {
  const hero = main.querySelector('.hero');
  const languages = main.querySelector('.language-strip');
  const opening = document.createElement('section');
  opening.className = 'pitch-slide pitch-opening';
  opening.setAttribute('aria-label', 'Kiro overview');
  const openingBody = document.createElement('div');
  openingBody.className = 'pitch-slide-body';
  openingBody.append(hero, languages);
  opening.append(openingBody);
  main.innerHTML = `<div class="pitch-scroll" style="--pitch-count:${chapters.length}"><div class="pitch-stage"><div class="pitch-track"></div><footer class="pitch-controls"><div class="pitch-caption"><span class="pitch-position" aria-live="polite">01 / 06</span><span class="pitch-chapter">Meet Kiro</span></div><nav class="pitch-dots" aria-label="Pitch slides">${chapters.map((chapter,index) => `<button type="button" data-pitch-slide="${index}" aria-label="${chapter}" aria-current="${index===0?'step':'false'}"><span></span></button>`).join('')}</nav><div class="pitch-buttons"><span class="pitch-scroll-hint">Scroll to explore</span><button type="button" data-pitch-back>Back</button><button type="button" data-pitch-next>Next</button></div></footer></div></div>`;
  const root = main.querySelector('.pitch-scroll');
  const stage = root.querySelector('.pitch-stage');
  const track = root.querySelector('.pitch-track');
  track.append(opening);
  track.insertAdjacentHTML('beforeend', slides().join(''));
  const panels = [...track.children];
  const last = chapters.length - 1;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const header = document.querySelector('.site-header');
  let index = -1, disposed = false, timer, width = 0;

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
  const target = hero.querySelector('.hero-hindi');
  target.classList.add('pitch-typewriter');
  target.setAttribute('aria-label', 'Speak, and the accounts are taken care of. Hindi, Kannada and Bangla.');
  target.innerHTML = '<span data-typewriter aria-hidden="true"></span><span class="pitch-caret" aria-hidden="true"></span>';
  const text = target.querySelector('[data-typewriter]');
  const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined,{granularity:'grapheme'}) : null;
  let language = 0, length = 0, deleting = false;
  function type() {
    if (disposed || document.hidden) return;
    const phrase = taglines[language];
    const letters = segmenter ? [...segmenter.segment(phrase.text)].map(part=>part.segment) : Array.from(phrase.text);
    target.lang = phrase.lang;
    if (reduced.matches) { text.textContent = phrase.text; return; }
    length += deleting ? -1 : 1;
    text.textContent = letters.slice(0,length).join('');
    let delay = deleting ? 45 : 90;
    if (!deleting && length >= letters.length) { deleting = true; delay = 2200; }
    else if (deleting && length <= 0) { deleting = false; language = (language+1)%taglines.length; delay = 350; }
    timer = setTimeout(type, delay);
  }
  function visibility() { clearTimeout(timer); if (!document.hidden) type(); }
  function motion() { clearTimeout(timer); type(); }
  const resize = new ResizeObserver(measure);
  root.addEventListener('click', click);
  stage.addEventListener('wheel', wheel, {passive:false});
  stage.addEventListener('touchstart', touchStart, {passive:true});
  stage.addEventListener('touchmove', touchMove, {passive:false});
  stage.addEventListener('touchend', touchEnd);
  stage.addEventListener('touchcancel', touchEnd);
  window.addEventListener('keydown', keys);
  document.addEventListener('visibilitychange', visibility);
  reduced.addEventListener('change', motion);
  resize.observe(stage); resize.observe(header);
  position = goal = rememberedSlide;  // back on Home: the slide you left, without sliding there again
  select(rememberedSlide); measure(); type();
  return () => {
    disposed = true; clearTimeout(timer); clearTimeout(wheelTimer); cancelAnimationFrame(frame); resize.disconnect();
    root.removeEventListener('click', click);
    window.removeEventListener('keydown', keys);
    document.removeEventListener('visibilitychange', visibility); reduced.removeEventListener('change', motion);
  };
}

"""Generates docs/kiro-hld.svg (hand-laid-out HLD). Render to PNG with headless Chrome."""

from html import escape
from pathlib import Path

W, H = 1700, 1600
STYLE = {
    "client": ("#E6F6F3", "#0F766E", "#083B36"),
    "api": ("#EEF0FF", "#4F46E5", "#1E1B4B"),
    "dlg": ("#FFF4E8", "#C2410C", "#431407"),
    "graph": ("#FBEFFD", "#A21CAF", "#4A044E"),
    "data": ("#EEF2F6", "#334155", "#0F172A"),
    "ext": ("#FEF9E3", "#A16207", "#422006"),
}
out: list[str] = []


def lane(x, y, w, h, label, fill, stroke, dash=False, right=False):
    d = ' stroke-dasharray="6 5"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{fill}" stroke="{stroke}" stroke-width="1.5"{d}/>')
    lx, anchor = (x + w - 16, "end") if right else (x + 16, "start")
    out.append(f'<text x="{lx}" y="{y + 24}" class="lane" fill="{stroke}" style="text-anchor:{anchor}">{escape(label)}</text>')


def box(x, y, w, h, title, lines=(), kind="api", dash=False):
    fill, stroke, ink = STYLE[kind]
    d = ' stroke-dasharray="7 5"' if dash or kind == "ext" else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="1.8"{d}/>')
    n = 1 + len(lines)
    top = y + h / 2 - (n - 1) * 8.5
    out.append(f'<text x="{x + w / 2}" y="{top + 5}" class="t" fill="{ink}">{escape(title)}</text>')
    for i, line in enumerate(lines):
        out.append(f'<text x="{x + w / 2}" y="{top + 5 + 17 * (i + 1)}" class="s" fill="{ink}">{escape(line)}</text>')


def cylinder(x, y, w, h, lines):
    fill, stroke, ink = STYLE["data"]
    ry = 14
    out.append(f'<path d="M{x},{y + ry} v{h - 2 * ry} a{w / 2},{ry} 0 0 0 {w},0 v{-(h - 2 * ry)}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>')
    out.append(f'<ellipse cx="{x + w / 2}" cy="{y + ry}" rx="{w / 2}" ry="{ry}" fill="#E2E8F0" stroke="{stroke}" stroke-width="1.8"/>')
    for i, line in enumerate(lines):
        cls = "t" if i == 0 else "s"
        out.append(f'<text x="{x + w / 2}" y="{y + 52 + 18 * i}" class="{cls}" fill="{ink}">{escape(line)}</text>')


def arrow(points, label=None, at=None, dotted=False, color="#475569"):
    d = " ".join(f"{'M' if i == 0 else 'L'}{px},{py}" for i, (px, py) in enumerate(points))
    dash = ' stroke-dasharray="5 5"' if dotted else ""
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2"{dash} marker-end="url(#arr)"/>')
    if label:
        lx, ly = at or points[len(points) // 2]
        wpx = 7.1 * len(label) + 14
        out.append(f'<rect x="{lx - wpx / 2}" y="{ly - 12}" width="{wpx}" height="20" rx="10" fill="#FFFFFF" stroke="#CBD5E1"/>')
        out.append(f'<text x="{lx}" y="{ly + 3}" class="lbl">{escape(label)}</text>')


# ------------------------------------------------------------------ title
out.append('<text x="40" y="50" class="h1">Kiro — high-level design</text>')
out.append('<text x="40" y="76" class="sub">Voice-first bookkeeping for one kirana shop · one turn from the counter to the ledger and back</text>')

# ------------------------------------------------------------------ lane A: browser
lane(30, 98, 1640, 214, "BROWSER APP · React, mobile, at the counter", "#F3FBF9", "#0F766E")
box(50, 134, 240, 66, "🎙  Mic capture", ["echo cancel · noise suppress"], "client")
box(320, 134, 240, 66, "VAD + 400 ms pre-roll", ["stricter when the shop is noisy"], "client")
box(590, 134, 240, 66, "Voiceprint", ["shopkeeper vs other voices"], "client")
box(860, 134, 300, 66, "16 kHz WAV turn + meta", ["trigger · SNR · speaker tag"], "client")
box(50, 226, 240, 66, "Browser speech-to-text", ["fallback when no Wispr key"], "client")
box(320, 226, 240, 66, "Type box · Keypad", ["keypad after 2 failed tries"], "client")
box(590, 226, 240, 66, "Offline queue", ["IndexedDB → replay on reconnect"], "client")
box(860, 226, 300, 66, "Wake 'Kiro' · tap · hold-to-talk", ["Command / Counter mode toggle"], "client")
box(1220, 134, 430, 66, "🔊  Playback · beep / chime", ["barge-in only if the owner speaks ≥ 500 ms"], "client")
box(1220, 226, 430, 66, "Home · Stock · Bikri · Khata · Restock", ["read-back card · 4 s countdown · Check karo tray"], "client")
arrow([(290, 167), (320, 167)])
arrow([(560, 167), (590, 167)])
arrow([(830, 167), (860, 167)])

# ------------------------------------------------------------------ lane B: backend
lane(30, 340, 1640, 1012, "FASTAPI BACKEND · Python", "#FAFAFF", "#4F46E5")
box(50, 378, 520, 64, "Gateway: shop token · rate limit · input bounds", ["POST /turn/audio · /turn/text · /card · /question"], "api")
box(640, 378, 520, 64, "Wispr Flow speech-to-text", ["shop language · names as dictionary · recent turns"], "ext")
arrow([(305, 312), (305, 378)], "audio turn or text · Bearer token", at=(470, 326))
arrow([(570, 410), (640, 410)], "audio", at=(605, 410))

lane(40, 468, 1140, 404, "DIALOGUE MANAGER · one session per shop", "#FFFAF4", "#C2410C", right=True)
box(60, 508, 260, 84, "Quality gate", ["silence · no words · filler", "self-echo  →  confidence"], "dlg")
box(345, 508, 260, 84, "End-of-turn model", ["'do Parle-G aur…'", "→ keep listening up to 2 s"], "dlg")
box(630, 508, 250, 84, "Wake word + speaker gate", ["Command mode ignores", "other voices"], "dlg")
box(905, 508, 260, 84, "Normaliser + entity match", ["bees · dhai · paav · darjan", "aliases · sound-alikes"], "dlg")
arrow([(190, 442), (190, 508)], "text", at=(150, 470))
arrow([(900, 442), (900, 456), (240, 456), (240, 508)])
arrow([(320, 550), (345, 550)])
arrow([(605, 550), (630, 550)])
arrow([(880, 550), (905, 550)])
box(905, 630, 260, 62, "Route by state", ["mode · pending card · question"], "dlg")
arrow([(1035, 592), (1035, 630)])
box(60, 636, 410, 118, "Counter tracker  (Counter mode)", ["logs only on shopkeeper price / hand-over",
    "at the final price after haggling", "high → save + chime · medium → tray", "customer / TV speech never logs"], "dlg")
box(490, 636, 360, 118, "Pending read-back card", ["haan or 4 s silence → save", "nahi → cancel · 'nahi, pandrah' → edit",
    "risky card needs an explicit haan", "confirmed → ToolBus"], "dlg")
arrow([(905, 661), (850, 661)], "card", at=(877, 640))
arrow([(990, 692), (990, 800), (265, 800), (265, 754)], "Counter mode", at=(630, 800))
arrow([(1080, 692), (1080, 846), (225, 846), (225, 934)], "new turn / answer to a question", at=(650, 846))

lane(40, 892, 1140, 330, "LANGGRAPH · Jev routes each turn to one specialist", "#FEF8FF", "#A21CAF", right=True)
box(60, 934, 330, 92, "Jev intent router", ["Naive Bayes on delexicalised text", "+ rules · pending question ⇒ answer"], "graph")
box(60, 1104, 330, 86, "Claude fallback (unclear turns)", ["structured parse only · no tools", "re-checked by the entity matcher"], "ext")
arrow([(200, 1026), (200, 1104)], "low confidence", at=(200, 1066), dotted=True)
arrow([(250, 1104), (250, 1026)], dotted=True)
out.append('<rect x="430" y="922" width="740" height="152" rx="12" fill="none" stroke="#A21CAF" stroke-dasharray="4 4"/>')
specs = [("Inventory", "stock in · stock queries"), ("Sales", "sales · payments · udhaar Qs"), ("Correction", "amend · undo · 'Kaunsa?'"),
         ("Restock", "live low-stock list"), ("Summary", "morning briefing"), ("Control", "sun mat · suno · rehne do")]
for i, (t, s) in enumerate(specs):
    box(445 + (i % 3) * 242, 934 + (i // 3) * 68, 228, 58, t, [s], "graph")
arrow([(390, 980), (430, 980)])
box(445, 1104, 712, 86, "Slot filling + risk checks", ["one question at a time (no answer in 8 s → Check karo) · unknown item → 'naya hai, jod doon?'",
    "confusable number · total > ₹2,000 · odd price  ⇒  big digits + explicit haan  →  read-back card"], "graph")
arrow([(800, 1074), (800, 1104)])

box(50, 1252, 520, 72, "ToolBus — the agents' only path to data", ["per-agent allowlist · strict validation · audit log"], "api")
box(640, 1252, 300, 72, "MCP server (stdio)", ["same tools · read-only by default"], "api")
arrow([(500, 1190), (500, 1252)], "tool calls", at=(500, 1222))
arrow([(640, 1288), (570, 1288)])

lane(1200, 468, 450, 754, "RESPONSE PATH", "#F7F8FF", "#4F46E5", right=True)
box(1220, 512, 410, 86, "Spoken reply < 12 words", ["Hinglish · Hindi · English · Tamil · Bengali", "+ card / question / sound"], "api")
box(1220, 640, 410, 72, "Sarvam TTS (Indian voice) · cached", ["or the browser voice when no key"], "ext")
box(1220, 756, 410, 72, "TurnResponse + live snapshot", ["tiles · activity · tray · pending cards"], "api")
arrow([(1170, 1000), (1190, 1000), (1190, 555), (1220, 555)])
arrow([(1425, 598), (1425, 640)])
arrow([(1630, 676), (1660, 676), (1660, 167), (1650, 167)], "speak", at=(1660, 420))
arrow([(1220, 792), (1208, 792), (1208, 259), (1220, 259)])
box(1220, 1252, 410, 72, "SSE broadcaster", ["pushes state after every ledger write"], "api")
arrow([(1630, 1288), (1645, 1288), (1645, 292)], dotted=True)

# ------------------------------------------------------------------ lane C: data
lane(30, 1380, 1640, 186, "DATA · SQLite in dev · Supabase Postgres in production", "#F8FAFC", "#334155")
box(50, 1420, 480, 116, "Ledger · append-only entries", ["a correction inserts a new entry (amends_entry_id)", "the original is marked superseded / voided",
    "stock & udhaar are derived, never stored"], "data")
cylinder(590, 1412, 300, 134, ["Postgres / SQLite", "RLS · append-only triggers", "views: product_stock,", "customer_udhaar"])
box(950, 1420, 330, 54, "utterances", ["transcript + confidence · never audio"], "data")
box(950, 1488, 330, 54, "check_items · 'Check karo' tray", ["unanswered · offline · unsure"], "data")
box(1320, 1420, 330, 54, "audit_log", ["every tool write and every denial"], "data")
box(1320, 1488, 330, 54, "shops · products · customers", ["aliases for sound-alike matching"], "data")
arrow([(470, 1324), (470, 1420)])
arrow([(530, 1478), (590, 1478)])
out.append('<text x="40" y="1594" class="foot">Dashed yellow = external service (optional, needs an API key). With no keys: browser speech-to-text, browser voice, no LLM fallback, SQLite.</text>')

svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H + 10}" viewBox="0 0 {W} {H + 10}">
<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
<path d="M0,0 L10,5 L0,10 z" fill="#475569"/></marker>
<style>
text{{font-family:-apple-system,"Segoe UI",Inter,Helvetica,Arial,sans-serif;text-anchor:middle}}
.h1{{font-size:30px;font-weight:800;fill:#0F172A;text-anchor:start}}
.sub{{font-size:16px;fill:#475569;text-anchor:start}}
.lane{{font-size:13px;font-weight:800;letter-spacing:.08em;text-anchor:start}}
.t{{font-size:15px;font-weight:700}}
.s{{font-size:12.5px;opacity:.9}}
.lbl{{font-size:12px;font-weight:600;fill:#334155}}
.foot{{font-size:13px;fill:#64748B;text-anchor:start}}
</style></defs>
<rect width="100%" height="100%" fill="#FFFFFF"/>
{chr(10).join(out)}
</svg>'''
Path(__file__).with_name("kiro-hld.svg").write_text(svg)
print("wrote kiro-hld.svg")

"""Draws docs/assets/architecture-{light,dark}.svg, the architecture diagram in the README. Owner: D (T0MYYY).

Run: python docs/assets/make_architecture.py   (standard library only; edit LAYOUT below and re-run)
"""
from __future__ import annotations

from html import escape
from pathlib import Path

W, H = 1240, 620
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

THEMES = {
    "light": dict(bg="#ffffff", node="#ffffff", node_line="#d0d7de", text="#1f2328", sub="#59636e", arrow="#8c959f",
                  label="#59636e", D=("#eef5ff", "#b6d4fb"), C=("#ecfbf3", "#a3e4c4"), B=("#fff6ea", "#f4cd96"),
                  A=("#eaf6fc", "#a3d6ef"), E=("#fdf0f0", "#f0bbb7"), guard="#d4a72c", loop="#1f883d"),
    "dark": dict(bg="#0d1117", node="#161b22", node_line="#30363d", text="#e6edf3", sub="#9198a1", arrow="#6e7681",
                 label="#9198a1", D=("#0f1d33", "#2d4f80"), C=("#0d2419", "#24603f"), B=("#2a1d0b", "#7a5720"),
                 A=("#0b2230", "#25607d"), E=("#2a1416", "#7a3a3a"), guard="#d29922", loop="#3fb950"),
}


class Svg:
    def __init__(self, t: dict):
        self.t, self.out = t, []

    def rect(self, x, y, w, h, fill, stroke, rx=12, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                        f'stroke="{stroke}" stroke-width="1.2"{d}/>')

    def text(self, x, y, s, size=13, weight=400, fill=None, anchor="start", spacing=0):
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        self.out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill or self.t["text"]}"'
                        f' text-anchor="{anchor}"{ls}>{escape(s)}</text>')

    def path(self, pts, dashed=False, both=False, color=None):
        d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
        c = color or self.t["arrow"]
        marks = ' marker-end="url(#arrow)"' + (' marker-start="url(#arrow)"' if both else "")
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self.out.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="1.6"{dash}{marks}/>')

    def panel(self, x, y, w, h, owner, title):
        fill, line = self.t[owner]
        self.rect(x, y, w, h, fill, line, rx=16)
        self.text(x + 16, y + 26, title.upper(), size=11.5, weight=700, fill=self.t["sub"], spacing=0.8)

    def node(self, x, y, w, h, title, subs=(), rx=10, accent=None):
        self.rect(x, y, w, h, self.t["node"], self.t["node_line"], rx=rx)
        if accent:
            self.out.append(f'<rect x="{x}" y="{y + 8}" width="3" height="{h - 16}" rx="1.5" fill="{accent}"/>')
        lines = 1 + len(subs)
        top = y + h / 2 - (lines - 1) * 8 + 5
        self.text(x + w / 2, top, title, size=14, weight=600, anchor="middle")
        for i, s in enumerate(subs):
            self.text(x + w / 2, top + 18 * (i + 1), s, size=11.5, fill=self.t["sub"], anchor="middle")

    def label(self, x, y, s, anchor="middle"):
        self.out.append(f'<text x="{x}" y="{y}" font-size="11" fill="{self.t["label"]}" text-anchor="{anchor}" '
                        f'stroke="{self.t["bg"]}" stroke-width="4" stroke-linejoin="round" paint-order="stroke">'
                        f'{escape(s)}</text>')

    def render(self) -> str:
        t = self.t
        defs = (f'<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{t["arrow"]}"/></marker></defs>')
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
                f'font-family="{FONT}">{defs}<rect width="{W}" height="{H}" fill="{t["bg"]}"/>'
                + "".join(self.out) + "</svg>\n")


STEPS = [  # (name, detail, is_check)
    ("Input guard", "blocks unsafe requests", True),
    ("Router", "intent · budget · age · materials", False),
    ("Planner", "the LLM chooses the tools", False),
    ("Retriever", "calls the MCP tools", False),
    ("Reconciler", "catalog vs live price", False),
    ("Answerer", "cited answer + spoken summary", False),
    ("Critic", "checks prices and citations", True),
    ("Output guard", "blocks unsupported claims", True),
]


def draw(theme: str) -> str:
    s = Svg(THEMES[theme])
    t = s.t

    # shopper
    s.rect(24, 285, 132, 66, t["node"], t["node_line"], rx=33)
    s.text(90, 314, "Shopper", size=15, weight=600, anchor="middle")
    s.text(90, 333, "voice or text", size=11.5, fill=t["sub"], anchor="middle")

    # D · voice and chat UI
    s.panel(196, 60, 236, 466, "D", "Voice & chat UI · D")
    s.node(214, 104, 200, 74, "Speech to text", ["ElevenLabs Scribe v3"])
    s.node(214, 262, 200, 96, "Chat UI", ["product cards · comparison", "table · citations · steps"])
    s.node(214, 428, 200, 74, "Text to speech", ["ElevenLabs Flash · ≤ 15 s"])

    # C · agent
    s.panel(478, 60, 290, 466, "C", "LangGraph agent · C")
    y0, h, gap = 98, 42, 9
    ys = [y0 + i * (h + gap) for i in range(len(STEPS))]
    for (name, detail, check), y in zip(STEPS, ys):
        s.rect(496, y, 254, h, t["node"], t["node_line"], rx=9)
        if check:
            s.out.append(f'<rect x="496" y="{y + 7}" width="3" height="{h - 14}" rx="1.5" fill="{t["guard"]}"/>')
        s.text(512, y + 18, name, size=13.5, weight=600)
        s.text(512, y + 34, detail, size=11, fill=t["sub"])
    for y in ys[:-1]:
        s.path([(623, y + h), (623, y + h + gap)])
    # critic -> answerer (revise once)
    ya, yc = ys[5] + h / 2, ys[6] + h / 2
    s.path([(750, yc), (760, yc), (760, ya), (752, ya)], color=t["loop"])
    s.text(764, (ya + yc) / 2 + 4, "revise once", size=10.5, fill=t["loop"])

    # B · MCP server
    s.panel(840, 186, 196, 244, "B", "MCP server · B")
    s.node(858, 230, 160, 60, "rag.search", ["private catalog"])
    s.node(858, 330, 160, 60, "web.search", ["cache · rate limit"])

    # A · catalog and the web
    fill, line = t["A"]
    cx, cy, cw = 1070, 204, 150
    s.out.append(f'<path d="M {cx} {cy + 14} a {cw / 2} 14 0 0 1 {cw} 0 v 92 a {cw / 2} 14 0 0 1 -{cw} 0 z" '
                 f'fill="{fill}" stroke="{line}" stroke-width="1.2"/>')
    s.out.append(f'<ellipse cx="{cx + cw / 2}" cy="{cy + 14}" rx="{cw / 2}" ry="14" fill="none" stroke="{line}" '
                 'stroke-width="1.2"/>')
    s.text(cx + cw / 2, cy + 52, "Private catalog · A", size=13.5, weight=600, anchor="middle")
    s.text(cx + cw / 2, cy + 70, "7,495 products", size=11.5, fill=t["sub"], anchor="middle")
    s.text(cx + cw / 2, cy + 86, "BM25 + vectors + rerank", size=11.5, fill=t["sub"], anchor="middle")
    s.rect(1070, 330, 150, 60, t["node"], t["node_line"], rx=30)
    s.text(1145, 356, "Live web search", size=13.5, weight=600, anchor="middle")
    s.text(1145, 373, "Serper · Tavily · Brave", size=11, fill=t["sub"], anchor="middle")

    # E · evaluation
    fill, line = t["E"]
    s.rect(478, 556, 742, 46, fill, line, rx=14)
    s.text(498, 584, "EVALUATION · E", size=11.5, weight=700, fill=t["sub"], spacing=0.8)
    s.text(628, 584, "ProofAgent  ·  scenario suite with stage attribution  ·  retrieval and voice evaluation",
           size=12.5, fill=t["text"])

    # flows
    s.path([(156, 305), (176, 305), (176, 141), (212, 141)]);           s.label(182, 228, "speech", "start")
    s.path([(212, 318), (158, 318)]);                                     s.label(185, 309, "screen")
    s.path([(212, 465), (176, 465), (176, 331), (158, 331)]);           s.label(182, 404, "audio", "start")
    s.path([(414, 141), (452, 141), (452, ys[0] + h / 2), (494, ys[0] + h / 2)]); s.label(433, 132, "transcript")
    yo = ys[-1] + h / 2
    s.path([(496, yo), (456, yo), (456, 310), (416, 310)]);              s.label(436, 301, "answer")
    s.path([(456, yo), (456, 465), (416, 465)]);                          s.label(436, 456, "summary")
    yr = ys[3] + h / 2
    s.path([(752, yr), (800, yr), (800, 260), (856, 260)], both=True)
    s.path([(800, 260), (800, 360), (856, 360)], both=False)
    s.label(776, yr - 8, "MCP")
    s.path([(1018, 260), (1068, 260)])
    s.path([(1018, 360), (1068, 360)])
    s.path([(623, 556), (623, 528)], dashed=True);                        s.label(632, 546, "runs the agent", "start")
    s.path([(478, 579), (314, 579), (314, 528)], dashed=True);            s.label(396, 572, "summary.json")
    return s.render()


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    for theme in THEMES:
        (here / f"architecture-{theme}.svg").write_text(draw(theme), encoding="utf-8")
        print("wrote", here / f"architecture-{theme}.svg")

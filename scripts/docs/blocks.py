"""Coloured block diagrams for the docs, drawn from a few lines of Python.

A diagram is boxes on a grid and arrows between them. Each box has a role,
and the role is its colour, the same in every diagram:

    actor     a person or a browser              blue
    edge      what faces the internet            violet
    app       the api and the desk               green
    engine    the six Python engines             orange
    store     Postgres and Redis                 amber
    external  what we do not run (IB, GitHub)    grey
    obs       metrics, logs, alerts              teal
    step      one step of an algorithm           light blue
    result    what a pipeline produces           green
    stop      a refusal or a failure             red

Three shapes cover the docs: ``Diagram`` (free placement on the grid),
``io_diagram`` (what comes in, the part, what goes out) and ``chain`` (the
steps of a pipeline, left to right, wrapping). ``scripts/docs/gen_diagrams.py``
holds the diagrams themselves and writes the SVG files.

The output is plain SVG, 1100 px wide at most, Helvetica on a white ground:
it renders the same on GitHub, in PyCharm and in the desk's Docs view.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape

ROLES: dict[str, tuple[str, str, str]] = {
    # role: (fill, stroke, legend label)
    "actor": ("#dbe6f4", "#3b6ea8", "person / browser"),
    "edge": ("#e9e0f5", "#6f42c1", "internet-facing"),
    "app": ("#d1e7dd", "#146c43", "api / desk"),
    "engine": ("#fbe3d6", "#d9480f", "engine"),
    "store": ("#fff3cd", "#b7791f", "store"),
    "external": ("#eceff3", "#5b6472", "external"),
    "obs": ("#d6f0f0", "#0f7b7b", "observability"),
    "step": ("#e7f1fb", "#3b6ea8", "step"),
    "result": ("#d1e7dd", "#146c43", "result"),
    "stop": ("#f8d7da", "#b02a37", "refusal / failure"),
}

BOX_W = 190
LINE_H = 16
PAD_Y = 12
COL_W = 250
ROW_H = 112
MARGIN_X = 30
TOP = 64  # room for the title
FONT = "Helvetica, Arial, sans-serif"


@dataclass(frozen=True)
class Node:
    id: str
    col: float
    row: float
    role: str
    title: str
    lines: tuple[str, ...] = ()
    width: int = BOX_W

    @property
    def height(self) -> int:
        return PAD_Y * 2 + LINE_H * (1 + len(self.lines)) + 2



@dataclass(frozen=True)
class Edge:
    a: str
    b: str
    label: str = ""
    dashed: bool = False
    both: bool = False  # arrow at both ends
    shift: float = 0.5  # where the label sits along the line, 0 = at a, 1 = at b


@dataclass
class Diagram:
    name: str
    title: str
    nodes: list[Node]
    edges: list[Edge] = field(default_factory=list)
    legend: bool = True
    note: str = ""
    col_w: int = COL_W  # distance between two columns of the grid
    row_h: int = ROW_H

    def svg(self) -> str:
        first_w = min((n.width for n in self.nodes if n.col == min(m.col for m in self.nodes)), default=BOX_W)
        cx = {n.id: MARGIN_X + first_w / 2 + n.col * self.col_w for n in self.nodes}
        cy = {n.id: TOP + 40 + n.row * self.row_h for n in self.nodes}
        by_id = {n.id: n for n in self.nodes}
        assert len(by_id) == len(self.nodes), f"{self.name}: duplicate node id"
        for n in self.nodes:
            assert n.role in ROLES, f"{self.name}: unknown role {n.role!r}"
        right = max(cx[n.id] + n.width / 2 for n in self.nodes) + MARGIN_X
        bottom = max(cy[n.id] + n.height / 2 for n in self.nodes) + 24
        roles_used = [r for r in ROLES if any(n.role == r for n in self.nodes)]
        legend_h = 34 if self.legend and len(roles_used) > 1 else 0
        note_h = 22 if self.note else 0
        width = int(max(right, 520))
        height = int(bottom + legend_h + note_h)
        assert width <= 1100, f"{self.name}: {width}px is wider than 1100"
        out: list[str] = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" font-family="{FONT}" font-size="12">',
            f"  <title>{escape(self.title)}</title>",
            f'  <rect width="{width}" height="{height}" fill="#ffffff"/>',
            '  <defs><marker id="arrow" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto-start-reverse">'
            '<path d="M0,0 L10,4 L0,8 z" fill="#3a3f47"/></marker></defs>',
            f'  <text x="{MARGIN_X}" y="30" font-size="16" font-weight="bold" fill="#1c2026">{escape(self.title)}</text>',
        ]
        labels: list[str] = []
        for e in self.edges:
            a, b = by_id[e.a], by_id[e.b]
            x1, y1 = _border(a, cx[a.id], cy[a.id], cx[b.id], cy[b.id])
            x2, y2 = _border(b, cx[b.id], cy[b.id], cx[a.id], cy[a.id])
            dash = ' stroke-dasharray="5 4"' if e.dashed else ""
            start = ' marker-start="url(#arrow)"' if e.both else ""
            out.append(
                f'  <line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#3a3f47" '
                f'stroke-width="1.4"{dash}{start} marker-end="url(#arrow)"/>'
            )
            if e.label:
                lx = x1 + (x2 - x1) * e.shift
                ly = y1 + (y2 - y1) * e.shift
                w = 7 + 6.1 * len(e.label)
                labels.append(
                    f'  <rect x="{lx - w / 2:.1f}" y="{ly - 9:.1f}" width="{w:.1f}" height="17" rx="3" fill="#ffffff" '
                    f'stroke="#d5d9df"/>\n'
                    f'  <text x="{lx:.1f}" y="{ly + 3.5:.1f}" text-anchor="middle" font-size="11" fill="#3a3f47">'
                    f"{escape(e.label)}</text>"
                )
        for n in self.nodes:
            fill, stroke, _ = ROLES[n.role]
            ncx, ncy = cx[n.id], cy[n.id]
            x = ncx - n.width / 2
            y = ncy - n.height / 2
            out.append(
                f'  <rect x="{x:.1f}" y="{y:.1f}" width="{n.width}" height="{n.height}" rx="8" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>'
            )
            ty = y + PAD_Y + 12
            out.append(
                f'  <text x="{ncx:.1f}" y="{ty:.1f}" text-anchor="middle" font-weight="bold" font-size="13" '
                f'fill="#1c2026">{escape(n.title)}</text>'
            )
            for i, line in enumerate(n.lines, start=1):
                out.append(
                    f'  <text x="{ncx:.1f}" y="{ty + i * LINE_H:.1f}" text-anchor="middle" fill="#3a3f47">'
                    f"{escape(line)}</text>"
                )
        out.extend(labels)  # labels above the boxes and the lines
        y = bottom
        if legend_h:
            x = MARGIN_X
            for r in roles_used:
                fill, stroke, label = ROLES[r]
                out.append(f'  <rect x="{x}" y="{y}" width="14" height="14" rx="3" fill="{fill}" stroke="{stroke}"/>')
                out.append(f'  <text x="{x + 20}" y="{y + 11.5}" font-size="11" fill="#5b6472">{escape(label)}</text>')
                x += 34 + int(6.2 * len(label))
            y += legend_h
        if self.note:
            out.append(f'  <text x="{MARGIN_X}" y="{y + 6}" font-size="11" fill="#5b6472">{escape(self.note)}</text>')
        out.append("</svg>")
        return "\n".join(out) + "\n"


def _border(n: Node, x: float, y: float, tx: float, ty: float) -> tuple[float, float]:
    """The point of ``n``'s border (centre x, y) on the segment towards (tx, ty)."""
    dx, dy = tx - x, ty - y
    if dx == 0 and dy == 0:
        return x, y
    hw, hh = n.width / 2 + 3, n.height / 2 + 3
    t = min(hw / abs(dx) if dx else float("inf"), hh / abs(dy) if dy else float("inf"))
    return x + dx * t, y + dy * t


Box = tuple[str, str, tuple[str, ...]]  # role, title, lines


def io_diagram(
    name: str,
    title: str,
    part: Box,
    inputs: list[tuple[Box, str]],
    outputs: list[tuple[Box, str]],
    note: str = "",
) -> Diagram:
    """What comes in (left), the part (centre), what goes out (right).

    Each input and output is ``((role, title, lines), arrow label)``.
    """
    rows = max(len(inputs), len(outputs), 1)
    mid = (rows - 1) / 2
    nodes = [Node("part", 1.55, mid, part[0], part[1], part[2], width=220)]
    edges: list[Edge] = []
    for i, (box, label) in enumerate(inputs):
        row = mid + (i - (len(inputs) - 1) / 2)
        nodes.append(Node(f"in{i}", 0, row, *box))
        edges.append(Edge(f"in{i}", "part", label, shift=0.45))
    for i, (box, label) in enumerate(outputs):
        row = mid + (i - (len(outputs) - 1) / 2)
        nodes.append(Node(f"out{i}", 3.1, row, *box))
        edges.append(Edge("part", f"out{i}", label, shift=0.55))
    return Diagram(name, title, nodes, edges, note=note)


def chain(name: str, title: str, steps: list[Box], labels: list[str] | None = None, per_row: int = 4, note: str = "") -> Diagram:
    """The steps of a pipeline, wrapping after ``per_row``.

    The rows snake: the first runs left to right, the second right to left,
    so the arrow that changes row is a short vertical one, not a diagonal
    across the whole picture.
    """
    labels = labels or []
    nodes: list[Node] = []
    edges: list[Edge] = []
    for i, box in enumerate(steps):
        row, col = divmod(i, per_row)
        if row % 2:
            col = per_row - 1 - col
        nodes.append(Node(f"s{i}", col * 1.14, row * 1.15, *box, width=185))
        if i:
            edges.append(Edge(f"s{i - 1}", f"s{i}", labels[i - 1] if i - 1 < len(labels) else ""))
    return Diagram(name, title, nodes, edges, note=note)

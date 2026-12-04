"""Block diagrams for the docs, drawn from a few lines of Python.

A diagram is boxes on a grid, arrows between them, and optional zones around
a group of boxes. Two things tell a reader what a box is, and they never
change from one diagram to the next:

**The shape says what kind of thing it is.**

    container   rounded rectangle     a container of docker-compose.yml,
                                      named exactly as the compose service
    person      pill                  a human, or their browser
    external    dashed sharp box      a system we do not run (the broker,
                                      GitHub, S3)
    data        parallelogram         a thing inside a store: a Redis key or
                                      channel, a Postgres table
    step        box with cut corners  one step of an algorithm or a procedure;
                                      not a container, nothing is deployed
    group       two stacked boxes     several containers named together
                                      ("the engines")
    zone        dashed frame          a group of containers (a compose profile)

**The colour says which family a container belongs to.**

    edge violet · app green · engine orange · store amber · third-party grey ·
    observability teal

A box that is not a container never takes a container's shape, so a concept
cannot be mistaken for something that runs.

Three builders cover the docs: ``Diagram`` (free placement on the grid),
``io_diagram`` (what comes in, the part, what goes out) and ``chain`` (the
steps of a pipeline, snaking over rows). ``scripts/docs/gen_diagrams.py``
holds the diagrams themselves and writes the SVG files: plain SVG, at most
1100 px wide, Helvetica on a white ground, the same on GitHub, in PyCharm
and in the Docs view.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape

# role: (shape, fill, stroke, legend label)
ROLES: dict[str, tuple[str, str, str, str]] = {
    "person": ("person", "#dbe6f4", "#3b6ea8", "person"),
    "edge": ("container", "#e9e0f5", "#6f42c1", "container: internet-facing"),
    "app": ("container", "#d1e7dd", "#146c43", "container: app"),
    "engine": ("container", "#fbe3d6", "#d9480f", "container: engine"),
    "store": ("container", "#fff3cd", "#b7791f", "container: store"),
    "third": ("container", "#eceff3", "#5b6472", "container: third-party image"),
    "obs": ("container", "#d6f0f0", "#0f7b7b", "container: observability"),
    "group": ("group", "#fbe3d6", "#d9480f", "several containers"),
    "external": ("external", "#ffffff", "#5b6472", "external system"),
    "data": ("data", "#fffaf0", "#b7791f", "data: key, channel, table"),
    "step": ("step", "#e7f1fb", "#3b6ea8", "step"),
    "result": ("step", "#d1e7dd", "#146c43", "result"),
    "stop": ("step", "#f8d7da", "#b02a37", "refusal / failure"),
}

BOX_W = 190
LINE_H = 16
PAD_Y = 12
COL_W = 250
ROW_H = 112
MARGIN_X = 30
TOP = 64  # room for the title
FONT = "Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
SKEW = 13  # parallelogram slant
CUT = 10  # cut corner of a step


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


@dataclass(frozen=True)
class Zone:
    """A dashed frame around some nodes, with a label: a group of containers."""

    label: str
    nodes: tuple[str, ...]
    pad: int = 14


def _shape(shape: str, x: float, y: float, w: float, h: float, fill: str, stroke: str) -> str:
    style = f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"'
    if shape == "container":
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{min(8.0, h / 3):.1f}" {style}/>'
    if shape == "group":  # a stack: one box in front of another
        off = min(6.0, h / 4)
        rx = min(8.0, h / 3)
        back = f'<rect x="{x + off:.1f}" y="{y - off:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" {style}/>'
        return back + f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" {style}/>'
    if shape == "person":
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" {style}/>'
    if shape == "external":
        return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="0" {style} stroke-dasharray="6 4"/>'
    if shape == "data":
        skew = min(SKEW, w / 4)
        pts = [(x + skew, y), (x + w, y), (x + w - skew, y + h), (x, y + h)]
    elif shape == "step":
        cut = min(CUT, h / 3.5)
        pts = [
            (x + cut, y), (x + w - cut, y), (x + w, y + cut), (x + w, y + h - cut),
            (x + w - cut, y + h), (x + cut, y + h), (x, y + h - cut), (x, y + cut),
        ]
    else:
        raise AssertionError(f"unknown shape {shape!r}")
    return f'<polygon points="{" ".join(f"{px:.1f},{py:.1f}" for px, py in pts)}" {style}/>'


@dataclass
class Diagram:
    name: str
    title: str
    nodes: list[Node]
    edges: list[Edge] = field(default_factory=list)
    zones: list[Zone] = field(default_factory=list)
    legend: bool = True
    note: str = ""
    col_w: int = COL_W  # distance between two columns of the grid
    row_h: int = ROW_H

    def svg(self) -> str:
        first_col = min(n.col for n in self.nodes)
        first_w = max(n.width for n in self.nodes if n.col == first_col)
        cx = {n.id: MARGIN_X + first_w / 2 + (n.col - first_col) * self.col_w for n in self.nodes}
        cy = {n.id: TOP + 40 + n.row * self.row_h for n in self.nodes}
        by_id = {n.id: n for n in self.nodes}
        assert len(by_id) == len(self.nodes), f"{self.name}: duplicate node id"
        for n in self.nodes:
            assert n.role in ROLES, f"{self.name}: unknown role {n.role!r}"
        right = max(cx[n.id] + n.width / 2 for n in self.nodes) + MARGIN_X
        bottom = max(cy[n.id] + n.height / 2 for n in self.nodes) + 24
        if self.zones:
            bottom += 8
        roles_used = [r for r in ROLES if any(n.role == r for n in self.nodes)]
        show_legend = self.legend and len(roles_used) > 1
        # The legend wraps: a role's label is long now that it names the shape.
        legend_rows: list[list[str]] = [[]]
        if show_legend:
            x = MARGIN_X
            for r in roles_used:
                w = 40 + int(6.0 * len(ROLES[r][3]))
                if x + w > max(right, 520) and legend_rows[-1]:
                    legend_rows.append([])
                    x = MARGIN_X
                legend_rows[-1].append(r)
                x += w
        legend_h = 24 * len(legend_rows) + 10 if show_legend else 0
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
        for z in self.zones:
            members = [by_id[i] for i in z.nodes]
            x0 = min(cx[m.id] - m.width / 2 for m in members) - z.pad
            x1 = max(cx[m.id] + m.width / 2 for m in members) + z.pad
            y0 = min(cy[m.id] - m.height / 2 for m in members) - z.pad - 16
            y1 = max(cy[m.id] + m.height / 2 for m in members) + z.pad
            out.append(
                f'  <rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" rx="10" '
                f'fill="#f7f8fa" stroke="#8a90a0" stroke-width="1.2" stroke-dasharray="7 5"/>'
            )
            out.append(
                f'  <text x="{x0 + 10:.1f}" y="{y0 + 15:.1f}" font-size="11" font-weight="bold" fill="#5b6472" '
                f'letter-spacing="0.6">{escape(z.label.upper())}</text>'
            )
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
            shape, fill, stroke, _ = ROLES[n.role]
            ncx, ncy = cx[n.id], cy[n.id]
            x = ncx - n.width / 2
            y = ncy - n.height / 2
            out.append("  " + _shape(shape, x, y, n.width, n.height, fill, stroke))
            ty = y + PAD_Y + 12
            # A container's title is its compose service name: set in monospace,
            # like every name that can be typed in a terminal.
            family = f' font-family="{MONO}"' if shape in ("container", "data") else ""
            size = "12.5" if shape in ("container", "data") else "13"
            out.append(
                f'  <text x="{ncx:.1f}" y="{ty:.1f}" text-anchor="middle" font-weight="bold" font-size="{size}"{family} '
                f'fill="#1c2026">{escape(n.title)}</text>'
            )
            for i, line in enumerate(n.lines, start=1):
                out.append(
                    f'  <text x="{ncx:.1f}" y="{ty + i * LINE_H:.1f}" text-anchor="middle" fill="#3a3f47">'
                    f"{escape(line)}</text>"
                )
        out.extend(labels)  # labels above the boxes and the lines
        y = bottom
        if show_legend:
            for row in legend_rows:
                x = MARGIN_X
                for r in row:
                    shape, fill, stroke, label = ROLES[r]
                    out.append("  " + _shape(shape, x, y, 24, 14, fill, stroke).replace('stroke-width="1.5"', 'stroke-width="1.2"'))
                    out.append(f'  <text x="{x + 30}" y="{y + 11.5}" font-size="11" fill="#5b6472">{escape(label)}</text>')
                    x += 40 + int(6.0 * len(label))
                y += 24
            y += 10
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

"""Derive the printable joining key from the labeled mesh and the paper guide."""

import argparse
import ast
from collections import defaultdict
import hashlib
from html import escape
from pathlib import Path
import re

PAPER = Path(__file__).resolve().parent
ROOT = PAPER.parent

# Observed left-to-right in every page of both numbered templates.
PAGE_PIECES = (
    (2, 6, 22, 9, 13, 16),
    (0, 18, 20, 4, 11, 12),
    (21, 7, 23, 10, 15, 17),
    (1, 19, 8, 3, 5, 14),
)
NUMBERED_TEMPLATES = {
    "mesh-8-color.pdf": "7a6079f35322d3ff722e818aea2bf324fddb472cb48fd3af8edf21061d1e4a19",
    "mesh-0-color.pdf": "e8cda90614606221a280abe35070ef53d003ce6eac32d48743f5daa52b3f5e82",
}
# Clockwise on the printed side. Adjacent letters identify the two repeated tabs.
OUTER = ("F", "G", "C", "D", "E", "A beside E", "A beside F")
INNER = ("E", "C", "H", "G", "B beside G", "B beside F", "F")

TSV_HEADER = (
    "guide_step", "piece", "page", "position_from_left", "printed_edge",
    "partner_piece", "partner_page", "partner_position_from_left", "partner_printed_edge",
    "obj_vertex_from", "obj_vertex_to", "partner_obj_vertex_from", "partner_obj_vertex_to",
)


def page_locations():
    for template, expected in NUMBERED_TEMPLATES.items():
        actual = hashlib.sha256((PAPER / template).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"{template} changed. Recheck its piece order and printed letters.")
    return {
        piece: (page, slot)
        for page, pieces in enumerate(PAGE_PIECES, 1)
        for slot, piece in enumerate(pieces, 1)
    }


def ordered_edge_uses():
    # kq.py also launches the historical Python 2 renderer. Read the literal IDs.
    source = (ROOT / "kq.py").read_text(encoding="utf-8")
    line = re.search(r"^kq_ids\s*=\s*(\[[^\n]+\])", source, re.MULTILINE)
    if not line:
        raise ValueError("kq.py has no kq_ids list")
    piece_ids = ast.literal_eval(line[1])
    mesh = (ROOT / "kq.obj").read_text(encoding="utf-8").splitlines()
    vertex_count = sum(line.startswith("v ") for line in mesh)
    faces = [tuple(map(int, line.split()[1:])) for line in mesh if line.startswith("f ")]
    if vertex_count != 56 or len(faces) != 24 or sorted(piece_ids) != list(range(24)):
        raise ValueError("expected 56 vertices and 24 uniquely labeled faces")

    boundaries = {}
    edge_uses = defaultdict(list)
    corners = defaultdict(set)
    for piece, face in zip(piece_ids, faces):
        if len(face) != 7 or len(set(face)) != 7 or not all(1 <= v <= vertex_count for v in face):
            raise ValueError(f"piece {piece} is not a seven-corner face in kq.obj")
        boundary = list(zip(face, face[1:] + face[:1]))
        boundaries[piece] = boundary
        for first, last in boundary:
            edge_uses[tuple(sorted((first, last)))].append((piece, first, last))
            corners[first].add(piece)
    if len(edge_uses) != 84 or len(corners) != 56 or any(len(faces) != 3 for faces in corners.values()):
        raise ValueError("expected 84 edges and three heptagons at each of 56 vertices")

    across = {}
    for vertices, uses in edge_uses.items():
        if len(uses) != 2:
            raise ValueError(f"edge {vertices} has {len(uses)} face uses")
        (left, v1, v2), (right, w1, w2) = uses
        if (v1, v2) != (w2, w1):
            raise ValueError(f"pieces {left} and {right} traverse edge {vertices} in the same direction")
        if (left, right) in across:
            raise ValueError(f"pieces {left} and {right} have multiple common edges")
        across[left, right] = (v1, v2)
        across[right, left] = (w1, w2)
    return boundaries, across


def guide_pairs():
    instructions = (PAPER / "readme.md").read_text(encoding="utf-8").split("\nInstructions\n", 1)[1]
    pairs = re.findall(r"\b(\d+)([A-H])\s*-\s*(\d+)([A-H])\b", instructions)
    return [(int(left), left_tab, int(right), right_tab) for left, left_tab, right, right_tab in pairs]


def build_rows():
    locations = page_locations()
    boundaries, across = ordered_edge_uses()
    pairs = guide_pairs()
    letters = {}
    for left, left_tab, right, right_tab in pairs:
        if (left, right) not in across:
            raise ValueError(f"guide pairs pieces {left} and {right} without a common edge")
        if (left, right) in letters:
            raise ValueError(f"guide repeats the edge between pieces {left} and {right}")
        letters[left, right] = left_tab
        letters[right, left] = right_tab
    if letters.keys() != across.keys():
        raise ValueError("guide does not cover all 84 heptagon joins")

    tab_names = {}
    for piece, boundary in boundaries.items():
        neighbors = {edge: other for (this, other), edge in across.items() if this == piece}
        cycle = [neighbors[edge] for edge in boundary]
        labels = OUTER if locations[piece][1] <= 3 else INNER
        candidates = []
        for direction in (cycle, cycle[::-1]):
            for start in range(len(direction)):
                rotated = direction[start:] + direction[:start]
                if [letters[piece, other] for other in rotated] == [label[0] for label in labels]:
                    candidates.append(rotated)
        if len(candidates) != 1:
            raise ValueError(f"piece {piece} has {len(candidates)} matches for its printed tab cycle")
        for other, label in zip(candidates[0], labels):
            tab_names[piece, other] = label

    return [
        (step, left, *locations[left], tab_names[left, right],
         right, *locations[right], tab_names[right, left], *across[left, right], *across[right, left])
        for step, (left, _, right, _) in enumerate(pairs, 1)
    ]


def tsv(rows):
    return "\n".join("\t".join(map(str, row)) for row in (TSV_HEADER, *rows)) + "\n"


def svg(rows):
    # SVG coordinates are in millimetres. The key is a separate A4 landscape page.
    elements = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210">',
        '<title>Klein quartic joining key</title>',
        '<desc>All 84 numbered joins and the four original sheets, with repeated tabs identified by adjacent letters.</desc>',
        '<rect width="297" height="210" fill="white"/>',
        '<g font-family="DejaVu Sans, sans-serif" fill="#161e24">',
    ]

    def label(x, y, contents, size=3.55, bold=False, fill="#161e24"):
        weight = 700 if bold else 400
        elements.append(
            f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" font-weight="{weight}" '
            f'fill="{fill}">{escape(contents)}</text>'
        )

    label(10, 15, "Klein quartic joining key", 7, True)
    label(10, 23, "Follow joins 1–84 in order. Read the letters looking at the printed side of each piece.", 3.8)
    label(10, 30, "A beside F is the upper A. A beside E is the lower A. B beside F is the upper B. B beside G is the lower B.")
    label(10, 37, "Step 19 joins piece 12’s upper B to piece 13’s lower B.", 3.55, True)

    for col in range(3):
        x = 10 + col * 93
        elements.append(f'<rect x="{x}" y="43" width="90" height="6" fill="#283c49"/>')
        for dx, text in ((2, "No."), (14, "First tab"), (53, "Second tab")):
            label(x + dx, 47.2, text, 3.3, True, "white")
        for offset, row in enumerate(rows[col * 28:(col + 1) * 28]):
            step, left, _, _, left_label, right, _, _, right_label, *_ = row
            y = 49 + offset * 4.52
            if step == 19:
                elements.append(f'<rect x="{x}" y="{y:.2f}" width="90" height="4.52" fill="#d9e7ef"/>')
            elif offset % 2 == 0:
                elements.append(f'<rect x="{x}" y="{y:.2f}" width="90" height="4.52" fill="#f0f2f4"/>')
            label(x + 2, y + 3.45, str(step), bold=step == 19)
            label(x + 14, y + 3.45, f"{left} {left_label}", bold=step == 19)
            label(x + 53, y + 3.45, f"{right} {right_label}", bold=step == 19)

    label(10, 182, "Piece numbers on each numbered sheet, left to right", 3.7, True)
    for page, pieces in enumerate(PAGE_PIECES, 1):
        x = 10 + (page - 1) * 70
        label(x, 189, f"Sheet {page}", bold=True)
        label(x + 17, 189, " · ".join(map(str, pieces)))
    elements.append('<path d="M10 193 H286" stroke="#687680" stroke-width="0.25"/>')
    label(10, 198, "Companion to Tim Hutton’s Klein quartic papercraft. Use the original sheets for cutting and folding.", 3.2)
    label(10, 203, "The original guide has handling tips for joins 62, 73, 83 and 84.", 3.2)
    return "\n".join((*elements, "</g>", "</svg>", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare the committed key with regeneration")
    args = parser.parse_args()
    try:
        rows = build_rows()
        for filename, contents in (("joins.tsv", tsv(rows)), ("joining-key.svg", svg(rows))):
            path = PAPER / filename
            if args.check:
                if path.read_text(encoding="utf-8") != contents:
                    parser.exit(1, f"{filename} differs from the guide, mesh and printed tabs. Regenerate it.\n")
            else:
                path.write_text(contents, encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{'Verified' if args.check else 'Wrote'} {len(rows)} joins across {len(PAGE_PIECES)} source sheets.")


if __name__ == "__main__":
    main()

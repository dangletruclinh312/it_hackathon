#!/usr/bin/env python3
"""Vẽ kết quả xếp mảnh ra file SVG và tạo trang gallery.html."""
import html, json, math, os, sys

def _poly_area(v):
    return abs(0.5 * sum(v[i][0] * v[i - 1][1] - v[i - 1][0] * v[i][1] for i in range(len(v))))

def _set_area(pieces):
    return sum(p['quantity'] * (math.pi * p['radius'] ** 2 if 'radius' in p else _poly_area(p['vertices']))
               for p in pieces)

def _piece_hash(pid):
    if isinstance(pid, int):
        return abs(pid)
    return sum((i + 1) * ord(c) for i, c in enumerate(str(pid)))

def render_svg(inst, sol, out_svg, title='', extra_info=None, show_labels=False):
    L = float(inst['L'])
    W = float(inst['W'])
    placements = sol.get('placements', []) if isinstance(sol, dict) else []
    pieces_by_id = {p['id']: p for p in inst.get('pieces', [])}
    A = _set_area(inst.get('pieces', []))
    set_ids = sorted({p['set_id'] for p in placements})
    n = len(set_ids)
    total_area = L * W
    util = (n * A / total_area) if total_area > 0 else 0.0
    WA = total_area - n * A

    HDR = 190.0
    M_LEFT = 135.0
    M_BOT = 65.0
    vb_x = -M_LEFT
    vb_y = -10.0
    vb_w = L + M_LEFT + 35.0
    vb_h = W + HDR + M_BOT + 10.0
    px_w = 1600
    px_h = int(round(px_w * vb_h / vb_w))

    # Bảng màu theo set_id (golden angle)
    color_idx = {sid: i for i, sid in enumerate(set_ids)}
    def set_hsl(sid, pid=None):
        i = color_idx.get(sid, 0)
        hue = (i * 137.508 + 25.0) % 360.0
        light = 60.0
        if pid is not None:
            light += ((_piece_hash(pid) % 3) - 1) * 5.0
        return f"hsl({hue:.1f}, 68%, {light:.0f}%)", f"hsl({hue:.1f}, 68%, 28%)"

    parts = []
    parts.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{px_w}" height="{px_h}" '
                 f'viewBox="{vb_x:.1f} {vb_y:.1f} {vb_w:.1f} {vb_h:.1f}">')
    parts.append('<style>'
                 'text{font-family:"Segoe UI",Arial,sans-serif;fill:#0f172a;}'
                 '.title{font-size:58px;font-weight:700;}'
                 '.sub{font-size:42px;fill:#334155;}'
                 '.leg{font-size:36px;}'
                 '.tick{font-size:32px;fill:#475569;}'
                 '.lbl{font-size:28px;fill:#0f172a;font-weight:600;text-anchor:middle;}'
                 '</style>')
    parts.append(f'<rect x="{vb_x:.1f}" y="{vb_y:.1f}" width="{vb_w:.1f}" height="{vb_h:.1f}" fill="#ffffff"/>')

    # Header text
    t_title = html.escape(title or 'Nesting result')
    line1 = f'{t_title} — Sets: {n} | Util: {util * 100:.2f}% | WA: {WA / 1e6:.3f} m² | Pieces: {len(placements)}'
    parts.append(f'<text x="10" y="62" class="title">{html.escape(line1)}</text>')

    if extra_info:
        info = ' | '.join(f'{k}={v}' for k, v in extra_info.items())
    else:
        info = f'A_set={A / 1e6:.4f} m² | Fabric={L:.0f}x{W:.0f} mm'
    parts.append(f'<text x="10" y="118" class="sub">{html.escape(info)}</text>')

    # Legend
    if set_ids:
        lx = 10.0
        ly_rect = HDR - 48.0
        ly_text = HDR - 24.0
        max_sets = 55
        for sid in set_ids[:max_sets]:
            lbl = f'S{sid}'
            w_item = max(96.0, 46.0 + 20.0 * len(lbl))
            if lx + w_item > L - 10:
                break
            fill, stroke = set_hsl(sid)
            parts.append(f'<rect x="{lx:.1f}" y="{ly_rect:.1f}" width="32" height="24" '
                         f'fill="{fill}" stroke="{stroke}" stroke-width="1.2" vector-effect="non-scaling-stroke"/>')
            parts.append(f'<text x="{lx + 38:.1f}" y="{ly_text:.1f}" class="leg">{html.escape(lbl)}</text>')
            lx += w_item
        if len(set_ids) > max_sets:
            parts.append(f'<text x="{lx:.1f}" y="{ly_text:.1f}" class="leg">... +{len(set_ids) - max_sets} sets</text>')

    # Fabric background + grid
    parts.append(f'<rect x="0" y="{HDR:.1f}" width="{L:.1f}" height="{W:.1f}" '
                 f'fill="#f8fafc" stroke="#0f172a" stroke-width="2.5" vector-effect="non-scaling-stroke"/>')

    for x in range(1000, int(L), 1000):
        parts.append(f'<line x1="{x}" y1="{HDR:.1f}" x2="{x}" y2="{HDR + W:.1f}" '
                     f'stroke="#cbd5e1" stroke-width="1" stroke-dasharray="6 6" vector-effect="non-scaling-stroke"/>')
    y_step = 500
    yv = y_step
    while yv < W:
        y_svg = HDR + W - yv
        parts.append(f'<line x1="0" y1="{y_svg:.1f}" x2="{L:.1f}" y2="{y_svg:.1f}" '
                     f'stroke="#cbd5e1" stroke-width="1" stroke-dasharray="6 6" vector-effect="non-scaling-stroke"/>')
        yv += y_step

    # Axis ticks
    xv = 0
    while xv <= L + 1e-6:
        parts.append(f'<text x="{xv:.1f}" y="{HDR + W + 38:.1f}" class="tick" text-anchor="middle">{int(round(xv))}</text>')
        xv += 1000
    parts.append(f'<text x="{L:.1f}" y="{HDR + W + 62:.1f}" class="tick" text-anchor="end">mm (L={L:.0f}, W={W:.0f})</text>')

    yv = 0
    while yv <= W + 1e-6:
        y_svg = HDR + W - yv
        parts.append(f'<text x="-14" y="{y_svg + 10:.1f}" class="tick" text-anchor="end">{int(round(yv))}</text>')
        yv += 500

    # Pieces
    if not placements:
        parts.append(f'<text x="{L / 2:.1f}" y="{HDR + W / 2:.1f}" class="title" '
                     f'text-anchor="middle" style="fill:#dc2626">Empty solution</text>')

    for pl in placements:
        sid = pl['set_id']
        pid = pl['piece_id']
        t = pieces_by_id.get(pid)
        fill, stroke = set_hsl(sid, pid)
        tip = f'Set {sid} | Piece {pid}'
        if t is not None and 'radius' in t and 'center' in pl:
            cx, cy = pl['center']
            cy_svg = HDR + W - cy
            r = t['radius']
            parts.append(f'<circle cx="{cx:.2f}" cy="{cy_svg:.2f}" r="{r:.2f}" fill="{fill}" fill-opacity="0.88" '
                         f'stroke="{stroke}" stroke-width="0.9" vector-effect="non-scaling-stroke">'
                         f'<title>{html.escape(tip)}</title></circle>')
            if show_labels and len(placements) <= 300:
                parts.append(f'<text x="{cx:.2f}" y="{cy_svg + 8:.2f}" class="lbl">{html.escape(str(sid))}</text>')
        else:
            V = pl.get('vertices', [])
            if len(V) < 3:
                continue
            pts = ' '.join(f'{x:.2f},{HDR + W - y:.2f}' for x, y in V)
            parts.append(f'<polygon points="{pts}" fill="{fill}" fill-opacity="0.88" '
                         f'stroke="{stroke}" stroke-width="0.9" vector-effect="non-scaling-stroke">'
                         f'<title>{html.escape(tip)}</title></polygon>')
            if show_labels and len(placements) <= 300:
                cx = sum(x for x, _ in V) / len(V)
                cy = sum(y for _, y in V) / len(V)
                parts.append(f'<text x="{cx:.2f}" y="{HDR + W - cy + 8:.2f}" class="lbl">{html.escape(str(sid))}</text>')

    parts.append('</svg>')
    os.makedirs(os.path.dirname(os.path.abspath(out_svg)), exist_ok=True)
    with open(out_svg, 'w', encoding='utf-8') as f:
        f.write('\n'.join(parts))
    return out_svg


def write_gallery(html_path, rows):
    """rows: list of dict(name, svg, n, util, time_s, valid, checker_n, blocks)"""
    os.makedirs(os.path.dirname(os.path.abspath(html_path)), exist_ok=True)
    cards = []
    for r in rows:
        ok = r.get('valid') is True
        badge = ('#16a34a', 'VALID') if ok else ('#dc2626', 'INVALID')
        cards.append(
            f'<div class="card">'
            f'<div class="head"><b>{html.escape(r["name"])}</b> '
            f'<span class="badge" style="background:{badge[0]}">{badge[1]}</span></div>'
            f'<div class="meta">n={r["n"]} | util={float(r["util"])*100:.2f}% | '
            f'time={r["time_s"]}s | checker_n={r["checker_n"]} | blocks={html.escape(str(r["blocks"]))}</div>'
            f'<a href="{html.escape(r["svg"])}" target="_blank">'
            f'<img src="{html.escape(r["svg"])}" loading="lazy" alt="{html.escape(r["name"])}"></a>'
            f'</div>'
        )
    doc = f"""<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><title>Nesting Gallery</title>
<style>
body{{font-family:"Segoe UI",Arial,sans-serif;background:#f1f5f9;margin:20px;color:#0f172a}}
h1{{font-size:20px}}
.grid{{display:grid;grid-template-columns:1fr;gap:16px}}
.card{{background:#fff;border-radius:10px;padding:12px;box-shadow:0 2px 8px rgba(0,0,0,.08)}}
.head{{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}}
.meta{{font-size:13px;color:#475569;margin-bottom:8px}}
.badge{{color:#fff;font-size:11px;padding:2px 8px;border-radius:999px;font-weight:600}}
img{{width:100%;height:auto;border:1px solid #e2e8f0;border-radius:6px}}
</style></head>
<body><h1>Kết quả xếp mảnh ({len(rows)} file)</h1>
<div class="grid">
{''.join(cards)}
</div></body></html>"""
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(doc)
    return html_path


if __name__ == '__main__':
    if len(sys.argv) < 4:
        sys.exit('Dùng: python visualize.py input.json output.json out.svg [--labels]')
    inst = json.load(open(sys.argv[1], encoding='utf-8'))
    sol = json.load(open(sys.argv[2], encoding='utf-8'))
    show_labels = '--labels' in sys.argv
    render_svg(inst, sol, sys.argv[3], title=os.path.basename(sys.argv[1]), show_labels=show_labels)
    print('Đã ghi', sys.argv[3])
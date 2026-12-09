# -*- coding: utf-8 -*-
"""事件图鉴渲染：总览图（按地图分组，图标 + 名称 + 编号）与单条事件卡。

素材：map_event/UT_MapEvent_<no>.png（地图事件）、event/UT_Event_<no>.png（事件卡）。
"""
import os

from PIL import Image, ImageDraw

from . import artlib, kb
from .cardrender import ACCENT, BG, BODY, MUTE, PANEL_BG, RULE, TITLE, _font, _wrap
from .artrender import _ellipsis, _fit, _open, _paste_center, _placeholder

GOLD = (198, 148, 60)


def _icon_path(e: dict) -> str:
    """事件图标路径：地图事件走 map_event/，事件卡走 event/。"""
    no = str(e.get("no") or "")
    if not no:
        return ""
    # 两个目录都试：有的条目数据归在地图事件里，图标却在 event/（反之亦然）
    order = ("event", "map_event") if e.get("kind") == "card" else ("map_event", "event")
    for cat in order:
        prefix = "UT_Event" if cat == "event" else "UT_MapEvent"
        p = artlib.icon(cat, f"{prefix}_{no}.png")
        if p and os.path.exists(p):
            return p
    return ""


def has_icon(e: dict) -> bool:
    """这条事件在图库里有没有图标（没有就不收录）。"""
    p = _icon_path(e)
    return bool(p) and os.path.exists(p)


def _map_order() -> list[str]:
    """/app map 的地图顺序（合作挑战 → 标准对战 → 限时 → 测试，类内按场景编号）。"""
    try:
        from . import maprender as MR
        names = []
        for key in MR._ordered_scenes():
            val = MR.WM.SCENE.get(key)
            if val:
                names.append(val[0])
        return names
    except Exception:      # noqa: BLE001
        return []


def has_desc(e: dict) -> bool:
    """这条事件有没有说明文本（列表里有的排前面）。"""
    if str(e.get("effect") or "").strip():
        return True
    return any(str(a).strip() for a in (e.get("actions") or []))


def _groups() -> list[tuple[str, list]]:
    """[(分组名, [事件...])]，顺序：角色限定 → 通用 PVE → 通用 PVP → 各地图事件。

    - 通用事件（kb/events.json）按 mode 分：LIMITED=角色限定、PVE=合作挑战、其余=PVP
    - 地图事件（kb/map_events.json）按所属地图分组，条数多的在前
    - 没有图标的事件一律不收录
    """
    out: list[tuple[str, list]] = []

    common = [dict(e, kind="card") for e in kb.events()]
    common = [e for e in common if has_icon(e)]

    def mode_of(e) -> str:
        return str(e.get("mode") or "").upper()

    def _desc_first(items: list) -> list:
        return sorted(items, key=lambda e: 0 if has_desc(e) else 1)

    limited = _desc_first([e for e in common if mode_of(e) == "LIMITED"])
    pve = _desc_first([e for e in common if mode_of(e) == "PVE"])
    pvp = _desc_first([e for e in common if mode_of(e) not in ("LIMITED", "PVE")])
    if pve:
        out.append(("通用事件 · PVE（合作挑战）", pve))
    if pvp:
        out.append(("通用事件 · PVP（对战）", pvp))
    if limited:
        out.append(("角色限定事件", limited))

    by_map = kb.map_events_by_map()
    order = _map_order()
    rank = {nm: i for i, nm in enumerate(order)}

    def _order(k: str) -> tuple:
        return (k == "未标注", rank.get(k, 999), -len(by_map[k]), k)

    for mapname in sorted(by_map, key=_order):
        items = [dict(e, kind="map") for e in by_map[mapname]]
        items = [e for e in items if has_icon(e)]
        items = sorted(items, key=lambda e: 0 if has_desc(e) else 1)
        if not items:
            continue
        label = "地图事件 · 其他（归属待补）" if mapname == "未标注" else f"地图事件 · {mapname}"
        out.append((label, items))
    return out


def render_event_list(out_path: str, cols: int = 6) -> str:
    """事件总览：按地图分组，每格图标 + 名称 + 编号。"""
    groups = _groups()
    if not groups:
        raise FileNotFoundError("知识库里没有事件数据")

    margin, gap, icon = 26, 10, 72
    cell_w, cell_h = icon + 64, icon + 44
    header_h, sec_h = 62, 40

    total = sum(len(v) for _t, v in groups)
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = margin + header_h + margin
    for _t, items in groups:
        H += sec_h + ((len(items) + cols - 1) // cols) * (cell_h + gap)
    H += margin - gap

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    tf = _font(30, True)
    head = "星趴事件图鉴"
    draw.text((margin, margin), head, font=tf, fill=TITLE)
    info = f"{total} 条 · 地图事件 + 通用事件（PVE / PVP）· 编号即游戏内 ID"
    draw.text((margin + tf.getlength(head) + 16, margin + 10), info,
              font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 14, W - margin, margin + header_h - 14],
              fill=RULE)

    name_f, no_f, sec_f = _font(15, True), _font(13), _font(21, True)
    y = margin + header_h + margin - 20

    for title, items in groups:
        draw.rectangle([margin, y + 6, margin + 5, y + sec_h - 12], fill=ACCENT)
        draw.text((margin + 16, y + 2), title, font=sec_f, fill=TITLE)
        cnt = f"{len(items)} 条"
        draw.text((W - margin - sec_f.getlength(cnt), y + 4), cnt, font=sec_f, fill=MUTE)
        y += sec_h

        for i, e in enumerate(items):
            c, row = i % cols, i // cols
            x = margin + c * (cell_w + gap)
            yy = y + row * (cell_h + gap)
            p = _icon_path(e)
            im = _open(p) if p else None
            if im:
                _paste_center(canvas, _fit(im, icon, icon),
                              x + (cell_w - icon) // 2, yy, icon, icon)
            else:
                _placeholder(draw, x + (cell_w - icon) // 2, yy, icon, icon)
            nm = _ellipsis(str(e.get("name") or ""), name_f, cell_w)
            draw.text((x + (cell_w - name_f.getlength(nm)) / 2, yy + icon + 2),
                      nm, font=name_f, fill=TITLE)
            no = str(e.get("no") or "—")
            draw.text((x + (cell_w - no_f.getlength(no)) / 2, yy + icon + 22),
                      no, font=no_f, fill=MUTE)
        y += ((len(items) + cols - 1) // cols) * (cell_h + gap)

    canvas.save(out_path, "PNG")
    return out_path


def render_event_card(e: dict, out_path: str) -> str:
    """单条事件卡：左图标，右名称 / 所属地图 / 效果。"""
    W, pad = 900, 30
    icon_box = 220
    body_w = W - pad * 2 - icon_box - 26

    name_f = _font(30, True)
    sub_f = _font(17)
    body_f = _font(18)

    # 先排版正文，量出高度
    blocks: list[tuple[str, list[str]]] = []
    if e.get("kind") == "card":
        if e.get("effect"):
            blocks.append(("效果", _wrap(str(e["effect"]), body_f, body_w)))
        else:
            blocks.append(("效果", ["（游戏配置表里没有这条事件的效果文本）"]))
        if e.get("flavor"):
            blocks.append(("风味", _wrap(str(e["flavor"]), body_f, body_w)))
        if e.get("note"):
            blocks.append(("备注", _wrap(str(e["note"]), body_f, body_w)))
        _m = str(e.get("mode") or "").upper()
        subtitle = ("角色限定事件" if _m == "LIMITED"
                    else "通用事件 · PVE（合作挑战）" if _m == "PVE"
                    else "通用事件 · PVP（对战）")
    else:
        acts = [str(a) for a in (e.get("actions") or []) if str(a).strip()]
        if not acts:
            acts = ["（游戏配置表里没有这条事件的效果文本，wiki 也尚未收录）"]
        if acts:
            lines = []
            for a in acts:
                lines += _wrap(a, body_f, body_w - 14)
            blocks.append(("效果", lines))
        app = [str(a) for a in (e.get("appendix") or []) if str(a).strip()]
        if app:
            lines = []
            for a in app:
                lines += _wrap(a, body_f, body_w - 14)
            blocks.append(("补充", lines))
        subtitle = f"地图事件 · {e.get('map') or '未知地图'}"

    body_h = 0
    for _t, lines in blocks:
        body_h += 30 + len(lines) * 26 + 10
    H = max(pad * 2 + icon_box + 20, pad + 60 + 40 + body_h + pad)

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, W, 8], fill=GOLD)

    # 左：图标
    p = _icon_path(e)
    im = _open(p) if p else None
    ix, iy = pad, pad + 56
    if im:
        _paste_center(canvas, _fit(im, icon_box, icon_box), ix, iy, icon_box, icon_box)
    else:
        _placeholder(draw, ix, iy, icon_box, icon_box, "无图标")

    # 右上：名称 + 副标题
    tx = pad + icon_box + 26
    draw.text((tx, pad), str(e.get("name") or ""), font=name_f, fill=TITLE)
    draw.text((tx, pad + 44), subtitle, font=sub_f, fill=MUTE)
    draw.line([tx, pad + 76, W - pad, pad + 76], fill=RULE)

    y = pad + 92
    for title, lines in blocks:
        draw.rectangle([tx, y + 5, tx + 4, y + 20], fill=ACCENT)
        draw.text((tx + 12, y), title, font=_font(17, True), fill=TITLE)
        y += 30
        for ln in lines:
            draw.text((tx + 12, y), ln, font=body_f, fill=BODY)
            y += 26
        y += 10

    # 底部编号
    no = f"编号 {e.get('no') or '—'}"
    draw.text((W - pad - _font(15).getlength(no), H - pad - 16), no,
              font=_font(15), fill=MUTE)

    canvas.save(out_path, "PNG")
    return out_path

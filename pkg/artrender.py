# -*- coding: utf-8 -*-
"""英雄 / 怪物 美术卡片渲染。

五个入口：
- render_hero_list    英雄总览（局内小人，含皮肤）
- render_hero_card    单个英雄简介卡（立绘 + 属性 + 技能）
- render_monster_list 怪物总览（按地图分组）
- render_monster_card 单个怪物简介卡（立绘 + 五档数值 + 机制 + 传记）
- render_hero_skins   角色全部立绘（一行三张）
- render_hero_cg      角色全部战斗CG（一行两张）
"""
from __future__ import annotations

import os
import re

from PIL import Image, ImageDraw

from . import artlib, kb
from .cardrender import ACCENT, BG, BODY, MUTE, PANEL_BG, RULE, TITLE, _font, _wrap

GOLD = (198, 148, 60)
STAT_COLOR = (66, 133, 244)


# ---------------------------------------------------------------- 基础绘制 ----
def _fit(im: Image.Image, bw: int, bh: int) -> Image.Image:
    s = min(bw / im.width, bh / im.height)
    return im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)


def _open(path: str) -> Image.Image | None:
    try:
        return Image.open(path).convert("RGBA")
    except Exception:
        return None


def _paste_center(canvas: Image.Image, im: Image.Image, x: int, y: int, w: int, h: int) -> None:
    canvas.paste(im, (x + (w - im.width) // 2, y + (h - im.height) // 2), im)


def _placeholder(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, text="无图") -> None:
    draw.rounded_rectangle([x, y, x + w, y + h], radius=10, fill=(240, 238, 232), outline=RULE)
    f = _font(16)
    tw = f.getlength(text)
    draw.text((x + (w - tw) / 2, y + h / 2 - 10), text, font=f, fill=MUTE)


def _ellipsis(text: str, font, max_w: int) -> str:
    if font.getlength(text) <= max_w:
        return text
    while text and font.getlength(text + "…") > max_w:
        text = text[:-1]
    return text + "…"


def _draw_chips(draw: ImageDraw.ImageDraw, x: int, y: int, chips: list,
                total: int | None = None) -> None:
    """属性小方块：攻击 / 防御 / 生命。

    total 给了（档案卡）就按可用宽度均分撑满整行；否则每块按内容自适应，
    「9999/12000」这种长数值会把方块撑宽，而不是顶出边框。
    """
    f1, f2 = _font(14), _font(26, True)
    gap = 12
    n = len(chips)
    need = [max(84, f2.getlength(str(v)) + 24) for _l, v, _c in chips]
    if total is not None:
        eq = (total - gap * (n - 1)) // n
        # 均分放不下最长那个数值时，退回按需宽度，宁可右侧留白也不让字顶出方块
        widths = [eq] * n if eq >= max(need) else need
    else:
        widths = need
    cx = x
    for i, (label, value, color) in enumerate(chips):
        w = widths[i]
        draw.rounded_rectangle([cx, y, cx + w, y + 62], radius=12,
                               fill=(250, 249, 245), outline=RULE)
        draw.text((cx + 12, y + 6), label, font=f1, fill=MUTE)
        draw.text((cx + 12, y + 24), str(value), font=f2, fill=color)
        cx += w + gap


class Blocks:
    """竖向流式排版：逐块累加高度，最后一次性画。"""

    def __init__(self, width: int, pad: int, top: int):
        self.width = width
        self.pad = pad
        self.y = top
        self.items: list[tuple] = []

    def gap(self, h: int) -> None:
        self.y += h

    def text(self, s: str, font, color=BODY, line_h: int | None = None,
             indent: int = 0, before: int = 0) -> None:
        if not s:
            return
        self.y += before
        lh = line_h or int(font.size * 1.55)
        for ln in _wrap(s, font, self.width - 2 * self.pad - indent):
            self.items.append(("t", ln, font, color, self.pad + indent, self.y, lh))
            self.y += lh

    def field(self, label: str, s: str, font, color=BODY, label_color=None,
              line_h: int | None = None, before: int = 0, indent: int = 8) -> None:
        """左侧小标签 + 右侧正文（正文首行与后续行按同一列对齐）。

        用来并列展示「PVE / PVP」两段说明：标签与正文同字号，不靠灰色区分主次。
        """
        if not s:
            return
        self.y += before
        lh = line_h or int(font.size * 1.55)
        lw = font.getlength(label) + 12
        lines = _wrap(s, font, self.width - 2 * self.pad - indent - lw)
        for i, ln in enumerate(lines):
            if i == 0:
                self.items.append(("t", label, font, label_color or color,
                                   self.pad + indent, self.y, lh))
            self.items.append(("t", ln, font, color, self.pad + indent + lw, self.y, lh))
            self.y += lh

    def heading(self, s: str, color=ACCENT, before: int = 14) -> None:
        self.text(s, _font(20, True), color, line_h=32, before=before)

    def runlines(self, rows: list[list[tuple]], line_h: int = 30, before: int = 0,
                 indent: int = 0) -> None:
        """多色混排：rows 每行是若干 (文字, 字体, 颜色) 段。

        color 传 RGB 就是单色；传颜色列表则按字符做横向渐变（用于 Ultimate）。
        """
        self.y += before
        for runs in rows:
            self.items.append(("run", runs, None, None, self.pad + indent, self.y, line_h))
            self.y += line_h

    def _draw_run(self, draw: ImageDraw.ImageDraw, runs: list[tuple], x: int, y: int):
        cx = x
        for seg in runs:
            text, font, color = seg[0], seg[1], seg[2]
            dy = seg[3] if len(seg) > 3 else 0      # 可选：相对本行的下移量（做右上/右下角标）
            if isinstance(color, (list, tuple)) and len(color) >= 2 and isinstance(color[0], (list, tuple)):
                self._draw_gradient(draw, text, font, color, cx, y + dy)
            else:
                draw.text((cx, y + dy), text, font=font, fill=color)
            cx += font.getlength(text)

    @staticmethod
    def _draw_gradient(draw: ImageDraw.ImageDraw, text: str, font, stops, x: int, y: int):
        """按字符把 stops 里的颜色横向插值，画出渐变文字。"""
        if not text:
            return
        n = max(len(text) - 1, 1)
        seg = (len(stops) - 1) / n
        cx = x
        for i, ch in enumerate(text):
            t = i * seg
            k = min(int(t), len(stops) - 2)
            f = t - k
            a, b = stops[k], stops[k + 1]
            col = tuple(int(a[j] + (b[j] - a[j]) * f) for j in range(3))
            draw.text((cx, y), ch, font=font, fill=col)
            cx += font.getlength(ch)

    def rule(self, before: int = 10) -> None:
        self.y += before
        self.items.append(("r", "", None, None, self.pad, self.y, 0))
        self.y += 8

    def bar(self, label: str, color, before: int = 14) -> None:
        """左侧色条小标题。"""
        self.y += before
        self.items.append(("b", label, _font(20, True), color, self.pad, self.y, 34))
        self.y += 34

    def icon_row(self, items: list, icon: int = 40, line_h: int = 40,
                 name_font=None, before: int = 2) -> None:
        """增益图标网格：图标在上、名字在下居中。

        items 每项是 (icon_path 或 None, 名字, 品质)；品质非空就画筹码圆盘底。
        图标取不到时画一个浅色圆点占位。
        """
        self.icon_grid(items, icon=icon, before=before, name_font=name_font,
                       kind="icons")

    def achieve_grid(self, items: list, icon: int = 64, before: int = 4) -> None:
        """成就图标网格：图标在上、名字在下居中（参考 /app achieve 的圆角图标）。

        items 每项是 (achieve 图标绝对路径 或 None, 中文名)。按格子宽度贪心换行。
        """
        if not items:
            return
        self.y += before
        nf = _font(14)
        pad_x, gap_x, gap_y = 14, 16, 6
        # 名字最多两行，格子宽按名字折行后的最大宽度 + 内边距，至少 icon 宽
        cells = []
        for ip, name in items:
            lines = _wrap(str(name or ""), nf, max(icon, 96))
            tw = max(nf.getlength(ln) for ln in lines) if lines else icon
            cw = max(icon, int(tw)) + pad_x
            ch = icon + 6 + len(lines) * 20
            cells.append((ip, lines, cw, ch))
        rows, cur, w = [], [], 0.0
        avail = self.width - 2 * self.pad
        for c in cells:
            if cur and w + c[2] + gap_x > avail:
                rows.append(cur)
                cur, w = [], 0.0
            cur.append(c)
            w += c[2] + gap_x
        if cur:
            rows.append(cur)
        for row in rows:
            self.items.append(("achieves", row, nf, icon, self.pad, self.y, 0))
            self.y += max(c[3] for c in row) + gap_y

    def card_strip(self, items: list, height: int = 52, gap: int = 8,
                   before: int = 2) -> None:
        """一行卡牌图标，**图下写中文名**。

        items 每项是 (图标路径 或 None, 名字)。名字按格子宽折行，
        一行放不下自动换行；格子宽取「图标宽」和「名字最宽行」的较大者。
        """
        # 没有图的卡也保留（画占位框 + 名字），否则「4 张」只显示 2 个格子
        items = [(p, str(n or "")) for p, n in (items or [])]
        if not items:
            return
        nf = _font(12)
        avail = self.width - 2 * self.pad
        cells = []
        for path, name in items:
            im = _open(path) if path else None
            iw = int(height * 2 / 3) if path is None else height
            if im is not None and im.height:
                iw = max(1, int(im.width * height / im.height))
            lines = _wrap(name, nf, max(iw, 64)) if name else []
            tw = max([nf.getlength(ln) for ln in lines] + [iw])
            cw = int(max(iw, min(tw, 108)))
            if lines:                                  # 按最终格宽重新折行
                lines = _wrap(name, nf, cw)
            ch = height + (6 + len(lines) * 15 if lines else 0)
            cells.append((path, lines, cw, ch, iw))
        rows, cur, w = [], [], 0
        for c in cells:
            if cur and w + c[2] + gap > avail:
                rows.append(cur)
                cur, w = [], 0
            cur.append(c)
            w += c[2] + gap
        if cur:
            rows.append(cur)
        self.y += before
        for row in rows:
            self.items.append(("cards", row, nf, height, self.pad, self.y, 0))
            self.y += max(c[3] for c in row) + 6

    def relic_row(self, items: list, icon: int = 44, line_h: int = 42,
                  name_font=None, before: int = 2) -> None:
        """筹码网格：游戏原始金/紫/蓝圆盘底在上、名字在下居中。

        items 每项是 (no 或 relic dict 可含 icon/quality/name, 名字)。
        与增益网格的区别：用 _relic_tile 画游戏原生的品质圆盘，而不是自绘方底。
        """
        self.icon_grid(items, icon=icon, before=before, name_font=name_font,
                       kind="relics")

    def icon_grid(self, items: list, icon: int = 40, before: int = 4,
                  name_font=None, kind: str = "icons") -> None:
        """图标网格：图标居中在上、名字折行在下方居中（增益与筹码共用）。

        items：kind == "icons"  → 每项 (icon_path 或 None, 名字, 品质)
               kind == "relics" → 每项 (筹码 spec, 名字)
        格子按文字宽度自适应（单行优先），图标居中在上、名字在下居中。
        """
        if not items:
            return
        self.y += before
        nf = name_font or _font(13)
        gap_x, gap_y, pad_x = 16, 8, 8
        tw_max = 150

        def _lines(name: str) -> list:
            lines = _wrap(name, nf, tw_max)
            if len(lines) > 2:  # 只有在名字极长时才折行，多出的并进末行
                lines = [lines[0], "".join(lines[1:])]
            return lines or [""]

        # 每格宽度自适应：优先单行放完，避免「拳击手套 · 高 / 级」这种断字
        cells = []
        for it in items:
            name = str(it[1] or "")
            payload = (it[0], it[2] if len(it) > 2 else "") if kind == "icons" else it[0]
            lines = _lines(name)
            tw = max((nf.getlength(ln) for ln in lines), default=0)
            cw = max(icon, int(tw)) + pad_x
            cells.append((payload, lines, cw, icon + 6 + len(lines) * 17))
        avail = self.width - 2 * self.pad
        rows, cur, w = [], [], 0.0
        for c in cells:
            if cur and w + c[2] + gap_x > avail:
                rows.append(cur)
                cur, w = [], 0.0
            cur.append(c)
            w += c[2] + gap_x
        if cur:
            rows.append(cur)
        for row in rows:
            self.items.append(("grid", row, nf, (kind, icon), self.pad, self.y, 0))
            self.y += max(c[3] for c in row) + gap_y

    def draw(self, canvas: Image.Image, draw: ImageDraw.ImageDraw) -> None:
        for kind, s, font, color, x, y, lh in self.items:
            if kind == "t":
                draw.text((x, y), s, font=font, fill=color)

            elif kind == "coin":
                # 星币图标 + 数字（赏金）
                # 星币图标：优先用插件自带 assets/coin.png（主人 p 过的圆圈+星星），
                # 没有再退回游戏素材 misc/coin.png
                _own = os.path.join(_OWN_ICON_DIR, "coin.png")
                icon_p = _own if os.path.exists(_own) else artlib.icon("misc", "coin.png")
                im = _open(icon_p) if icon_p else None
                size = 22
                if im:
                    canvas.paste(_fit(im, size, size), (int(x), int(y)), _fit(im, size, size))
                draw.text((x + size + 4, y), str(s), font=_font(17, True), fill=GOLD)
            elif kind == "r":
                # 两栏布局时 items 的 x 已被整体右移，横线也要跟着走，
                # 否则会从画布最左边画起、横穿立绘
                draw.line([x, y, x + (self.width - 2 * self.pad), y],
                          fill=RULE, width=1)
            elif kind == "b":
                draw.rectangle([x, y + 7, x + 6, y + 30], fill=color)
                draw.text((x + 16, y + 3), s, font=font, fill=TITLE)
            elif kind == "chips":
                # 四块一排（档案卡 / 局内卡 / 建议卡）撑满整行；三块沿用按需宽度
                fill = len(s) >= 4
                _draw_chips(draw, x, y, s, (self.width - 2 * self.pad) if fill else None)
            elif kind == "run":
                self._draw_run(draw, s, x, y)
            elif kind == "grid":
                self._draw_grid(canvas, draw, s, x, y, font, color, lh)
            elif kind == "cards":
                self._draw_cards(canvas, draw, s, x, y, font, lh)
            elif kind == "achieves":
                self._draw_achieves(canvas, draw, s, x, y, font, color, lh)

    def _draw_cards(self, canvas: Image.Image, draw: ImageDraw.ImageDraw,
                    row: list, x: int, y: int, meta, lh: int) -> None:
        """画一行卡牌：图标按高度缩放并居中，名字折行写在图下方。"""
        nf = meta if meta is not None else _font(12)
        height = lh or 52
        cx = int(x)
        for path, lines, cw, _ch, iw in row:
            ix = cx + (cw - iw) // 2
            im = _open(path) if path else None
            if im is None:                       # 占位：浅底 + 虚线感边框
                draw.rounded_rectangle([ix, int(y), ix + iw, int(y) + height],
                                       radius=4, fill=(236, 233, 226), outline=RULE)
            elif im is not None:
                try:
                    th = _fit(im, iw, height)
                    canvas.paste(th, (ix, int(y)), th)
                except Exception:      # noqa: BLE001
                    pass
            ty = int(y) + height + 4
            for ln in lines:
                draw.text((cx + (cw - nf.getlength(ln)) / 2, ty), ln, font=nf, fill=BODY)
                ty += 15
            cx += cw + 8

    def _draw_grid(self, canvas: Image.Image, draw: ImageDraw.ImageDraw,
                   row: list, x: int, y: int, name_font, meta, lh: int) -> None:
        """画一格：图标在上居中，名字折行在下方居中。

        meta 是 (kind, icon)：kind=icons 画 buff 图标，kind=relics 画筹码品质圆盘。
        """
        kind, icon = meta
        cx = int(x)
        for payload, lines, cw, _ch in row:
            ix = cx + (cw - icon) // 2
            if kind == "relics":
                _relic_tile(canvas, draw, payload, ix, int(y), icon, 0.80)
            else:
                ip, q = payload
                # 品质底：一律用插件自带的游戏原生圆盘（assets/relicbase/），不再自绘
                base = artlib.relic_base(q) if q else None
                im_base = _open(base) if base else None
                if im_base is not None:
                    b = _fit(im_base, icon, icon)
                    canvas.paste(b, (ix + (icon - b.width) // 2,
                                     int(y) + (icon - b.height) // 2), b)
                im = _open(ip) if ip else None
                if im:
                    inner = int(icon * 0.72) if im_base is not None else icon - 8
                    _paste_center(canvas, _fit(im, inner, inner),
                                  ix, int(y), icon, icon)
                else:
                    draw.ellipse([ix + 4, int(y) + 4, ix + icon - 4, int(y) + icon - 4],
                                 fill=(238, 235, 228), outline=RULE)
            ty = int(y) + icon + 6
            for ln in lines:
                draw.text((cx + (cw - name_font.getlength(ln)) // 2, ty), ln,
                          font=name_font, fill=BODY)
                ty += 17
            cx += cw + 16

    def _draw_achieves(self, canvas: Image.Image, draw: ImageDraw.ImageDraw,
                       row: list, x: int, y: int, name_font, icon: int, lh: int) -> None:
        """画一行成就格子：圆角图标在上、名字在下居中。"""
        cx = int(x)
        for ip, lines, cw, ch in row:
            pic = _round_pic(ip, icon, 14) if ip else None
            if pic:
                canvas.paste(pic, (cx + (cw - icon) // 2, int(y)), pic)
            else:
                _placeholder(draw, cx + (cw - icon) // 2, int(y), icon, icon)
            ty = int(y) + icon + 6
            for ln in lines:
                draw.text((cx + (cw - name_font.getlength(ln)) // 2, ty), ln,
                          font=name_font, fill=BODY)
                ty += 20
            cx += cw + 16

    @property
    def height(self) -> int:
        return self.y


# ------------------------------------------------------------ 皮肤标签 ----
# wiki「皮肤名1/2/3…」与素材后缀 `_01`/`_02` 一一对应（已用照、帕露南的立绘逐张核对）；
# `_Max` 是羁绊外观，wiki 没有单独命名。
#
# 品质（Sapphire / Amethyst / Emerald / Platinum / Ultimate）= 皮肤稀有度，也是获取方式，
# 游戏里就是立绘底部那条彩色绶带。标签一律保留英文原文，只按稀有度换颜色：
#   Sapphire 商店常售 / Amethyst 限时活动 / Emerald 通行证
#   Platinum 限时直购 / Ultimate 点灯皮肤（带额外战斗特效：背景、音乐）
#   羁绊皮肤（Max）不设品质，满羁绊免费解锁
QUALITY_GET = {
    "Sapphire": "商店常售",
    "Amethyst": "限时活动",
    "Emerald": "通行证",
    "Platinum": "限时直购",
    "Ultimate": "点灯皮肤·带战斗特效",
}

# 各稀有度的字色（取自游戏绶带配色，压暗到浅底上可读）
QUALITY_COLOR = {
    "Sapphire": (32, 146, 198),
    "Amethyst": (158, 82, 188),
    "Emerald": (30, 156, 128),
    "Platinum": (206, 128, 56),
}
# 究极没有单色：绶带本身就是渐变的，用四段渐变还原
QUALITY_GRADIENT = {
    "Ultimate": [(44, 168, 214), (66, 190, 152), (236, 178, 68), (218, 108, 166)],
}


_SERIF_CACHE: dict = {}


def _serif_font(size: int, weight: int = 600):
    """/app map 同款衬线字体（Noto Serif SC Semibold）。

    优先系统变量字体，其次插件自带的 fonts/NotoSerifSC-voice.ttf，最后退回黑体。
    """
    key = ("serif", size, weight)
    if key in _SERIF_CACHE:
        return _SERIF_CACHE[key]
    from PIL import ImageFont

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    font = None
    for path, vary in (("C:/Windows/Fonts/NotoSerifSC-VF.ttf", True),
                       (os.path.join(here, "fonts", "NotoSerifSC-voice.ttf"), False)):
        if not os.path.exists(path):
            continue
        try:
            font = ImageFont.truetype(path, size)
            if vary:
                try:
                    font.set_variation_by_name("SemiBold")
                except Exception:      # noqa: BLE001
                    font.set_variation_by_axes([weight])
            break
        except Exception:      # noqa: BLE001
            font = None
    if font is None:
        font = _font(size, True)
    _SERIF_CACHE[key] = font
    return font


def _quality_tag(q) -> str:
    """品质标签：保留英文原文（首字母规范成大写），空值返回空串。"""
    q = str(q or "").strip()
    if not q:
        return ""
    return q[:1].upper() + q[1:]


def _quality_get(q) -> str:
    """品质对应的获取途径，没有该品质返回空串。"""
    return QUALITY_GET.get(_quality_tag(q), "")


def _quality_style(q):
    """品质的字色：单色返回 RGB，渐变返回颜色列表，未知返回 None。"""
    q = _quality_tag(q)
    if q in QUALITY_GRADIENT:
        return QUALITY_GRADIENT[q]
    return QUALITY_COLOR.get(q)


def _skin_tags(hero: dict | None, sfx: str) -> tuple[str, str]:
    """返回 (主标签, 副标签)。

    主标签 = 皮肤名（原始 / 羁绊 / 皮肤 NN 兜底），副标签 = 品质。
    """
    s = str(sfx or "").strip()
    if not s:
        return "原始", ""
    if s.lower() == "max":
        return "羁绊", ""
    for it in (hero or {}).get("skins") or []:
        if str(it.get("no") or "").zfill(2) == s.zfill(2):
            return str(it.get("name") or f"皮肤 {s}"), _quality_tag(it.get("quality"))
    return f"皮肤 {s}", ""


# ---------------------------------------------------------------- 英雄总览 ----
def hero_list_cells() -> list[tuple[str, str, str | None]]:
    """[(名字, 皮肤标签, 图片路径)]，按角色编号排序；总览只取原始皮肤。"""
    cells = []
    for h in sorted(kb.heroes().values(), key=lambda x: int(x["id"])):
        arts = artlib.hero_chibi(h["id"], first=True)
        if not arts:
            cells.append((h["name"], str(h["id"]), None))
            continue
        sfx, pick = next(((s, p) for s, p in arts if s == ""), arts[0])
        cells.append((h["name"], str(h["id"]), pick))
    return cells


def render_hero_list(out_path: str, cols: int = 6) -> str:
    cells = hero_list_cells()
    thumb_w, thumb_h = 116, 156
    pad, gap, margin = 6, 10, 24
    cell_w = thumb_w + pad * 2
    cell_h = pad + thumb_h + 40 + pad
    header_h, title_h = 66, 42

    groups = []
    cur: list[tuple] = []
    for c in cells:
        cur.append(c)
        if len(cur) == cols:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)

    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    n_hero = len({c[0] for c in cells})
    H = margin + header_h + len(groups) * (cell_h + gap) + margin - gap

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)

    draw.text((margin, margin), "星趴英雄图鉴", font=_font(30, True), fill=TITLE)
    info = f"{n_hero} 位 · 数字为角色 ID（皮肤与立绘见 /app skin 名字）"
    draw.text((margin + _font(30, True).getlength("星趴英雄图鉴") + 16, margin + 8),
              info, font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 14, W - margin, margin + header_h - 14], fill=RULE)

    name_font = _font(15, True)
    tag_font = _font(12)
    y = margin + header_h
    for row in groups:
        for i, (name, tag, path) in enumerate(row):
            x = margin + i * (cell_w + gap)
            draw.rectangle([x, y, x + cell_w, y + cell_h], fill=PANEL_BG, outline=RULE)
            im = _open(path) if path else None
            if im:
                _paste_center(canvas, _fit(im, thumb_w, thumb_h), x + pad, y + pad, thumb_w, thumb_h)
            else:
                _placeholder(draw, x + pad, y + pad, thumb_w, thumb_h)
            nm = _ellipsis(name, name_font, cell_w - 8)
            draw.text((x + (cell_w - name_font.getlength(nm)) / 2, y + pad + thumb_h + 4),
                      nm, font=name_font, fill=TITLE)
            tg = _ellipsis(tag, tag_font, cell_w - 8)
            draw.text((x + (cell_w - tag_font.getlength(tg)) / 2, y + pad + thumb_h + 25),
                      tg, font=tag_font, fill=MUTE)
        y += cell_h + gap

    canvas.save(out_path, "PNG")
    return out_path


# ---------------------------------------------------------------- 英雄简介卡 ----


def render_hero_card(hero: dict, out_path: str, max_bio: int = 5) -> str:
    """角色卡：左栏立绘、右栏说明（两栏布局，避免长条形）。"""
    PAD = 28
    LW = 430                      # 左栏立绘宽度
    RW = 584                      # 右栏正文宽度（与旧版正文宽度一致，换行不变）
    W = PAD + LW + PAD + RW + 2 * PAD

    portrait = None
    for sfx, path in artlib.hero_portraits(hero["id"]):
        if sfx == "":
            portrait = path
            break

    img = _open(portrait) if portrait else None
    if img:
        img = _fit(img, LW, 1400)

    blocks = Blocks(RW + 2 * PAD, PAD, 0)

    # 标题
    blocks.y = PAD
    blocks.items.append(("t", hero["name"], _font(34, True), TITLE, PAD, blocks.y, 46))
    blocks.y += 46
    if hero.get("title"):
        blocks.items.append(("t", hero["title"], _font(19, True), ACCENT, PAD, blocks.y, 28))
        blocks.y += 28
    if hero.get("org"):
        blocks.items.append(("t", f"从属：{hero['org']}", _font(15), MUTE, PAD, blocks.y, 24))
        blocks.y += 24

    # 属性条
    blocks.y += 12
    chip_y = blocks.y
    chips = [("攻击", hero.get("atk", 0), ACCENT), ("防御", hero.get("def", 0), STAT_COLOR),
             ("生命", hero.get("hp", 0), (74, 175, 120))]
    blocks.items.append(("chips", chips, None, None, PAD, chip_y, 62))
    blocks.y += 62 + 8

    # 简介
    bio = "\n".join([b for b in hero.get("bio") or []])
    if bio:
        blocks.heading("人物简介")
        lines = bio.split("\n")
        shown = lines[:max_bio]
        text = "\n".join(shown)
        if len(lines) > max_bio:
            text += "…"
        blocks.text(text, _font(18), BODY, line_h=30)

    # 技能
    sk = kb.hero_skills(hero["id"])
    if sk:
        blocks.heading("技能")
        for s in sk:
            cd = f"（冷却 {s['cd']}）" if s.get("cd") else ""
            blocks.text(f"【{s['kind']}】{s['name']}{cd}", _font(20, True), TITLE,
                        line_h=34, before=8)
            pve = str(s.get("pve") or "").strip()
            pvp = str(s.get("pvp") or "").strip()
            if pve and pvp and pve != pvp:
                # PVE 在前、PVP 在后，同字号同色并排（PVE 是合作/单机版的差异描述）
                blocks.field("PVE", pve, _font(18), BODY, label_color=TITLE, line_h=30)
                blocks.field("PVP", pvp, _font(18), BODY, label_color=TITLE,
                             line_h=30, before=4)
            elif pve or pvp:
                # 只有一种模式：也标出来，免得看不出是 PVE 还是 PVP
                label = "PVE" if pve else "PVP"
                blocks.field(label, pve or pvp, _font(18), BODY,
                             label_color=TITLE, line_h=30)
            else:
                blocks.text("", _font(18), BODY, line_h=30, indent=8)

    # 皮肤（品质标签保留英文，按稀有度上色；顺序同样按稀有度升序，最高在最后）
    # 皮肤列表：只列有名字的皮肤（原始 / 羁绊不参与），按稀有度升序，最稀有排最后
    skins = sorted(hero.get("skins") or [],
                   key=lambda it: (SKIN_RANK.get(_quality_tag(it.get("quality")), 0),
                                   int(str(it.get("no") or "0").zfill(2) or 0)))
    if skins:
        blocks.heading("皮肤")
        f17, fq, room = _font(17), _serif_font(15), RW
        # 按整套皮肤换行，避免把「04 球队经理」从中间劈开
        rows: list[list[tuple]] = []
        cur: list[tuple] = []
        cur_w = 0.0
        for idx, it in enumerate(skins, 1):
            # 序号按列表位置重编（01 起），与 /app skin 里皮肤的先后顺序一致
            no = f"{idx:02d}"
            q = _quality_tag(it.get("quality"))
            seg = [(f"{no} {it['name']}", f17, BODY)]
            if q:
                seg.append((" " + q, fq, _quality_style(q) or MUTE))
            seg_w = sum(f.getlength(t) for t, f, _c in seg)
            sep = f17.getlength("、")
            add_w = seg_w + (sep if cur else 0)
            if cur and cur_w + add_w > room:
                rows.append(cur)
                cur, cur_w, add_w = [], 0.0, seg_w
            if cur:
                cur.append(("、", f17, MUTE))
            cur.extend(seg)
            cur_w += add_w
        if cur:
            rows.append(cur)
        blocks.runlines(rows, line_h=28)

        tips, seen = [], set()
        for it in skins:
            q = _quality_tag(it.get("quality"))
            g = _quality_get(q)
            if g and q not in seen:
                seen.add(q)
                tips.append((q, g))
        if tips:
            # 说明行也按整套换行（英文品质名不能被劈成 Sapph／ire）
            f14, f14b = _font(14), _serif_font(14)
            pre = "皮肤稀有度＝获取方式："
            rows2: list[list[tuple]] = []
            cur2: list[tuple] = [(pre, f14, MUTE)]
            w2 = f14.getlength(pre)
            sepw = f14.getlength("　")
            for q, g in tips:
                seg = [(q, f14b, _quality_style(q) or MUTE), (" " + g, f14, MUTE)]
                seg_w = sum(f.getlength(t) for t, f, _c in seg)
                if len(cur2) > 1 and w2 + seg_w + sepw > room:
                    rows2.append(cur2)
                    cur2, w2 = [], 0.0
                if cur2:
                    cur2.append(("　", f14, MUTE))
                    w2 += sepw
                cur2.extend(seg)
                w2 += seg_w
            if cur2:
                rows2.append(cur2)
            blocks.runlines(rows2, line_h=24, before=4)

    # 台词
    if hero.get("quote"):
        blocks.rule(before=14)
        blocks.text("“" + hero["quote"] + "”", _font(16), MUTE, line_h=27)

    panel_h = blocks.y + PAD
    total_h = max(panel_h, (img.height + 2 * PAD) if img else 0, 420)

    canvas = Image.new("RGB", (W, total_h), BG)
    draw = ImageDraw.Draw(canvas)

    # 左栏：立绘（垂直居中）
    if img:
        canvas.paste(img, (PAD + (LW - img.width) // 2,
                           max(PAD, (total_h - img.height) // 2)), img)

    # 右栏：说明面板
    px = PAD + LW + PAD
    draw.rectangle([px, 0, W - PAD // 2, total_h], fill=PANEL_BG, outline=RULE)
    moved = Blocks(RW + 2 * PAD, PAD, 0)
    for kind, s_, font, color, x, y, h in blocks.items:
        moved.items.append((kind, s_, font, color, x + px, y, h))
    moved.draw(canvas, draw)

    canvas.save(out_path, "PNG")
    return out_path


# ---------------------------------------------------------------- 怪物总览 ----
def _map_order() -> list[str]:
    names = [m["name"] for m in (kb.index().get("maps") or [])]
    if names:
        return names
    seen = []
    for m in kb.monsters():
        for x in m.get("maps") or []:
            if x not in seen:
                seen.append(x)
    return seen


def render_monster_list(out_path: str, cols: int = 6) -> str:
    groups_all = kb.monster_groups()          # [[主形态, 其他形态...], ...]
    total_forms = sum(len(g) for g in groups_all)

    covered: list[str] = []
    for g in groups_all:
        for m in g:
            for x in (m.get("maps") or []):
                if x not in covered:
                    covered.append(x)
    order = [n for n in _map_order() if n in covered]
    order += [x for x in covered if x not in order]

    groups: list[tuple[str, list[list[dict]]]] = []
    for name in order:
        pick = [g for g in groups_all if any(name in (m.get("maps") or []) for m in g)]
        if pick:
            groups.append((name, pick))

    # 每张地图的怪物排成一行（不折行），列数取最挤的那张图
    cols = max([cols] + [len(g[1]) for g in groups])

    thumb_w, thumb_h = 104, 104
    pad, gap, margin = 6, 10, 24
    cell_w = thumb_w + pad * 2
    cell_h = pad + thumb_h + 42 + pad
    header_h, sec_h = 66, 46

    rows_total = sum((len(g[1]) + cols - 1) // cols for g in groups)
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = (margin + header_h + len(groups) * sec_h + rows_total * (cell_h + gap)
         + len(groups) * 12 + margin)

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    title_f = _font(30, True)
    draw.text((margin, margin), "星趴怪物图鉴", font=title_f, fill=TITLE)
    caption = f"{len(groups_all)} 种 · {total_forms} 形态"
    if total_forms > len(groups_all):
        caption += "（同名多形态合并）"
    caption += " · 按地图分类"
    draw.text((margin + title_f.getlength("星趴怪物图鉴") + 16, margin + 8),
              caption, font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 14, W - margin, margin + header_h - 14], fill=RULE)

    name_f, no_f = _font(14, True), _font(12)
    sec_f = _font(21, True)
    y = margin + header_h
    for name, pick in groups:
        draw.rectangle([margin, y + 6, margin + 6, y + sec_h - 12], fill=ACCENT)
        draw.text((margin + 18, y + 4), name, font=sec_f, fill=TITLE)
        cnt = f"{len(pick)} 种"
        draw.text((W - margin - sec_f.getlength(cnt), y + 9), cnt, font=sec_f, fill=MUTE)
        y += sec_h

        for i, g in enumerate(pick):
            r, c = divmod(i, cols)
            x = margin + c * (cell_w + gap)
            yy = y + r * (cell_h + gap)
            draw.rectangle([x, yy, x + cell_w, yy + cell_h], fill=PANEL_BG, outline=RULE)
            head = g[0]
            path = None
            for m in g:
                path = artlib.monster_portrait(m["no"])
                if path:
                    break
            im = _open(path)
            if im:
                _paste_center(canvas, _fit(im, thumb_w, thumb_h), x + pad, yy + pad, thumb_w, thumb_h)
            else:
                _placeholder(draw, x + pad, yy + pad, thumb_w, thumb_h)
            nm = _ellipsis(head["name"], name_f, cell_w - 8)
            draw.text((x + (cell_w - name_f.getlength(nm)) / 2, yy + pad + thumb_h + 4),
                      nm, font=name_f, fill=TITLE)
            no = " / ".join(str(m["no"]) for m in g)
            no = _ellipsis(no, no_f, cell_w - 8)
            draw.text((x + (cell_w - no_f.getlength(no)) / 2, yy + pad + thumb_h + 24),
                      no, font=no_f, fill=MUTE)
        y += ((len(pick) + cols - 1) // cols) * (cell_h + gap) + 12

    canvas.save(out_path, "PNG")
    return out_path


# ---------------------------------------------------------------- 怪物简介卡 ----
_STAT_ICONS = {
    "攻击": ("relic", "UT_Relic_Attack.png"),
    "防御": ("relic", "UT_Relic_Defend.png"),
    "生命": ("relic", "UT_Relic_Hp.png"),
}
_STAT_ICON_CACHE: dict = {}


_OWN_ICON_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")


def _own_icon(fn: str, size: int):
    """插件自带图标（主人 p 好的），没有就返回 None。"""
    p = os.path.join(_OWN_ICON_DIR, fn)
    if not os.path.exists(p):
        return None
    im = _open(p)
    return _fit(im, size, size) if im else None


def _stat_icon(name: str, size: int = 18):
    """攻/防/血小图标：优先插件自带 assets/{atk,def,hp}.png，退回游戏筹码图标。"""
    if name in _STAT_ICON_CACHE:
        return _STAT_ICON_CACHE[name]
    own = {"攻击": "atk.png", "防御": "def.png", "生命": "hp.png"}.get(name, "")
    im = _own_icon(own, size) if own else None
    if im is None:
        cat, fn = _STAT_ICONS.get(name, ("", ""))
        if cat:
            p = artlib.icon(cat, fn)
            if p:
                im = _open(p)
                if im:
                    im = _fit(im, size, size)
    _STAT_ICON_CACHE[name] = im
    return im


def _stats_table(draw, x: int, y: int, stats: dict, width: int, canvas=None) -> int:
    """五档数值表：难度 / 攻 / 防 / 血（攻防血带图标）。返回占用高度。"""
    order = [d for d in ("普通", "困难", "噩梦", "疯狂", "极限") if d in stats]
    if not order:
        return 0
    f = _font(16)
    hf = _font(15, True)
    row_h = 26
    col_w = [width * 0.34, width * 0.22, width * 0.22, width * 0.22]
    draw.rectangle([x, y, x + width, y + row_h], fill=(247, 245, 240))
    head = "难度", "攻击", "防御", "生命"
    cx = x
    centers = []          # 每列表头「图标 + 文字」的视觉中心，数值按这个居中
    for i, t in enumerate(head):
        tx = cx + 8
        block_w = hf.getlength(t)
        if i > 0:
            ic = _stat_icon(t)
            if ic is not None and canvas is not None:
                canvas.paste(ic, (int(cx + 6), int(y + 3)), ic)
                tx = cx + 6 + ic.width + 4
                block_w = ic.width + 4 + hf.getlength(t)
        draw.text((tx, y + 4), t, font=hf, fill=MUTE)
        centers.append(cx + 6 + block_w / 2 if i > 0 else None)
        cx += col_w[i]
    yy = y + row_h
    for d in order:
        s = stats[d]
        draw.line([x, yy, x + width, yy], fill=RULE)
        cx = x
        vals = [d, str(s.get("atk")), str(s.get("def")), str(s.get("hp"))]
        for i, v in enumerate(vals):
            if i == 0 or centers[i] is None:
                draw.text((cx + 8, yy + 4), v, font=f, fill=TITLE if i == 0 else BODY)
            else:
                draw.text((centers[i], yy + 3), v, font=f, fill=BODY, anchor="ma")
            cx += col_w[i]
        yy += row_h
    draw.rectangle([x, y, x + width, yy], outline=RULE)
    return yy - y


def _form_label(m: dict) -> str:
    """从称号里读形态名（敌方 / 友方）。"""
    t = str(m.get("title") or "")
    for key in ("友方", "敌方"):
        if key in t:
            return f"{key}形态"
    return ""


def render_monster_card(m: dict, out_path: str, difficulty: str = "普通",
                        forms: list[dict] | None = None) -> str:
    """单只怪物简介卡。forms 传入同一名字的多个形态时会合并成一张卡。"""
    from .skilltext import clean_game_text

    forms = list(forms) if forms else [m]
    if m not in forms:
        forms.insert(0, m)
    main = forms[0]
    multi = len(forms) > 1

    PAD, LW, RW = 28, 380, 584
    W = PAD + LW + PAD + RW + 2 * PAD

    img = None
    for f in forms:
        img = _open(artlib.monster_portrait(f.get("no")))
        if img:
            break
    if img:
        img = _fit(img, LW, 1200)

    blocks = Blocks(RW + 2 * PAD, PAD, PAD)
    blocks.items.append(("t", main["name"], _font(34, True), TITLE, PAD, blocks.y, 46))
    blocks.y += 46

    sub = []
    # 称号不再显示（主人要求）：只留编号与形态标签
    nos = " / ".join(str(f.get("no")) for f in forms if f.get("no"))
    if nos:
        sub.append(f"No.{nos}")
    if multi:
        sub.append(" / ".join(_form_label(f) or "敌方形态" for f in forms))
    if sub:
        sub_text = "  ".join(sub)
        sub_font = _font(19, True)
        blocks.items.append(("t", sub_text, sub_font, ACCENT, PAD, blocks.y, 30))
        coin = str(main.get("coin") or "").strip()
        if coin and coin not in ("/", "-"):
            cx = PAD + sub_font.getlength(sub_text) + 10
            blocks.items.append(("coin", coin, None, None, cx, blocks.y + 3, 26))
        blocks.y += 30

    note = artlib.art_note(main.get("no"))
    if note:
        blocks.text("※ " + note, _font(14), MUTE, line_h=22, before=2)

    def clean_lines(body):
        out = []
        for x in (body or []):
            t = clean_game_text(x)
            t = re.sub(r"^\s*(?:\d+[.、)]|[-·])\s*", "", t)
            if t and t != "无":
                out.append(t)
        return out

    def section(title: str, body):
        lines = clean_lines(body)
        if not lines:
            return
        blocks.heading(title, before=12 if multi else 14)
        for line in lines[:8]:
            blocks.text("· " + line, _font(18), BODY, line_h=30, indent=6)

    for idx, f in enumerate(forms):
        if multi:
            label = _form_label(f) or "敌方形态"
            blocks.bar(f"{label} · No.{f.get('no')}", GOLD if label.startswith("友方") else ACCENT,
                       before=18 if idx == 0 else 14)
        for line in _form_meta_lines(f):
            blocks.items.append(("t", line, _font(15), MUTE, PAD, blocks.y, 24))
            blocks.y += 24

        stats = f.get("stats") or {}
        if stats:
            if not multi:
                blocks.heading("数值（五档）", before=12)
            blocks.y += 2
            blocks.items.append(("table", stats, None, None, PAD, blocks.y, 0))
            blocks.y += 26 * (len(stats) + 1)

        # 顺序统一：数值 → 游戏机制 → 主动技能 → 被动技能 → 传记（Boss 形态放被动之后）
        if f.get("mech"):
            section("游戏机制", f["mech"])
        if f.get("active") and f["active"] != "无":
            section(f"【主动】{f['active']}", f.get("active_desc"))
        if f.get("passive") and f["passive"] != "无":
            section(f"【被动】{f['passive']}", f.get("passive_desc"))
        if f.get("passive2") and f["passive2"] != "无":
            section(f"【被动】{f['passive2']}", f.get("passive2_desc"))
        boss = f.get("boss")
        if boss:
            head = f"【Boss 形态】{boss.get('name') or '强化形态'}"
            section(head, boss.get("desc"))

    bio = []
    for f in forms:
        for b in (f.get("bio") or []):
            t = clean_game_text(b)
            if t and t != f.get("name") and t not in bio:
                bio.append(t)
    if bio:
        blocks.heading("传记")
        blocks.text("\n".join(bio[:3]), _font(17), BODY, line_h=28)

    maps = []
    for f in forms:
        for x in (f.get("maps") or []):
            if x not in maps:
                maps.append(x)
    if maps:
        blocks.heading("出没地图")
        blocks.text("、".join(maps), _font(16), MUTE, line_h=27)

    panel_h = blocks.y + PAD
    total_h = max(panel_h, (img.height + 2 * PAD) if img else 0, 420)
    canvas = Image.new("RGB", (W, total_h), BG)
    draw = ImageDraw.Draw(canvas)

    # 左栏：立绘（垂直居中）
    if img:
        canvas.paste(img, (PAD + (LW - img.width) // 2,
                           max(PAD, (total_h - img.height) // 2)), img)

    # 右栏：说明面板
    px = PAD + LW + PAD
    draw.rectangle([px, 0, W - PAD // 2, total_h], fill=PANEL_BG, outline=RULE)

    moved = Blocks(RW + 2 * PAD, PAD, 0)
    for kind, s_, font, color, x, y, h in blocks.items:
        if kind == "table":
            _stats_table(draw, x + px, y, s_, RW, canvas)
        else:
            moved.items.append((kind, s_, font, color, x + px, y, h))
    moved.draw(canvas, draw)

    canvas.save(out_path, "PNG")
    return out_path


def _form_meta_lines(f: dict) -> list[str]:
    """表头小字行。

    标签 / 赏金不再单独列：赏金改成星币图标放在 No. 后面（见 render_monster_card），
    标签也不再显示。
    """
    return []


# ---------------------------------------------------------------- 立绘总览 ----
SKIN_RANK = {
    "Sapphire": 1,
    "Amethyst": 2,
    "Emerald": 3,
    "Platinum": 4,
    "Ultimate": 5,
}


def _skin_rank(hero: dict, sfx: str) -> int:
    """皮肤稀有度权重（越大越稀有），查不到算 0。"""
    for it in (hero or {}).get("skins") or []:
        if str(it.get("no") or "").zfill(2) == str(sfx or "").zfill(2):
            return SKIN_RANK.get(_quality_tag(it.get("quality")), 0)
    return 0


def hero_skin_sets(hero: dict) -> list[tuple[str, str, str | None, str | None]]:
    """[(皮肤后缀, 标签, 局内小人路径, 立绘路径)]：原始在最前，其次 01…，最后 Max。"""
    chibi = dict(artlib.hero_chibi(hero["id"]))
    ports = dict(artlib.hero_portraits(hero["id"]))

    def key(s):
        s = str(s or "")
        if s == "":
            return (0, 0, 0)                       # 原始皮肤永远最前
        if s.lower() == "max":
            return (2, 0, 0)                       # 羁绊皮肤永远最后
        try:
            no = int(s)
        except ValueError:
            return (3, 0, s)
        # 中间：按稀有度升序（最高排最后），同稀有度按序号
        return (1, _skin_rank(hero, s), no)

    out = []
    for sfx in sorted(set(chibi) | set(ports), key=key):
        out.append((sfx, _skin_tags(hero, sfx)[0], chibi.get(sfx), ports.get(sfx)))
    return out


def render_hero_skins(hero: dict, out_path: str, cols: int = 3,
                      cell_w: int = 380, cell_h: int = 540) -> str:
    """皮肤总览：第一段是局内小人各皮肤（一行），第二段是立绘（一行三张）。"""
    chibi_map = dict(artlib.hero_chibi(hero["id"]))
    port_map = dict(artlib.hero_portraits(hero["id"]))
    order = [sfx for sfx, _lab, _c, _p in hero_skin_sets(hero)]
    ports = [(sfx, port_map[sfx]) for sfx in order if sfx in port_map]
    chibis = [(sfx, chibi_map[sfx]) for sfx in order if sfx in chibi_map]
    if not ports and not chibis:
        raise FileNotFoundError("没有找到该角色的立绘")

    pad, gap, margin = 8, 16, 26
    label_h, header_h, sec_h = 46, 62, 46

    # 立绘一行排开（不换行）：张数多就把格子收窄，最少 240px，再挤就整幅加宽
    n = len(ports)
    base_w = 1224
    if n:
        cw = int(min(cell_w, max(240, (base_w - 2 * margin - (n - 1) * gap) / n)))
        ch = int(cw * 1.42)
        W = margin * 2 + n * cw + (n - 1) * gap
    else:
        cw, ch, W = cell_w, cell_h, base_w

    chibi_h = 220
    H = margin + header_h
    if chibis:
        H += sec_h + chibi_h + 32 + gap
    if n:
        H += sec_h + ch + label_h
    H += margin

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    tf = _font(28, True)
    head = f"{hero['name']} · 皮肤"
    draw.text((margin, margin), head, font=tf, fill=TITLE)
    info = f"小人 {len(chibis)} 款 · 立绘 {len(ports)} 张"
    draw.text((margin + tf.getlength(head) + 14, margin + 6), info, font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 16, W - margin, margin + header_h - 16], fill=RULE)

    name_f, tag_f = _font(17, True), _font(13)
    sec_f, lab_f = _font(20, True), _font(15, True)
    y = margin + header_h

    def section(title: str, count: str) -> None:
        nonlocal y
        draw.rectangle([margin, y + 6, margin + 5, y + sec_h - 12], fill=ACCENT)
        draw.text((margin + 16, y + 2), title, font=sec_f, fill=TITLE)
        draw.text((W - margin - sec_f.getlength(count), y + 6), count, font=sec_f, fill=MUTE)
        y += sec_h

    if chibis:
        section("局内小人", f"{len(chibis)} 款")
        n = len(chibis)
        cw = (W - 2 * margin - (n - 1) * gap) // n
        box_h = chibi_h + 32
        for i, (sfx, path) in enumerate(chibis):
            x = margin + i * (cw + gap)
            draw.rectangle([x, y, x + cw, y + box_h], fill=PANEL_BG, outline=RULE)
            im = _open(path)
            iw, ih = cw - pad * 2, chibi_h - pad * 2
            if im:
                _paste_center(canvas, _fit(im, iw, ih), x + pad, y + pad, iw, ih)
            else:
                _placeholder(draw, x + pad, y + pad, iw, ih)
            # 小人一格较窄，只写皮肤名；品质在下面的立绘那行用彩色英文标出
            lab = _ellipsis(_skin_tags(hero, sfx)[0], lab_f, cw - 12)
            draw.text((x + (cw - lab_f.getlength(lab)) / 2, y + chibi_h + 4),
                      lab, font=lab_f, fill=TITLE if not sfx else ACCENT)
        y += box_h + gap

    if ports:
        section("立绘", f"{len(ports)} 张")
        for i, (sfx, path) in enumerate(ports):
            x = margin + i * (cw + gap)
            yy = y
            draw.rectangle([x, yy, x + cw, yy + ch + label_h], fill=PANEL_BG, outline=RULE)
            im = _open(path)
            iw, ih = cw - pad * 2, ch - pad * 2
            if im:
                _paste_center(canvas, _fit(im, iw, ih), x + pad, yy + pad, iw, ih)
            else:
                _placeholder(draw, x + pad, yy + pad, iw, ih)
            lab = _skin_tags(hero, sfx)[0]
            name = _ellipsis(f"{hero['name']} · {lab}", name_f, cw - 16)
            draw.text((x + pad, yy + ch + 6), name, font=name_f, fill=TITLE)
            q = _skin_tags(hero, sfx)[1]
            sy = yy + ch + 26
            cx, right = x + pad, x + cw - 10
            if q:
                col = _quality_style(q)
                if isinstance(col, list):
                    Blocks._draw_gradient(draw, q, tag_f, col, cx, sy)
                else:
                    draw.text((cx, sy), q, font=tag_f, fill=col or MUTE)
                cx += tag_f.getlength(q)
            title = str(hero.get("title") or "")
            if title and cx < right:
                rest = _ellipsis((" · " if q else "") + title, tag_f, int(right - cx))
                draw.text((cx, sy), rest, font=tag_f, fill=MUTE)

    canvas.save(out_path, "PNG")
    return out_path


# ---------------------------------------------------------------- 战斗CG ----
def hero_cg_frames(hero: dict) -> list[tuple[str, str]]:
    """按 /app cg 的展示顺序返回 [(标签, 图片路径)]：先皮肤（原始 → 01…→ Max），再帧序。"""
    frames: list[tuple[str, str]] = []
    for sfx, fr in artlib.hero_cgs(hero["id"]):
        for idx in sorted(fr):
            lab = _skin_tags(hero, sfx)[0]
            if len(fr) > 1:
                lab += f" · {idx + 1}"
            frames.append((lab, fr[idx]))
    return frames


def render_hero_cg(hero: dict, out_path: str, cols: int = 2,
                   cell_w: int = 600, cell_h: int = 346) -> str:
    frames = hero_cg_frames(hero)
    if not frames:
        raise FileNotFoundError("没有找到该角色的战斗CG")

    pad, gap, margin = 8, 16, 26
    label_h = 40
    header_h = 62
    rows = (len(frames) + cols - 1) // cols
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = margin + header_h + rows * (cell_h + label_h + gap) - gap + margin

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    tf = _font(28, True)
    head = f"{hero['name']} · 战斗CG"
    draw.text((margin, margin), head, font=tf, fill=TITLE)
    draw.text((margin + tf.getlength(head) + 14, margin + 6),
              f"{len(frames)} 张", font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 16, W - margin, margin + header_h - 16], fill=RULE)

    lab_f = _font(15)
    y = margin + header_h
    for i, (lab, path) in enumerate(frames):
        r, c = divmod(i, cols)
        x = margin + c * (cell_w + gap)
        yy = y + r * (cell_h + label_h + gap)
        draw.rectangle([x, yy, x + cell_w, yy + cell_h + label_h], fill=PANEL_BG, outline=RULE)
        im = _open(path)
        if im:
            _paste_center(canvas, _fit(im, cell_w - pad * 2, cell_h - pad * 2),
                          x + pad, yy + pad, cell_w - pad * 2, cell_h - pad * 2)
        else:
            _placeholder(draw, x + pad, yy + pad, cell_w - pad * 2, cell_h - pad * 2)
        t = _ellipsis(lab, lab_f, cell_w - 16)
        draw.text((x + pad, yy + cell_h + 8), t, font=lab_f, fill=BODY)

    canvas.save(out_path, "PNG")
    return out_path


# ---------------------------------------------------------------- 表情包 ----
def render_hero_emoji(hero: dict, out_path: str, cols: int = 8,
                      icon: int = 160) -> str:
    """角色表情包总览：默认 8 个一行，图标下方标序号。"""
    items = artlib.hero_emojis(hero["id"])
    if not items:
        raise FileNotFoundError("没有找到该角色的表情包")

    pad, gap, margin = 8, 12, 26
    cell = icon + pad * 2
    label_h = 24
    header_h = 62

    rows = (len(items) + cols - 1) // cols
    W = margin * 2 + cols * cell + (cols - 1) * gap
    H = margin + header_h + rows * (cell + label_h + gap) - gap + margin

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    tf = _font(28, True)
    head = f"{hero['name']} · 表情包"
    draw.text((margin, margin), head, font=tf, fill=TITLE)
    draw.text((margin + tf.getlength(head) + 14, margin + 6),
              f"{len(items)} 张 · {cols} 个一行", font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 16, W - margin, margin + header_h - 16], fill=RULE)

    no_f = _font(12)
    y = margin + header_h
    for i, (nn, path) in enumerate(items):
        r, c = divmod(i, cols)
        x = margin + c * (cell + gap)
        yy = y + r * (cell + label_h + gap)
        draw.rectangle([x, yy, x + cell, yy + cell], fill=PANEL_BG, outline=RULE)
        im = _open(path)
        if im:
            _paste_center(canvas, _fit(im, icon, icon), x + pad, yy + pad, icon, icon)
        else:
            _placeholder(draw, x + pad, yy + pad, icon, icon)
        lab = str(nn)
        draw.text((x + (cell - no_f.getlength(lab)) / 2, yy + cell + 4),
                  lab, font=no_f, fill=MUTE)
        if artlib.is_emoji_anim(hero["id"], nn):
            # 动态表情：右上角打个小「动」标，免得总览里看着都是静图
            tag_f = _font(12, True)
            tw = tag_f.getlength("动") + 10
            draw.rounded_rectangle([x + cell - tw - 4, yy + 4, x + cell - 4, yy + 20],
                                   radius=6, fill=ACCENT)
            draw.text((x + cell - tw + 1, yy + 4), "动", font=tag_f, fill=(255, 255, 255))

    canvas.save(out_path, "PNG")
    return out_path


# ------------------------------------------------------------ 动态表情包 ----
# 动态表情是一张序列图：`misc/VEmoji_<英雄>_<序号>.png`，每格 168×168
# （160 的画面 + 4px 内边距，对应 Unlit/Sequence 的 _FramePaddingPixels），
# 帧按「从左到右、从上到下」排，末尾空格子是补齐用的。
EMOJI_CELL = 168
EMOJI_PAD = 4
EMOJI_FPS = 30              # 游戏里由代码传给着色器的 _Sequence.z，资产里没有；可配置


def emoji_anim_frames(sheet_path: str, cell: int = EMOJI_CELL) -> list:
    """把序列图切成帧（裁掉末尾的空格子）；返回 PIL.Image 列表。"""
    im = Image.open(sheet_path).convert("RGBA")
    W, H = im.size
    cols, rows = W // cell, H // cell
    frames = []
    for r in range(rows):
        for c in range(cols):
            box = (c * cell, r * cell, (c + 1) * cell, (r + 1) * cell)
            frames.append(im.crop(box))
    # 末尾可能有多余的空格子（补齐成矩形），只丢尾部，中间的空帧（淡入）要留
    while frames and frames[-1].getchannel("A").getextrema()[1] == 0:
        frames.pop()
    return frames


def render_emoji_gif(hero: dict, seq: str, out_path: str,
                     fps: float = EMOJI_FPS, transparent: bool = True) -> str:
    """把一个动态表情的序列图渲染成 GIF。

    transparent=True 时用 GIF 的**单色透明**（调色板留一个索引当透明）：
    背景透掉，贴到深色聊天底上不再有白框；代价是半透明边缘会被二值化，
    发丝级柔边会比原图硬一点（这些表情本身就是硬描边卡通，影响很小）。
    transparent=False 时铺白底，边缘柔但会带一块白色方块。
    """
    seq = str(seq).zfill(2)
    sheet = artlib.hero_emoji_anim(hero["id"]).get(seq)
    if not sheet:
        raise FileNotFoundError("没有找到该表情的动态序列图")
    frames = emoji_anim_frames(sheet)
    if not frames:
        raise FileNotFoundError("动态表情序列图是空的")
    dur = max(20, int(round(1000.0 / (fps or EMOJI_FPS))))

    if not transparent:
        # GIF 只有 256 色：用自适应调色板；透明底改成白底（否则会出黑边）
        flat = []
        for f in frames:
            bg = Image.new("RGB", f.size, (255, 255, 255))
            bg.paste(f, (0, 0), f)
            flat.append(bg.convert("P", palette=Image.ADAPTIVE, colors=255))
        flat[0].save(out_path, "GIF", save_all=True, append_images=flat[1:],
                     duration=dur, loop=0, disposal=1, optimize=False)
        return out_path

    # 透明版：先按 RGB 量化到 255 色，再把「几乎全透明」的像素涂成保留索引 255
    flat = []
    for f in frames:
        rgba = f.convert("RGBA")
        alpha = rgba.getchannel("A")
        p = Image.merge("RGB", rgba.split()[:3]).convert("P", palette=Image.ADAPTIVE, colors=255)
        p.paste(255, mask=alpha.point(lambda a: 255 if a < 128 else 0))
        flat.append(p)
    flat[0].save(out_path, "GIF", save_all=True, append_images=flat[1:],
                 duration=dur, loop=0, disposal=2, transparency=255, optimize=False)
    return out_path


# ---------------------------------------------------------------- 筹码 ----
# 筹码品质只有蓝 / 紫 / 金三档（与皮肤那套 Sapphire/Amethyst 不是一回事）
RELIC_QUALITY_COLOR = {
    "蓝": (32, 146, 198),
    "紫": (158, 82, 188),
    "金": (206, 148, 56),
}
# 展示与排序用：金 > 紫 > 蓝
RELIC_QUALITY_RANK = {"金": 0, "紫": 1, "蓝": 2}
# 展示顺序（2026-11-14 主人定）：治愈 → 标记 → 星光 → 充能 → 通用 → 地图专用。
# 地图专用在**评分**里算通用（roles.is_map_faction），但排版上单独一组显示。
RELIC_FACTION_ORDER = [
    "治愈系", "标记系", "星光系", "充能系", "通用系",
    "星趴·梦想号专属", "御魂庆典专属", "水乡古镇专属", "魔法学院专属",
    "龙宫游乐园专属", "幽魂暗巷专属", "园林中庭专属", "运动场专属",
    "决赛大赛场", "异变图书馆专属", "森秋幻境专属",
]


def _relic_color(q) -> tuple:
    return RELIC_QUALITY_COLOR.get(str(q or "").strip(), MUTE)


def _relic_rank(q) -> int:
    return RELIC_QUALITY_RANK.get(str(q or "").strip(), 9)


def _relic_tile(canvas: Image.Image, draw: ImageDraw.ImageDraw, relic: dict,
                x: int, y: int, size: int, inner_ratio: float = 0.72) -> None:
    """品质底 + 居中叠放图标。

    底框只用游戏原生的圆盘（artlib.relic_base → 插件自带 assets/relicbase/）。
    拿不到（比如没有原生底框的「白」）就直接不放底，只用图标，绝不自绘替代品。
    """
    base_path = artlib.relic_base(relic.get("quality"))
    im_base = _open(base_path) if base_path else None
    if im_base is not None:
        b = _fit(im_base, size, size)
        canvas.paste(b, (x + (size - b.width) // 2, y + (size - b.height) // 2), b)
        ratio = inner_ratio
    else:
        ratio = min(0.92, inner_ratio + 0.12)          # 没底就把图标放宽一点

    path = artlib.relic_icon(relic.get("icon") or "")
    im = _open(path) if path else None
    inner = max(8, int(size * ratio))
    if im:
        _paste_center(canvas, _fit(im, inner, inner), x, y, size, size)
    else:
        f = _font(max(12, int(size * 0.2)))
        txt = "?"
        draw.text((x + (size - f.getlength(txt)) / 2, y + size / 2 - size * 0.11),
                  txt, font=f, fill=(255, 255, 255, 210))


def _relic_groups() -> list[tuple[str, list[dict]]]:
    """按流派分组，流派顺序固定；组内先按品质（金 → 紫 → 蓝），再按编号。"""
    rows = kb.relics()
    order = {f: i for i, f in enumerate(RELIC_FACTION_ORDER)}
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r.get("faction") or "其他"), []).append(r)
    out = []
    for fac in sorted(groups, key=lambda f: (order.get(f, 99), f)):
        items = sorted(groups[fac], key=lambda r: (
            _relic_rank(r.get("quality")),
            0 if str(r.get("no") or "—").isdigit() else 1,
            int(r["no"]) if str(r.get("no") or "—").isdigit() else 0,
            str(r.get("name") or ""),
        ))
        out.append((fac, items))
    return out


def render_relic_list(out_path: str, cols: int = 9) -> str:
    """筹码总览：按流派分组，每格是图标 + 数字编号 + 中文名。"""
    groups = _relic_groups()
    if not groups:
        raise FileNotFoundError("知识库里没有筹码数据")

    margin, gap = 26, 10
    icon = 74
    cell_w = icon + 58
    cell_h = icon + 46
    header_h, sec_h = 62, 40

    total_cells = sum(len(items) for _f, items in groups)
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = margin + header_h + margin
    for _fac, items in groups:
        rows = (len(items) + cols - 1) // cols
        H += sec_h + rows * (cell_h + gap)
    H += margin - gap

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    tf = _font(30, True)
    head = "星趴筹码图鉴"
    draw.text((margin, margin), head, font=tf, fill=TITLE)
    info = f"{total_cells} 种 · 排序：金 → 紫 → 蓝 · — 表示纯属性筹码，无独立图标"
    draw.text((margin + tf.getlength(head) + 16, margin + 10), info, font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 14, W - margin, margin + header_h - 14], fill=RULE)

    name_f, no_f, sec_f = _font(15, True), _font(13), _font(21, True)
    y = margin + header_h + margin - 20

    for fac, items in groups:
        draw.rectangle([margin, y + 6, margin + 5, y + sec_h - 12], fill=ACCENT)
        draw.text((margin + 16, y + 2), fac, font=sec_f, fill=TITLE)
        cnt = f"{len(items)} 种"
        draw.text((W - margin - sec_f.getlength(cnt), y + 4), cnt, font=sec_f, fill=MUTE)
        y += sec_h

        for i, r in enumerate(items):
            c, row = i % cols, i // cols
            x = margin + c * (cell_w + gap)
            yy = y + row * (cell_h + gap)
            # 图标要在单元格里居中：cell_w 比 icon 宽，直接贴左会显得「比文字偏左」
            _relic_tile(canvas, draw, r, x + (cell_w - icon) // 2, yy, icon, 0.80)
            col = _relic_color(r.get("quality"))
            nm = _ellipsis(str(r.get("name") or ""), name_f, cell_w)
            draw.text((x + (cell_w - name_f.getlength(nm)) / 2, yy + icon + 2),
                      nm, font=name_f, fill=TITLE)
            no = str(r.get("no") or "—")
            draw.text((x + (cell_w - no_f.getlength(no)) / 2, yy + icon + 24),
                      no, font=no_f, fill=col)
        y += (len(items) + cols - 1) // cols * (cell_h + gap)

    canvas.save(out_path, "PNG")
    return out_path


def render_relic_card(relic: dict, out_path: str, others: list[dict] | None = None,
                      others_label: str = "同套系") -> str:
    """单个筹码：左侧图标，右侧名称 + 品质/流派/编号，效果说明紧贴在这一行正下方。

    效果不再单独占一块面板，直接填进图标右侧的空白区；描述过长时面板自动加高。

    others 是共用编号或共用图标的其它筹码（如「普通瞄具 / 鹰眼瞄具」），作脚注列出；
    others_label 决定脚注前缀（共用编号用「同套系」，共用图标用「同系列」）。
    """
    W, margin = 900, 30
    icon, pad = 150, 20

    name = str(relic.get("name") or "")
    quality = str(relic.get("quality") or "")
    faction = str(relic.get("faction") or "")
    no = str(relic.get("no") or "—")
    desc = str(relic.get("desc") or "（暂无效果说明）")
    col = _relic_color(quality)

    # 右栏几何：名称行 → 品质行 → 细分隔线 → 效果正文
    tx = margin + pad + icon + 26
    col_w = W - margin - pad - tx
    text_x = tx + 18
    text_w = col_w - 18

    name_f, tag_f = _font(34, True), _font(17, True)
    meta_f, desc_f, note_f = _font(17), _font(18), _font(15)
    line_h = 28

    cy = margin + pad
    name_y = cy
    cy += 46
    tag_y = cy
    cy += 30
    rule_y = cy
    cy += 15
    desc_y = cy
    desc_lines = _wrap(desc, desc_f, text_w)
    cy += len(desc_lines) * line_h

    note_lines = []
    note_y = cy
    if others:
        note = f"{others_label}：" + " / ".join(
            f"{o.get('name')}（{o.get('quality')}）" for o in others)
        note_lines = _wrap(note, note_f, col_w)[:2]
        cy += 10
        note_y = cy
        cy += len(note_lines) * 22

    panel_bottom = max(margin + icon + pad * 2, cy + pad)

    canvas = Image.new("RGB", (W, panel_bottom + margin), BG)
    draw = ImageDraw.Draw(canvas)

    draw.rounded_rectangle([margin, margin, W - margin, panel_bottom],
                           radius=16, fill=PANEL_BG, outline=RULE)
    _relic_tile(canvas, draw, relic, margin + pad, margin + pad, icon, 0.72)

    draw.text((tx, name_y), _ellipsis(name, name_f, W - margin - tx - pad),
              font=name_f, fill=TITLE)

    # 品质 + 流派 + 编号（纯属性筹码没有图标编号，直接说明，不留空「—」）
    draw.text((tx, tag_y), quality or "—", font=tag_f, fill=col)
    cx = tx + tag_f.getlength(quality or "—") + 14
    if faction:
        draw.text((cx, tag_y), faction, font=meta_f, fill=MUTE)
        cx += meta_f.getlength(faction) + 14
    no_txt = f"编号 {no}" if no and no != "—" else "纯属性筹码 · 无图标编号"
    draw.text((cx, tag_y), no_txt, font=meta_f, fill=MUTE)

    # 细分隔线 + 效果正文（左侧竖条标记）
    draw.line([tx, rule_y, W - margin - pad, rule_y], fill=RULE)
    bar_top = desc_y - 3
    bar_bot = desc_y + len(desc_lines) * line_h - 9
    draw.rounded_rectangle([tx, bar_top, tx + 4, bar_bot], radius=2, fill=ACCENT)
    dy = desc_y
    for line in desc_lines:
        draw.text((text_x, dy), line, font=desc_f, fill=BODY)
        dy += line_h

    for i, line in enumerate(note_lines):
        draw.text((tx, note_y + i * 22), line, font=note_f, fill=MUTE)

    canvas.save(out_path, "PNG")
    return out_path


# ---------------------------------------------------------------- 成就 ----
def _round_pic(path: str | None, size: int, radius: int = 14) -> Image.Image | None:
    """把方图裁成圆角小图；成就插画是不透明方形，直接贴会显得硬。"""
    im = _open(path) if path else None
    if not im:
        return None
    im = _fit(im, size, size)
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    tile.paste(im.convert("RGBA"), ((size - im.width) // 2, (size - im.height) // 2))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1],
                                           radius=radius, fill=255)
    tile.putalpha(mask)
    return tile


def _cut_pic(path: str | None, size: int) -> Image.Image | None:
    """奖励小图标：保留它自己的透明通道，不套方框。

    货币图标外圈有一层近黑描边，缩到 24px 会糊成一坨黑底，所以先把外圈的黑边
    抠成透明再贴，图标就直接落在卡片底色上。
    """
    im = _open(path) if path else None
    if not im:
        return None
    px = im.load()
    w, h = im.size
    cx, cy = w / 2, h / 2
    r = min(w, h) / 2 * 0.65
    for y in range(h):
        for x in range(w):
            cr, cg, cb, _ = px[x, y]
            if max(cr, cg, cb) <= 45 and (x - cx) ** 2 + (y - cy) ** 2 > r * r:
                px[x, y] = (cr, cg, cb, 0)
    im = _fit(im, size, size)
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    tile.paste(im, ((size - im.width) // 2, (size - im.height) // 2), im)
    return tile


def render_achieve_list(out_path: str, cols: int = 8) -> str:
    """成就总览：一张图铺开，每格是成就图 + 中文名 + 数字 ID。"""
    rows = sorted(kb.achievements(), key=lambda r: int(r.get("id") or 0))
    if not rows:
        raise FileNotFoundError("知识库里没有成就数据")

    margin, gap = 26, 10
    icon = 72
    cell_w = 130
    cell_h = icon + 46
    header_h = 62

    total = len(rows)
    nrows = (total + cols - 1) // cols
    W = margin * 2 + cols * cell_w + (cols - 1) * gap
    H = margin + header_h + margin + nrows * (cell_h + gap) - gap + margin

    canvas = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(canvas)
    tf = _font(30, True)
    head = "星趴成就图鉴"
    draw.text((margin, margin), head, font=tf, fill=TITLE)
    info = f"{total} 个 · 金色数字是成就 ID"
    draw.text((margin + tf.getlength(head) + 16, margin + 10), info,
              font=_font(17), fill=MUTE)
    draw.line([margin, margin + header_h - 14, W - margin, margin + header_h - 14], fill=RULE)

    name_f, id_f = _font(15, True), _font(12)
    y0 = margin + header_h + margin

    for i, r in enumerate(rows):
        c, row = i % cols, i // cols
        x = margin + c * (cell_w + gap)
        yy = y0 + row * (cell_h + gap)
        pic = _round_pic(artlib.achieve_icon(r.get("icon") or ""), icon, 14)
        if pic:
            canvas.paste(pic, (x + (cell_w - icon) // 2, yy), pic)
        else:
            _placeholder(draw, x + (cell_w - icon) // 2, yy, icon, icon)
        nm = _ellipsis(str(r.get("name") or ""), name_f, cell_w)
        draw.text((x + (cell_w - name_f.getlength(nm)) / 2, yy + icon + 4),
                  nm, font=name_f, fill=TITLE)
        aid = str(r.get("id") or "")
        draw.text((x + (cell_w - id_f.getlength(aid)) / 2, yy + icon + 26),
                  aid, font=id_f, fill=ACCENT)

    canvas.save(out_path, "PNG")
    return out_path


def render_achieve_card(ach: dict, out_path: str) -> str:
    """单个成就：左侧成就图，右侧名称 + ID，达成条件与奖励紧贴在这行下方。"""
    W, margin = 900, 30
    icon, pad = 150, 20

    name = str(ach.get("name") or "")
    aid = str(ach.get("id") or "")
    desc = str(ach.get("desc") or "（暂无达成条件）")
    reward = ach.get("reward") or {}
    rw_icon = str(reward.get("icon") or "")
    rw_amt = reward.get("amount")

    tx = margin + pad + icon + 26
    col_w = W - margin - pad - tx
    text_x = tx + 18
    text_w = col_w - 18

    name_f, meta_f, desc_f = _font(34, True), _font(17), _font(18)
    line_h = 28

    cy = margin + pad
    name_y = cy
    cy += 46
    meta_y = cy
    cy += 30
    rule_y = cy
    cy += 15
    desc_y = cy
    desc_lines = _wrap(desc, desc_f, text_w)
    cy += len(desc_lines) * line_h

    rw_y = cy + 12
    if rw_icon or rw_amt is not None:
        cy = rw_y + 28

    panel_bottom = max(margin + icon + pad * 2, cy + pad)

    canvas = Image.new("RGB", (W, panel_bottom + margin), BG)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle([margin, margin, W - margin, panel_bottom],
                           radius=16, fill=PANEL_BG, outline=RULE)

    pic = _round_pic(artlib.achieve_icon(ach.get("icon") or ""), icon, 22)
    if pic:
        canvas.paste(pic, (margin + pad, margin + pad), pic)
    else:
        _placeholder(draw, margin + pad, margin + pad, icon, icon)

    draw.text((tx, name_y), _ellipsis(name, name_f, W - margin - tx - pad),
              font=name_f, fill=TITLE)
    draw.text((tx, meta_y), f"成就 ID {aid}", font=meta_f, fill=MUTE)

    # 细分隔线 + 达成条件（左侧竖条标记，与筹码卡同一套观感）
    draw.line([tx, rule_y, W - margin - pad, rule_y], fill=RULE)
    bar_top = desc_y - 3
    bar_bot = desc_y + len(desc_lines) * line_h - 9
    draw.rounded_rectangle([tx, bar_top, tx + 4, bar_bot], radius=2, fill=ACCENT)
    dy = desc_y
    for line in desc_lines:
        draw.text((text_x, dy), line, font=desc_f, fill=BODY)
        dy += line_h

    # 奖励：小图标 + 数量
    if rw_icon or rw_amt is not None:
        draw.text((tx, rw_y + 2), "奖励", font=_font(15, True), fill=MUTE)
        rx = tx + 40
        ri = _cut_pic(artlib.item_icon(rw_icon), 24) if rw_icon else None
        if ri:
            canvas.paste(ri, (rx, rw_y), ri)
            rx += 30
        if rw_amt is not None:
            draw.text((rx, rw_y + 2), f"×{rw_amt}", font=_font(16, True), fill=TITLE)

    canvas.save(out_path, "PNG")
    return out_path

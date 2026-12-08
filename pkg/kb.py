# -*- coding: utf-8 -*-
"""星趴知识库查询接口（对局 AI 用）。

    import kb
    kb.card("攻击(中)")          # 手牌
    kb.monster("小偷")           # 怪物（名字或称号）
    kb.buff("100121")            # buff id -> 文本
    kb.state("心智")             # 状态：谁给的、相关句子、buffId
    kb.land(20)                  # 地块类型 -> 名称/效果
    kb.map("星趴·梦想号")        # 地图拓扑
    kb.cell("星趴·梦想号", 9)    # 单格（含运行时可变地块）
    kb.for_map("星趴·梦想号")    # 该图会出现的怪物 / 事件 / 专属卡
    kb.search("移除1层")         # 全文搜索

    python kb.py card 丧心病狂
    python kb.py state 心智
"""
import json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_cache = {}

# 游戏地块配置里不存在的类型号（目前只有 5 悬赏），查询与展示一律跳过。
LAND_DROP = {5}


def _load(name, path):
    if name not in _cache:
        p = os.path.join(HERE, path)
        try:
            with open(p, encoding="utf-8") as f:
                _cache[name] = json.load(f)
        except FileNotFoundError:
            _cache[name] = {} if name != "cards" else []
    return _cache[name]


def cards():      return _load("cards", "kb/cards.json")
def monsters():   return _load("monsters", "kb/monsters.json")
def events():     return _load("events", "kb/events.json")
def map_events(): return _load("map_events", "kb/map_events.json")
def buffs():      return _load("buffs", "kb/buffs.json")
def relics():     return _load("relics", "kb/relics.json")
def relic_no_map(): return _load("relic_no_map", "kb/relic_no_map.json")
def map_no_map(): return _load("map_no_map", "kb/map_no_map.json")
def achievements(): return _load("achievements", "kb/achievements.json")
def states():     return _load("states", "kb/states.json")
def lands():
    """地形地块类型表。

    5 号「悬赏」在游戏自己的地块配置（cfg/Land.bytes）里根本没有这一条，
    没图标、没说明、21 张地图也从未摆过一格，只是类型表里留下的占位，直接舍弃。
    """
    return [l for l in _load("lands", "kb/lands.json") if int(l.get("type") or 0) not in LAND_DROP]
def index():      return _load("index", "kb/index.json")


def maps_index():
    """maps/index.json：每张地图的格子类型统计（types_id / types）。"""
    return _load("maps_index", "maps/index.json")


# ---------------------------------------------------------------- 查询 ---------
def _eq(a, b):
    return (a or "").strip() == (b or "").strip()


def _alias_eq(q: str, name: str) -> bool:
    """别名比较忽略大小写（sex / Sex、蟹bro / 蟹BRO 都能中）。"""
    return str(q).strip().casefold() == str(name).strip().casefold()


def card(q):
    """按名字/编号/英文名找手牌。"""
    q = str(q)
    for c in cards():
        if _eq(c["name"], q) or _eq(c["no"], q) or _eq(c.get("en"), q):
            return c
    for c in cards():
        if q in c["name"]:
            return c
    return None


# 出牌时要做什么（kb/cards.json 的 play 字段，2026-11-09 按主人给的六类补的）
PLAY_KINDS = ("none", "monster", "mate", "all", "land", "special", "battle")


def play_kind(q) -> str:
    """这张牌出牌时的操作类别。

    none    拖到中心就生效，不点目标
    monster 拖中心 → 选怪窗点怪 → 确定
    mate    拖中心 → 点左列友方头像（不含自己）
    all     拖中心 → 点全员类目标（点法待实测）
    land    拖中心 → 点 3D 地块 → 确定
    special 特殊牌（骰子选点数 / 双目标 / PVP 反击 / 限时 / 打不出）→ 暂不自动出
    battle  战斗牌，走战斗界面，不走普通拖动
    没有 play 字段的老数据按 target 退化：空→battle、none→none、Land→land、Entity→mate。
    """
    c = card(q) if not isinstance(q, dict) else q
    if not c:
        return "unknown"
    k = str(c.get("play") or "").strip().lower()
    if k in PLAY_KINDS:
        return k
    t = str(c.get("target") or "")
    if not t:
        return "battle"
    if t == "none":
        return "none"
    if t == "Land":
        return "land"
    return "mate"


def monster_alias():
    """社区别名表 {怪物编号: [别名...]}（小偷 / 茶壶 / 嘎呜 / 猿神 …）。"""
    return _load("monster_alias", "kb/monster_alias.json")


def monster_aliases(no) -> list[str]:
    return list(monster_alias().get(str(no)) or [])


def monster_find_all(q) -> list[dict]:
    """按编号 / 名字 / 称号 / 社区别名找怪物，可能多只（「茶壶」有三只、「嘎呜」有五只）。"""
    q = str(q).strip()
    ms = monsters()
    # 1 编号 / 名字 / 称号精确
    hits = [m for m in ms if _eq(m["no"], q) or _eq(m["name"], q) or _eq(m.get("title"), q)]
    if hits:
        return hits
    # 2 别名精确（要早于名字包含：「虾」不该被「虾布罗」之外的东西抢走）
    ids = [k for k, names in monster_alias().items() if any(_alias_eq(q, n) for n in names)]
    hits = [m for m in ms if str(m["no"]) in ids]
    if hits:
        return hits
    # 3 名字 / 称号包含
    hits = [m for m in ms if q and (q in m["name"] or q in (m.get("title") or ""))]
    if hits:
        return hits
    # 4 别名包含
    ids = [k for k, names in monster_alias().items()
           if q and any(q.casefold() in n.casefold() for n in names)]
    return [m for m in ms if str(m["no"]) in ids]


def monster(q):
    """按名字 / 称号 / 编号 / 社区别名找怪物（多义时取第一条，调用方可先看 monster_find_all）。"""
    hits = monster_find_all(q)
    return hits[0] if hits else None


def monsters_on(mapname):
    return [m for m in monsters() if any(_eq(x, mapname) or mapname in x for x in m["maps"])]


def monster_forms(m):
    """同一只怪物的多个形态（如「天川真梦梓」的敌方 1026 / 友方 2026）。

    游戏给每个形态发了独立 id，但 wiki 编号和名字是共用的，所以同一名字下会
    有多条记录。这里按名字聚合，主形态（称号=名字，即非友方版）排最前。
    """
    if not m:
        return []
    same = [x for x in monsters() if x.get("name") == m.get("name")]
    if not same:
        return [m]
    same.sort(key=lambda x: (0 if x.get("title") == x.get("name") else 1, str(x.get("no"))))
    return same


def monster_groups():
    """按名字聚合后的怪物列表：[[主形态, 其他形态...], ...]（保持原始顺序）。"""
    out, seen = [], set()
    for m in monsters():
        n = m.get("name")
        if n in seen:
            continue
        seen.add(n)
        out.append(monster_forms(m))
    return out


# ---------------------------------------------------------------- 英雄 ---------
def heroes():
    """kb/heroes.json：wiki 补全版（攻防血 + 主动/被动技能文本 + 皮肤名）。"""
    return _load("heroes", "kb/heroes.json")


def hero_alias():
    """社区别名表 {英雄编号: [别名...]}（老板娘 / 忍者 / 触手娘 …）。"""
    return _load("hero_alias", "kb/hero_alias.json")


def hero_aliases(hid) -> list[str]:
    return list(hero_alias().get(str(hid)) or [])


def skills():
    return _load("skills", "kb/skills.json").get("skills", {})


def hero(q):
    """按名字 / 称号 / 编号 / 英日文 / 社区别名找英雄。"""
    q = str(q).strip()
    hs = heroes()
    for hid, h in hs.items():
        if _eq(str(hid), q) or _eq(h["name"], q) or _eq(h.get("title"), q) \
                or _eq(h.get("en"), q) or _eq(h.get("jp"), q):
            return h
    # 别名精确命中要先于名字模糊匹配：否则「00」会被 Z3000 里的 "3000" 抢走
    al = hero_alias()
    for hid, names in al.items():
        if any(_alias_eq(q, n) for n in names) and str(hid) in hs:
            return hs[str(hid)]
    for hid, h in hs.items():
        if q and (q in h["name"] or q in (h.get("title") or "")):
            return h
    for hid, names in al.items():
        if q and any(q.casefold() in n.casefold() for n in names) and str(hid) in hs:
            return hs[str(hid)]
    return None


def hero_skills(hid) -> list[dict]:
    """英雄技能列表：[{kind: 主动/被动, name, pvp, pve, cd}]。

    优先用 wiki 版（纯文本、分 PVP/PVE），wiki 缺字段时退回游戏原始技能表。
    """
    h = heroes().get(str(hid)) or {}
    out = []
    if h.get("active"):
        out.append({"kind": "主动", "name": h["active"], "pvp": h.get("active_pvp", ""),
                    "pve": h.get("active_pve", ""), "cd": h.get("active_cd", "")})
    if h.get("passive"):
        out.append({"kind": "被动", "name": h["passive"], "pvp": h.get("passive_pvp", ""),
                    "pve": h.get("passive_pve", ""), "cd": ""})
    if h.get("passive2"):
        out.append({"kind": "被动", "name": h["passive2"], "pvp": h.get("passive2_pvp", ""),
                    "pve": h.get("passive2_pve", ""), "cd": ""})
    if out:
        return out
    # 兜底：原始技能表（描述里带 [Astral=Buff:x] 标记，由渲染层清洗）
    from .skilltext import clean_game_text
    seen = set()
    for sid in (h.get("skills") or []):
        s = skills().get(str(sid))
        if not s or s.get("name") in seen:
            continue
        seen.add(s.get("name"))
        out.append({"kind": "主动" if s.get("kind") == "active" else "被动",
                    "name": s.get("name", ""), "pvp": clean_game_text(s.get("desc", "")),
                    "pve": "", "cd": ""})
    return out


def buff(q):
    q = str(q)
    for b in buffs():
        if b["id"] == q or _eq(b["name"], q) or _eq(b["text"], q):
            return b
    for b in buffs():
        if q and q in (b["text"] or ""):
            return b
    return None


def state(q):
    return states().get(str(q))


def relic_alias():
    """玩家别名表 {筹码名: [别名...]}（金拳套 / 紫饼干 / 哈基米 / 欧金金 …）。

    键用筹码全名而不是编号：19 个纯属性筹码（拳击手套 / 夹心饼干…）没有图标编号，
    三档共用一张通用图，只有名字能区分。
    """
    return _load("relic_alias", "kb/relic_alias.json")


def relic_aliases(name) -> list[str]:
    return list(relic_alias().get(str(name)) or [])


def _relic_alias_names(q) -> list[str]:
    """别名精确命中的筹码全名列表。"""
    return [name for name, names in relic_alias().items()
            if any(_alias_eq(q, n) for n in names)]


def relic(q):
    """按名字 / 编号 / 社区别名找筹码；名字支持模糊（「瞄具」能匹配到鹰眼瞄具）。"""
    hits = relic_find_all(q)
    return hits[0] if hits else None


def relic_find_all(q) -> list[dict]:
    """模糊匹配，可能多条（同名套系 / 共用编号 / 一个别名对应两个筹码）。"""
    q = str(q).strip()
    rs = relics()
    hits = [r for r in rs if _eq(r.get("name"), q) or str(r.get("no")) == q]
    if hits:
        return hits
    # 别名精确要早于名字包含：「手环」直接对彩羽手环 / 运动手环，别让包含匹配先捞走一个
    names = _relic_alias_names(q)
    if names:
        return [r for r in rs if r.get("name") in names]
    hits = [r for r in rs if q and q in (r.get("name") or "")]
    if hits:
        return hits
    names = [n for n, al in relic_alias().items()
             if q and any(q.casefold() in x.casefold() for x in al)]
    return [r for r in rs if r.get("name") in names]


def achieve_find_all(q) -> list[dict]:
    """按名字 / 数字 ID 找成就，名字支持模糊匹配。"""
    q = str(q).strip()
    rows = achievements()
    hits = [r for r in rows if _eq(r.get("name"), q) or str(r.get("id")) == q]
    if hits:
        return hits
    return [r for r in rows if q and q in (r.get("name") or "")]


def achieve(q):
    hits = achieve_find_all(q)
    return hits[0] if hits else None


def land(t):
    t = int(t)
    for l in lands():
        if l["type"] == t:
            return l
    return None


def land_find(q):
    """按名字 / 别名 / 英文标识 / 类型号找地块，找不到返回 None。"""
    q = str(q).strip()
    for l in lands():
        if (_eq(l.get("name"), q) or _eq(l.get("wiki_name"), q)
                or _eq(l.get("en"), q) or str(l.get("type")) == q):
            return l
    for l in lands():
        if q and q in (l.get("name") or ""):
            return l
    return None


def mapinfo(q):
    for m in index().get("maps", []):
        if _eq(m["name"], q) or _eq(m["scene"], q):
            return m
    for m in index().get("maps", []):
        if str(q) in m["name"]:
            return m
    return None


def map_by_id(mid):
    """协议里的 map_id（如 82013）→ {name, scene}；查不到返回 None。

    数字 map_id 来自房间协议（model.Room.map_id），和知识库的场景号（Map_015）
    不是一套编号。这里用从游戏配置表（Map.bytes + STRMap.bytes）解出的权威映射
    kb/map_no_map.json 反查中文名。
    """
    return map_no_map().get(str(int(mid)))


_mapcache = {}


def mapcells(q):
    """返回该地图的 lands 列表（含坐标、邻接、可变分组）。"""
    m = mapinfo(q)
    if not m:
        return None
    key = m["scene"]
    if key not in _mapcache:
        with open(os.path.join(HERE, "maps", key + ".json"), encoding="utf-8") as f:
            _mapcache[key] = json.load(f)
    return _mapcache[key]["lands"]


def cell(mapq, idx):
    cs = mapcells(mapq)
    if not cs:
        return None
    for c in cs:
        if c["id"] == int(idx):
            c = dict(c)
            c["type_name"] = (land(c["t"]) or {}).get("name", "?")
            c["desc"] = (land(c["t"]) or {}).get("desc", "")
            return c
    return None


def for_map(mapname):
    """该地图的怪物 / 地图事件 / 专属手牌。"""
    x = index().get("cross", {}).get("by_map", {}).get(mapname, {})
    return {
        "monsters": [monster(n) for n in x.get("monsters", [])],
        "events": [e for e in map_events() if _eq(e["map"], mapname)],
        "cards": [card(n) for n in x.get("cards", [])],
    }


def event_find_all(q) -> list[dict]:
    """按名字 / 编号找「地图事件」和「事件卡」，返回带 kind 标记的条目。

    地图事件（map_events）：有 map / actions；事件卡（events）：有 effect / flavor。
    """
    q = str(q).strip()
    out = []
    for e in map_events():
        if _eq(e.get("name"), q) or str(e.get("no")) == q:
            out.append(dict(e, kind="map"))
    for e in events():
        if _eq(e.get("name"), q) or str(e.get("no")) == q:
            out.append(dict(e, kind="card"))
    if out:
        return out
    # 模糊：名字包含
    for e in map_events():
        if q and q in str(e.get("name") or ""):
            out.append(dict(e, kind="map"))
    for e in events():
        if q and q in str(e.get("name") or ""):
            out.append(dict(e, kind="card"))
    return out


def map_events_by_map() -> dict:
    """{地图名: [事件...]}，按地图分组（给 /app event 列表用）。"""
    out: dict = {}
    for e in map_events():
        out.setdefault(str(e.get("map") or "未标注"), []).append(e)
    return out


def search(q, limit=20):
    """全文检索，返回 [(类型, 名字, 命中片段)]。"""
    hits, q = [], str(q)
    def scan(kind, rows, fields, namef):
        for r in rows:
            for f in fields:
                v = r.get(f)
                if isinstance(v, list):
                    v = " ".join(str(x) for x in v)
                if v and q in str(v):
                    i = str(v).find(q)
                    hits.append((kind, namef(r), str(v)[max(0, i - 30):i + 50].replace("\n", " ")))
                    break
    scan("卡牌", cards(), ["name", "en", "eff_common", "eff_pvp", "eff_pve", "note", "source"], lambda r: r["name"])
    mal = monster_alias()
    ms = []
    for m in monsters():
        d = dict(m)
        d["alias"] = " ".join(mal.get(str(m.get("no")), []))
        ms.append(d)
    scan("怪物", ms, ["name", "title", "alias", "mech", "active_desc", "passive_desc", "passive2_desc"], lambda r: r["name"])
    scan("事件", events(), ["name", "effect", "flavor", "note"], lambda r: r["name"])
    scan("地图事件", map_events(), ["name", "actions"], lambda r: r["name"])
    scan("Buff", buffs(), ["text"], lambda r: r["name"] or r["text"][:12])
    ral = relic_alias()
    rl = []
    for r in relics():
        d = dict(r)
        d["alias"] = " ".join(ral.get(str(r.get("name")), []))
        rl.append(d)
    scan("筹码", rl, ["name", "alias", "desc", "faction"], lambda r: r["name"])
    scan("成就", achievements(), ["name", "desc"], lambda r: r["name"])
    scan("地块", lands(), ["name", "desc"], lambda r: r["name"])
    al = hero_alias()
    hs = []
    for hid, h in heroes().items():
        d = dict(h)
        d["alias"] = " ".join(al.get(str(hid), []))
        hs.append(d)
    scan("英雄", hs, ["name", "title", "en", "jp", "alias"], lambda r: r["name"])
    return hits[:limit]


# ---------------------------------------------------------------- CLI ----------
def _dump(o):
    print(json.dumps(o, ensure_ascii=False, indent=1))


def main():
    if len(sys.argv) < 3:
        _dump({"counts": index().get("counts", {}),
               "用法": ["card 名字", "monster 名字", "buff id", "state 状态名",
                       "land 类型号", "map 地图名", "cell 地图名 格子id",
                       "for_map 地图名", "search 关键词"]})
        return
    fn, arg = sys.argv[1], sys.argv[2]
    if fn == "cell" and len(sys.argv) > 3:
        _dump(cell(arg, sys.argv[3]))
        return
    table = {"card": card, "monster": monster, "buff": buff, "state": state,
             "land": land, "map": mapinfo, "for_map": for_map,
             "monsters_on": monsters_on, "search": search}
    if fn not in table:
        print("未知命令", fn)
        return
    r = table[fn](arg)
    if fn == "for_map":
        _dump({"monsters": [m["name"] for m in r["monsters"] if m],
               "events": [e["name"] for e in r["events"]],
               "cards": [c["name"] for c in r["cards"] if c]})
    else:
        _dump(r)


if __name__ == "__main__":
    main()

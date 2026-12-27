"""Deterministic FGO servant / Noble Phantasm identity & class-advantage fact checks.

Prevents persistent identity hallucinations (such as mistaking the Final Chapter guest
Caster Cú Chulainn's "Wicker Man / 灼烧殆尽的炎笼" for Zhuge Liang's "Unreturning Formation /
石兵八阵") from polluting quest guides, notes, or final reports — even offline without
requiring network access to Atlas Academy.
"""
from __future__ import annotations

import re
import unicodedata

# Normalized CN/JP/EN NP aliases -> (collectionNo, canonical English servant name, CN label, NP name)
NP_ALIAS_TABLE: tuple[tuple[tuple[str, ...], int, str, str, str], ...] = (
    (
        ("灼烧殆尽的炎笼", "灼燒殆盡的炎籠", "燃烧殆尽的炎笼", "wicker man", "wickerman", "ウィッカーマン"),
        38,
        "Cú Chulainn",
        "库·丘林〔Caster〕(C狗)",
        "Wicker Man / 灼烧殆尽的炎笼",
    ),
    (
        ("石兵八阵", "石兵八陣", "unreturning formation", "かえらずのじん"),
        37,
        "Zhuge Liang (Lord El-Melloi II)",
        "诸葛孔明〔埃尔梅罗Ⅱ世〕",
        "Unreturning Formation / 石兵八阵",
    ),
    (
        ("真圆集结誓约之星", "真圓集結誓約之星", "round of avalon", "around caliburn", "ラウンド・オブ・アヴァロン"),
        284,
        "Altria Caster",
        "阿尔托莉雅·卡斯特(C呆)",
        "Around Caliburn / Round of Avalon",
    ),
    (
        ("闪烁于终局宇宙的兽冠", "閃爍於終局宇宙的獸冠", "终局宇宙的兽冠", "edin shugurra collapsar", "edin shugrra collapsar"),
        417,
        "Ereshkigal",
        "安基埃列什基伽勒(兽艾蕾)",
        "Edin Shugurra Collapsar",
    ),
    (
        ("誓约胜利之剑", "誓約勝利之劍", "excalibur", "エクスカリバー"),
        2,
        "Altria Pendragon",
        "阿尔托莉雅·潘德拉贡(Saber)",
        "Excalibur / 誓约胜利之剑",
    ),
    (
        ("光辉之大复合神殿", "光輝之大複合神殿", "ramesseum tentyris", "ラムセウム・テンティリス"),
        118,
        "Ozymandias",
        "奥斯曼狄斯(拉二)",
        "Ramesseum Tentyris / 光辉之大复合神殿",
    ),
    (
        ("为你撰写的故事", "為你撰寫的故事", "marchen meines lebens", "märchen meines lebens"),
        33,
        "Hans Christian Andersen",
        "安徒生",
        "Märchen Meines Lebens",
    ),
    (
        ("永世隔绝的理想乡", "永世隔絕的理想鄉", "garden of avalon", "ガーデン・オブ・アヴァロン"),
        150,
        "Merlin",
        "梅林",
        "Garden of Avalon",
    ),
    (
        ("咆哮吧吾之愤怒", "咆哮吧，吾之愤怒", "la grondement du haine"),
        106,
        "Jeanne d'Arc (Alter)",
        "贞德·Alter(黑贞)",
        "La Grondement Du Haine",
    ),
    (
        ("星驰终幕的蔷薇", "fax caelestis"),
        90,
        "Nero Claudius (Bride)",
        "尼禄·克劳狄乌斯〔新娘〕",
        "Fax Caelestis",
    ),
    (
        ("已然遥远的理想之城", "lord camelot", "lord chaldeas", "rayproof kyrielight", "圣剑装填"),
        1,
        "Mash Kyrielight",
        "玛修·基列莱特",
        "Lord Chaldeas / Lord Camelot",
    ),
    (
        ("回忆的残响", "memory of lonnrot", "memory of londinium", "希望之枪", "水镜", "hopeful"),
        385,
        "Aesc the Rain Witch",
        "雨之魔女梣(救世主梣)",
        "Memory of Londinium",
    ),
)

# High-impact known identity-conflict rules: (wrong_servant_re, true_owner_np_re, correction_msg)
_CONFLICT_RULES: tuple[tuple[re.Pattern, re.Pattern, str], ...] = (
    (
        re.compile(r"(?:诸葛孔明|諸葛孔明|孔明|埃尔梅罗[ⅡII2]世|エルメロイ|zhuge\s*liang|waver)", re.I),
        re.compile(r"(?:wicker\s*man|ウィッカーマン|灼[烧燒]殆[尽盡]的炎[笼籠]|燃[烧燒]殆[尽盡]的炎[笼籠])", re.I),
        "身份/宝具矛盾：『Wicker Man / 灼烧殆尽的炎笼』是 #38 库·丘林〔Caster〕(C狗, 3★) 的全体伤害宝具，"
        "不是 #37 诸葛孔明（诸葛孔明的宝具是『石兵八阵 / Unreturning Formation』且无直接伤害）。"
        "严禁沿用旧笔记或编造剧情替换宝具！",
    ),
    (
        re.compile(r"(?:雨之魔女梣|救世主梣|aesc|tonelico)", re.I),
        re.compile(r"(?:around\s*caliburn|round\s*of\s*avalon|真[圆圓]集[结結]誓[约約]之星|对肃正防御)", re.I),
        "身份/宝具矛盾：『Around Caliburn / Round of Avalon / 对肃正防御』是 #284 阿尔托莉雅·卡斯特(C呆) 的宝具，"
        "不是 #385 雨之魔女梣(救世主梣)。",
    ),
)

# Phrases indicating the sentence is explicitly correcting / negating a past mistake.
_CORRECTION_NEGATION_RE = re.compile(
    r"(?:不是|并非|並非|而非|实为|實為|实际是|實際是|其实是|其實是|误认|誤認|误叫|誤叫|误判|誤判|纠正|糾正|勘误|勘誤|更正|not\s+zhuge|actually\s+c[uú])",
    re.I,
)

# Standard class advantage multipliers (attacker -> set of classes it deals >= 1.5x to)
_STRONG_AGAINST: dict[str, set[str]] = {
    "saber": {"lancer", "berserker"},
    "archer": {"saber", "berserker"},
    "lancer": {"archer", "berserker"},
    "rider": {"caster", "berserker"},
    "caster": {"assassin", "berserker"},
    "assassin": {"rider", "berserker"},
    "berserker": {"saber", "archer", "lancer", "rider", "caster", "assassin", "berserker", "ruler", "avenger", "mooncancer", "alterego", "pretender"},
    "ruler": {"mooncancer", "berserker"},
    "avenger": {"ruler", "berserker"},
    "mooncancer": {"avenger", "berserker"},
    "alterego": {"rider", "caster", "assassin", "foreigner", "berserker"},
    "foreigner": {"berserker", "foreigner", "pretender"},
    "pretender": {"saber", "archer", "lancer", "alterego", "berserker"},
}

_WEAK_TO: dict[str, set[str]] = {
    "saber": {"archer", "berserker"},
    "archer": {"lancer", "berserker"},
    "lancer": {"saber", "berserker"},
    "rider": {"assassin", "berserker"},
    "caster": {"rider", "berserker"},
    "assassin": {"caster", "berserker"},
    "berserker": {"saber", "archer", "lancer", "rider", "caster", "assassin", "berserker", "foreigner"},
    "ruler": {"avenger", "berserker"},
    "avenger": {"mooncancer", "berserker"},
    "mooncancer": {"ruler", "berserker"},
    "alterego": {"pretender", "berserker"},
    "foreigner": {"alterego", "foreigner"},
    "pretender": {"foreigner", "berserker"},
}

_CLASS_CN_ALIASES: dict[str, str] = {
    "剑": "saber", "剑士": "saber", "saber": "saber",
    "弓": "archer", "弓兵": "archer", "archer": "archer",
    "枪": "lancer", "枪兵": "lancer", "lancer": "lancer",
    "骑": "rider", "骑兵": "rider", "rider": "rider",
    "术": "caster", "魔术师": "caster", "caster": "caster",
    "杀": "assassin", "暗匿者": "assassin", "assassin": "assassin",
    "狂": "berserker", "狂战士": "berserker", "berserker": "berserker",
    "裁": "ruler", "裁定者": "ruler", "ruler": "ruler",
    "仇": "avenger", "复仇者": "avenger", "avenger": "avenger",
    "月癌": "mooncancer", "mooncancer": "mooncancer",
    "他人格": "alterego", "降临者": "foreigner", "foreigner": "foreigner",
    "alterego": "alterego", "伪阶": "pretender", "欺诈师": "pretender", "pretender": "pretender",
    "盾": "shielder", "盾兵": "shielder", "shielder": "shielder",
    "兽": "beast", "超兽": "beast", "beast": "beast",
}

_CLASS_COUNTERS_CN: dict[str, str] = {
    "saber": "弓兵(Archer)",
    "archer": "枪兵(Lancer)",
    "lancer": "剑士(Saber)",
    "rider": "暗匿者(Assassin)/AlterEgo",
    "caster": "骑兵(Rider)/AlterEgo",
    "assassin": "魔术师(Caster)/AlterEgo",
    "berserker": "降临者(Foreigner)或任意高爆发输出",
    "ruler": "复仇者(Avenger)",
    "avenger": "月癌(MoonCancer)",
    "mooncancer": "裁定者(Ruler)",
}


def _norm(text: object) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def normalize_class_name(raw: str) -> str:
    k = _norm(raw)
    if k in _CLASS_CN_ALIASES:
        return _CLASS_CN_ALIASES[k]
    for alias, cls in _CLASS_CN_ALIASES.items():
        if alias and alias in k:
            return cls
    return k


def lookup_np_alias(query: str) -> list[dict]:
    """Match a CN/JP/EN Noble Phantasm name against known aliases (offline-safe)."""
    q = _norm(query)
    if not q or len(q) < 2:
        return []
    hits = []
    for aliases, col_no, en_name, cn_name, np_label in NP_ALIAS_TABLE:
        if any(q == _norm(a) or q in _norm(a) or _norm(a) in q for a in aliases):
            hits.append({
                "collectionNo": col_no,
                "name": en_name,
                "cn_name": cn_name,
                "np": np_label,
            })
    return hits


def check_identity_conflicts(text: str) -> list[str]:
    """Scan text sentence-by-sentence for known servant <-> NP identity contradictions.

    Sentences containing explicit correction/negation phrasing (e.g. '实为 C狗 而非诸葛孔明')
    are ignored so errata/correction notes are never falsely flagged.
    """
    raw = str(text or "")
    if not raw.strip():
        return []
    segments = re.split(r"[\r\n。；;!！?？]+", raw)
    warnings: list[str] = []
    for seg in segments:
        s = seg.strip()
        if not s:
            continue
        if _CORRECTION_NEGATION_RE.search(s):
            continue
        for svt_re, np_re, msg in _CONFLICT_RULES:
            if svt_re.search(s) and np_re.search(s):
                if msg not in warnings:
                    warnings.append(msg)
    return warnings


def _guess_class_from_name(name: str) -> str | None:
    n = _norm(name)
    # 1. Explicit class qualifier in parentheses or suffix ALWAYS wins (e.g. "Ereshkigal (Lancer)" != beast!)
    m_qual = re.search(r"[\(（\[]\s*([^\)\]）]+)\s*[\)）\]]", str(name or ""))
    if m_qual:
        qual_cls = normalize_class_name(m_qual.group(1))
        if qual_cls in _STRONG_AGAINST or qual_cls in ("shielder", "beast"):
            return qual_cls
    # 2. Quick local hints when Atlas lookup is offline or uses Chinese nicknames
    hints = (
        (("c狗", "库丘林caster", "库·丘林caster", "c呆", "诸葛孔明", "孔明", "安徒生", "梅林", "玉藻前", "梣", "斯卡蒂", "altriacaster"), "caster"),
        (("汇呆", "野猪公主", "水c呆", "摩根", "狂娜", "卢希", "louhi"), "berserker"),
        (("兽艾蕾", "安基埃列什基伽勒", "超兽", "beasteresh", "ereshkigalbeast"), "beast"),
        (("奥斯曼狄斯", "拉二", "骑兵", "ozymandias"), "rider"),
        (("玛修", "盾兵", "mash"), "shielder"),
        (("尼禄", "剑士", "阿尔托莉雅saber", "呆毛", "阿蒂拉", "nerobride"), "saber"),
        (("黑贞", "贞德alter", "复仇者", "岩窟王", "jalter"), "avenger"),
        (("枪兵", "妖兰", "美露莘", "梅柳齐娜", "melusine", "mélusine", "斯卡哈", "恩奇都", "enkidu", "艾蕾"), "lancer"),
        (("弓兵", "吉尔伽美什", "闪闪", "卫宫"), "archer"),
        (("暗匿者", "杀狐", "光之高扬斯卡娅", "暗之高扬斯卡娅"), "assassin"),
    )
    for keys, cls in hints:
        if any(_norm(k) in n for k in keys):
            return cls
    for alias, cls in _CLASS_CN_ALIASES.items():
        if len(alias) >= 2 and alias in n:
            return cls
    return None


def check_party_class_match(
    party: list[str],
    enemy_classes: list[str] | None,
    *,
    class_resolver=None,
) -> dict:
    """Assess whether a party has class-advantaged attackers vs the given enemy classes."""
    enemies = [normalize_class_name(c) for c in (enemy_classes or []) if str(c or "").strip()]
    enemies = [c for c in enemies if c]
    members: list[dict] = []
    for idx, raw_name in enumerate(party or [], 1):
        name = str(raw_name or "").strip()
        if not name:
            continue
        cls = None
        if class_resolver is not None:
            try:
                cls = class_resolver(name)
            except Exception:
                cls = None
        if not cls:
            cls = _guess_class_from_name(name)
        members.append({"slot": idx, "name": name, "class": cls or "unknown"})

    if not enemies or not members:
        return {"enemies": enemies, "members": members, "advantaged": [], "disadvantaged": [], "warnings": []}

    advantaged: list[str] = []
    disadvantaged: list[str] = []
    for m in members:
        mc = m["class"]
        if mc == "unknown":
            continue
        strong_targets = _STRONG_AGAINST.get(mc, set())
        weak_from = _WEAK_TO.get(mc, set())
        if any(e in strong_targets for e in enemies):
            advantaged.append(f"槽{m['slot']} {m['name']}({mc})")
        if any(e in weak_from for e in enemies) and mc != "berserker":
            disadvantaged.append(f"槽{m['slot']} {m['name']}({mc})")

    warnings: list[str] = []
    if not advantaged:
        rec = " / ".join(_CLASS_COUNTERS_CN.get(e, e) for e in enemies)
        warnings.append(
            f"当前队伍中未检测到对敌方职阶 {enemies} 具备克制优势的主手（建议优先考虑：{rec}）；"
            "切勿直接沿用上一关不同职阶的旧编队硬打。"
        )
    if disadvantaged:
        warnings.append(
            f"队伍中存在被敌方职阶 {enemies} 克制（受 2.0x 伤害）的成员：{', '.join(disadvantaged)}。"
        )
    return {
        "enemies": enemies,
        "members": members,
        "advantaged": advantaged,
        "disadvantaged": disadvantaged,
        "warnings": warnings,
    }


# --- Tactical servant summary & NP-card / support-color synergy checks ---

# Known color-specific supports: (keywords, supported_card_color, skill_desc, general_utility)
_COLOR_SUPPORTS: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (
        ("梅林", "merlin", "#150"),
        "B",
        "梅林 S3「英雄作成」仅给单体 Buster(红卡)+50% & 暴击威力+100%（对 Arts/Quick 宝具无卡色加成）",
        "S1 全体攻+20%/NP+20% 与 S2 全体无敌 1T 仍可作为泛用生存拐",
    ),
    (
        ("光之高扬斯卡娅", "杀狐", "koyanskaya of light", "#314"),
        "B",
        "光之高扬斯卡娅 S3 仅给单体 Buster(红卡)+50%（对 Arts/Quick 宝具无卡色加成）",
        "S1 单体充能+50% & 减 CD 2 回合",
    ),
    (
        ("奥伯龙", "oberon", "#316"),
        "B",
        "奥伯龙 S3 给单体 Buster+50% & 宝具威力翻倍（泛用宝威翻倍对所有色卡宝具生效，但红魔放仅加成 Buster）",
        "S1+S2 共充能 70%",
    ),
    (
        ("c呆", "阿尔托莉雅·卡斯特", "altria caster", "castoria", "#284"),
        "A",
        "C呆 S3「选定之剑」仅给单体 Arts(蓝卡)+50%（对 Buster/Quick 宝具无卡色加成）",
        "S1 全体攻+20%/NP+30%、S2 单体NP+20%、宝具全体对肃正防御与弱化解除仍泛用",
    ),
    (
        ("玉藻前", "tamamo", "#62"),
        "A",
        "玉藻前 S3「狐之嫁入」仅给单体 Arts(蓝卡)+50%",
        "宝具全体减 CD + 回血 + 充能",
    ),
    (
        ("斯卡蒂", "skadi", "rba", "水斯卡蒂", "#215", "#357"),
        "Q",
        "斯卡蒂 S1 仅给单体 Quick(绿卡)+50%",
        "S3 单体充能 50%",
    ),
)

# Offline fallback table of high-frequency servant NP colors & form switches:
# (keywords, col_no, canonical_name, np_card, np_scope, special_note)
_KNOWN_NP_PROFILES: tuple[tuple[tuple[str, ...], int, str, str, str, str], ...] = (
    (("兽艾蕾", "安基埃列什基伽勒", "ereshkigal (beast)", "beasteresh", "#417"), 417, "Ereshkigal (Beast)", "A", "AoE", "全体 Arts 宝具（无视防御/无视无敌/解除强化），吃 Arts 拐不吃红魔放"),
    (("ereshkigal (lancer)", "枪艾蕾", "艾蕾", "#196"), 196, "Ereshkigal (Lancer)", "B", "AoE", "全体 Buster 宝具（冥界加护全队防/HP）"),
    (("mélusine", "melusine", "妖兰", "梅柳齐娜", "美露莘", "#312"), 312, "Mélusine", "A->B", "ST->AoE", "⚠️ S3 触发不可逆变身(Transform)：宝具从 Arts 单体「Innocence Arondight」变为 Buster 全体「Hollow Heart Albion」并自充 100% NP！变身前吃 Arts 拐，开 S3 变身后吃 Buster 拐"),
    (("汇呆", "野猪公主", "水c呆", "altria caster (berserker)", "#386"), 386, "Altria Caster (Berserker)", "A", "ST", "单体 Arts 宝具，吃 Arts 拐不吃红魔放"),
    (("卢希", "louhi", "#429"), 429, "Louhi", "Q", "AoE", "全体 Quick 宝具，吃 Quick 拐"),
    (("奥斯曼狄斯", "拉二", "ozymandias", "#118"), 118, "Ozymandias", "B", "ST", "单体 Buster 宝具（宝具封印/防降）"),
    (("贞德alter", "黑贞", "jeanne d'arc (alter)", "#106"), 106, "Jeanne d'Arc (Alter)", "B", "ST", "单体 Buster 宝具"),
    (("尼禄新娘", "尼禄·新娘", "nero claudius (bride)", "#90"), 90, "Nero Claudius (Bride)", "A", "ST", "单体 Arts 宝具 + S1 单体充能30%/NP获取率+45%"),
    (("c呆", "altria caster", "#284"), 284, "Altria Caster", "A", "Support", "辅助 Arts 宝具（全队攻+30~50%、弱化解除、对肃正防御）"),
    (("梅林", "merlin", "#150"), 150, "Merlin", "A", "Support", "辅助 Arts 宝具（每回合回血/充能/产星）；S3 仅加成 Buster+50%"),
    (("安徒生", "andersen", "#33"), 33, "Hans Christian Andersen", "A", "Support", "辅助 Arts 宝具（全队攻/防/回血/产星）"),
    (("玛修", "mash", "#1"), 1, "Mash Kyrielight", "A/B", "Support/AoE", "Lord Chaldeas 防御减伤；开后获得圣剑装填变 Rayproof（Buster 全体无视防御/解除强化）"),
    (("c狗", "库丘林caster", "库·丘林caster", "wicker man", "#38"), 38, "Cú Chulainn (Caster)", "B", "AoE", "全体 Buster 伤害宝具「Wicker Man / 灼烧殆尽的炎笼」"),
    (("诸葛孔明", "孔明", "zhuge liang", "#37"), 37, "Zhuge Liang", "A", "Support", "无伤害辅助 Arts 宝具「石兵八阵」（降充能/防降/概率眩晕）"),
    (("雨之魔女梣", "救世主梣", "aesc", "#385"), 385, "Aesc the Rain Witch", "B", "AoE", "全体 Buster 宝具「Memory of Londinium」；注意 S3 开局处于冷却"),
)

_CARD_LABEL = {"1": "A", "2": "B", "3": "Q", "arts": "A", "buster": "B", "quick": "Q"}


def build_servant_brief(servant_dict: dict) -> dict:
    """Compress raw Atlas servant JSON into an actionable tactical brief (NP card/scope,
    transform/form-switch mechanics, color-support tags, and OC vs NP-charge disambiguation)."""
    col = servant_dict.get("collectionNo")
    name = str(servant_dict.get("name") or "")
    cls = str(servant_dict.get("className") or "")
    rarity = servant_dict.get("rarity")

    nps_summary: list[dict] = []
    seen_np: set[tuple] = set()
    for np in servant_dict.get("noblePhantasms") or []:
        funcs = np.get("functions") or []
        if not funcs:
            continue
        card = _CARD_LABEL.get(str(np.get("card") or "").lower(), str(np.get("card") or ""))
        dmg_funcs = [f for f in funcs if str(f.get("funcType") or "").startswith("damageNp")]
        if dmg_funcs:
            t_type = str(dmg_funcs[0].get("funcTargetType") or "")
            scope = "AoE(全体)" if "All" in t_type or "Full" in t_type else "ST(单体)"
        else:
            scope = "Support(辅助/无直接伤害)"
        key = (np.get("name"), card, scope)
        if key in seen_np:
            continue
        seen_np.add(key)
        effect_tags: list[str] = []
        for f in funcs:
            ft = str(f.get("funcType") or "")
            if ft == "subState":
                effect_tags.append("解除强化/弱化")
            elif ft == "delayNpturn":
                effect_tags.append("削减敌方充能")
            for b in f.get("buffs") or []:
                bt = str(b.get("type") or "")
                bn = str(b.get("name") or "")
                if bt == "pierceInvincible":
                    effect_tags.append("无敌贯通")
                elif bt == "avoidance" and "Anti" in bn:
                    effect_tags.append("对肃正防御")
                elif bt == "invincible":
                    effect_tags.append("无敌")
        nps_summary.append({
            "name": np.get("name"),
            "card": card,
            "scope": scope,
            "damaging": bool(dmg_funcs),
            "tags": sorted(set(effect_tags)),
        })

    # Detect transform skills & color buffs / OC vs NP-charge disambiguation
    transform_notes: list[str] = []
    support_tags: list[str] = []
    oc_notes: list[str] = []
    for sk in servant_dict.get("skills") or []:
        s_num = sk.get("num")
        s_name = sk.get("name") or f"S{s_num}"
        for f in sk.get("functions") or []:
            ft = str(f.get("funcType") or "")
            tgt = str(f.get("funcTargetType") or "")
            if ft == "transformServant":
                if col == 312 or "mélusine" in name.lower() or "melusine" in name.lower():
                    transform_notes.append(
                        f"S{s_num}({s_name}) 触发不可逆变身(Transform)：宝具从 Arts 单体「Innocence Arondight」"
                        "永久切换为 Buster 全体「Hollow Heart Albion」（且带自充 NP），变身后改吃 Buster 拐！"
                    )
                else:
                    transform_notes.append(
                        f"S{s_num}({s_name}) 触发形态切换(Transform)，宝具卡色或范围会变化，请核对变身前后卡色再给拐！"
                    )
            elif ft == "hastenNpturn":
                oc_notes.append(f"S{s_num}({s_name}) 提升宝具充能阶段/OC（非直接加 NP%）")
            elif ft == "gainNp":
                svals = f.get("svals") or []
                top_v = svals[-1].get("Value") if svals else None
                if top_v:
                    support_tags.append(f"S{s_num}({s_name}): 充能 +{round(top_v / 100, 1):g}% NP ({tgt})")
            for b in f.get("buffs") or []:
                bt = str(b.get("type") or "")
                bn = str(b.get("name") or "")
                if bt == "upCommandall":
                    vals = [str(t.get("name") or "").lower() for t in (b.get("ckSelfIndv") or [])]
                    color = "Buster(红)" if any("buster" in v for v in vals) else (
                        "Arts(蓝)" if any("arts" in v for v in vals) else (
                            "Quick(绿)" if any("quick" in v for v in vals) else ""
                        )
                    )
                    if color and tgt in ("ptOne", "ptAll", "ptOther", "ptOneOther"):
                        support_tags.append(f"S{s_num}({s_name}): 给队友 {color} 卡魔放 ({bn} -> {tgt})")
                elif bt == "upNpturn" or "Overcharge" in bn:
                    oc_notes.append(f"S{s_num}({s_name}) 仅提高 OC 过充阶段，不增加 NP 槽百分比！")

    # Deduplicate compactly
    return {
        "collectionNo": col,
        "name": name,
        "class": cls,
        "rarity": rarity,
        "noble_phantasms": nps_summary,
        "transform_notes": list(dict.fromkeys(transform_notes)),
        "support_tags": list(dict.fromkeys(support_tags))[:8],
        "oc_vs_np_notes": list(dict.fromkeys(oc_notes))[:4],
    }


def _infer_np_profile(name: str, servant_resolver=None) -> dict | None:
    """Resolve NP card color & scope for a party member (via Atlas resolver or offline table)."""
    if servant_resolver is not None:
        try:
            svt = servant_resolver(name)
            if isinstance(svt, dict):
                brief = build_servant_brief(svt)
                nps = brief["noble_phantasms"]
                if nps:
                    dmg = [n for n in nps if n["damaging"]]
                    primary = dmg[-1] if dmg else nps[0]
                    card = primary["card"]
                    if brief["transform_notes"] and len({n["card"] for n in dmg}) > 1:
                        card = "->".join(dict.fromkeys(n["card"] for n in dmg))
                    return {
                        "name": name,
                        "canonical": brief["name"],
                        "card": card,
                        "damaging": primary["damaging"],
                        "scope": primary["scope"],
                        "transform_notes": brief["transform_notes"],
                    }
        except Exception:
            pass
    n = _norm(name)
    for keys, col, cname, card, scope, note in _KNOWN_NP_PROFILES:
        if any(_norm(k) in n for k in keys):
            return {
                "name": name,
                "canonical": cname,
                "card": card,
                "damaging": "Support" not in scope,
                "scope": scope,
                "transform_notes": [note] if "Transform" in note or "变身" in note else [],
                "note": note,
            }
    return None


def check_party_synergy(party: list[str], *, servant_resolver=None) -> dict:
    """Deterministically check NP card color vs color-support alignment (e.g. Merlin S3 Buster
    buff vs Beast Ereshkigal's Arts NP, or Mélusine's S3 Arts->Buster transform)."""
    members_info: list[dict] = []
    supports_found: list[tuple[str, str, str, str]] = []
    attackers: list[dict] = []
    warnings: list[str] = []
    transform_notes: list[str] = []

    for idx, raw in enumerate(party or [], 1):
        name = str(raw or "").strip()
        if not name:
            continue
        prof = _infer_np_profile(name, servant_resolver=servant_resolver)
        members_info.append({"slot": idx, "name": name, "profile": prof})
        if prof:
            for tn in prof.get("transform_notes") or []:
                if tn not in transform_notes:
                    transform_notes.append(f"槽{idx} {name}: {tn}")
            if prof.get("damaging"):
                attackers.append({"slot": idx, **prof})
        n_low = _norm(name)
        for keys, color, desc, util in _COLOR_SUPPORTS:
            if any(_norm(k) in n_low for k in keys):
                supports_found.append((f"槽{idx} {name}", color, desc, util))
                break

    for sup_label, sup_color, sup_desc, sup_util in supports_found:
        if not attackers:
            continue
        matching = [a for a in attackers if sup_color in str(a.get("card") or "")]
        mismatched = [a for a in attackers if sup_color not in str(a.get("card") or "")]
        if mismatched and not matching:
            names = ", ".join(f"槽{a['slot']} {a['name']}[{a['card']}宝具]" for a in mismatched)
            warnings.append(
                f"色卡配合错配：{sup_desc}；但当前队伍主力输出均为非 {sup_color} 宝具（{names}）！"
                f"切勿把该色卡魔放当宝具增伤浪费在异色输出上（{sup_util}）。"
            )
        elif mismatched:
            names = ", ".join(f"槽{a['slot']} {a['name']}[{a['card']}宝具]" for a in mismatched)
            warnings.append(
                f"色卡目标提醒：{sup_desc}；请只把该色卡技能给同色主力，勿误给异色宝具（{names}）。"
            )

    return {
        "members": members_info,
        "transform_notes": transform_notes,
        "warnings": warnings,
    }


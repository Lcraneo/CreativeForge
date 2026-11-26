"""Build the image-generation prompt sent to a model API."""

import re
import unicodedata

from .local_character_lexicon import CHARACTER_TERMS

_HAN_RUN = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\U00020000-\U000323af]+")

# Per-style tails. NOTE: no "transparent background" here — text-to-image
# models cannot produce real alpha and will silently ignore/blank it; ask for a
# plain solid background instead. Tails are language-matched to the base prompt
# so a Chinese goal gets a Chinese tail (friendlier for DashScope/wanx).
STYLE_PROMPT_TAILS = {
    "pixel": "pixel art game asset, clean 1px lineart, limited palette, plain solid background",
    "2d": "2d anime style illustration, clean cel shading, full body, plain solid background",
    "3d": "3d rendered full-body game character, soft studio lighting, plain solid background",
}
AUTO_TAIL = "full body, clean lineart, high detail, plain solid background"

STYLE_PROMPT_TAILS_ZH = {
    "pixel": "像素风游戏素材，干净的1像素描边，有限调色板，纯色背景",
    "2d": "2D 动漫风插画，干净的赛璐璐上色，全身，纯色背景",
    "3d": "3D 渲染全身游戏角色，柔和棚拍光，纯色背景",
}
AUTO_TAIL_ZH = "全身，干净线稿，高细节，纯色背景"

# 本地 CLIP 系模型只有 77 token：必须把「单人全身、一颗头」放在最前面，
# 否则长段落会被直接截断，全身约束反而丢失。
STYLE_PROMPT_TAILS_COMPACT = {
    "pixel": "pixel art, clean lineart, plain background",
    "2d": "anime illustration, cel shading, plain background",
    "3d": "3d render, studio lighting, plain background",
}
AUTO_TAIL_COMPACT = "clean lineart, high detail, plain background"

STYLE_PROMPT_TAILS_ZH_COMPACT = {
    "pixel": "像素风，干净描边，纯色背景",
    "2d": "动漫插画，赛璐璐上色，纯色背景",
    "3d": "3D 渲染，棚拍光，纯色背景",
}
AUTO_TAIL_ZH_COMPACT = "全身，干净线稿，纯色背景"

_CHARACTER_FRAMING_ZH_COMPACT = (
    "单人站姿全身立绘，从头到脚完整入画，双脚着地，"
    "只有一颗头、一个脖子和一张脸，画面居中，纯白背景"
)
_CHARACTER_FRAMING_EN_COMPACT = (
    "solo standing full-body character, entire body visible from head to toe, "
    "both feet on the ground, exactly one head and one neck, centered, plain white background"
)

# C① 提示词整备：goal 里混入的工程指令（「并导入Unity」等）会一起送进
# 文生图模型，污染画面语义——引擎归属是结构化字段，不属于画布。
_ENGINE_CLAUSE_RE = re.compile(
    r"[，,；;、]?\s*(?:并)?\s*导入\s*(?:到|至|进)?\s*"
    r"(?:unity|cocos|godot|unreal|ue\d?|游戏引擎)\s*(?:项目|引擎|工程)?\s*",
    re.IGNORECASE,
)


def _strip_engine_clauses(text):
    """剥掉目标文本里的引擎导入子句（导入 Unity/Cocos/Godot 及变体）。"""

    return _ENGINE_CLAUSE_RE.sub(" ", str(text or "")).strip(" ，,；;、")


# C② 短词扩写：超短目标（如「法师」「骑士」）缺少构图与呈现方向，
# 补一组中性描述（不指定风格/配色，交由 style tail 与模型默认）。
_BARE_EXPANSION_ZH = "全身立绘，居中构图，造型特征鲜明，服装与配饰细节丰富"
_BARE_EXPANSION_EN = (
    "full-body character illustration, centered composition, "
    "distinctive silhouette, rich costume detail"
)
_BARE_THRESHOLD = 8

# 角色原画是三视图的正面基准：最终 image prompt 必须锁定「完整全身」构图。
# 用户原始描述里可能带「侧视站立 / 正侧面 / 背面 / 回头看」等会破坏正面
# 参考的构图词，先移除再追加统一约束，避免同一句里出现互相冲突的视角。
_CHARACTER_FRAMING_ZH = (
    "单人全身角色标准设定图，正面或轻微三分之四侧身，角色从头到脚完整入画；"
    "画面中只能有一个完整人物，只有一颗头、一个脖子和一张脸，不要双头、多头、"
    "多人、分身、复制人物或人物拼贴；"
    "头部、双手、双腿和双脚完整可见，不被画面裁切；"
    "双脚完整露出，身体比例自然，四肢无遮挡；"
    "画面居中，人物上下左右留出适当边距；"
    "纯白背景，无文字、无边框、无场景、无其他人物；"
    "服装和身体轮廓完整清晰。"
)
_CHARACTER_FRAMING_EN = (
    "single full-body character reference sheet, front view or a slight three-quarter turn, "
    "exactly one complete character only with exactly one head, one neck and one face, "
    "no two heads, extra heads, extra people, duplicates, clones, or character collage; "
    "character framed head to toe; head, both hands, both legs and both feet fully visible "
    "and not cropped; both feet fully shown, natural proportions, limbs unobstructed; "
    "centered composition with margin on all sides; pure white background, no text, "
    "no border, no scenery, no other characters; costume and body silhouette fully clear."
)

_CONFLICT_VIEW_RE = re.compile(
    r"(?:正侧视站立姿势|侧视站立姿势|正侧视站立|侧视站立|正侧面|侧面站立姿势|侧面站立|"
    r"侧身站立|侧视|侧身|回头看|回头|背影|背面|"
    r"side[-\s]?view|back[-\s]?view|looking\s+back|from\s+behind|facing\s+away)",
    re.IGNORECASE,
)


def _strip_conflicting_view_words(text):
    """移除会与「正面 / 三分之四」冲突的构图词。"""

    return _CONFLICT_VIEW_RE.sub(" ", str(text or "")).strip(" ，,；;、")


def _is_chinese(text):
    return bool(_HAN_RUN.search(str(text or "")))


# 中文「双丸子头」常被文生图模型误读成「两个头」。进入模型前先改写为
# 明确描述：两个丸子发髻长在同一个头上，只有一颗头。
_HEAD_AMBIGUITY_ZH_RE = re.compile(
    r"(?:双|两|兩|二)(?:个)?(?:丸子头|丸子发型|丸子发髻|丸子头造型|丸子)"
)
_HEAD_AMBIGUITY_EN_RE = re.compile(
    r"(?:double|two|twin)\s*[- ]?(?:hair\s*)?buns?(?:\s*hairstyle)?",
    re.IGNORECASE,
)
_HEAD_AMBIGUITY_ZH_VALUE = "丸子头发型（发髻盘在头顶）"
_HEAD_AMBIGUITY_EN_VALUE = "bun hairstyle with buns on the crown of one head"

# 无论用户是否填写负面提示词，这些构图/解剖约束都必须送给模型。
# OpenAI 兼容服务若不支持 negative_prompt 会忽略它，因此正向 framing
# 仍然承担兜底作用；DashScope 与本地 LCM 则直接使用这份合并结果。
MANDATORY_NEGATIVE_TERMS = (
    "two heads",
    "duplicate head",
    "extra head",
    "multiple heads",
    "multiple people",
    "twins",
    "clone",
    "character collage",
    "character sheet grid",
    "cropped feet",
    "out of frame",
    "multiple views",
    "text",
    "watermark",
    "signature",
    "lowres",
    "bad anatomy",
)


def _normalize_head_ambiguity(text):
    """把容易生成双头的发型词改写为单头描述。"""

    value = str(text or "")
    if _is_chinese(value):
        return _HEAD_AMBIGUITY_ZH_RE.sub(_HEAD_AMBIGUITY_ZH_VALUE, value)
    return _HEAD_AMBIGUITY_EN_RE.sub(_HEAD_AMBIGUITY_EN_VALUE, value)


def build_image_negative_prompt(user_negative=""):
    """合并用户负面提示词与强制的单人/全身构图约束。"""

    terms = [
        term.strip()
        for term in re.split(r"[,，;；]", str(user_negative or ""))
        if term.strip()
    ]
    terms.extend(MANDATORY_NEGATIVE_TERMS)
    return ", ".join(dict.fromkeys(terms))


_LOCAL_EN_TERMS = {
    "法师": "mage",
    "战士": "warrior",
    "弓箭手": "archer",
    "刺客": "rogue",
    "牧师": "priest",
    "骑士": "knight",
    "召唤师": "summoner",
    "德鲁伊": "druid",
    "武僧": "monk",
    "机械师": "engineer",
    "吟游诗人": "bard",
    "冒险者": "adventurer",
    "女性": "female",
    "女生": "female",
    "女法师": "female mage",
    "女战士": "female warrior",
    "男性": "male",
    "男生": "male",
    "男法师": "male mage",
    "男战士": "male warrior",
    "长发": "long hair",
    "短发": "short hair",
    "马尾": "ponytail",
    "双马尾": "twin-tail hair",
    "卷发": "curly hair",
    "直发": "straight hair",
    "齐刘海": "bangs",
    "光头": "bald",
    "银白": "silver hair",
    "白发": "white hair",
    "金色": "blonde hair",
    "金发": "blonde hair",
    "黑色": "black hair",
    "黑发": "black hair",
    "赤红": "red hair",
    "红发": "red hair",
    "海蓝": "blue hair",
    "蓝发": "blue hair",
    "紫罗兰": "violet hair",
    "紫发": "purple hair",
    "墨绿": "green hair",
    "绿发": "green hair",
    "樱粉": "pink hair",
    "粉发": "pink hair",
    "火焰": "fire",
    "火系": "fire",
    "冰霜": "ice",
    "冰系": "ice",
    "雷霆": "lightning",
    "雷系": "lightning",
    "剧毒": "poison",
    "毒系": "poison",
    "自然": "nature",
    "潮汐": "water",
    "水系": "water",
    "疾风": "wind",
    "风系": "wind",
    "神圣": "holy",
    "暗影": "shadow",
    "斗篷": "cloak",
    "长袍": "robe",
    "法杖": "staff",
    "大剑": "great sword",
    "长剑": "sword",
    "剑": "sword",
    "长弓": "long bow",
    "弓": "bow",
    "匕首": "dagger",
    "战斧": "axe",
    "战锤": "hammer",
    "长枪": "spear",
    "镰刀": "scythe",
    "盾": "shield",
    "魔典": "spell tome",
    "法球": "magic orb",
    "像素": "pixel art",
    "动漫": "anime illustration",
    "水彩": "watercolor",
    "全身": "full-body",
    "丸子头": "bun hairstyle",
    "boss": "boss",
    "RPG": "RPG",
}

_OVERRIDE_EN = {
    "female": "female",
    "male": "male",
    "neutral": "androgynous",
    "mage": "mage",
    "warrior": "warrior",
    "archer": "archer",
    "rogue": "rogue",
    "priest": "priest",
    "summoner": "summoner",
    "druid": "druid",
    "monk": "monk",
    "engineer": "engineer",
    "bard": "bard",
    "hero": "adventurer",
    "fire": "fire",
    "ice": "ice",
    "lightning": "lightning",
    "poison": "poison",
    "nature": "nature",
    "water": "water",
    "wind": "wind",
    "holy": "holy",
    "dark": "shadow",
    "silver": "silver hair",
    "white": "white hair",
    "gold": "blonde hair",
    "black": "black hair",
    "red": "red hair",
    "blue": "blue hair",
    "violet": "violet hair",
    "green": "green hair",
    "brown": "brown hair",
    "pink": "pink hair",
    "gray": "gray hair",
    "long": "long hair",
    "short": "short hair",
    "ponytail": "ponytail",
    "twin_tail": "twin-tail hair",
    "braid": "braided hair",
    "curly": "curly hair",
    "straight": "straight hair",
    "bangs": "bangs",
    "bald": "bald",
    "staff": "staff",
    "sword": "sword",
    "bow": "bow",
    "dagger": "dagger",
    "axe": "axe",
    "hammer": "hammer",
    "spear": "spear",
    "scythe": "scythe",
    "shield": "shield",
    "tome": "spell tome",
    "orb": "magic orb",
    "slim": "slim build",
    "muscular": "muscular build",
    "petite": "petite build",
    "tall": "tall build",
    "plump": "plump build",
    "cold": "cold expression",
    "warm": "warm smile",
    "angry": "angry expression",
    "stern": "stern expression",
    "mysterious": "mysterious expression",
    "sad": "sad expression",
    "cute": "cute expression",
}


def is_usable_image_prompt(text):
    """本地 Qwen 的英文候选经常输出 color=any 这类约束清单，不可直接送模型。"""

    value = str(text or "").strip()
    if len(value) < 24 or "\n" in value or "=" in value or _is_chinese(value):
        return False
    lowered = value.lower()
    if "no style change" in lowered or " color=any" in lowered:
        return False
    words = [word for word in lowered.replace(",", " ").split() if word]
    return len(words) >= 6 and "any" not in words


class LocalPromptTranslationError(ValueError):
    """The local English-only model cannot faithfully represent this input."""

    def __init__(self, message, untranslated=()):
        super().__init__(message)
        self.untranslated = untranslated


def confirmed_image_prompt(goal, overrides=None):
    """A cached candidate is usable only after consent for this exact text."""
    values = overrides or {}
    chinese = str(values.get("_prompt_zh") or "").strip()
    english = str(values.get("_prompt_en") or "").strip()
    if (values.get("_prompt_confirmed") is not True or not chinese or not english
            or _strip_engine_clauses(chinese) != _strip_engine_clauses(goal)):
        return None
    return {"prompt": goal, "prompt_zh": chinese, "prompt_en": english,
            "candidate_prompt": chinese, "applied": True, "confirmed": True,
            "provider": "user", "model": "user-confirmed-pair", "cloud_called": False}


# Literal substitutions, longest match first. Colours describe their actual
# neighbouring noun, rather than turning every white garment into white hair.
_LOCAL_LITERAL_TERMS = {
    **_LOCAL_EN_TERMS,
    "像素风": "pixel art", "角色": "character", "道具": "prop", "洞穴": "cave",
    "攻击动画": "attack animation", "待机动画": "idle animation", "动画": "animation",
    "攻击": "attack", "待机": "idle", "包含": "including", "一把": "", "做": "",
    "双丸子头": "bun hairstyle", "两个丸子头": "bun hairstyle",
    "银白": "silver-white", "金色": "golden", "黑色": "black",
    "赤红": "red", "海蓝": "ocean blue", "紫罗兰": "violet",
    "墨绿": "dark green", "樱粉": "pink",
    "跑酷少年": "male teenage parkour runner", "跑酷少女": "parkour girl", "跑酷": "parkour runner",
    "街头未来感": "futuristic street-style", "高马尾": "high ponytail",
    "利落短款机能外套": "sleek cropped techwear jacket",
    "宽松束脚工装裤": "loose cuffed cargo pants",
    "防滑高帮跑鞋": "grippy high-top running shoes", "手腕护具": "wrist guards",
    "脖子挂着半透明护目镜": "translucent goggles around neck",
    "斜挎小型机能包": "small crossbody utility bag",
    "动态向前冲刺跑酷姿势": "dynamic forward sprint",
    "重心前倾": "forward-leaning", "手臂自然摆动": "natural arm swing",
    "少年": "teenage boy", "少女": "teenage girl", "年轻": "young",
    "未来科技": "futuristic", "未来": "futuristic", "科技服": "techwear",
    "短夹克": "short jacket", "夹克": "jacket", "护目镜": "goggles",
    "轻便": "lightweight", "战术背包": "tactical backpack", "背包": "backpack",
    "运动鞋": "sneakers", "红蓝色": "red and blue", "红蓝": "red and blue",
    "轮廓清晰": "clear silhouette", "身体微微前倾": "leaning slightly forward",
    "微微前倾": "leaning slightly forward", "前倾": "leaning forward",
    "一只脚向前迈出": "one foot stepping forward", "手臂摆动": "swinging arms",
    "齐肩": "shoulder-length", "刘海": "bangs", "眼镜": "glasses",
    "棕色": "brown", "灰色": "gray", "深蓝色": "dark blue", "蓝色": "blue",
    "白色": "white", "红色": "red", "绿色": "green", "紫色": "purple",
    "黄色": "yellow", "橙色": "orange", "粉色": "pink", "淡蓝": "pale blue",
    "长裙": "long dress", "短裙": "short skirt", "连衣裙": "dress",
    "短裤": "shorts", "长裤": "trousers", "校服": "school uniform",
    "外套": "coat", "衬衫": "shirt", "短袖": "short sleeves", "长袖": "long sleeves",
    "卫衣": "hoodie", "围巾": "scarf", "靴子": "boots", "皮鞋": "leather shoes",
    "运动服": "sportswear", "休闲服": "casual clothes", "裙子": "skirt",
    "手持": "holding", "拿着": "holding", "戴着": "wearing", "戴": "wearing",
    "穿着": "wearing", "身穿": "wearing", "背着": "carrying", "抱着": "holding",
    "小女孩": "little girl", "小男孩": "little boy", "女孩": "girl", "男孩": "boy",
    "学生": "student", "老师": "teacher", "医生": "doctor", "护士": "nurse",
    "宇航员": "astronaut", "机器人": "robot", "老人": "elderly person",
    "骑手": "rider", "跑步": "running", "奔跑": "running", "行走": "walking",
    "站立": "standing", "站姿": "standing", "正面": "front view", "侧面": "side view",
    "纯白背景": "plain white background", "白色背景": "white background",
    "透明背景": "transparent background", "纯色背景": "plain background",
    "单人": "solo", "完整全身": "full body", "全身立绘": "full body illustration",
    "完整入画": "entire body visible", "轮廓": "silhouette", "清晰": "clear",
    "不要": "without", "没有": "without", "不带": "without", "无": "without",
    "武器": "weapons", "枪械": "firearms", "步枪": "rifle", "手枪": "pistol", "枪": "gun",
    "盔甲": "armor", "装甲": "armor", "武装": "armed", "战斗": "combat",
    "带": "with", "和": "and", "与": "and", "一个": "", "一位": "",
    "生成": "", "创建": "", "画一个": "", "请画": "", "的": "",
    **CHARACTER_TERMS,
}

_LOCAL_TERM_PATTERN = re.compile("|".join(
    re.escape(term) for term in sorted(_LOCAL_LITERAL_TERMS, key=len, reverse=True)
    if _is_chinese(term)
))
_LOCAL_NONVISUAL = re.compile(
    r"(?:并\s*)?(?:导出|输出到)\s*(?:unity|cocos|godot|unreal|ue\d?)\s*(?:项目|引擎|工程)?"
    r"|(?:不要|无需|不需要|不做)\s*(?:(?:生成|制作)\s*)?(?:任何\s*)?动画",
    re.IGNORECASE,
)


def build_local_english_prompt(goal, overrides=None):
    """Translate supported terms literally; never invent a fallback identity.

    Untranslated content is an explicit error, rather than silently dropping
    the user's distinguishing details or invoking a rewriting model.
    """

    overrides = overrides or {}
    if overrides.get("_pve_enemy"):
        return build_enemy_english_prompt(overrides.get("_enemy_original_prompt") or goal,
                                          overrides.get("_enemy_prompt_en"))
    text = _LOCAL_NONVISUAL.sub("", _strip_engine_clauses(unicodedata.normalize("NFKC", str(goal or ""))))
    if _HAN_RUN.search(text):
        translated = _LOCAL_TERM_PATTERN.sub(
            lambda match: " " + _LOCAL_LITERAL_TERMS[match.group()] + " ", text
        )
        unknown = tuple(dict.fromkeys(_HAN_RUN.findall(translated)))
        if unknown:
            raise LocalPromptTranslationError(
                "本地英文适配尚不能完整保留这些描述：{}。已停止生成并保留原文；"
                "请改用云端生图，或手动增强并核对中英文后采用。".format("、".join(unknown)[:120]),
                unknown,
            )
        text = re.sub(r"[^\S\n]+", " ", translated).strip()
    text = re.sub(r"(?:\s*[,，；;。、：:\n])+\s*", ", ", text).strip(" ,")
    if not text:
        raise LocalPromptTranslationError("原始角色描述为空，已停止生成")
    weapon = str(overrides.get("weapon") or "").strip()
    if (weapon in {"", "auto", "none"} and not re.search(
            r"\b(?:unarmed|gun|rifle|pistol|firearm|sword|staff|bow|dagger|axe|hammer|spear|scythe|shield|weapon|tome|orb|scepter|wand)\b",
            text, re.I)):
        text = "unarmed " + text
    phrases = []
    for code in ("gender", "class", "element", "hair_color", "hair_style",
                 "weapon", "build", "expression"):
        value = str(overrides.get(code) or "").strip()
        if value and value != "auto" and value in _OVERRIDE_EN:
            phrases.append(_OVERRIDE_EN[value])
    # Original subject precedes optional structured selections.
    phrases.insert(0, text)
    style = str(overrides.get("style") or "").strip()
    if style == "pixel":
        phrases.append("pixel art")
    elif style == "2d":
        phrases.append("anime illustration")
    elif style == "3d":
        phrases.append("3d render")
    elif "pixel" in text.lower():
        phrases.append("pixel art")
    elif "动漫" in text or "二次元" in text:
        phrases.append("anime illustration")
    for combined, base in (
        ("female mage", "mage"),
        ("male mage", "mage"),
        ("female warrior", "warrior"),
        ("male warrior", "warrior"),
    ):
        if combined in phrases and base in phrases:
            phrases.remove(base)
    unique = []
    for phrase in phrases:
        if phrase in unique or any(phrase in existing for existing in unique):
            continue
        unique.append(phrase)
    return ", ".join(unique)


def _compact_base(text, max_words=38, max_chars=64):
    """CLIP 77 token 限制下压缩主体描述，优先保留发型/服装等具体特征。"""

    value = str(text or "").strip()
    if _is_chinese(value):
        if len(value) <= max_chars:
            return value
        cut = value[:max_chars]
        index = max(cut.rfind(sep) for sep in "，,；;。")
        return (cut[:index] if index > max_chars // 2 else cut).strip(" ，,；;、")
    words = value.split()
    if len(words) <= max_words:
        return value
    return " ".join(words[:max_words]).rstrip(" ,;、")


_PRESENTATION_CUE = re.compile(
    r"\b(?:masterpiece|high detail|lineart|cel shading|lighting|sunlight|"
    r"rim light|sharp image|vivid colors|centered composition|background|"
    r"concept art|anime illustration|front view)\b", re.IGNORECASE,
)


def build_local_character_image_prompt(english, style=None, count_tokens=None):
    """Fit complete visual clauses before adding optional presentation cues."""
    base = _strip_conflicting_view_words(_normalize_head_ambiguity(english))
    clauses = list(dict.fromkeys(part.strip() for part in base.split(",") if part.strip()))
    framing = "solo full-body, one head"
    defaults = STYLE_PROMPT_TAILS_COMPACT.get(style, AUTO_TAIL_COMPACT).split(", ")
    if not any("background" in clause.lower() for clause in clauses):
        defaults = ["white background", *(cue for cue in defaults if cue != "plain background")]
    else:
        defaults = [cue for cue in defaults if cue != "plain background"]

    def fits(parts):
        return count_tokens is None or count_tokens(", ".join(parts)) <= 75

    selected = set()
    # Keep the initial brief first, then favour appearance and pose over lighting
    # and other presentation cues. Emit the surviving clauses in source order.
    priority = sorted(range(len(clauses)), key=lambda i: i != 0 and bool(_PRESENTATION_CUE.search(clauses[i])))
    for i in priority:
        candidate = [clauses[index] for index in sorted(selected | {i})]
        if fits([*candidate, framing]):
            selected.add(i)
    kept = [clause for i, clause in enumerate(clauses) if i in selected]
    omitted = [clause for i, clause in enumerate(clauses) if i not in selected]
    if not kept or 0 not in selected:
        raise LocalPromptTranslationError("本地生图的首段描述超出长度上限。请用逗号分开角色、服装和姿势。")
    parts = [*kept, framing]
    for cue in defaults:
        if cue not in parts and fits([*parts, cue]):
            parts.append(cue)
    return ", ".join(parts), omitted


def build_image_prompt(goal, overrides=None, enhanced_prompt=None, style=None, compact=False):
    """Compose a style-aware image prompt.

    Prefers an enhanced brief from the chat provider, falls back to the raw
    goal, and appends a style tail **in the same language** as the base text.
    Never forces "pixel" when the user did not ask for it. Engine-import
    clauses are stripped and ultra-short goals get a composition expansion
    so bare inputs like「法师」still render with usable framing.
    """

    if (overrides or {}).get("_pve_enemy"):
        base = str(enhanced_prompt or goal).strip()
        if compact:
            # Subject comes first: CLIP truncation must never drop 'slime' while
            # retaining a generic human standing/full-body template.
            base = _compact_base(base, max_words=48)
            return base + ", single game enemy, entire creature visible, centered with generous white margins, plain white background, pixel art"
        return base + "。单个完整游戏敌人，保留描述中的物种、形状和身体结构；完整入画，纯白背景，清晰轮廓，无文字、无其他角色。"
    if enhanced_prompt:
        base = enhanced_prompt
    elif goal:
        base = goal
    else:
        base = "a game character"

    stripped = _strip_engine_clauses(base)
    if stripped:
        base = stripped
    # 先修正「双丸子头→两个头」这类歧义词，再判断是否属于超短目标。
    base = _normalize_head_ambiguity(base)
    if len(base.strip()) < _BARE_THRESHOLD:
        subject = base.strip().rstrip("，,、") or ("游戏角色" if _is_chinese(base) else "a game character")
        expansion = _BARE_EXPANSION_ZH if _is_chinese(base) else _BARE_EXPANSION_EN
        base = "{}, {}".format(subject, expansion)

    base = _strip_conflicting_view_words(base)
    if not base:
        base = "游戏角色" if _is_chinese(goal) else "a game character"

    style_key = style or (overrides or {}).get("style") or "auto"
    if compact:
        if not _is_chinese(base):
            return build_local_character_image_prompt(base, style_key)[0]
        tail = STYLE_PROMPT_TAILS_ZH_COMPACT.get(style_key, AUTO_TAIL_ZH_COMPACT)
        return "{}, {}, {}".format(_compact_base(base), _CHARACTER_FRAMING_ZH_COMPACT, tail)

    if _is_chinese(base):
        tail = STYLE_PROMPT_TAILS_ZH.get(style_key, AUTO_TAIL_ZH)
        framing = _CHARACTER_FRAMING_ZH
    else:
        tail = STYLE_PROMPT_TAILS.get(style_key, AUTO_TAIL)
        framing = _CHARACTER_FRAMING_EN
    return "{}, {}, {}".format(base, framing, tail)


def build_enemy_english_prompt(original, translated=None):
    """Preserve creature identity; never replace an unknown subject with a human.

    The existing enemy-analysis call provides a faithful English visual brief.
    Known subjects have a deterministic fallback when that call is unavailable.
    """
    original = str(original or "").strip()
    translated = str(translated or "").strip()
    is_slime = bool(re.search(r"史莱姆|史来姆|slime", original, re.I))
    if (translated and not _is_chinese(translated) and is_usable_image_prompt(translated)
            and (not is_slime or re.search(r"slime|gelatinous|blob", translated, re.I))):
        return translated
    if not _is_chinese(original):
        return original
    subjects = {
        "史莱姆": "gelatinous slime blob", "史来姆": "gelatinous slime blob",
        "甲壳": "armored insect creature", "虫": "insect monster",
        "蘑菇": "mushroom monster", "菌": "fungal creature",
        "狼": "wolf beast", "蜘蛛": "spider creature", "蝙蝠": "bat creature",
        "骷髅": "skeleton monster", "巨像": "giant golem", "构装": "golem construct",
        "岩石": "rock creature", "龙": "dragon", "精灵": "fantasy sprite creature",
        "哥布林": "goblin", "机器人": "robot enemy", "兽": "monster beast",
        "人类": "human enemy", "士兵": "soldier", "骑士": "knight enemy",
    }
    subject = next((english for word, english in subjects.items() if word in original), None)
    if not subject:
        raise ValueError("无法取得忠实的敌人英文外形描述，请使用英文描述或检查敌人分析模型后重试")
    traits = {
        "球形": "simple spherical body", "圆润": "rounded body", "半透明": "translucent",
        "淡蓝": "pale blue", "两个小圆眼睛": "two small round eyes",
        "六条": "six legs", "四根": "four limbs", "节肢": "jointed insect legs",
        "厚重": "heavy armored body", "熔岩": "glowing lava cracks", "翅膀": "wings",
        "触手": "tentacles", "尖锐": "sharp edges", "巨大": "giant size",
        "绿色": "green", "紫色": "purple", "红色": "red", "蓝色": "blue",
    }
    if is_slime and "球形" in original:
        descriptors = []
        if "淡蓝" in original: descriptors.append("pale blue")
        if "半透明" in original: descriptors.append("translucent")
        return " ".join(descriptors + ["small round slime blob"]) + ", two tiny black dot eyes, simple smooth spherical jelly body"
    return ", ".join([subject, *(value for word, value in traits.items() if word in original)])

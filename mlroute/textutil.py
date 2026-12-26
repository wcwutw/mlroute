"""文字工具：數字正規化、語言檢查、解析。都不需要標準答案。"""
import json
import re
import unicodedata
from opencc import OpenCC

_s2t, _t2s = OpenCC("s2t"), OpenCC("t2s")
# 繁體中文本來就會用到、但 s2t 會改動的字
_SHARED = set("台后里面只干斗谷系松余范云几了表丑制志岳征郁朱准冲別并于卜沈咸姜游注床群峰吃喂炮痴秋灶周布采舍占托向暗凶伙杰才扎借杯灾布凭致布采欲家卷回念")
_cache: dict[str, bool] = {}
_EN = set("the a an is are was were of to in and that it for with on as this be so we he she they his her have has".split())
_SW = set("na ya wa kwa ni za la katika kila hivyo hii jumla jibu idadi yake wake kama alikuwa ana".split())
_NUM = r"\d[\d,]*(?:\.\d+)?"


def normalize_digits(t: str) -> str:
    """把孟加拉數字、全形數字等統一成 0-9。"""
    return "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in t)


def is_simplified_char(c: str) -> bool:
    if c not in _cache:
        _cache[c] = c not in _SHARED and _s2t.convert(c) != c and _t2s.convert(c) == c
    return _cache[c]


def strip_code(t: str) -> str:
    return re.sub(r"`[^`\n]*`", " ", re.sub(r"```.*?(```|\Z)", " ", t, flags=re.S))


def without_blocks(t: str) -> str:
    """只移除程式碼區塊，保留行內的 `函式名稱`。"""
    return re.sub(r"```.*?(```|\Z)", " ", t, flags=re.S)


def is_traditional_chinese(text: str, ignore_terms=()) -> bool:
    t = strip_code(text)
    for term in ignore_terms:
        t = t.replace(term, " ")
    cjk = re.findall(r"[\u4e00-\u9fff]", t)
    latin_words = re.findall(r"[A-Za-z]{2,}", t)
    if not cjk:
        return False
    simplified = sum(map(is_simplified_char, cjk)) / len(cjk)
    return simplified <= 0.02 and len(cjk) / (len(cjk) + 2 * len(latin_words)) >= 0.5


def language_ok(text: str, language: str, ignore_terms=()) -> bool:
    """輸出語言是否正確。約魯巴語用啟發式規則（拉丁字母、非英文、含約魯巴字符），只供參考。"""
    if language == "zh-TW":
        return is_traditional_chinese(text, ignore_terms)
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True  # 只有數字
    script = {"bn": ("\u0980", "\u09ff"), "te": ("\u0c00", "\u0c7f"), "th": ("\u0e00", "\u0e7f"),
              "ko": ("\uac00", "\ud7a3"), "hi": ("\u0900", "\u097f")}.get(language)
    if script:
        return sum(script[0] <= c <= script[1] for c in letters) / len(letters) >= 0.5
    words = re.findall(r"[^\W\d_]+", text.lower())
    english = sum(w in _EN for w in words) / max(1, len(words))
    if language == "en":
        return all(ord(c) < 0x250 for c in letters)
    if language == "sw":
        return english < 0.15 and sum(w in _SW for w in words) / max(1, len(words)) >= 0.08
    marks = any(c in "ẹọṣ" or unicodedata.combining(c) for c in unicodedata.normalize("NFD", text.lower()))
    return english < 0.15 and marks


def recall(terms, text) -> float:
    low = text.lower()
    return sum(t.lower() in low for t in terms) / len(terms) if terms else 1.0


_MARK = r"(?:答案|Answer|উত্তর|[IÌ]d[aá]h[uù]n|Jibu|సమాధానం|คำตอบ|정답|답|उत्तर)"


def has_answer_marker(text: str) -> bool:
    return re.search(_MARK, unicodedata.normalize("NFC", text), flags=re.I) is not None


def final_number(text: str):
    t = normalize_digits(unicodedata.normalize("NFC", text))
    t = re.sub(r"(?<=\d),(?=\d)", "", t)
    marked = re.findall(_MARK + r"\s*(?:是|為|is|은|는)?\s*[:：]?\s*[*$\\boxed{(৳₦₩₹]*\s*(-?\d+(?:\.\d+)?)", t, flags=re.I)
    if marked:
        return marked[-1]
    nums = re.findall(r"-?\d+(?:\.\d+)?", t)
    return nums[-1] if nums else None


def numbers(text: str) -> list[str]:
    """題目中的數字（去千分位逗號），保留出現次數。"""
    return [m.rstrip(",").replace(",", "") for m in re.findall(_NUM, normalize_digits(text))]


def replace_numbers(text: str, mapping: dict[str, int]) -> str:
    """一次替換所有數字，避免 3→5、5→7 互相干擾；保留千分位格式。"""
    def rep(m):
        raw = m.group(0)
        tail = raw[len(raw.rstrip(",")):]
        raw = raw.rstrip(",")
        v = raw.replace(",", "")
        if v not in mapping:
            return raw + tail
        return (f"{mapping[v]:,}" if "," in raw else str(mapping[v])) + tail
    return re.sub(_NUM, rep, normalize_digits(text))


def shared_numbers(texts: dict[str, str]) -> list[str]:
    """在每個語言版本中都以數字形式恰好出現一次的整數，只有這些可以安全地同步替換。"""
    lists = {k: numbers(t) for k, t in texts.items()}
    first = lists["en"]
    return [v for v in first if v.isdigit() and int(v) >= 2 and all(x.count(v) == 1 for x in lists.values())]


def code_block(text: str):
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", text, flags=re.S | re.I)
    return "\n\n".join(blocks) if blocks else None


def ngrams(t, n=3):
    t = re.sub(r"\s+", "", t)
    return {t[i:i + n] for i in range(max(1, len(t) - n + 1))}


def jaccard(a, b) -> float:
    x, y = ngrams(a), ngrams(b)
    return len(x & y) / len(x | y)


def quoted(text: str) -> set[str]:
    """題目引號中的用語，用來避免重複考同一句話。"""
    return {re.sub(r"\W", "", q) for q in re.findall(r"[「『“\"]([^」』”\"]{2,40})[」』”\"]", text)} - {""}


def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise ValueError("找不到 JSON")
    return json.loads(m.group(0))

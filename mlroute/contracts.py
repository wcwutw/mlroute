"""模組間唯一的共用介面。其他模組只能透過這些型別溝通。"""
import hashlib
import json
from typing import Literal, Optional
from pydantic import BaseModel, Field

PROMPT_VERSION = "p3"    # 改 strategies.py 的 prompt 時要 +1，否則會讀到舊快取
VERIFIER_VERSION = "v3"  # 改 verify.py 時要 +1

Phenomenon = Literal["cultural_idiom_loss", "non_en_multistep_reasoning", "code_switching_drift"]


def digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]


class Case(BaseModel):
    id: str
    phenomenon: Phenomenon
    language: Literal["zh-TW", "yo", "bn", "ko", "hi", "sw", "te", "th", "en"] = "zh-TW"  # 題目與輸出語言
    prompt: str
    verification_type: Literal["exact", "code", "rubric"]
    ground_truth: Optional[str] = None                             # exact
    tests: Optional[str] = None                                    # code：assert 敘述
    reference_solution: Optional[str] = None                       # code：Critic 用來驗證 tests
    required_concepts: list[str] = Field(default_factory=list)     # rubric：可判是非的敘述
    must_keep_terms: list[str] = Field(default_factory=list)
    good_answer: Optional[str] = None                              # judge 校準用
    bad_answer: Optional[str] = None                               # judge 校準用
    expected_failure_mode: str = ""
    corpus_index: Optional[int] = None   # 數學：平行語料中的題號
    cell: str = ""                       # plan.json 的組合名稱，例如 math_yo
    group: str = ""                      # 同源題目共用；切分與信賴區間都以此為單位
    split: Literal["r1", "r2"] = "r1"


class Job(BaseModel):
    case_id: str
    case_hash: str
    model: str
    strategy: str
    seed: int = 0

    @property
    def key(self) -> str:
        return digest([self.model_dump(), PROMPT_VERSION])


class Prediction(BaseModel):
    key: str
    job: Job
    answer: str
    calls: int
    tokens_in: int
    tokens_out: int
    latency_s: float
    truncated: bool = False
    extra: dict = Field(default_factory=dict)  # 中間產物，例如翻譯後的題目、classifier 的選擇


class Verdict(BaseModel):
    key: str
    passed: bool
    confidence: float
    method: Literal["exact", "code", "rubric"]
    lang_ok: bool
    entity_recall: float
    failure_type: Optional[str] = None
    detail: str = ""

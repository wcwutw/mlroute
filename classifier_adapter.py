"""論文 classifier 的接點（選用，目前未啟用）。

實作 load() 與 decide_batch()，並在 plan.json 的 repair_strategies 加入 "classifier_route" 即可啟用。

decide_batch 收到的每個 item 都是 dict：
    model                受測模型名稱（"qwen" / "llama"）
    language             "hi" / "sw" / "bn" / "yo" / "zh"
    phenomenon           現象名稱，可對應到 subject 特徵
    question             原始題目（母語）
    native_response      母語作答的完整回答
    translated_question  受測模型翻成英文的題目
    translated_response  根據英文題目產生的英文回答
item 內沒有標準答案，也不應該去讀取。

回傳與 items 等長的 list，每個元素是 "native" 或 "translate"。
"""


class PaperClassifier:
    def load(self):
        """載入權重、LaBSE 等資源。只會被呼叫一次。"""
        raise NotImplementedError("尚未接上 classifier 權重")

    def decide_batch(self, items: list[dict]) -> list[str]:
        raise NotImplementedError("尚未接上 classifier 特徵")


class MockClassifier:
    """--mock 專用。"""

    def load(self):
        pass

    def decide_batch(self, items):
        return ["translate" if i["language"] in ("yo", "bn") else "native" for i in items]

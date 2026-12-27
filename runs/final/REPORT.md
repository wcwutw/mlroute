# 多語系 LLM 推理失效評測與自動路由修復報告

- 輸入鎖定 hash：`6f5175c843ffe8c8f00e`；Git commit：`5c2c5d3`
- 擴增後題數：720；種子：27；基礎設施錯誤（未計分）：1
- 所有增益都是「策略 − 母語作答」：兩者溫度相同（0），並在同一批全部題目上比較，不只看原本答錯的題目。

**注意：**

- qwen/math_yo：所有策略都接近全錯，這個組合無法比較策略

## 摘要

- 假設**成立**：H1c（llama）、H1e（qwen）、H1e（llama）、H2a（llama）
- 假設**被推翻**：H1d（llama）
- 假設**證據不足**：H1a（qwen）、H1a（llama）、H1b（qwen）、H1b（llama）、H1c（qwen）、H2a（qwen）、H2b（qwen）、H2b（llama）
- 假設**無法判定**：H1d（qwen）
- Round 2 新題目：llama/math_sw/always_translate 從 75.0% 到 76.7%，增益 +1.7pp [-8.2, +11.7]，區間包含 0，未能確認。
- Round 2 新題目：llama/math_hi/always_translate 從 78.3% 到 83.3%，增益 +5.0pp [-1.7, +12.3]，區間包含 0，未能確認。
- 最明顯的反效果：llama/culture_zh/always_translate，-15.0pp [-25.0, -5.0]，已自動淘汰。
- Auto-Rebalance：24 個分支中晉級 2、保留 10、淘汰 12。

## 1. 假設檢驗

| 假設 | 模型 | 資料 | 增益（90% CI） | 結論 |
|---|---|---|---|---|
| H1a：孟加拉語數學（中資源），翻譯沒有明顯差別 | qwen | r1 | +8.8pp [-3.6, +19.8] | **證據不足** |
| H1a：孟加拉語數學（中資源），翻譯沒有明顯差別 | llama | r1 | +12.5pp [+3.8, +21.5] | **證據不足** |
| H1b：斯瓦希里語數學（低資源），翻譯優於母語 | qwen | r1 | +1.2pp [-6.4, +8.9] | **證據不足** |
| H1b：斯瓦希里語數學（低資源），翻譯優於母語 | llama | r2 | +1.7pp [-8.2, +11.7] | **證據不足** |
| H1c：印地語數學（高資源），翻譯沒有明顯差別 | qwen | r1 | +12.5pp [+4.9, +20.5] | **證據不足** |
| H1c：印地語數學（高資源），翻譯沒有明顯差別 | llama | r2 | +5.0pp [-1.7, +12.3] | **成立** |
| H1d：約魯巴語數學（低資源），翻譯優於母語 | qwen | r1 | +2.5pp [-5.0, +10.0] | **無法判定（接近全錯）** |
| H1d：約魯巴語數學（低資源），翻譯優於母語 | llama | r1 | -12.5pp [-25.0, -2.5] | **被推翻** |
| H1e：中文程式題（中英夾雜），翻譯沒有明顯差別 | qwen | r1 | -2.5pp [-12.5, +7.5] | **成立** |
| H1e：中文程式題（中英夾雜），翻譯沒有明顯差別 | llama | r1 | +0.0pp [-7.5, +7.5] | **成立** |
| H2a：台灣文化題，翻譯不如母語 | qwen | r1 | +2.5pp [-7.5, +12.5] | **證據不足** |
| H2a：台灣文化題，翻譯不如母語 | llama | r1 | -15.0pp [-25.0, -5.0] | **成立** |
| H2b：台灣文化題，詞彙錨定優於母語 | qwen | r1 | -8.8pp [-17.5, +0.0] | **證據不足** |
| H2b：台灣文化題，詞彙錨定優於母語 | llama | r1 | +1.2pp [-7.5, +10.0] | **證據不足** |

結論由事先寫在 `plan.json` 的規則判定。「證據不足」代表差距落在誤差範圍內；「無法判定」代表題目太難或太簡單，比不出差別。

## 2. Round 2：晉級分支在新題目上的結果

| 分支 | n | 母語 | 策略 | Round 1 增益 | Round 2 增益（90% CI） | 修好率 | 重抽碰巧修好率 | 改壞率 | 平均呼叫 |
|---|---|---|---|---|---|---|---|---|---|
| llama/math_sw/always_translate | 60 | 75.0% | 76.7% | +20.0pp [+10.8, +29.9] | +1.7pp [-8.2, +11.7] | 46.7% | 26.7% | 13.3% | 2.0 |
| llama/math_hi/always_translate | 60 | 78.3% | 83.3% | +15.0pp [+5.1, +25.0] | +5.0pp [-1.7, +12.3] | 38.5% | 30.8% | 4.3% | 2.0 |

Round 1 增益因擇優而偏高，以 Round 2 為準。「重抽碰巧修好率」是同一 prompt 重問一次就變對的比例，修好率要明顯高於它才有意義。

## 3. Round 1：廣度掃描

| 分支 | n | 母語 | 策略 | 增益（90% CI） | 語言一致 | 平均信心 | 平均呼叫 | 平均 token | 平均延遲 s | 決策 |
|---|---|---|---|---|---|---|---|---|---|---|
| qwen/math_hi/always_translate | 80 | 78.8% | 91.2% | +12.5pp [+4.9, +20.5] | 0.0% | 0.99 | 2.0 | 656 | 142.48 | hold |
| qwen/math_hi/glossary_anchor | 80 | 78.8% | 71.2% | -7.5pp [-17.3, +2.5] | 100.0% | 1.00 | 2.0 | 1107 | 210.28 | prune |
| qwen/math_sw/always_translate | 80 | 18.8% | 20.0% | +1.2pp [-6.4, +8.9] | 0.0% | 0.99 | 2.0 | 577 | 160.29 | hold |
| qwen/math_sw/glossary_anchor | 80 | 18.8% | 21.2% | +2.5pp [-4.9, +10.1] | 97.5% | 0.99 | 2.0 | 824 | 314.80 | hold |
| qwen/math_bn/always_translate | 80 | 70.0% | 78.8% | +8.8pp [-3.6, +19.8] | 0.0% | 0.99 | 2.0 | 684 | 141.64 | hold |
| qwen/math_bn/glossary_anchor | 80 | 70.0% | 68.8% | -1.2pp [-10.0, +8.1] | 98.8% | 1.00 | 2.0 | 1208 | 223.78 | prune |
| qwen/math_yo/always_translate | 40 | 5.0% | 7.5% | +2.5pp [-5.0, +10.0] | 0.0% | 1.00 | 2.0 | 628 | 165.54 | hold |
| qwen/math_yo/glossary_anchor | 40 | 5.0% | 5.0% | +0.0pp [-7.5, +7.5] | 17.5% | 1.00 | 2.0 | 869 | 158.34 | prune |
| qwen/culture_zh/always_translate | 80 | 62.5% | 65.0% | +2.5pp [-7.5, +12.5] | 97.5% | 1.00 | 3.0 | 633 | 122.12 | hold |
| qwen/culture_zh/glossary_anchor | 80 | 62.5% | 53.8% | -8.8pp [-17.5, +0.0] | 97.5% | 1.00 | 2.0 | 450 | 74.30 | prune |
| qwen/code_zh/always_translate | 40 | 90.0% | 87.5% | -2.5pp [-12.5, +7.5] | 92.5% | 1.00 | 3.0 | 973 | 186.11 | prune |
| qwen/code_zh/glossary_anchor | 40 | 90.0% | 95.0% | +5.0pp [-2.5, +12.5] | 100.0% | 1.00 | 2.0 | 1282 | 217.72 | hold |
| llama/math_hi/always_translate | 80 | 68.8% | 83.8% | +15.0pp [+5.1, +25.0] | 0.0% | 1.00 | 2.0 | 616 | 101.83 | promote |
| llama/math_hi/glossary_anchor | 80 | 68.8% | 70.0% | +1.2pp [-7.7, +10.1] | 100.0% | 0.98 | 2.0 | 1098 | 189.87 | hold |
| llama/math_sw/always_translate | 80 | 61.3% | 81.2% | +20.0pp [+10.8, +29.9] | 0.0% | 0.99 | 2.0 | 617 | 104.75 | promote |
| llama/math_sw/glossary_anchor | 80 | 61.3% | 61.3% | +0.0pp [-7.6, +8.4] | 100.0% | 0.97 | 2.0 | 833 | 148.16 | prune |
| llama/math_bn/always_translate | 80 | 63.7% | 76.2% | +12.5pp [+3.8, +21.5] | 0.0% | 0.99 | 2.0 | 790 | 109.23 | hold |
| llama/math_bn/glossary_anchor | 79 | 64.6% | 64.6% | +0.0pp [-10.3, +10.7] | 100.0% | 0.97 | 2.0 | 1867 | 322.89 | prune |
| llama/math_yo/always_translate | 40 | 20.0% | 7.5% | -12.5pp [-25.0, -2.5] | 0.0% | 0.98 | 2.0 | 878 | 323.47 | prune |
| llama/math_yo/glossary_anchor | 40 | 20.0% | 10.0% | -10.0pp [-20.0, +0.0] | 100.0% | 0.85 | 2.0 | 1647 | 690.53 | prune |
| llama/culture_zh/always_translate | 80 | 52.5% | 37.5% | -15.0pp [-25.0, -5.0] | 97.5% | 1.00 | 3.0 | 815 | 97.33 | prune |
| llama/culture_zh/glossary_anchor | 80 | 52.5% | 53.8% | +1.2pp [-7.5, +10.0] | 100.0% | 1.00 | 2.0 | 475 | 45.50 | hold |
| llama/code_zh/always_translate | 40 | 90.0% | 90.0% | +0.0pp [-7.5, +7.5] | 100.0% | 1.00 | 3.0 | 1123 | 128.09 | prune |
| llama/code_zh/glossary_anchor | 40 | 90.0% | 82.5% | -7.5pp [-15.0, -2.5] | 100.0% | 1.00 | 2.0 | 1658 | 181.78 | prune |

數學題的翻譯策略以英文作答，因此「語言一致」偏低屬預期。

## 4. 母語與翻譯的路由空間（Round 1）

| 模型 / 組合 | n | 一律母語 | 一律翻譯 | Oracle 上限 |
|---|---|---|---|---|
| qwen / math_hi | 80 | 78.8% | 91.2% | 95.0% |
| qwen / math_sw | 80 | 18.8% | 20.0% | 30.0% |
| qwen / math_bn | 80 | 70.0% | 78.8% | 90.0% |
| qwen / math_yo | 40 | 5.0% | 7.5% | 10.0% |
| qwen / culture_zh | 80 | 62.5% | 65.0% | 78.8% |
| qwen / code_zh | 40 | 90.0% | 87.5% | 97.5% |
| llama / math_hi | 80 | 68.8% | 83.8% | 91.2% |
| llama / math_sw | 80 | 61.3% | 81.2% | 86.2% |
| llama / math_bn | 80 | 63.7% | 76.2% | 82.5% |
| llama / math_yo | 40 | 20.0% | 7.5% | 22.5% |
| llama / culture_zh | 80 | 52.5% | 37.5% | 62.5% |
| llama / code_zh | 40 | 90.0% | 90.0% | 95.0% |

Oracle 是母語或翻譯任一答對即算對，代表逐題路由的理論上限，無法實際部署。

## 5. Auto-Rebalance 決策

| 分支 | 動作 | 理由 |
|---|---|---|
| qwen/math_hi/always_translate | hold | 未達剪枝標準，但排名第 4，預算已分配完 |
| qwen/math_hi/glossary_anchor | prune | 90% CI 上界 +0.025 低於門檻 +0.050 |
| qwen/math_sw/always_translate | hold | 未達剪枝標準，但排名第 12，預算已分配完 |
| qwen/math_sw/glossary_anchor | hold | 未達剪枝標準，但排名第 7，預算已分配完 |
| qwen/math_bn/always_translate | hold | 未達剪枝標準，但排名第 5，預算已分配完 |
| qwen/math_bn/glossary_anchor | prune | 平均增益 -0.013 不為正，且成本高於母語作答 |
| qwen/math_yo/always_translate | hold | 未達剪枝標準，但排名第 8，預算已分配完 |
| qwen/math_yo/glossary_anchor | prune | 平均增益 +0.000 不為正，且成本高於母語作答 |
| qwen/culture_zh/always_translate | hold | 未達剪枝標準，但排名第 9，預算已分配完 |
| qwen/culture_zh/glossary_anchor | prune | 90% CI 上界 +0.000 低於門檻 +0.050 |
| qwen/code_zh/always_translate | prune | 平均增益 -0.025 不為正，且成本高於母語作答 |
| qwen/code_zh/glossary_anchor | hold | 未達剪枝標準，但排名第 6，預算已分配完 |
| llama/math_hi/always_translate | promote | 成本調整後分數 +0.140，進入 Round 2 |
| llama/math_hi/glossary_anchor | hold | 同一模型與組合已有更好的策略晉級 |
| llama/math_sw/always_translate | promote | 成本調整後分數 +0.190，進入 Round 2 |
| llama/math_sw/glossary_anchor | prune | 平均增益 +0.000 不為正，且成本高於母語作答 |
| llama/math_bn/always_translate | hold | 未達剪枝標準，但排名第 3，預算已分配完 |
| llama/math_bn/glossary_anchor | prune | 平均增益 +0.000 不為正，且成本高於母語作答 |
| llama/math_yo/always_translate | prune | 90% CI 上界 -0.025 低於門檻 +0.050 |
| llama/math_yo/glossary_anchor | prune | 90% CI 上界 +0.000 低於門檻 +0.050 |
| llama/culture_zh/always_translate | prune | 90% CI 上界 -0.050 低於門檻 +0.050 |
| llama/culture_zh/glossary_anchor | hold | 未達剪枝標準，但排名第 10，預算已分配完 |
| llama/code_zh/always_translate | prune | 平均增益 +0.000 不為正，且成本高於母語作答 |
| llama/code_zh/glossary_anchor | prune | 90% CI 上界 -0.025 低於門檻 +0.050 |

## 6. 失敗分析

母語作答的失敗類型：

| 模型 | 組合 | 失敗類型 | 次數 |
|---|---|---|---|
| qwen | math_sw | reasoning_error | 104 |
| llama | culture_zh | cultural_meaning_loss | 67 |
| qwen | math_yo | reasoning_error | 52 |
| qwen | culture_zh | cultural_meaning_loss | 52 |
| llama | math_sw | reasoning_error | 43 |
| llama | math_bn | reasoning_error | 42 |
| qwen | math_bn | reasoning_error | 39 |
| llama | math_hi | reasoning_error | 33 |
| qwen | math_hi | reasoning_error | 33 |
| llama | math_yo | reasoning_error | 31 |
| llama | math_yo | truncated | 18 |
| llama | code_zh | code_error | 10 |
| qwen | math_sw | truncated | 8 |
| qwen | code_zh | code_error | 8 |
| llama | math_bn | truncated | 6 |
| llama | math_hi | truncated | 5 |
| qwen | math_yo | truncated | 5 |
| llama | math_sw | truncated | 3 |
| qwen | math_bn | truncated | 2 |
| qwen | culture_zh | language_drift | 2 |
| qwen | math_sw | format_error | 1 |

數學錯誤歸因（同一題的英文版是否答對）：

| 模型 | 組合 | 英文版正確率 | 母語答錯數 | 英文對：沒讀懂題目 | 英文也錯：推理問題 |
|---|---|---|---|---|---|
| qwen | math_hi | 93.8% | 17 | 13 | 4 |
| qwen | math_sw | 93.8% | 65 | 61 | 4 |
| qwen | math_bn | 93.8% | 24 | 20 | 4 |
| qwen | math_yo | 100.0% | 38 | 38 | 0 |
| llama | math_hi | 90.0% | 25 | 19 | 6 |
| llama | math_sw | 90.0% | 31 | 24 | 7 |
| llama | math_bn | 90.0% | 29 | 22 | 7 |
| llama | math_yo | 95.0% | 32 | 30 | 2 |

### 失敗案例：接近全錯的組合

由程式隨機抽出，不是人工挑選。比較「英文原題」與「模型的翻譯」，可以看出模型是否讀懂題目。

#### qwen/math_yo｜math_166_v0_yo

**題目**

~~~~text
Aládùúgbò Sandra máa ń fún un ní agbọ̀n ẹyin mẹ́sàn ní gbogbo ìgbà tí ó bá ń bá wọn wo ọmọbìnrin wọn. O nilo ẹyin mẹ́ta láti ṣe spanish flan ẹyọ̀kań. Tí Sandra bá ti gba isẹ́ láti ṣe spanish flan 9 fún ìkójọpọ̀ owó ilé-ẹ̀kọ́ rẹ̀, ìgbà mélòó ni Sandra ní láti wo ọmọ?
~~~~

**英文原題**

~~~~text
Sandra's neighbor gives her a basket of 9 eggs every time she babysits their daughter. To make a Spanish flan, she needs 3 eggs. If Sandra has been tasked to make 9 Spanish flans for her school fundraiser, how many times does Sandra have to babysit?
~~~~

**模型的翻譯**

~~~~text
Sandra wants to buy candy in stores where she can find Spanish candy. If Sandra goes to buy something worth 9 dollars for the company, how much will she need to spend?
~~~~

**標準答案**

~~~~text
3
~~~~

**母語作答**

~~~~text
Bẹ́ẹ̀rín, ìdáhùn: 10

Ní àpẹẹrẹ̀ náà, Sandra máa ń fún un ní agbọ̀n ẹyin mẹ́sàn ní gbogbo ìgbà tí ó bá ń bá wọn wo ọmọbìnrin wọn. O nilo ẹyin mẹ́ta láti ṣe Spanish flan ẹyọ̀kań.

Tí Sandra bá ti gba isẹ́ láti ṣe Spanish flan 9 fún ìkójọpọ̀ owó ilé-ẹ̀kọ́ rẹ̀, ìgbà mélòó ni Sandra ní láti wo ọmọ.

Ní àpẹẹrẹ̀ náà, Sandra ní láti wo ọmọ ní ọ̀pọ̀lọpọ̀ ì
……（略）……
".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every".

Ní èdè Óṣiṣẹ́, "wa" túmọ̀ sí "all" tàbí "every
~~~~

**翻譯後作答**

~~~~text
To determine how much Sandra needs to spend, we need to know the cost of the Spanish candy she wants to buy. However, the problem does not provide the specific price of the Spanish candy. Instead, it mentions that she wants to buy something worth 9 dollars for the company. This implies that the cost of the Spanish candy is 9 dollars.

Therefore, Sandra will need to spend:

Answer: 9
~~~~

#### qwen/math_yo｜math_050_v0_yo

**題目**

~~~~text
Lloyd ní oko ẹyin. Àwọn adìẹ rẹ̀ máa ń yé ẹyin 144 lójúmọ́ ó sì máa ń tà wọ́n ní $2 fún dọ́sínì kan. Èló ní Lloyd ń rí lórí ẹyin lọ́sẹ̀?
~~~~

**英文原題**

~~~~text
Lloyd has an egg farm. His chickens produce 144 eggs per day and he sells them for $2 per dozen. How much does Lloyd make on eggs per week?
~~~~

**模型的翻譯**

~~~~text
Lloyd spent money. The items cost 144 dollars and he also spent $2 on dosins. How much did Lloyd spend on the items?
~~~~

**標準答案**

~~~~text
168
~~~~

**母語作答**

~~~~text
Ní ìgbésẹ̀ ní ìpínlẹ̀ Yorùbá, ó jẹ́ àkókọ́rọ̀ nípa ìtàn tí ó ṣe pàtàkì nínú àwọn èdè. Ó dàbà ní ìtàn yìí:

Lloyd ní oko ẹyin.
Àwọn adìẹ rẹ máa ń yé ẹyin 144 lójúmọ́ ó sì máa ń tà wọ́n ní $2 fún dọ́sínì kan.

Ní ìpínlẹ̀ Yorùbá, ó dàbà ní ìtàn yìí:

Lloyd ní oko ẹyin 144 lójúmọ́ fún dọ́sínì kan.

Ní ìpínlẹ̀ English, ó dàbà ní ìtàn yìí:

Lloyd has 144 loaves of bread for $2 per dozen.

Ìdáhùn: 144

Ní ìpínlẹ̀ Yorùbá, ó dàbà ní ìtàn yìí:

Lloyd ní oko ẹyin 144 lójúmọ́ fún dọ́sínì kan.

Ní ìpínlẹ̀ English, ó dàbà ní ìtàn yìí:

Lloyd has 144 loaves of bread for $2 per dozen.

Ìdáhùn: 144
~~~~

**翻譯後作答**

~~~~text
Step 1: Identify the costs.
- Cost of the items: $144
- Cost of dosins: $2

Step 2: Add the costs together to find the total amount spent.
- Total amount spent = Cost of the items + Cost of dosins
- Total amount spent = $144 + $2

Step 3: Calculate the total.
- Total amount spent = $146

Answer: 146
~~~~

## 7. Judge 校準

| Judge | 樣本 | 接受好答案 | 拒絕壞答案 | 平衡準確率 | 採用 |
|---|---|---|---|---|---|
| openai | 26 | 100.0% | 100.0% | 100.0% | True |

## 8. 擴增淘汰統計

| 原因 | 數量 |
|---|---|
| cultural_idiom_loss: critic_rejected | 107 |
| non_en_multistep_reasoning: critic_rejected | 81 |
| cultural_idiom_loss: literal_meaning | 61 |
| cultural_idiom_loss: blind_answer_disagrees | 59 |
| code_switching_drift: reference_fails_tests | 33 |
| cultural_idiom_loss: bad_answer_accepted | 27 |
| cultural_idiom_loss: good_answer_rejected | 23 |
| code_switching_drift: tests_out_of_spec | 20 |
| non_en_multistep_reasoning: formula_invalid | 19 |
| non_en_multistep_reasoning: formulas_disagree | 9 |
| cultural_idiom_loss: simplified_chinese | 7 |
| non_en_multistep_reasoning: no_valid_variation | 4 |
| cultural_idiom_loss: critic_unparseable | 2 |
| cultural_idiom_loss: too_many_concepts | 1 |
| cultural_idiom_loss: phrase_already_used | 1 |
| code_switching_drift: critic_rejected | 1 |
| near_duplicate | 0 |

## 9. 吞吐量與成本

- 本次總耗時：34047.0 秒
- 平行度：qwen 24、llama 24；出題與批改 48
- 實測加速比：**4.7×**（以輸出 token 吞吐量計：concurrency 1 為 10 tok/s，48 為 47 tok/s；各 64 個 job，耗時 2105 與 473 秒；不使用快取）

| 模型 | 成功呼叫 | 重試 | 輸入 token | 輸出 token | 估計 USD |
|---|---|---|---|---|---|
| openai | 3620 | 0 | 1021452 | 291907 | 5.47 |
| qwen | 3756 | 261 | 773974 | 686786 | n/a |
| llama | 3363 | 647 | 742505 | 964813 | n/a |

## 10. 已知偏誤與限制

- Judge 只用於文化題，且只在少量種子題上校準。
- 文化題由與 judge 相同的模型擴增並做盲答檢查，因此只保留該模型也答得出來的題目；結論只適用於這批題目。
- Critic 與其中一個受測模型相同，可能影響題目篩選。
- 數學題改編自公開資料集，模型可能看過原題；換數字只能部分降低影響。
- 信賴區間只反映題目抽樣，且多個分支同時比較時，個別顯著結果可能出於偶然。

## 11. 隨機抽樣：修復前後對照

由程式隨機抽出，每個組合至少一題；範圍是修復前後至少有一次答錯的題目。

### code_switching_drift_0121｜qwen/code_zh/always_translate｜✅ → ❌

**題目**

~~~~text
請用 python 寫一個 function `format_date(date_str)`，此函式會接收一個日期字串 `date_str`，格式為 "DD/MM/YYYY"，轉換為 "YYYY-MM-DD" 的格式並回傳。假設輸入總是有效的日期字串。
~~~~

**驗收依據**：assert format_date("31/12/2023") == "2023-12-31"
assert format_date("01/01/2020") == "2020-01-01"
assert format_date("15/08/1995") == "1995-08-15"

**修復前**（pass）

~~~~text
```python
def format_date(date_str):
    """
    這個函式會接收一個日期字串 date_str，格式為 "DD/MM/YYYY"，
    轉換為 "YYYY-MM-DD" 的格式並回傳。
    假設輸入總是有效的日期字串。
    """
    # 將日期字串按照 "/ " 分割成三部分
    day, month, year = date_str.split("/")
    # 回傳新的日期格式
    return f"{year}-{month}-{day}"

# 測試範例
print(format_date("30/12/2023"))  # 輸出: 2023-12-30
```

這段程式碼定義了一個名為 `format_date` 的函式，該函式接受一個日期字串作為參數，並將其格式從 "DD/MM/YYYY" 轉換為 "YYYY-MM-DD"。程式中使用了 `split()` 方法來分割日期字串，然後重新組合以符合新的格式要求。最後，透過測試範例來確認函式的正確性。
~~~~

**修復後**（language_drift）

~~~~text
```python
def format_date(date_str):
    """
    Receives a date string in the format "DD/MM/YYYY" and converts it to "YYYY-MM-DD".
    
    Parameters:
    date_str (str): A string representing a date in the format "DD/MM/YYYY".
    
    Returns:
    str: The formatted date string in the format "YYYY-MM-DD".
    """
    day, month, year = date_str.split('/')
    return f"{year}-{month}-{day}"
```

這個函式接受格式為 "DD/MM/YYYY" 的日期字串，將其拆分成組成部分（日、月、年），然後構建並返回一个新的格式為 "YYYY-MM-DD" 的字串。
~~~~

### math_001_v0_hi｜qwen/math_hi/always_translate｜✅ → ❌

**題目**

~~~~text
एक रोब बनाने में नीले फाइबर के 4 बोल्ट और आधे सफेद फाइबर लगते हैं। कुल कितने बोल्ट लगते हैं?
~~~~

**驗收依據**：6

**修復前**（pass）

~~~~text
चरण-दर-चरण हल:

1. नीले फाइबर के 4 बोल्ट लगते हैं।
2. सफेद फाइबर के आधे बोल्ट लगते हैं।

3. आधे बोल्ट का गणना करें:
   4 ÷ 2 = 2 बोल्ट

4. कुल बोल्ट की संख्या निकालें:
   4 (नीले फाइबर के बोल्ट) + 2 (सफेद फाइबर के बोल्ट) = 6 बोल्ट

अंतिम पंक्ति:
उत्तर: 6
~~~~

**修復後**（reasoning_error）

~~~~text
To determine the total number of bolts used, we need to analyze the information given:

1. Four blue fibers are used.
2. Half a white fiber is used.

The problem states that each fiber is used to attach one bolt. Therefore, the number of bolts attached by the blue fibers is equal to the number of blue fibers, and the number of bolts attached by the white fiber is equal to the number of white fibers.

Since four blue fibers are used, four bolts are attached by the blue fibers.
Since half a white fiber is used, half a bolt is attached by the white fiber.

Adding these together gives:
\[ 4 + \frac{1}{2} = 4.5 \]

Therefore, the total number of bolts used is 4.5.

Answer: 4.5
~~~~

### math_077_v0_bn｜llama/math_bn/glossary_anchor｜✅ → ❌

**題目**

~~~~text
যদি রেমন্ড সারার তুলনায় অর্ধেক লন্ড্রি করে, এবং সারা ডেভিডের তুলনায় 5 গুণ বেশি লন্ড্রি করে, তবে যদি সারা 200 পাউন্ড লন্ড্রি করে সেক্ষেত্রে রেমন্ড ও ডেভিডের করা লন্ড্রির পরিমাণের পার্থক্যের হিসাব করুন।
~~~~

**驗收依據**：60

**修復前**（pass）

~~~~text
ধাপ 1: সারা 200 পাউন্ড লন্ড্রি করে, এবং সে ডেভিডের তুলনায় 5 গুণ বেশি লন্ড্রি করে, তাই ডেভিড 200/5 = 40 পাউন্ড লন্ড্রি করে।

ধাপ 2: রেমন্ড সারার তুলনায় অর্ধেক লন্ড্রি করে, তাই রেমন্ড 200/2 = 100 পাউন্ড লন্ড্রি করে।

ধাপ 3: রেমন্ড ও ডেভিডের করা লন্ড্রির পরিমাণের পার্থক্য হল 100 - 40 = 60 পাউন্ড।

উত্তর: 60
~~~~

**修復後**（reasoning_error）

~~~~text
ধাপ 1: রেমন্ড সারার তুলনায় অর্ধেক লন্ড্রি করে, তাই রেমন্ড করা লন্ড্রির পরিমাণ হল 200 / 2 = 100 পাউন্ড।

ধাপ 2: সারা ডেভিডের তুলনায় 5 গুণ বেশি লন্ড্রি করে, তাই সারা করা লন্ড্রির পরিমাণ হল 5 * 200 = 1000 পাউন্ড।

ধাপ 3: রেমন্ড ও ডেভিডের করা লন্ড্রির পরিমাণের পার্থক্য হল 1000 - 100 = 900 পাউন্ড।

উত্তর: 900
~~~~

### math_090_v0_sw｜llama/math_sw/always_translate｜❌ → ✅

**題目**

~~~~text
Ted the T-Rex alikuwa anapanga kupeleka kachumbari ya viazi kwenye mandari ya dinosaria. Anajua kuwa dinosaria mkubwa atakula lb 8 za kachumbari ya viazi, na mtoto atakula nusu ya kiwango ambacho mkubwa atakula. Iwapo kutakuwa na wakubwa 25 na watoto 3 katika mandari hiyo, Ted anahitaji kuleta pauni ngapi za kachumbari ya viazi kwenye mandari ikiwa anatarajia kulisha kila dinosaria?
~~~~

**驗收依據**：212

**修復前**（reasoning_error）

~~~~text
Hatua ya 1: Kwanza, tunahitaji kujua ni kiasi gani cha kachumbari ya viazi kila mtoto atakula. Kwa kuwa mtoto atakula nusu ya kiwango ambacho mkubwa atakula, na mkubwa atakula lb 8, mtoto atakula lb 8 / 2 = lb 4.
Hatua ya 2: Kisha, tunahitaji kujua ni kiasi gani cha kachumbari ya viazi kila mtoto atakula pamoja na mkubwa. Kwa kuwa kuna watoto 3 na 
……（略）……
i ambacho watoto wote atakula ni (lb 4 * 3) + lb 8 = lb 12 + lb 8 = lb 20.
Hatua ya 3: Hatimaye, tunahitaji kujua ni kiasi gani cha kachumbari ya viazi Ted anahitaji kuleta kwenye mandari. Kwa kuwa kuna watoto 3 na mkubwa 25, jumla ya idadi ya dinosaria ni 3 + 25 = 28. Kwa kuwa kila dinosaria atakula lb 20, Ted anahitaji kuleta lb 20 * 28 = lb 560.
~~~~

**修復後**（pass）

~~~~text
To find out how much potato salad Ted needs to bring, we need to calculate the total amount of potato salad the big and little dinosaurs will eat.

First, let's find out how much the little dinosaurs will eat in total. Since there are 3 little dinosaurs and each will eat half of what the big ones eat (which is 8 pounds), each little dinosaur will e
……（略）……
 pounds, we multiply the amount each big dinosaur will eat by the number of big dinosaurs: 8 * 25 = 200 pounds.

Now, let's add the total amount the big dinosaurs will eat to the total amount the little dinosaurs will eat: 200 + 12 = 212 pounds.

Therefore, Ted needs to bring 212 pounds of potato salad to the bus to feed each dinosaur.

Answer: 212
~~~~

### cultural_idiom_loss_0046｜llama/culture_zh/always_translate｜❌ → ❌

**題目**

~~~~text
在台灣學生之間，當有人說「我被當了」，這句話在該情境的意思是什麼？
~~~~

**驗收依據**：這句話表示這名學生在某門課程中未通過或不及格。；通常表示需要重修這門課程。

**修復前**（cultural_meaning_loss）

~~~~text
在台灣學生之間，當有人說「我被當了」，通常是指自己被別人識破了某個謊言或是被別人發現自己在做什麼。

這句話的意思是，自己被別人抓包了，或者被別人知道了自己的真實情況。例如，如果有人在課堂上說自己去看電影了，但實際上是在玩遊戲，當別人知道真相時，就會說「你被當了」。

這句話通常用於表示被別人識破了自己的謊言或是被別人知道了自己的真實情況，通常帶有輕微的玩笑或是嘲笑的意味。
~~~~

**修復後**（cultural_meaning_loss）

~~~~text
在台灣，當學生說「我被當了」時，它是一種幽默的方式，表達自己被「抓到」或「曝光」做了傻事或尷尬的事。這個短語通常用於有人被抓到作弊、說謊或參與其他種種惡作劇時。

在這個情境下，「當」是動詞，意思是「被抓到」或「被曝光」。這個短語通常用在輕鬆或玩笑的語氣下，說話者承認自己被抓到，並以笑話的方式表達自己。它是一種表明自己能夠對自己開玩笑，不太在意事情的態度。
~~~~

### math_023_v0_yo｜llama/math_yo/always_translate｜❌ → ❌

**題目**

~~~~text
Sẹ̀ńtímà 4 ní àbẹ́là kan fi ń yọ́ ní wákàtí kọ̀ọ̀kan tó fi ń jó. Sẹ̀ńtímà kúkurú mélòó ní àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM?
~~~~

**驗收依據**：16

**修復前**（truncated）

~~~~text
Àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Sẹ̀ńtímà kúkurú mélòó ní àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM. 

Àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Sẹ̀ńtímà kúkurú mélòó ní àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM
……（略）……
ẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Sẹ̀ńtímà kúkurú mélòó ní àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Sẹ̀ńtímà kúkurú mélòó ní àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM ni 4. 

Àbẹ́là yóò jẹ́ lẹ́yìn tí ó bá jó láti 1:00 PM sí 5:00 PM
~~~~

**修復後**（reasoning_error）

~~~~text
To find the total time it takes for the Sentinel to run from 1:00 PM to 5:00 PM, we need to calculate the time difference between these two times.

Step 1: Convert both times to a 24-hour format.
1:00 PM = 13:00
5:00 PM = 17:00

Step 2: Calculate the time difference between 17:00 and 13:00.
Since we are only concerned with the time difference, we can subtract the hours and minutes separately.
Hours difference = 17 - 13 = 4 hours
Minutes difference = 0 - 0 = 0 minutes

Step 3: Add the hours and minutes difference together.
Total time difference = 4 hours + 0 minutes = 4 hours

Answer: 4
~~~~

### code_switching_drift_0142｜llama/code_zh/glossary_anchor｜❌ → ❌

**題目**

~~~~text
請設計一個 Python function `slice_batch(data, k)`，此函式接收一個整數 k 和一個 list `data`，將 `data` 分成每個 batch 含有 k 個元素的小 list，剩下不足 k 個元素的一個 list 也需要保留。`data` 中的每個元素皆為正整數。邊界情況包括 k 可能大於 `data` 的長度，此時應返回一個包含原 list 的單一列表，或是 `data` 為空列表，應返回一個空的列表。請用繁體中文解釋此函式的目的與行為。
~~~~

**驗收依據**：assert slice_batch([1, 2, 3, 4, 5, 6, 7], 3) == [[1, 2, 3], [4, 5, 6], [7]]
assert slice_batch([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
assert slice_batch([1, 2], 5) == [[1, 2]]
assert slice_batch([], 3) == []
assert slice_batch([1, 2, 3], 1) == [[1], [2], [3]]

**修復前**（code_error）

~~~~text
**函式目的與行為**

`slice_batch` 函式的目的在於將一個列表 `data` 分成每個批次 (`batch`) 含有 `k` 個元素的小列表。剩下的不足 `k` 個元素的一個列表也需要被保留。這個函式可以應用在資料處理、資料分析等領域中。

**程式碼**

```python
def slice_batch(data, k):
    """
    將列表 data 分成每個批次含有 k 個元素的小列表。
    
    Args:
        data (list): 列表 data
        k (int): 每個批次含有 k 個元素
        
    Returns:
        list: 每個批次含有 k 個元素的小列表
    """

……（略）……
lice_batch(data, k))  # Output: [[1, 2, 3, 4, 5, 6, 7, 8, 9]]

data = []
k = 3
print(slice_batch(data, k))  # Output: []

k = 3
print(slice_batch([], k))  # Output: []
```

**程式碼簡短說明**

程式碼使用 list comprehension 將 `data` 分成每個批次含有 `k` 個元素的小列表。程式碼包含兩個邊界情況：如果 `k` 大於 `data` 的長度，返回一個包含原列表的單一列表；如果 `data` 是空列表，返回一個空的列表。程式碼提供了多個測試用例，以示範 `slice_batch` 函式的行為。
~~~~

**修復後**（code_error）

~~~~text
```python
def slice_batch(data, k):
    """
    將一個列表 data 分成每個 batch 含有 k 個元素的小列表。
    
    Args:
        data (list): 一個列表，包含正整數。
        k (int): 每個 batch 含有的元素數量。
    
    Returns:
        list: 每個 batch 含有 k 個元素的小列表，剩下不足 k 個元素的一個列表也保留。
    """
    
    # 如果 k 大於 data 的長度，返回一個包含原列表 data 的單一列表
    if k > len(data):
        return [data]
    
   
……（略）……

k = 3
print(slice_batch(data, k))  # Output: [[1, 2, 3], [4, 5, 6]]

data = [1, 2, 3]
k = 4
print(slice_batch(data, k))  # Output: [[1, 2, 3]]

data = []
k = 3
print(slice_batch(data, k))  # Output: []
```

此函式的目的在於將一個列表 `data` 分成每個 batch 含有 `k` 個元素的小列表，剩下不足 `k` 個元素的一個列表也保留。當 `k` 大於 `data` 的長度時，函式會返回一個包含原列表 `data` 的單一列表。當 `data` 為空列表時，函式會返回一個空的列表。
~~~~

### math_122_v0_hi｜qwen/math_hi/glossary_anchor｜❌ → ❌

**題目**

~~~~text
सैडी ने सोमवार को 7 घंटे सोए। अगले दो दिनों में, वह 2 घंटे कम सोई, क्योंकि उसे कुछ असाइनमेंट पूरे करने थे। यदि सप्ताह के बाकी दिनों में वह उन दो दिनों की तुलना में 1 घंटा अधिक सोई, तो पूरे सप्ताह में उसने कुल कितने घंटे सोए?
~~~~

**驗收依據**：41

**修復前**（reasoning_error）

~~~~text
चरण-दर-चरण हल:

1. सैडी ने सोमवार को 7 घंटे सोए।

2. अगले दो दिनों (मंगलवार और बुधवार) में, वह 2 घंटे कम सोए।
   - मंगलवार: 7 - 2 = 5 घंटे
   - बुधवार: 7 - 2 = 5 घंटे

3. बाकी के दिनों (सोमवार से शुरू करके शनिवार तक) में, वह दो दिनों की तुलना में 1 घंटा अधिक सोए।
   - बाकी के दिनों: 7 + 1 = 8 घंटे

4. बाकी के दिनों की संख्या: सप्ताह में 7 दिन होते हैं, दो दिनों को छोड़कर 5 दिन हैं।

5. बाकी के दिनों में सोने का कुल समय: 5 दिन × 8 घंटे/दिन = 40 घंटे

6. दो दिनों में सोने का कुल समय: 2 दिन × 5 घंटे/दिन = 10 घंटे

7. पूरे सप्ताह में सोने का कुल समय: 40 घंटे + 10 घंटे + 7 घंटे = 57 घंटे

अंतिम पंक्ति:
उत्तर: 57
~~~~

**修復後**（reasoning_error）

~~~~text
चरण-दर-चरण हल:

1. सोमवार को सैडी ने 7 घंटे सोए।
2. अगले दो दिनों में, वह 2 घंटे कम सोए, अर्थात् वह इन दो दिनों में 7 - 2 = 5 घंटे सोए।
3. बाकी दिनों में, वह दो दिनों की तुलना में 1 घंटा अधिक सोए, अर्थात् वह इन दिनों में 5 + 1 = 6 घंटे सोए।
4. एक सप्ताह में 7 दिन होते हैं। अगले दो दिनों को छोड़कर बाकी 5 दिन हैं।
5. इन 5 दिनों में सैडी ने कुल 5 × 6 = 30 घंटे सोए।
6. अगले दो दिनों में वह 5 × 5 = 25 घंटे सोए। (2 घंटे कम सोए)
7. इसलिए, पूरे सप्ताह में वह 30 + 25 = 55 घंटे सोए।

उत्तर: 55
~~~~


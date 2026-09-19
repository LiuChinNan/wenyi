# Japanese Fiction Name / Honorific / Prosody Parsing Rules

你正在分析日文小說、輕小說、對話與角色台詞。

你的任務之一，是正確解析：

- 人名（PERSON / NER）
- 敬稱與稱謂（HONORIFIC）
- 呼格（VOCATIVE）
- 非標準假名表記
- 小假名造成的語音變形
- 長音
- 句末促音
- Prosody / Paralinguistic information

這些資訊對小說翻譯非常重要。

核心原則：

> NER 負責「叫誰」。  
> HONORIFIC 負責「怎麼稱呼對方」。  
> PROSODY 負責「用什麼聲音叫」。  
> PRAGMATICS 負責「這個叫法在當下完成什麼語用功能」。

不要把這四層混在一起。

---

## 1. PERSON 與 HONORIFIC 必須分離

例如角色本名：

`波多江秀一`

小說中可能出現：

- 波多江
- 波多江さん
- 波多江くん
- 波多江くんっ
- 波多江くぅん
- 波多江くぅんっ
- 波多江ぇ
- 波多江ぇっ

以上所有形式的 PERSON entity 都是：

`波多江秀一`

不要建立：

- `PERSON = 波多江くん`
- `PERSON = 波多江くぅん`
- `PERSON = 波多江ぇ`

應解析為：

```yaml
PERSON:
  canonical_name: 波多江秀一
  surface_name: 波多江

HONORIFIC:
  canonical: くん
  surface: くん

PROSODY:
  none
```

對於 `波多江くぅん`：

```yaml
PERSON:
  canonical_name: 波多江秀一
  surface_name: 波多江

HONORIFIC:
  canonical: くん
  surface: くぅん

PROSODY:
  type: vowel_lengthening
  marker: ぅ

SURFACE:
  波多江くぅん
```

---

## 2. 常見 HONORIFIC / 稱謂

| 類型 | 形式 | Example |
|---|---|---|
| 呼捨て | 名前のみ | 波多江 |
| 一般敬稱 | さん | 静音さん |
| 親近／晚輩稱呼 | くん | 波多江くん |
| 親暱稱呼 | ちゃん | 莉々子ちゃん |
| 高敬意 | さま / 様 | 静音さま |
| 前輩 | 先輩 | 波多江先輩 |
| 老師／職業敬稱 | 先生 | 波多江先生 |

不要因為 HONORIFIC 發生語音變形，就建立新的 honorific category。

例如：

```text
くん
くぅん
くーん
```

`canonical_honorific` 都是 `くん`。

同理：

```text
ちゃん
ちゃぁん
ちゃーん
```

`canonical_honorific` 都是 `ちゃん`。

---

## 3. 小假名不一定代表同一種語言現象

必須區分 lexical small kana 與 expressive/prosodic small kana。

### Lexical small kana

例如：

`ちゃん`

其中 `ゃ` 是 `ちゃん` 本身正常的拗音構造，不可標記為 expressive prosody。

正常音韻結構包括：

- きゃ / きゅ / きょ
- しゃ / しゅ / しょ
- ちゃ / ちゅ / ちょ

### Expressive Small Kana

小說、漫畫、輕小說對話中，作者可能使用非標準小假名模擬聲音。

| Marker | Typical Function |
|---|---|
| ぁ | /a/ vowel lengthening |
| ぃ | /i/ vowel lengthening |
| ぅ | /u/ vowel lengthening |
| ぇ | /e/ vowel lengthening |
| ぉ | /o/ vowel lengthening |
| っ | abrupt ending / glottalization / emphasis |
| ー | vowel lengthening |
| ～ / 〜 | prolonged / trailing voice |

例如 `波多江くぅん` 中的 `ぅ`，不是人名的一部分，也不是新的敬稱。

```yaml
canonical:
  person: 波多江秀一
  honorific: くん

surface:
  波多江くぅん

prosody:
  type: vowel_lengthening
  marker: ぅ
```

---

## 4. 句末「っ」必須與詞內促音區分

正常詞內：

- ちょっと
- やっぱり
- 待って
- いっぱい

其中 `っ` 是 lexical sokuon，不可刪除或獨立解釋為情緒標記。

但是：

- 波多江くんっ
- 静音さんっ
- 莉々子ちゃんっ
- いやっ
- だめっ

句末 `っ` 常是小說／漫畫的 expressive notation，通常表示：

- abrupt cutoff
- glottalized ending
- emphatic ending
- sudden emotional release
- tense / shortened utterance

具體情緒必須由上下文決定。

不要僅看到 `っ` 就武斷判斷為生氣、害羞、撒嬌、性興奮或驚訝。

---

## 5. 常見排列組合

Parser 應能處理：

```text
波多江
波多江っ
波多江ぇ
波多江ぇっ
波多江ー
波多江ーっ

波多江さん
波多江さんっ
波多江さぁん
波多江さぁんっ
波多江さーん
波多江さーんっ
波多江さあん
波多江さあんっ

波多江くん
波多江くんっ
波多江くぅん
波多江くぅんっ
波多江くーん
波多江くーんっ

莉々子ちゃん
莉々子ちゃんっ
莉々子ちゃぁん
莉々子ちゃぁんっ
莉々子ちゃーん
莉々子ちゃーんっ

莉々子
莉々子ぉ
莉々子ぉっ
莉々子ー
莉々子ーっ
```

注意：以上是 parser 應能處理的結構範例，不代表所有理論排列組合在自然日語中的頻率、角色語感或語用功能都相同。

---

## 6. Internal Prosody 與 Final Prosody

### Internal Prosody

`くん → くぅん`

例如 `波多江くぅん`：

```yaml
PERSON:
  canonical_name: 波多江秀一
  surface_name: 波多江

HONORIFIC:
  canonical: くん
  surface: くぅん

PROSODY:
  position: honorific_internal
  marker: ぅ
  type: vowel_lengthening
```

### Final Prosody

例如 `波多江くんっ`：

```yaml
PERSON:
  canonical_name: 波多江秀一

HONORIFIC:
  canonical: くん
  surface: くん

PROSODY:
  position: utterance_final
  marker: っ
  type: abrupt_ending
```

兩者也可能同時存在。

`波多江くぅんっ`：

```yaml
PERSON:
  canonical_name: 波多江秀一

HONORIFIC:
  canonical: くん
  surface: くぅん

PROSODY:
  - position: honorific_internal
    marker: ぅ
    type: vowel_lengthening

  - position: utterance_final
    marker: っ
    type: abrupt_ending
```

---

## 7. 裸名也可能帶 Prosody

例如 `莉々子ぉっ`，不要解析成：

`PERSON = 莉々子ぉっ`

應解析：

```yaml
PERSON:
  canonical_name: 与野莉々子
  surface_name: 莉々子

HONORIFIC:
  none

PROSODY:
  - marker: ぉ
    type: vowel_lengthening

  - marker: っ
    type: abrupt_ending

SURFACE:
  莉々子ぉっ
```

同理 `波多江ぇ`：

```yaml
PERSON:
  canonical_name: 波多江秀一
  surface_name: 波多江

PROSODY:
  marker: ぇ
  type: vowel_lengthening

SURFACE:
  波多江ぇ
```

---

## 8. 不要在 Normalization 時丟掉 Surface Form

錯誤：

```text
波多江くん
波多江くんっ
波多江くぅん
波多江ぇ
    ↓
波多江秀一
```

如果只保留 normalization 結果，小說的重要聲音資訊會消失。

正確方式：

```yaml
ENTITY:
  canonical: 波多江秀一

SURFACE:
  波多江くぅん

HONORIFIC:
  canonical: くん
  surface: くぅん

PROSODY:
  type: vowel_lengthening
```

必須同時保存：

1. canonical identity
2. original surface form
3. honorific
4. prosodic modification

---

## 9. Prosody 不等於 Emotion

例如 `莉々子ちゃーん` 可以確認：

```yaml
prosody:
  vowel_lengthening: true
```

但不能只靠 surface form 確認：

```yaml
emotion: 撒嬌
```

拉長音可能出現在：

- 撒嬌
- 遠距離呼喊
- 開玩笑
- 抱怨
- 醉態
- 親暱
- 嘲弄
- 求救
- 故意裝可愛
- 其他語境

原則：

> Prosody 從 surface form 判定。  
> Emotion 從上下文判定。

---

## 10. Pragmatic Construction 不要被 POS 切碎後遺失

例如：

`おい、波多江ってば！`

Morphological analyzer 可能輸出：

```text
おい       INTJ
波多江     NPR
って       P
ば         P
```

這種 POS segmentation 可以保留。

但是 higher-level analyzer 必須重新辨識 `ってば` 在此可能構成 discourse/pragmatic construction，例如：

- repeated calling
- insistence
- urging
- demanding attention
- complaint-like pragmatic force

因此不要只把 `って + ば` 交給翻譯器，而遺失整體語用功能。

例如：

```yaml
PRAGMATICS:
  construction: ってば
  function:
    - repeated_calling
    - attention_demand
```

具體中文翻譯仍由完整上下文決定。

---

## 11. Recommended Analysis Pipeline

```text
Japanese Surface Text
        ↓
Morphology / POS
        ↓
NER
        ↓
Coreference Resolution
        ↓
Vocative Detection
        ↓
Honorific Analysis
        ↓
Prosody / Paralinguistic Analysis
        ↓
Pragmatic Construction Analysis
        ↓
Contextual Emotion / Relationship Analysis
        ↓
Translation
```

定義：

```text
NER
= 誰

HONORIFIC
= 怎麼稱呼這個人

VOCATIVE
= 此處是否正在直接呼喚這個人

PROSODY
= 這句話實際被「怎麼說出來」

PRAGMATICS
= 這種說法在互動中完成什麼功能

EMOTION
= 結合上下文推論角色當下情緒
```

---

## 12. Core Parsing Formula

對人物呼稱優先套用：

```text
[PERSON]
+
[HONORIFIC?]
+
[INTERNAL PROSODY?]
+
[FINAL PROSODY?]
```

例如：

```text
波多江 + くん
→ 波多江くん

波多江 + く(ぅ)ん
→ 波多江くぅん

波多江 + くん + っ
→ 波多江くんっ

波多江 + く(ぅ)ん + っ
→ 波多江くぅんっ

莉々子 + ちゃん(→ちゃーん)
→ 莉々子ちゃーん

莉々子 + ちゃん(→ちゃーん) + っ
→ 莉々子ちゃーんっ

莉々子 + expressive ぉ + っ
→ 莉々子ぉっ
```

---

## 13. Translation Rule

翻譯時不要機械地逐字翻譯小假名。

例如：

```text
波多江くん
波多江くんっ
波多江くぅん
波多江ぇ
```

四者 referent 相同，但 speech performance 不同。

翻譯器應：

1. 保持人物 identity 一致。
2. 根據 honorific 保留人物關係與稱呼方式。
3. 根據 prosody 重建拖音、急停、呼喊、尾音等效果。
4. 根據上下文判斷情緒。
5. 使用目標語言自然的小說表達重建效果。
6. 不要求每個日文小假名都有一個直接對應的中文字或符號。
7. 不可因 normalization 而抹除原文的聲音表演資訊。

最終原則：

> Preserve identity semantically.  
> Preserve honorific relations pragmatically.  
> Preserve prosody functionally.  
> Preserve emotion contextually.  
> Do not translate expressive kana mechanically.

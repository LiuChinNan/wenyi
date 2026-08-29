# type 欄位遷移映射表（實測語料推導）

語料：`state/全人類が全裸で…始まりました_All/glossary.db`，1806 列，96 個相異 type 值。
產生方式：映射字典覆蓋全部 96 值，腳本 assert 無遺漏。

## 提案 PRIMARY 枚舉（合併後計數）

| primary | 列數 | 來源 |
|---|---|---|
| `PHRASE` | 756 | **新增（語料證據）** |
| `ACTION` | 232 | prompts.py:477 既有 |
| `TERM` | 215 | prompts.py:477 既有 |
| `ITEM` | 192 | prompts.py:477 既有 |
| `LOC` | 88 | OntoNotes 5.0 NER 子集 |
| `PERSON` | 79 | OntoNotes 5.0 NER 子集 |
| `ONOMATOPOEIA` | 75 | **新增（語料證據）** |
| `BODY_PART` | 40 | prompts.py:477 既有 |
| `APPEARANCE` | 30 | **新增（語料證據）** |
| `STATE` | 28 | prompts.py:477 既有 |
| `ORG` | 24 | OntoNotes 5.0 NER 子集 |
| `TITLE` | 22 | prompts.py:477 既有 |
| `CONCEPT` | 12 | prompts.py:477 既有 |
| `SETTING` | 9 | prompts.py:477 既有 |
| `EVENT` | 3 | OntoNotes 5.0 NER 子集 |
| `WORK_OF_ART` | 1 | OntoNotes 5.0 NER 子集 |

## 提案 SECONDARY 受控詞表（種子，來自語料）

`descriptor`(25) | `appearance`(18) | `descriptive`(14) | `verbal_tic`(12) | `expression`(8) | `food`(5) | `academic`(4) | `adverbial`(4) | `posture`(3) | `metaphor`(2) | `relationship`(2) | `narrative_person`(2) | `dish`(2) | `hair`(2) | `mimetic`(2) | `residence`(1) | `publication_info`(1) | `artist`(1) | `cuisine`(1) | `component`(1) | `media`(1) | `game`(1) | `action`(1) | `term_usage`(1) | `emotional`(1) | `onomatopoeic`(1) | `skin_color`(1) | `modifier`(1) | `tone`(1) | `state`(1) | `tactile`(1)

## 完整映射表（96 值 → primary/secondary）

| 現值 | 列數 | → primary | → secondary | 備註 |
|---|---|---|---|---|
| `固定表達` | 667 | `PHRASE` | `—` |  |
| `術語` | 168 | `TERM` | `—` |  |
| `物品` | 161 | `ITEM` | `—` |  |
| `動作` | 159 | `ACTION` | `—` |  |
| `固定表达` | 76 | `PHRASE` | `—` |  |
| `人物` | 74 | `PERSON` | `—` |  |
| `地名` | 49 | `LOC` | `—` |  |
| `擬聲詞` | 38 | `ONOMATOPOEIA` | `—` |  |
| `擬聲` | 31 | `ONOMATOPOEIA` | `—` |  |
| `地點` | 27 | `LOC` | `—` |  |
| `身體部位` | 25 | `BODY_PART` | `—` |  |
| `ITEM` | 21 | `ITEM` | `—` |  |
| `TERM` | 21 | `TERM` | `—` |  |
| `外貌` | 20 | `APPEARANCE` | `—` |  |
| `組織` | 19 | `ORG` | `—` |  |
| `動作/外貌` | 18 | `ACTION` | `appearance` | ⚠需人工複核 |
| `動作/動作` | 18 | `ACTION` | `—` |  |
| `稱謂` | 15 | `TITLE` | `—` |  |
| `术语` | 14 | `TERM` | `—` |  |
| `形容` | 13 | `STATE` | `descriptor` | ⚠需人工複核 |
| `動作/形容` | 12 | `ACTION` | `descriptive` | ⚠需人工複核 |
| `形容詞` | 12 | `STATE` | `descriptor` | ⚠需人工複核 |
| `口癖` | 11 | `PHRASE` | `verbal_tic` |  |
| `概念` | 6 | `CONCEPT` | `—` |  |
| `地名/場所` | 5 | `LOC` | `—` |  |
| `場所` | 5 | `LOC` | `—` |  |
| `外貌特徵` | 5 | `APPEARANCE` | `—` |  |
| `食材` | 5 | `ITEM` | `food` |  |
| `部位` | 5 | `BODY_PART` | `—` |  |
| `動作/表情` | 5 | `ACTION` | `expression` |  |
| `學術` | 4 | `TERM` | `academic` |  |
| `SETTING` | 4 | `SETTING` | `—` |  |
| `SETING` | 4 | `SETTING` | `—` |  |
| `BODY_PART` | 4 | `BODY_PART` | `—` |  |
| `身体部位` | 4 | `BODY_PART` | `—` |  |
| `动作` | 4 | `ACTION` | `—` |  |
| `表情` | 3 | `ACTION` | `expression` | ⚠需人工複核 |
| `副詞` | 3 | `ACTION` | `adverbial` | ⚠需人工複核 |
| `組織名` | 2 | `ORG` | `—` |  |
| `稱號` | 2 | `TITLE` | `—` |  |
| `METAPHER` | 2 | `CONCEPT` | `metaphor` |  |
| `ORGANIZATION` | 2 | `ORG` | `—` |  |
| `ACTION` | 2 | `ACTION` | `—` |  |
| `關係` | 2 | `CONCEPT` | `relationship` |  |
| `CONCEPT` | 2 | `CONCEPT` | `—` |  |
| `第一人称` | 2 | `TERM` | `narrative_person` |  |
| `菜式` | 2 | `ITEM` | `dish` |  |
| `動作/姿勢` | 2 | `ACTION` | `posture` |  |
| `拟声` | 2 | `ONOMATOPOEIA` | `—` |  |
| `部位/部位` | 2 | `BODY_PART` | `—` |  |
| `動作/副詞` | 2 | `ACTION` | `—` |  |
| `地名/居所` | 1 | `LOC` | `residence` |  |
| `書名` | 1 | `WORK_OF_ART` | `—` |  |
| `出版資訊` | 1 | `TERM` | `publication_info` |  |
| `人名` | 1 | `PERSON` | `—` |  |
| `人名/畫師` | 1 | `PERSON` | `artist` |  |
| `イベント` | 1 | `EVENT` | `—` |  |
| `料理` | 1 | `ITEM` | `cuisine` |  |
| `部件` | 1 | `ITEM` | `component` |  |
| `TERIM` | 1 | `TERM` | `—` |  |
| `設定` | 1 | `SETTING` | `—` |  |
| `PERSON` | 1 | `PERSON` | `—` |  |
| `媒體` | 1 | `ORG` | `media` |  |
| `术語` | 1 | `TERM` | `—` |  |
| `遊戲術語` | 1 | `TERM` | `game` |  |
| `角色` | 1 | `PERSON` | `—` |  |
| `活動` | 1 | `EVENT` | `—` |  |
| `副詞/動作` | 1 | `ACTION` | `adverbial` |  |
| `頭髮特徵` | 1 | `APPEARANCE` | `hair` |  |
| `職稱` | 1 | `TITLE` | `—` |  |
| `擬聲/形容` | 1 | `ONOMATOPOEIA` | `descriptive` |  |
| `擬聲/動作` | 1 | `ONOMATOPOEIA` | `action` |  |
| `人物/術語` | 1 | `PERSON` | `term_usage` | ⚠需人工複核 |
| `外貌特徵/動作` | 1 | `APPEARANCE` | `—` |  |
| `概念/用語` | 1 | `TERM` | `—` |  |
| `地点/物品` | 1 | `ITEM` | `—` |  |
| `术语/固定表達` | 1 | `PHRASE` | `—` |  |
| `称谓` | 1 | `TITLE` | `—` |  |
| `外貌/口癖` | 1 | `APPEARANCE` | `verbal_tic` | ⚠需人工複核 |
| `人物/稱謂` | 1 | `TITLE` | `—` |  |
| `擬聲/擬態` | 1 | `ONOMATOPOEIA` | `mimetic` |  |
| `擬聲擬態` | 1 | `ONOMATOPOEIA` | `mimetic` |  |
| `人物稱謂` | 1 | `TITLE` | `—` |  |
| `心理狀態` | 1 | `STATE` | `emotional` |  |
| `動作/擬聲` | 1 | `ACTION` | `onomatopoeic` |  |
| `活动` | 1 | `EVENT` | `—` |  |
| `人物/固定表達` | 1 | `TITLE` | `—` |  |
| `形容/固定表達` | 1 | `PHRASE` | `descriptive` |  |
| `地点` | 1 | `LOC` | `—` |  |
| `髮型` | 1 | `APPEARANCE` | `hair` |  |
| `外貌/膚色` | 1 | `APPEARANCE` | `skin_color` |  |
| `形容/修飾` | 1 | `STATE` | `modifier` |  |
| `動作/語調` | 1 | `ACTION` | `tone` |  |
| `動作/狀態` | 1 | `ACTION` | `state` |  |
| `形容詞/觸感` | 1 | `STATE` | `tactile` |  |
| `術語/姿勢` | 1 | `TERM` | `posture` | ⚠需人工複核 |

// 说话人审校 Web UI 的 API 数据形状（与 trans_novel/speech_web.py 对齐）。

// 杂角虚拟说话人（09-26-misc-speaker-dropdown）：前端常駐下拉選項，值恆 "MISC"。
export const MISC_SPEAKER = "MISC";
export const MISC_LABEL = "MISC（雜角）";

export interface ChapterSummary {
  index: number;
  title: string;
  status: string;
  unconfirmed_count?: number;
}

export interface BookInfo {
  title: string;
  source_lang: string;
  target_lang: string;
  chapters: ChapterSummary[];
}

export interface SegmentMeta {
  speaker?: string | null;
  conf?: number;
  status?: string;
  [key: string]: unknown;
}

export interface Segment {
  index: number;
  source: string;
  target: string | null;
  kind: string;
  meta: SegmentMeta;
}

export interface Character {
  source: string;
  target: string;
  reading?: string;
  gender?: string;
  aliases?: string[];
  note?: string;
  // 旧角色快照可能为 null（v9_bad 形状）；面板需区分「无语用档案」。
  pragmatics?: Record<string, string> | null;
  [key: string]: unknown;
}

export interface ReviewCounts {
  auto: number;
  unresolved: number;
  confirmed: number;
  mixed: number;
}

export interface ChapterPayload {
  chapter: {
    index: number;
    title: string;
    segments: Segment[];
  };
  roster: Character[];
  review_counts: ReviewCounts;
  revision: string;
  // 该章角色快照（meta.chapter_analysis.characters 直透，无分析章为 []）。
  chapter_characters: Character[];
  // 章风格 7 键直透（tone/narration/pacing/register/dialogue_style/rhetoric/style_note，缺块为 {}）。
  chapter_style: Record<string, string>;
}

// 規則說話人建議（GET /speaker-suggestions，只讀；speaker 恆為 roster canonical source）。
export type SpeakerSuggestionStatus = "suggested" | "weak" | "ambiguous" | "none";

export interface SpeakerSuggestion {
  chapter: number;
  segment: number;
  speaker: string | null;
  status: SpeakerSuggestionStatus;
  matched_cues: string[];
  anchors: string[];
  colliding: string[];
}

export interface SpeakerSuggestionsPayload {
  chapter: number;
  suggestions: SpeakerSuggestion[];
  counts: Record<SpeakerSuggestionStatus, number>;
}

export type BatchAction = "confirm" | "assign" | "narration";

export interface BatchOperation {
  segment_index: number;
  action: BatchAction;
  speaker?: string;
}

export interface BatchRequest {
  revision: string;
  operations: BatchOperation[];
}

export interface BatchResult {
  status: "applied" | "stale";
  applied?: number;
  revision: string;
  error?: string;
}

// 前端易失 dirty 操作（未保存改动）。
export interface DirtyOp {
  segment_index: number;
  action: BatchAction;
  speaker?: string;
  // 撤销用：记录原始 meta 快照
  prev: SegmentMeta;
}

// ===== 术语审查（glossary）类型（与 trans_novel/speech_web.py 的 glossary 端点对齐）=====

// 术语列表行（GET /api/v1/glossary 的 terms[] 形状，键名与 build_glossary_payload 严格一致）。
export interface GlossaryTermRow {
  source: string;
  target: string;
  reading: string;
  type: string;
  type_secondary: string;
  gender: string;
  aliases: string[];
  first_chapter: number | null;
  note: string;
  status: string;
  provenance: string;
  keep: boolean;
  verdict: string;
  reason: string;
  // 同 source 未裁決 conflict 投影；確認合法性唯一前端依據，不能以 status 推導。
  open_conflict_count: number;
}

// 术语列表 payload（GET /api/v1/glossary）。
export interface GlossaryListPayload {
  pair: string;
  count: number;
  glossary_revision: string;
  terms: GlossaryTermRow[];
  grep_counts_available: boolean;
  grep_counts: Record<string, number>;
}

// glossary_revision 类型（max(updated_at) 字符串）。
export type GlossaryRevision = string;

// 术语 fix 请求体（POST /api/v1/glossary/fix）。
export interface GlossaryFixRequest {
  term: string;
  target?: string;
  type?: string;
  subtype?: string;
  note?: string;
  gender?: string;
  extra?: string;
  alias_to?: string;
  canonical?: boolean;
  idx?: string[];
  revision: GlossaryRevision;
}

// 术语 fix 结果（POST /api/v1/glossary/fix 200 响应）。
export interface GlossaryFixResult {
  status: "applied";
  term: string;
  upsert_result: string;
  keep_set: boolean;
  canonical_updated: number;
  occurrences_written: number;
  revision: GlossaryRevision;
}

// 確認／取消確認端點回應：只回報狀態、詞條與新 revision。
export interface GlossaryStateActionResult {
  status: "applied";
  term: string;
  revision: GlossaryRevision;
}

// 术语易失 dirty 操作（按 term source 键控，保存经 POST /api/v1/glossary/fix）。
export interface GlossaryDirtyOp {
  term: string;
  target?: string;
  type?: string;
  subtype?: string;
  gender?: string;
  extra?: string;
  alias_to?: string;
  canonical?: boolean;
  note?: string;
  // 撤销用：记录原始行快照
  prev: GlossaryTermRow;
}

// v1 預定義 subtype 表（來源：parent research/pairing-review.md v1 表）。
// 每個 primary type 對應的受控子類型靜態選項；未列 type 一律空（DISTINCT 動態補）。
export const SUBTYPE_PREDEFINED: Record<string, readonly string[]> = {
  PERSON: ["name_variant", "nickname", "character_descriptor", "full_name"],
  TERM: ["giongo", "gitaigo", "gijougo", "onomatopoeia", "slang", "speech_habit", "dialect", "euphemism", "interjection", "colloquial"],
  ACTION: ["sexual_act"],
  BODY_PART: ["sexual_anatomy", "anatomical_term"],
  STATE: ["posture", "sexual_state", "physical_state", "emotional_state", "sexual_fluid"],
  IDIOM: ["metaphor", "saying", "cultural_ref", "fixed_expression", "proverb", "lyric", "drama_quote", "wordplay"],
  TITLE: ["honorific_form", "form_of_address"],
  PRODUCT: ["clothing", "food", "furniture", "accessory", "appliance"],
  CONCEPT: ["academic_term", "genre_term", "sexual_concept"],
  SETTING: ["fictional_game", "fictional_disease"],
};

// ACTION extra 四方向（值 snake，顯示中文）。
export const ACTION_EXTRA_DIRECTIONS: readonly { value: string; label: string }[] = [
  { value: "female_to_male", label: "女→男 (female_to_male)" },
  { value: "male_to_female", label: "男→女 (male_to_female)" },
  { value: "male_to_male", label: "男→男 (male_to_male)" },
  { value: "female_to_female", label: "女→女 (female_to_female)" },
];

// subtype 中文標籤表（繁中；值恆為英文 snake，DB 照存英文）。
// 未映射值回退顯示原值（動態 DISTINCT／自由輸入不斷）。
export const SUBTYPE_LABELS: Record<string, string> = {
  // PERSON
  name_variant: "名稱變體",
  nickname: "綽號",
  character_descriptor: "角色描述",
  full_name: "全名",
  // TERM
  giongo: "擬音語",
  gitaigo: "擬態語",
  gijougo: "擬情語",
  onomatopoeia: "擬聲詞",
  slang: "俚語",
  speech_habit: "口癖",
  dialect: "方言",
  euphemism: "委婉語",
  interjection: "感嘆詞",
  colloquial: "口語",
  // ACTION
  sexual_act: "性行為",
  // BODY_PART
  sexual_anatomy: "性解剖",
  anatomical_term: "解剖術語",
  // STATE
  posture: "姿勢/體態",
  sexual_state: "性狀態",
  physical_state: "生理狀態",
  emotional_state: "情緒狀態",
  sexual_fluid: "體液",
  // IDIOM
  metaphor: "隱喻",
  saying: "俗語",
  cultural_ref: "文化承載",
  fixed_expression: "固定表達",
  proverb: "諺語",
  lyric: "歌詞",
  drama_quote: "劇文短語",
  wordplay: "雙關",
  // TITLE
  honorific_form: "敬稱形態",
  form_of_address: "稱呼",
  // PRODUCT
  clothing: "服裝",
  food: "食品",
  furniture: "家具",
  accessory: "配件",
  appliance: "家電",
  // CONCEPT
  academic_term: "學術詞",
  genre_term: "類型詞",
  sexual_concept: "性概念",
  // SETTING
  fictional_game: "虛構遊戲",
  fictional_disease: "虛構疾病",
};

// 依 primary type 取靜態 subtype 選項（v1 預定義）；label 取中文表，未映射回退原值。
export function getSubtypeOptions(type: string): { value: string; label: string }[] {
  return (SUBTYPE_PREDEFINED[type] ?? []).map((v) => {
    const cn = SUBTYPE_LABELS[v];
    return { value: v, label: cn ? `${cn} (${v})` : v };
  });
}

// 依 primary type 取 extra 選項（ACTION 四方向；其他 type 回空）。
export function getExtraOptions(type: string): { value: string; label: string }[] {
  if (type === "ACTION") return [...ACTION_EXTRA_DIRECTIONS];
  return [];
}

// 從已載 term 表計算某 type 的 DISTINCT subtype 值（動態段）。
export function computeDistinctSubtype(terms: { type: string; type_secondary: string }[]): Record<string, string[]> {
  const map: Record<string, Set<string>> = {};
  for (const term of terms) {
    if (!term.type_secondary) continue;
    const t = term.type;
    if (!map[t]) map[t] = new Set();
    map[t].add(term.type_secondary);
  }
  const result: Record<string, string[]> = {};
  for (const [type, set] of Object.entries(map)) {
    result[type] = [...set].sort();
  }
  return result;
}

// 從 effective rows 計算某 type 的 DISTINCT extra 值（動態段）。
export function computeDistinctExtra(rows: { type: string; extra: string }[]): Record<string, string[]> {
  const map: Record<string, Set<string>> = {};
  for (const row of rows) {
    if (!row.extra) continue;
    const t = row.type;
    if (!map[t]) map[t] = new Set();
    map[t].add(row.extra);
  }
  const result: Record<string, string[]> = {};
  for (const [type, set] of Object.entries(map)) {
    result[type] = [...set].sort();
  }
  return result;
}

// 术语主要类型白名单（镜像 trans_novel/glossary/store.py:26 TERM_TYPE_PRIMARY_ORDER）。
export const TERM_TYPE_PRIMARY_ORDER: readonly string[] = [
  "PERSON", "GPE", "ORG", "LOCATION", "FAC", "LOC",
  "WORK_OF_ART", "EVENT", "NORP", "PRODUCT", "LANGUAGE",
  "DATE", "TIME", "CARDINAL", "ORDINAL", "PERCENT", "MONEY", "QUANTITY",
  "TERM", "CONCEPT", "SETTING", "BODY_PART", "ACTION", "STATE", "TITLE", "ITEM",
  "FOREIGN_LANG",
  "IDIOM",
];

// 术语主要类型白名单唯一判定点，grid、工具条与 legacy card 共用。
export function isGlossaryTypeValid(type: string): boolean {
  return TERM_TYPE_PRIMARY_ORDER.includes(type);
}

// 性别枚举（unknown/male/female）。
export const GENDER_OPTIONS: readonly string[] = ["unknown", "male", "female"];

// ===== 术语 grep 命中位点 + nlp-fix-apply（铺）=====

// 术语 grep 命中位点（GET /api/v1/glossary/{term}/occurrences 的 occurrences[] 形状）。
export interface OccurrenceRow {
  index: string; // ch:seg:occ 冒号契约
  chapter: number;
  segment: number;
  occurrence: number;
  surface: string;
  snippet: string;
  target: string | null;
}

// 术语 grep 命中位点 payload。
export interface OccurrencesPayload {
  term: string;
  count: number;
  occurrences: OccurrenceRow[];
}

// nlp-fix-apply 请求行（import_pack 行：term + idx + 编辑字段 + keep）。
export interface NlpFixRow {
  term: string;
  idx: string; // 单个 ch:seg:occ
  target?: string;
  type?: string;
  subtype?: string;
  gender?: string;
  extra?: string;
  alias_to?: string;
  canonical?: boolean;
  no_db?: string;
  // 当前术语的 keep 标记（列表数据），避免 import_pack 把已 keep 术语重置为 0（F1）。
  keep?: boolean;
}

// nlp-fix-apply 结果（POST /api/v1/glossary/nlp-fix-apply 200 响应，5 计数）。
export interface NlpFixApplyResult {
  status: "applied";
  upserted: number;
  ner_applied: number;
  no_db_claims: number;
  collisions: number;
  skipped: number;
  revision: string;
}

// ===== 术语研议 refine（研）=====

// refine/research 提案（confirm 步骤所需字段，键名与后端 _handle_glossary_refine_research 严格对齐）。
export interface RefineProposal {
  source: string;
  target: string;
  reading: string;
  type: string;
  subtype: string;
  gender: string;
  aliases: string[];
  note: string;
  rationale: string;
}

// refine/research 响应（status=proposed 带 proposal；status=no_suggestion 无 proposal）。
export interface RefineResearchResult {
  status: "proposed" | "no_suggestion";
  term: string;
  proposal?: RefineProposal;
}

// refine/apply 结果（POST /api/v1/glossary/refine/apply 200 响应）。
export interface RefineApplyResult {
  status: "applied";
  term: string;
  upsert_result: string;
  keep_set: boolean;
  note_truncated: boolean;
  revision: string;
}

// 术语冲突行（GET /api/v1/glossary/{term}/conflicts 的 conflicts[] 形状）。
export interface ConflictRow {
  id: number;
  source: string;
  existing_target: string;
  proposed_target: string;
  chapter: number;
  note: string;
  resolved: boolean;
  created_at: string;
}

// 术语冲突 payload。
export interface ConflictsPayload {
  term: string;
  count: number;
  conflicts: ConflictRow[];
}

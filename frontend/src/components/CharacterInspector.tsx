// 固定角色信息侧栏：随选中/聚焦角色联动，三段展示 Dialog keys / Global info / Chapter info（互不合并）。
import type { Character } from "../types";

interface Props {
  // global（roster 条目，canonical master）
  character: Character | null;
  // 该章角色快照（meta.chapter_analysis.characters 直透，无快照为 null）
  chapterChar: Character | null;
  // 章风格 7 键直透（缺块为 {}）
  chapterStyle: Record<string, string>;
  preview: boolean;
}

const GENDER_COLOR: Record<string, string> = {
  女: "#d16ba3",
  男: "#4a90d9",
};

// pragmatics 7 栏（tenor/deixis/stance/act/modality/register/target_voice）。
const PRAGMATIC_KEYS = ["tenor", "deixis", "stance", "act", "modality", "register", "target_voice"];
// 章风格 7 键（tone/narration/pacing/register/dialogue_style/rhetoric/style_note）。
const CHAPTER_STYLE_KEYS = ["tone", "narration", "pacing", "register", "dialogue_style", "rhetoric", "style_note"];

// 把任意值转成可展示字符串（数组 join、嵌套对象逐子键、null 回空串）。
function toDisplay(value: unknown): string {
  if (value == null) return "";
  if (Array.isArray(value)) return value.join("、");
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${v == null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v)}`)
      .join("；");
  }
  return String(value);
}

// Global/Chapter 段隐藏键：sexual_* 前缀 + illustrate_reference（R3/R4 不展示）。
const HIDDEN_KEYS = ["illustrate_reference"];
function isHiddenKey(key: string): boolean {
  return HIDDEN_KEYS.includes(key) || key.startsWith("sexual_");
}

// 渲染一条 Character 记录的全部键（跳过已在头部展示的键 + 隐藏键），缺键不占位。
function renderRecordFields(char: Character, skipKeys: string[]): JSX.Element[] {
  const rows: JSX.Element[] = [];
  for (const key of Object.keys(char)) {
    if (skipKeys.includes(key)) continue;
    if (isHiddenKey(key)) continue;
    rows.push(
      <div key={key} className="flex gap-2">
        <dt className="w-24 shrink-0 text-ink/50">{key}</dt>
        <dd className="whitespace-pre-wrap">{toDisplay(char[key])}</dd>
      </div>,
    );
  }
  return rows;
}

function SectionTitle({ children }: { children: string }) {
  return <h3 className="mb-1 mt-3 text-xs font-semibold uppercase tracking-wide text-ink/50">{children}</h3>;
}

export function CharacterInspector({ character, chapterChar, chapterStyle, preview }: Props) {
  if (!character) {
    return (
      <section role="region" aria-label="角色檢視" className="rounded border border-ink/15 bg-white p-4 text-sm text-ink/50" data-testid="inspector-empty">
        选择或聚焦一条对话后，此处显示该角色的辨识资料。
      </section>
    );
  }

  const genderColor = character.gender ? GENDER_COLOR[character.gender] : undefined;
  // 头部已展示的键（Global info 段不重复）。
  const headerKeys = ["source", "target", "reading", "gender", "aliases"];
  // Dialog keys：pragmatics 7 栏（默认展开）+ 快照 note/gender + 章风格 tone/dialogue_style。
  const pragmatics = chapterChar?.pragmatics;
  const hasPragmatics = !!pragmatics && Object.keys(pragmatics).length > 0;

  return (
    <section role="region" aria-label="角色檢視" className="rounded border border-ink/15 bg-white p-4 text-sm" data-testid="inspector">
      {preview && (
        <div className="mb-2 inline-block rounded bg-accent-soft px-2 py-0.5 text-xs text-accent">
          预览中
        </div>
      )}
      <div className="flex items-center gap-2">
        {genderColor && (
          <span
            className="inline-block h-3 w-3 rounded-full ring-2 ring-offset-1"
            style={{ backgroundColor: genderColor }}
            aria-hidden
          />
        )}
        <span className="text-lg font-semibold">{character.target || character.source}</span>
        {character.gender && (
          <span className="rounded bg-ink/10 px-1.5 py-0.5 text-xs">{character.gender}</span>
        )}
      </div>
      <dl className="mt-3 space-y-1 text-ink/80">
        {character.source && (
          <div className="flex gap-2">
            <dt className="w-14 shrink-0 text-ink/50">日文名</dt>
            <dd>{character.source}</dd>
          </div>
        )}
        {character.reading && (
          <div className="flex gap-2">
            <dt className="w-14 shrink-0 text-ink/50">假名</dt>
            <dd>{character.reading}</dd>
          </div>
        )}
        {character.aliases && character.aliases.length > 0 && (
          <div className="flex gap-2">
            <dt className="w-14 shrink-0 text-ink/50">别名</dt>
            <dd>{character.aliases.join("、")}</dd>
          </div>
        )}
      </dl>

      {/* 段 1：Dialog keys —— 反映对话的键（pragmatics 7 栏默认展开 + 快照 note/gender + 章风格 tone/dialogue_style） */}
      <SectionTitle>Dialog keys</SectionTitle>
      <div data-testid="inspector-dialog-keys">
        {hasPragmatics ? (
          <dl className="space-y-1 text-ink/80">
            {PRAGMATIC_KEYS.map((k) => (
              <div key={k} className="flex gap-2">
                <dt className="w-24 shrink-0 text-ink/50">{k}</dt>
                <dd className="whitespace-pre-wrap">{pragmatics[k] ?? ""}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-ink/50">本章无语用档案</p>
        )}
        {chapterChar?.note && (
          <div className="mt-2 flex gap-2 text-ink/80">
            <dt className="w-24 shrink-0 text-ink/50">note</dt>
            <dd className="whitespace-pre-wrap">{chapterChar.note}</dd>
          </div>
        )}
        {chapterChar?.gender && (
          <div className="mt-1 flex gap-2 text-ink/80">
            <dt className="w-24 shrink-0 text-ink/50">gender</dt>
            <dd>{chapterChar.gender}</dd>
          </div>
        )}
        {(chapterStyle.tone || chapterStyle.dialogue_style) && (
          <dl className="mt-2 space-y-1 text-ink/80">
            {chapterStyle.tone && (
              <div className="flex gap-2">
                <dt className="w-24 shrink-0 text-ink/50">tone</dt>
                <dd className="whitespace-pre-wrap">{chapterStyle.tone}</dd>
              </div>
            )}
            {chapterStyle.dialogue_style && (
              <div className="flex gap-2">
                <dt className="w-24 shrink-0 text-ink/50">dialogue_style</dt>
                <dd className="whitespace-pre-wrap">{chapterStyle.dialogue_style}</dd>
              </div>
            )}
          </dl>
        )}
      </div>

      {/* 段 2：Global info —— analysis.json 全量记录（缺键不占位） */}
      <SectionTitle>Global info</SectionTitle>
      <div data-testid="inspector-global-info">
        <dl className="space-y-1 text-ink/80">{renderRecordFields(character, headerKeys)}</dl>
      </div>

      {/* 段 3：Chapter info —— 该章快照整条记录 + 章风格 7 键（无快照走空态） */}
      <SectionTitle>Chapter info</SectionTitle>
      <div data-testid="inspector-chapter-info">
        {chapterChar ? (
          <>
            <dl className="space-y-1 text-ink/80">{renderRecordFields(chapterChar, headerKeys)}</dl>
            {CHAPTER_STYLE_KEYS.filter((k) => chapterStyle[k] != null && String(chapterStyle[k]).trim() !== "").length > 0 && (
              <dl className="mt-2 space-y-1 text-ink/80">
                {CHAPTER_STYLE_KEYS.filter((k) => chapterStyle[k] != null && String(chapterStyle[k]).trim() !== "").map((k) => (
                  <div key={k} className="flex gap-2">
                    <dt className="w-24 shrink-0 text-ink/50">{k}</dt>
                    <dd className="whitespace-pre-wrap">{chapterStyle[k]}</dd>
                  </div>
                ))}
              </dl>
            )}
          </>
        ) : (
          <p className="text-ink/50">本章无角色分析</p>
        )}
      </div>
    </section>
  );
}

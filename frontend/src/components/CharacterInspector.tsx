// 固定角色信息侧栏：随选中/聚焦角色联动，展示完整辨识资料。
import { useState } from "react";
import type { Character } from "../types";

interface Props {
  character: Character | null;
  preview: boolean;
}

const GENDER_COLOR: Record<string, string> = {
  女: "#d16ba3",
  男: "#4a90d9",
};

export function CharacterInspector({ character, preview }: Props) {
  const [showPragmatics, setShowPragmatics] = useState(false);

  if (!character) {
    return (
      <aside className="rounded border border-ink/15 bg-white p-4 text-sm text-ink/50" data-testid="inspector-empty">
        选择或聚焦一条对话后，此处显示该角色的辨识资料。
      </aside>
    );
  }

  const genderColor = character.gender ? GENDER_COLOR[character.gender] : undefined;

  return (
    <aside className="rounded border border-ink/15 bg-white p-4 text-sm" data-testid="inspector">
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
      {character.pragmatics && Object.keys(character.pragmatics).length > 0 && (
        <div className="mt-3">
          <button
            type="button"
            className="text-accent underline"
            onClick={() => setShowPragmatics((s) => !s)}
            data-testid="inspector-pragmatics-toggle"
          >
            {showPragmatics ? "收起语用/声口" : "展开语用/声口"}
          </button>
          {showPragmatics && (
            <dl className="mt-2 space-y-1 text-ink/80">
              {Object.entries(character.pragmatics).map(([k, v]) => (
                <div key={k} className="flex gap-2">
                  <dt className="w-14 shrink-0 text-ink/50">{k}</dt>
                  <dd className="whitespace-pre-wrap">{v}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      )}
    </aside>
  );
}

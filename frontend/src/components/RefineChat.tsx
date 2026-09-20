// 术语研议 chat（研）：按选中术语 — 研究按钮 → 提案卡（字段 + 确认按钮）；
// 确认调 refine/apply（proposal + confirm:true + revision）；研究路径永不触发 apply；
// 冲突只读列表渲染在下方；研究在途显示乐观草稿行。
import { useEffect, useState } from "react";
import { fetchConflicts, refineApply, refineResearch } from "../api";
import { researchingDraftLine } from "./chat-draft";
import type { ConflictRow, RefineApplyResult, RefineProposal } from "../types";

interface Props {
  term: string | null;
  revision: string;
  onApplied: (result: RefineApplyResult) => void;
}

export function RefineChat({ term, revision, onApplied }: Props) {
  const [proposal, setProposal] = useState<RefineProposal | null>(null);
  const [noSuggestion, setNoSuggestion] = useState(false);
  const [researching, setResearching] = useState(false);
  const [applying, setApplying] = useState(false);
  const [result, setResult] = useState<RefineApplyResult | null>(null);
  const [conflicts, setConflicts] = useState<ConflictRow[]>([]);
  const [error, setError] = useState<string | null>(null);

  // 术语或 revision 变化：重置状态 + 拉取冲突（只读），采纳后即时移除已裁决冲突。
  useEffect(() => {
    setProposal(null);
    setNoSuggestion(false);
    setResult(null);
    setError(null);
    if (!term) {
      setConflicts([]);
      return;
    }
    fetchConflicts(term)
      .then((p) => setConflicts(p.conflicts))
      .catch((e) => setError(String(e)));
  }, [term, revision]);

  // 研究：调 refine/research（零写库），回 proposal 或 no_suggestion。
  async function handleResearch() {
    if (!term || researching) return;
    setResearching(true);
    setError(null);
    try {
      const res = await refineResearch(term);
      if (res.status === "proposed" && res.proposal) {
        setProposal(res.proposal);
        setNoSuggestion(false);
      } else {
        setNoSuggestion(true);
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setResearching(false);
    }
  }

  // 确认：调 refine/apply（confirm=true 落库），成功后 onApplied（触发 refresh）。
  async function handleConfirm() {
    if (!term || !proposal || applying) return;
    setApplying(true);
    setError(null);
    try {
      const res = await refineApply(proposal, true, revision);
      setResult(res);
      onApplied(res);
    } catch (e) {
      setError(String(e));
    } finally {
      setApplying(false);
    }
  }

  if (!term) {
    return (
      <section className="rounded border border-ink/10 p-3" data-testid="refine-chat">
        <h2 className="text-base font-semibold">术语研议（chat）</h2>
        <p className="text-sm text-ink/60">请在上方术语列表点击一个术语，发起 LLM 深度研究。</p>
      </section>
    );
  }

  return (
    <section className="rounded border border-ink/10 p-3" data-testid="refine-chat">
      <h2 className="text-base font-semibold">术语研议（chat）</h2>
      <p className="text-sm text-ink/60">术语「{term}」LLM 深度研究。</p>

      {error && (
        <div className="mt-2 rounded bg-red-100 px-3 py-2 text-sm text-red-700" data-testid="refine-error">
          {error}
        </div>
      )}

      <div className="mt-2 flex items-center gap-2 text-sm">
        <button
          type="button"
          onClick={handleResearch}
          disabled={researching}
          className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
          data-testid="refine-research-btn"
        >
          {researching ? "研究中…" : "发起研究"}
        </button>
      </div>

      {/* 研究在途：乐观草稿行 */}
      {researching && (
        <div className="mt-2 rounded bg-ink/5 px-3 py-2 text-sm text-ink/70" data-testid="refine-draft">
          {researchingDraftLine(term)}
        </div>
      )}

      {/* 无建议 */}
      {noSuggestion && !researching && (
        <div className="mt-2 rounded bg-ink/5 px-3 py-2 text-sm text-ink/60" data-testid="refine-no-suggestion">
          LLM 未给出建议（no_suggestion）。
        </div>
      )}

      {/* 提案卡：字段 + 确认按钮 */}
      {proposal && (
        <div className="mt-2 rounded border border-ink/15 p-3 text-sm" data-testid="refine-proposal-card">
          <div className="grid grid-cols-2 gap-x-4 gap-y-1">
            <div><span className="text-ink/50">源词</span>：{proposal.source}</div>
            <div><span className="text-ink/50">译法</span>：{proposal.target}</div>
            <div><span className="text-ink/50">读音</span>：{proposal.reading}</div>
            <div><span className="text-ink/50">类型</span>：{proposal.type}</div>
            <div><span className="text-ink/50">子类型</span>：{proposal.subtype}</div>
            <div><span className="text-ink/50">性别</span>：{proposal.gender}</div>
            <div><span className="text-ink/50">别名</span>：{proposal.aliases.join("、") || "—"}</div>
            <div><span className="text-ink/50">备注</span>：{proposal.note || "—"}</div>
            <div className="col-span-2"><span className="text-ink/50">依据</span>：{proposal.rationale || "—"}</div>
          </div>
          <div className="mt-2">
            <button
              type="button"
              onClick={handleConfirm}
              disabled={applying}
              className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
              data-testid="refine-confirm"
            >
              {applying ? "应用中…" : "确认应用"}
            </button>
          </div>
          {result && (
            <div className="mt-2 text-ink/70" data-testid="refine-result">
              已应用：upsert {result.upsert_result}，keep 已置位，revision {result.revision}
            </div>
          )}
        </div>
      )}

      {/* 冲突只读列表 */}
      <div className="mt-3" data-testid="refine-conflicts">
        <h3 className="text-sm font-semibold">术语冲突（只读）</h3>
        {conflicts.length === 0 ? (
          <p className="text-sm text-ink/50">无冲突记录。</p>
        ) : (
          <ul className="mt-1 space-y-1 text-sm">
            {conflicts.map((c) => (
              <li key={c.id} className="rounded border border-ink/10 px-2 py-1" data-testid={`refine-conflict-${c.id}`}>
                <span className="text-ink/50">#{c.id}</span>
                <span> 既有译法「{c.existing_target}」 vs 提案译法「{c.proposed_target}」</span>
                {c.resolved ? <span className="text-ink/50">（已裁决）</span> : <span className="text-amber-600">（待裁决）</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

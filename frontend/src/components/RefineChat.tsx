// 术语研议 chat（研）：按选中术语 — 研究按钮 → 提案卡（字段 + 确认按钮）；
// 确认调 refine/apply（proposal + confirm:true + revision）；研究路径永不触发 apply；
// 冲突只读列表渲染在下方；研究在途显示乐观草稿行。
import { useEffect, useRef, useState } from "react";
import { ApiError, fetchConflicts, refineApply, refineResearch } from "../api";
import { researchingDraftLine } from "./chat-draft";
import type { ConflictRow, RefineApplyResult, RefineProposal } from "../types";

function errorInfo(e: unknown) {
  if (e instanceof ApiError) {
    return { message: e.message, code: e.code, logTs: e.logTs, status: e.status };
  }
  return { message: String(e) };
}

interface Props {
  term: string | null;
  revision: string;
  onApplied: (result: RefineApplyResult) => void;
  mutationBlocked: boolean;
  onStale: () => void;
}

export function RefineChat({ term, revision, onApplied, mutationBlocked, onStale }: Props) {
  const [proposal, setProposal] = useState<RefineProposal | null>(null);
  const [noSuggestion, setNoSuggestion] = useState(false);
  const [researching, setResearching] = useState(false);
  const [applying, setApplying] = useState(false);
  const [result, setResult] = useState<RefineApplyResult | null>(null);
  const [conflicts, setConflicts] = useState<ConflictRow[]>([]);
  const [error, setError] = useState<{ message: string; code?: string; logTs?: string; status?: number } | null>(null);
  const [proposalContext, setProposalContext] = useState<{ term: string } | null>(null);
  const [stale, setStale] = useState(false);
  const conflictRequest = useRef(0);
  const researchRequest = useRef(0);
  const firstRevisionRender = useRef(true);
  // 最近一次自身 apply 成功后的 revision：revision 效果用它区分「自己写入导致的
  // revision 变化」与「无关写入导致的 revision 变化」，前者不算 stale。
  const appliedRevision = useRef<string | null>(null);

  // 术语变化：全量重置状态 + 拉取冲突（只读）。清提案只跟 term，不跟 revision。
  useEffect(() => {
    let active = true;
    const request = ++conflictRequest.current;
    researchRequest.current += 1;
    appliedRevision.current = null;
    setProposal(null);
    setProposalContext(null);
    setNoSuggestion(false);
    setResult(null);
    setResearching(false);
    setApplying(false);
    setError(null);
    setStale(false);
    setConflicts([]);
    if (!term) {
      return () => {
        active = false;
      };
    }
    fetchConflicts(term)
      .then((p) => {
        if (active && request === conflictRequest.current) setConflicts(p.conflicts);
      })
      .catch((e) => {
        if (active && request === conflictRequest.current) setError(errorInfo(e));
      });
    return () => {
      active = false;
    };
  }, [term]);

  // revision 变化：只标 stale + 重拉冲突，提案卡保留（不重置）。首帧跳过（避免与 term 效果重复拉取）。
  // 自身 apply 成功导致的 revision 变化不算 stale（清 result 由 term 效果负责）。
  useEffect(() => {
    if (firstRevisionRender.current) {
      firstRevisionRender.current = false;
      return;
    }
    if (!term) return;
    if (appliedRevision.current === revision) {
      appliedRevision.current = null;
      return;
    }
    setStale(true);
    const request = ++conflictRequest.current;
    fetchConflicts(term)
      .then((p) => {
        if (request === conflictRequest.current) setConflicts(p.conflicts);
      })
      .catch((e) => {
        if (request === conflictRequest.current) setError(errorInfo(e));
      });
  }, [revision]);

  // 研究：调 refine/research（零写库），回 proposal 或 no_suggestion。
  async function handleResearch() {
    if (!term || researching) return;
    const researchTerm = term;
    const request = ++researchRequest.current;
    setResearching(true);
    setError(null);
    try {
      const res = await refineResearch(researchTerm);
      if (request !== researchRequest.current) return;
      if (res.status === "proposed" && res.proposal) {
        setProposal(res.proposal);
        setProposalContext({ term: researchTerm });
        setNoSuggestion(false);
      } else {
        setNoSuggestion(true);
      }
    } catch (e) {
      if (request === researchRequest.current) setError(errorInfo(e));
    } finally {
      if (request === researchRequest.current) setResearching(false);
    }
  }

  // 确认：调 refine/apply（confirm=true 落库），成功后 onApplied（触发 refresh）。
  // 提案卡保留：staleness 只跟 term（revision 变化只标 stale，确认仍传当前 revision，后端 409 兜底）。
  async function handleConfirm() {
    const proposalIsCurrent = proposalContext?.term === term;
    if (!term || !proposal || !proposalIsCurrent || applying || mutationBlocked) return;
    setApplying(true);
    setError(null);
    try {
      const res = await refineApply(proposal, true, revision);
      appliedRevision.current = res.revision;
      setResult(res);
      onApplied(res);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) onStale();
      setError(errorInfo(e));
    } finally {
      setApplying(false);
    }
  }

  // 仅写备注/别名：同 proposal + note_only:true 重发（target 对齐既有条目，走 unchanged 合并分支）。
  async function handleNoteOnly() {
    if (!proposal || applying || mutationBlocked) return;
    setApplying(true);
    setError(null);
    try {
      const res = await refineApply(proposal, true, revision, true);
      appliedRevision.current = res.revision;
      setResult(res);
      onApplied(res);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) onStale();
      setError(errorInfo(e));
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

  const proposalIsCurrent = proposalContext?.term === term;

  return (
    <section className="rounded border border-ink/10 p-3" data-testid="refine-chat">
      <h2 className="text-base font-semibold">术语研议（chat）</h2>
      <p className="text-sm text-ink/60">术语「{term}」LLM 深度研究。</p>

      {error && (
        <div className="mt-2 rounded bg-red-100 px-3 py-2 text-sm text-red-700" data-testid="refine-error">
          {error.status ? `${error.status} ` : ""}{error.code ? `(${error.code}) ` : ""}{error.message}
          {error.logTs ? ` · 已记日志 ${error.logTs}` : ""}
        </div>
      )}

      {stale && proposal && proposalIsCurrent && (
        <div className="mt-2 rounded bg-amber-100 px-3 py-2 text-sm text-amber-700" data-testid="refine-stale-hint">
          术语库已更新（revision 变化），确认提交时后端可能回 409。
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
      {proposal && proposalIsCurrent && (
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
              disabled={applying || mutationBlocked}
              title={stale ? "库 revision 已变，提交可能 409" : undefined}
              className="rounded bg-accent px-3 py-1 text-white disabled:opacity-50"
              data-testid="refine-confirm"
            >
              {applying ? "应用中…" : "确认应用"}
            </button>
          </div>
          {result && (
            <div className="mt-2 text-sm" data-testid="refine-result">
              {result.upsert_result === "conflict" ? (
                <>
                  <div className="text-amber-700" data-testid="refine-conflict-hint">
                    已记录待裁决：未覆写词条，请在上方工具条裁决冲突。
                  </div>
                  <button
                    type="button"
                    onClick={handleNoteOnly}
                    disabled={applying || mutationBlocked}
                    className="mt-1 rounded border border-ink/20 px-2 py-1 text-sm disabled:opacity-50"
                    data-testid="refine-note-only-btn"
                  >
                    仅写备注/别名
                  </button>
                </>
              ) : (
                <span className="text-ink/70">提案已應用：upsert {result.upsert_result}，revision {result.revision}</span>
              )}
              {result.note_truncated && (
                <div className="mt-1 text-amber-700" data-testid="refine-note-truncated">
                  备注超 64 字已截断入库，完整理由见依据
                </div>
              )}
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

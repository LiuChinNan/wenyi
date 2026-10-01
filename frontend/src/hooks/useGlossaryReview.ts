// 术语审查（glossary）核心状态与保存逻辑（book-scoped 列表、逐词 dirty、fix 保存、409 留草稿）。
import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  fetchGlossary,
  submitGlossaryConfirm,
  submitGlossaryFix,
  submitGlossaryResolve,
  submitGlossaryRetire,
  submitGlossaryUnconfirm,
} from "../api";
import { genderFromBackend, genderToBackend } from "../gender-map";
import type {
  GlossaryDirtyOp,
  GlossaryRevision,
  GlossaryTermRow,
} from "../types";

export interface GlossaryFilters {
  status: string | null; // ok/conflict/retired（服务端过滤）
  verdict: string | null; // keep/noise（客户端过滤）
  confirmation: "unconfirmed" | "confirmed" | "all"; // live keep（客户端过滤）
  search: string; // source/target 子串（服务端过滤）
}

export const EMPTY_GLOSSARY_FILTERS: GlossaryFilters = {
  // 空字串是預設工作隊列：API 不傳 status 以取得 conflict，讀入時排除 retired。
  // null 是使用者在狀態篩選選「全部」後的全歷史檢視。
  status: "",
  verdict: null,
  confirmation: "unconfirmed",
  search: "",
};

export function useGlossaryReview() {
  const [terms, setTerms] = useState<GlossaryTermRow[]>([]);
  const [filters, setFilters] = useState<GlossaryFilters>(EMPTY_GLOSSARY_FILTERS);
  const [dirty, setDirty] = useState<GlossaryDirtyOp[]>([]);
  const [glossaryRevision, setGlossaryRevision] = useState<GlossaryRevision>("");
  const [grepCountsAvailable, setGrepCountsAvailable] = useState(false);
  const [grepCounts, setGrepCounts] = useState<Record<string, number>>({});
  const [appliedListEpoch, setAppliedListEpoch] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [saving, setSaving] = useState(false);
  const listRequestSequence = useRef(0);

  const applyList = useCallback((list: Awaited<ReturnType<typeof fetchGlossary>>, workQueue = false) => {
    const visibleTerms = workQueue ? list.terms.filter((term) => term.status !== "retired") : list.terms;
    setTerms(visibleTerms.map((term) => ({ ...term, gender: genderFromBackend(term.gender) })));
    setGlossaryRevision(list.glossary_revision);
    setGrepCountsAvailable(list.grep_counts_available === true);
    setGrepCounts(list.grep_counts ?? {});
    setAppliedListEpoch((epoch) => epoch + 1);
  }, []);

  // 拉取术语列表（status/search 服务端过滤），同步 revision。
  // 读入边界：后端性别值域（男/女/未知/空）→ 前端 enum，否则有性别也全显示 unknown。
  const loadList = useCallback(async () => {
    const requestSequence = ++listRequestSequence.current;
    try {
      const list = await fetchGlossary(filters.status ?? undefined, filters.search || undefined);
      if (requestSequence !== listRequestSequence.current) return false;
      applyList(list, filters.status === "");
      setError(null);
      return true;
    } catch (e) {
      if (requestSequence !== listRequestSequence.current) return false;
      setError(String(e));
      return false;
    }
  }, [applyList, filters.status, filters.search]);

  // 初始加载 + status/search 变化时重拉（服务端过滤）。
  useEffect(() => {
    loadList();
  }, [loadList]);

  const setFilter = useCallback(<K extends keyof GlossaryFilters>(key: K, value: GlossaryFilters[K]) => {
    setFilters((f) => ({ ...f, [key]: value }));
  }, []);

  // 逐词 dirty：按 term source 键控；同词多字段编辑合并到既有草稿（F3：
  // 后一次字段编辑并入同词草稿，prev 保留首次编辑的原始行快照）。
  const addDirty = useCallback((op: GlossaryDirtyOp) => {
    setDirty((d) => {
      const existing = d.find((x) => x.term === op.term);
      if (!existing) {
        return [...d, op];
      }
      // 合并：仅覆盖 op 中非 undefined 的字段，prev 沿用既有草稿的原始行
      const merged: GlossaryDirtyOp = { ...existing };
      for (const k of ["target", "type", "subtype", "gender", "extra", "alias_to", "note"] as const) {
        if (op[k] !== undefined) {
          merged[k] = op[k];
        }
      }
      // canonical 是 boolean，與上列 string 欄分開合併（聯合鍵賦值會炸 tsc）
      if (op.canonical !== undefined) {
        merged.canonical = op.canonical;
      }
      const rest = d.filter((x) => x.term !== op.term);
      return [...rest, merged];
    });
  }, []);

  const undoDirty = useCallback((term: string) => {
    setDirty((d) => d.filter((x) => x.term !== term));
  }, []);

  const undoAll = useCallback(() => setDirty([]), []);

  // 采纳不要求先编辑：以草稿优先的有效译法裁定当前词，成功后丢弃同词旧草稿。
  const adopt = useCallback(
    async (term: string) => {
      const row = terms.find((item) => item.source === term);
      if (!row) return false;
      const operation = dirty.find((item) => item.term === term);
      setSaving(true);
      setError(null);
      try {
        await submitGlossaryResolve(term, operation?.target ?? row.target, glossaryRevision);
        if (!(await loadList())) return false;
        undoDirty(term);
        setStale(false);
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) {
          setStale(true);
          setError("术语表已变更（409）：草稿已保留，请刷新。");
        } else {
          setError(String(e));
        }
        return false;
      } finally {
        setSaving(false);
      }
    },
    [dirty, glossaryRevision, loadList, terms, undoDirty],
  );

  const retire = useCallback(
    async (term: string) => {
      if (!terms.some((item) => item.source === term)) return false;
      setSaving(true);
      setError(null);
      try {
        await submitGlossaryRetire(term, glossaryRevision);
        if (!(await loadList())) return false;
        undoDirty(term);
        setStale(false);
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) {
          setStale(true);
          setError("术语表已变更（409）：草稿已保留，请刷新。");
        } else {
          setError(String(e));
        }
        return false;
      } finally {
        setSaving(false);
      }
    },
    [glossaryRevision, loadList, terms, undoDirty],
  );

  // 確認／取消確認只改 keep；API 成功且列表刷新後才回報成功，供視圖安全移動選取。
  const setConfirmation = useCallback(
    async (term: string, confirmed: boolean) => {
      if (!terms.some((item) => item.source === term)) return false;
      setSaving(true);
      setError(null);
      try {
        if (confirmed) await submitGlossaryConfirm(term, glossaryRevision);
        else await submitGlossaryUnconfirm(term, glossaryRevision);
        if (!(await loadList())) return false;
        setStale(false);
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) {
          setStale(true);
          setError("术语表已变更（409）：草稿已保留，请刷新。");
        } else {
          setError(String(e));
        }
        return false;
      } finally {
        setSaving(false);
      }
    },
    [glossaryRevision, loadList, terms],
  );

  const confirm = useCallback((term: string) => setConfirmation(term, true), [setConfirmation]);
  const unconfirm = useCallback((term: string) => setConfirmation(term, false), [setConfirmation]);

  // 全部保存：逐词调 fix（每次成功后重拉列表同步新 revision）；409 → stale 留草稿。
  const saveAll = useCallback(async () => {
    if (dirty.length === 0) return;
    setSaving(true);
    setError(null);
    try {
      let revision = glossaryRevision;
      for (const op of dirty) {
        const res = await submitGlossaryFix({
          term: op.term,
          target: op.target,
          type: op.type,
          subtype: op.subtype,
          note: op.note,
          // F4：提交边界把前端 enum（male/female/unknown）映射为后端值域（男/女/未知）
          gender: genderToBackend(op.gender),
          extra: op.extra,
          alias_to: op.alias_to,
          canonical: op.canonical,
          revision,
        });
        // fix 会 bump updated_at → 重拉列表同步新 revision 供后续词使用（同上做读入 normalize）
        const list = await fetchGlossary(filters.status ?? undefined, filters.search || undefined);
        revision = list.glossary_revision;
        applyList(list, filters.status === "");
      }
      setDirty([]);
      setStale(false);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setStale(true);
        setError("术语表已变更（409）：草稿已保留，请刷新。");
      } else {
        setError(String(e));
      }
    } finally {
      setSaving(false);
    }
  }, [applyList, dirty, glossaryRevision, filters.status, filters.search]);

  const refresh = useCallback(async () => {
    if (await loadList()) setStale(false);
  }, [loadList]);

  const markStale = useCallback(() => {
    setStale(true);
    setError("术语表已变更（409）：草稿已保留，请刷新。");
  }, []);

  return {
    terms,
    filters,
    setFilter,
    setFilters,
    dirty,
    addDirty,
    undoDirty,
    undoAll,
    adopt,
    confirm,
    unconfirm,
    retire,
    glossaryRevision,
    grepCountsAvailable,
    grepCounts,
    appliedListEpoch,
    saveAll,
    error,
    stale,
    saving,
    // 重拉术语列表（同步新 revision），供 nlp-fix-apply 应用后刷新
    refresh,
    markStale,
  };
}

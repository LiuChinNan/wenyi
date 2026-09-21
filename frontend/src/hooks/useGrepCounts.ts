// 术语 grep 计数：当前筛选集并发预取，source 缓存跨排序/筛选复用；切换集合即中止旧批次。
import { useEffect, useMemo, useRef, useState } from "react";
import { fetchOccurrences } from "../api";

const MAX_CONCURRENT_REQUESTS = 6;

export function useGrepCounts(sources: readonly string[]): ReadonlyMap<string, number> {
  const cacheRef = useRef(new Map<string, number>());
  const requestSequence = useRef(0);
  const [counts, setCounts] = useState<ReadonlyMap<string, number>>(() => new Map());
  const sourceKey = useMemo(() => [...new Set(sources)].sort().join("\u0000"), [sources]);

  useEffect(() => {
    const request = ++requestSequence.current;
    const controller = new AbortController();
    const unresolved = sourceKey
      .split("\u0000")
      .filter(Boolean)
      .filter((source) => !cacheRef.current.has(source));
    let nextIndex = 0;

    async function resolveNext() {
      while (!controller.signal.aborted) {
        const source = unresolved[nextIndex++];
        if (!source) return;
        try {
          const payload = await fetchOccurrences(source, true, controller.signal);
          if (controller.signal.aborted || request !== requestSequence.current) continue;
          cacheRef.current.set(source, payload.count);
          setCounts((previous) => {
            const updated = new Map(previous);
            updated.set(source, payload.count);
            return updated;
          });
        } catch (error) {
          if (controller.signal.aborted || request !== requestSequence.current) return;
          // 单词 grep 失败时维持 pending（排序值 -1），不阻塞其余术语的计数。
        }
      }
    }

    const workers = Array.from(
      { length: Math.min(MAX_CONCURRENT_REQUESTS, unresolved.length) },
      () => resolveNext(),
    );
    void Promise.all(workers);

    return () => controller.abort();
  }, [sourceKey]);

  return counts;
}

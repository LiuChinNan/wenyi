// LEGACY：术语主入口已改为 TermReviewWorkbench 的 EditableTermGrid；保留供旧独立调用方迁移。
import { useEffect, useRef } from "react";
import type { GlossaryDirtyOp, GlossaryTermRow } from "../types";
import { TermCard } from "./TermCard";

interface Props {
  terms: GlossaryTermRow[];
  selectedTerm: string | null;
  setSelectedTerm: (term: string | null) => void;
  dirty: GlossaryDirtyOp[];
  addDirty: (op: GlossaryDirtyOp) => void;
  undoDirty: (term: string) => void;
}

function isEditingTarget(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLInputElement ||
    target instanceof HTMLSelectElement ||
    target instanceof HTMLTextAreaElement ||
    (target instanceof HTMLElement && target.isContentEditable)
  );
}

export function TermFocus({ terms, selectedTerm, setSelectedTerm, dirty, addDirty, undoDirty }: Props) {
  const touchStartX = useRef<number | null>(null);
  const selectedIndex = terms.findIndex((term) => term.source === selectedTerm);
  const activeIndex = selectedIndex >= 0 ? selectedIndex : 0;
  const selected = terms[activeIndex];
  const dirtyOf = (source: string) => dirty.find((op) => op.term === source);

  // 首次载入选首词；服务端或 verdict 过滤移走当前词时，同样回到可见首词。
  useEffect(() => {
    if (terms.length === 0) {
      if (selectedTerm !== null) setSelectedTerm(null);
      return;
    }
    if (!terms.some((term) => term.source === selectedTerm)) setSelectedTerm(terms[0].source);
  }, [selectedTerm, setSelectedTerm, terms]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (isEditingTarget(event.target) || terms.length === 0) return;
      if (event.key === "ArrowLeft" && activeIndex > 0) {
        event.preventDefault();
        setSelectedTerm(terms[activeIndex - 1].source);
      }
      if (event.key === "ArrowRight" && activeIndex < terms.length - 1) {
        event.preventDefault();
        setSelectedTerm(terms[activeIndex + 1].source);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activeIndex, setSelectedTerm, terms]);

  function handleTouchEnd(event: React.TouchEvent<HTMLElement>) {
    if (touchStartX.current === null) return;
    const distance = event.changedTouches[0].clientX - touchStartX.current;
    touchStartX.current = null;
    if (Math.abs(distance) < 48) return;
    if (distance > 0 && activeIndex > 0) setSelectedTerm(terms[activeIndex - 1].source);
    if (distance < 0 && activeIndex < terms.length - 1) setSelectedTerm(terms[activeIndex + 1].source);
  }

  if (!selected) {
    return (
      <section className="rounded border border-dashed border-ink/20 bg-white p-8 text-center text-sm text-ink/50" data-testid="glossary-grid">
        <p data-testid="term-focus-empty">无匹配术语</p>
      </section>
    );
  }

  const previous = terms[activeIndex - 1];
  const next = terms[activeIndex + 1];
  const compactPreview = next ?? previous;

  return (
    <section
      className="min-w-0 touch-pan-y"
      data-testid="glossary-grid"
      onTouchStart={(event) => {
        touchStartX.current = event.touches[0].clientX;
      }}
      onTouchEnd={handleTouchEnd}
    >
      <div className="snap-y snap-mandatory space-y-3 sm:grid sm:grid-cols-[minmax(0,1fr)_minmax(0,0.72fr)] sm:items-center sm:gap-3 sm:space-y-0 lg:flex lg:flex-col">
        {previous && (
          <div className="hidden snap-start lg:block" data-testid={`term-focus-preview-${previous.source}`}>
            <TermCard
              row={previous}
              dirtyOp={dirtyOf(previous.source)}
              addDirty={addDirty}
              undoDirty={undoDirty}
              onSelectTerm={setSelectedTerm}
              readOnly
              className="opacity-60"
            />
          </div>
        )}
        <div className="snap-center min-w-0 sm:order-1 lg:order-none" data-testid="term-focus-card">
          <TermCard
            row={selected}
            dirtyOp={dirtyOf(selected.source)}
            addDirty={addDirty}
            undoDirty={undoDirty}
            onSelectTerm={setSelectedTerm}
          />
        </div>
        {compactPreview && !next && (
          <div className="hidden snap-start sm:block lg:hidden" data-testid={`term-focus-preview-${compactPreview.source}`}>
            <TermCard
              row={compactPreview}
              dirtyOp={dirtyOf(compactPreview.source)}
              addDirty={addDirty}
              undoDirty={undoDirty}
              onSelectTerm={setSelectedTerm}
              readOnly
              className="opacity-60"
            />
          </div>
        )}
        {next && (
          <div className="hidden snap-end sm:block" data-testid={`term-focus-preview-${next.source}`}>
            <TermCard
              row={next}
              dirtyOp={dirtyOf(next.source)}
              addDirty={addDirty}
              undoDirty={undoDirty}
              onSelectTerm={setSelectedTerm}
              readOnly
              className="opacity-60"
            />
          </div>
        )}
      </div>
    </section>
  );
}

"""命令行入口（Typer + Rich）。

``translate`` 保持一键完整流程并天然支持断点续跑；``prepare``、``review``、
``qa``、``report`` 与 ``assemble`` 提供可单独执行的阶段入口。
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from importlib.metadata import version as package_version
from typing import Any, Protocol

import typer
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table
from rich.text import Text
from typer.core import TyperGroup

from .agents.polisher import POLISH_MODES
from .config import Config
from .ingest.errors import IngestError
from .ingest.segmenter import load_document
from .pipeline.runstore import STATUS_DONE, RunStore, slugify


def _configure_windows_console(
    streams: tuple[object, ...] | None = None,
    *,
    is_windows: bool | None = None,
) -> None:
    """让 Windows 控制台能输出中文；PyInstaller 单文件启动时尤其需要。"""
    if is_windows is None:
        is_windows = os.name == "nt"
    if not is_windows:
        return
    for stream in streams or (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


_configure_windows_console()

_CONFIG: dict[str, Any] = {"path": "config.yaml", "skip_api_check": False}
_API_CHECK_EXEMPT_COMMANDS = {
    "assemble",
    "fix-nlp",
    "glossary",
    "report",
    "status",
}


def _config_path_from_args(args: Sequence[str]) -> str:
    """在 Click 解析参数前取得全局配置路径，确保帮助等早退命令也会初始化。"""
    for index, arg in enumerate(args):
        if arg in {"--config", "-c"}:
            if index + 1 < len(args):
                return args[index + 1]
            break
        if arg.startswith("--config="):
            return arg.partition("=")[2]
        if arg.startswith("-c") and len(arg) > 2:
            return arg[2:]
    return "config.yaml"


class _ConfigInitializingGroup(TyperGroup):
    """所有 CLI 调用在 Click 分派或早退前都检查默认配置。"""

    def main(
        self,
        args: Sequence[str] | None = None,
        *main_args: Any,
        **main_kwargs: Any,
    ) -> Any:
        """在 Click 解析命令前定位并创建缺失的默认配置文件。"""
        cli_args = list(args) if args is not None else sys.argv[1:]
        config_path = _config_path_from_args(cli_args)
        _CONFIG["path"] = config_path
        _CONFIG["skip_api_check"] = any(arg in {"--help", "-h"} for arg in cli_args)
        Config.create_default_file(config_path)
        return super().main(*main_args, args=args, **main_kwargs)


app = typer.Typer(
    cls=_ConfigInitializingGroup,
    add_completion=False,
    no_args_is_help=True,
    help="面向长篇小说的多语言翻译工作流。",
)
glossary_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="查看术语、检查冲突并裁定固定译名。",
)
console = Console()


class _RichProgressBridge:
    """把流水线的阶段进度映射到同一个 Rich 任务。"""

    def __init__(self, progress: Progress, initial_description: str) -> None:
        self.progress = progress
        self.task = progress.add_task(initial_description, total=None)

    def __call__(self, done: int, total: int, label: str) -> None:
        """刷新当前阶段的标题与计数，避免阶段切换产生多行进度条。"""
        if total > 0:
            self.progress.update(
                self.task,
                completed=done,
                total=total,
                description=label,
            )
            return
        # Rich 的 update(total=None) 表示“不修改 total”，无法从上一阶段的
        # 确定总数切回滚动模式；重建任务以清除残留的章节/段落计数。
        self.progress.remove_task(self.task)
        self.task = self.progress.add_task(label, total=None)


def _version_callback(value: bool) -> None:
    """打印由 Git 标签生成的已安装包版本并立即退出。"""
    if value:
        console.print(package_version("trans-novel"))
        raise typer.Exit()


class _ManifestStore(Protocol):
    def load_manifest(self) -> dict[str, Any]:
        """返回运行目录中的 manifest 数据。"""
        ...


@app.callback()
def _root(
    ctx: typer.Context,
    config: str = typer.Option(
        "config.yaml",
        "--config",
        "-c",
        help="配置文件路径；文件不存在时自动创建",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="显示版本号并退出",
    ),
):
    """记录全局配置路径，并在子命令运行前校验模型凭据。"""
    del version
    _CONFIG["path"] = config
    command = ctx.invoked_subcommand
    should_validate = (
        not _CONFIG.get("skip_api_check")
        and command is not None
        and command not in _API_CHECK_EXEMPT_COMMANDS
    )
    if should_validate:
        try:
            _validate_api_configuration()
        except (OSError, RuntimeError, ValueError) as error:
            console.print(f"[red]错误：{error}[/]")
            raise typer.Exit(1) from None


def _load_config() -> Config:
    """加载当前 CLI 调用选定的配置文件。"""
    return Config.load(str(_CONFIG["path"]))


def _validate_api_configuration() -> None:
    """构建当前 provider 并在任何命令逻辑前校验所需 API 凭据。"""
    from .llm.factory import build_client

    build_client(_load_config()).validate_credentials()


def _require_input_file(input_path: str) -> None:
    """确认输入路径是文件，否则打印错误并以状态码 1 退出。"""
    if not os.path.isfile(input_path):
        console.print(f"[red]输入文件不存在：{input_path}[/]")
        raise typer.Exit(1)


def _validate_output_format(fmt: str) -> str:
    """规范化并校验用户可选择的输出格式。"""
    normalized = fmt.strip().lower()
    allowed = {"epub", "txt", "html", "markdown", "pdf"}
    if normalized not in allowed:
        console.print(f"[red]不支持的输出格式：{fmt}（可选 epub / txt / html / markdown / pdf）[/]")
        raise typer.Exit(2)
    return normalized


def _validate_pdf_engine(engine: str) -> str:
    """规范化并校验 PDF 渲染引擎。"""
    normalized = engine.strip().lower()
    if normalized not in {"weasyprint", "fpdf2"}:
        console.print(f"[red]不支持的 PDF 引擎：{engine}（可选 weasyprint / fpdf2）[/]")
        raise typer.Exit(2)
    return normalized


def _runstore_for(config: Config, input_path: str) -> RunStore:
    """解析输入书名并定位其已有状态目录，不主动创建目录。"""
    _require_input_file(input_path)
    if os.path.splitext(input_path)[1].lower() == ".pdf":
        title = os.path.splitext(os.path.basename(input_path))[0]
        run_dir = os.path.join(config.state_dir, slugify(title))
        return RunStore(run_dir, create=False)
    doc = load_document(input_path, config.source_lang, config.target_lang)
    run_dir = os.path.join(config.state_dir, slugify(doc.title))
    return RunStore(run_dir, create=False)


def _apply_store_languages(config: Config, store: _ManifestStore) -> None:
    """独立阶段命令从运行 manifest 恢复实际源语言和目标语言。"""
    manifest = store.load_manifest()
    source_lang = manifest.get("source_lang")
    target_lang = manifest.get("target_lang")
    if isinstance(source_lang, str) and source_lang:
        config.source_lang = source_lang
    if isinstance(target_lang, str) and target_lang:
        config.target_lang = target_lang


def _review_subject_digest(result: dict[str, Any]) -> str:
    """从新旧 Review record 读取 subject 摘要；无法识别时返回空串。

    新版记录在 ``content_digests.subject``；旧版在顶层 ``subject_content_digest``。
    """
    digests = result.get("content_digests")
    if isinstance(digests, dict):
        subject = digests.get("subject")
        if isinstance(subject, str) and subject:
            return subject
    subject = result.get("subject_content_digest")
    return subject if isinstance(subject, str) else ""


def _print_review_stale_hint(store: RunStore, chapter: int) -> None:
    """若上次覆盖该章的 Review 基于的正文摘要与当前章摘要不符，打印过期提示。

    通过 ``latest_review_covering(chapter=...)`` 取章级或全书最近一次记录
    （兼容旧字段 ``chapter`` 与新版 ``scope.chapter``；全书 Review 覆盖全部章）。
    不自动删除任何只读证据。
    """
    latest = store.latest_review_covering(chapter=chapter)
    if not isinstance(latest, dict):
        return
    subject = _review_subject_digest(latest)
    if not subject:
        return
    try:
        current = store.chapter_digest(chapter)
    except (OSError, ValueError, KeyError):
        return
    if subject == current:
        return
    review_id = latest.get("review_id") or "?"
    console.print(
        f"[yellow]提示：上次审校（{review_id}）基于第 {chapter} 章的旧正文，"
        f"证据已过期。请运行 review --chapter {chapter} 重新生成。[/]"
    )


def _translate_impl(
    input_path: str,
    *,
    chapter: int | None = None,
    fmt: str = "epub",
    out: str | None = None,
    pdf_engine: str = "weasyprint",
    review: bool | None = None,
    polish: bool | None = None,
    qa: bool | None = None,
    mono: bool | None = None,
    bilingual: bool | None = None,
) -> None:
    """执行一键翻译流程，并把预期的输入/配置错误转成简洁 CLI 提示。"""
    try:
        _translate_impl_or_raise(
            input_path,
            chapter=chapter,
            fmt=fmt,
            out=out,
            pdf_engine=pdf_engine,
            review=review,
            polish=polish,
            qa=qa,
            mono=mono,
            bilingual=bilingual,
        )
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None


def _translate_impl_or_raise(
    input_path: str,
    *,
    chapter: int | None = None,
    fmt: str = "epub",
    out: str | None = None,
    pdf_engine: str = "weasyprint",
    review: bool | None = None,
    polish: bool | None = None,
    qa: bool | None = None,
    mono: bool | None = None,
    bilingual: bool | None = None,
) -> None:
    """执行翻译并保留原异常，由 ``_translate_impl`` 转为 CLI 错误。"""
    from .pipeline.orchestrator import Orchestrator

    _require_input_file(input_path)
    fmt = _validate_output_format(fmt)
    pdf_engine = _validate_pdf_engine(pdf_engine)
    config = _load_config()
    if review is not None:
        config.pipeline.review = review
    if polish is not None:
        config.pipeline.polish = polish
    if mono is not None:
        config.output.mono = mono
    if bilingual is not None:
        config.output.bilingual = bilingual
    if chapter is not None:
        ignored: list[str] = []
        if fmt != "epub":
            ignored.append("--format")
        if out is not None:
            ignored.append("--out")
        if review is not None:
            ignored.append("--review/--no-review")
        if polish is not None:
            ignored.append("--polish/--no-polish")
        if qa is not None:
            ignored.append("--qa/--no-qa")
        if mono is not None:
            ignored.append("--mono/--no-mono")
        if bilingual is not None:
            ignored.append("--bilingual/--no-bilingual")
        if ignored:
            raise ValueError(
                "--chapter 只翻译并保存指定章节，不能同时使用收尾选项：" + "、".join(ignored)
            )

    orch = Orchestrator(config)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as prog:
        cb = _RichProgressBridge(prog, "准备中…")

        if chapter is not None:
            try:
                store = orch.run(input_path, only_chapter=chapter, progress=cb)
            except ValueError as error:
                console.print(f"[red]{error}[/]")
                raise typer.Exit(2) from error
            console.print(f"[green]已翻第 {chapter} 章[/]，状态目录：{store.run_dir}")
            _print_usage({"usage": store.load_usage() or {}})
            return

        result = orch.run_all(
            input_path,
            progress=cb,
            out_format=fmt,
            out_path=out,
            do_qa=qa,
            pdf_engine=pdf_engine,
        )

    s = result["report"]["summary"]
    console.print(
        f"[bold green]完成[/]：{s['chapters_done']}/{s['chapters_total']} 章，"
        f"术语 {s['terms']}，一致性问题 {len(result['qa_issues'])} 项。"
    )
    _print_usage({"usage": result["store"].load_usage() or {}})
    for path in result.get("outputs") or [result["output"]]:
        console.print(f"译文：[bold]{path}[/]")
    if result.get("review_dir"):
        review_result = result.get("review_result") or {}
        review_summary = review_result.get("summary") or {}
        console.print(
            f"审校结果：{review_result.get('termination', 'unknown')}，"
            f"问题 {review_summary.get('issue_count', 0)} 项，"
            f"修改建议 {review_summary.get('change_count', 0)} 项。"
        )
        console.print(f"审校目录：{result['review_dir']}")


def _prepare_impl(input_path: str, *, nlp: bool = False) -> None:
    """完成译前准备并停止，不生成正文译文或输出文件。"""
    from .pipeline.orchestrator import Orchestrator

    try:
        _require_input_file(input_path)
        config = _load_config()
        orch = Orchestrator(config)
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as prog:
            task = prog.add_task("准备中…", total=None)

            def cb(done: int, total: int, label: str) -> None:
                """把译前准备进度同步到 Rich 任务。"""
                nonlocal task
                if total > 0:
                    prog.update(task, completed=done, total=total, description=label)
                    return
                prog.remove_task(task)
                task = prog.add_task(label, total=None)

            store = orch.prepare_for_translation(input_path, nlp=nlp, progress=cb)
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    manifest = store.load_manifest()
    chapters = manifest.get("chapters", [])
    analysis = store.load_analysis() or {}
    digests = sum(
        bool(store.load_chapter(item["index"]).meta.get("source_digest")) for item in chapters
    )
    console.print(
        f"[bold green]准备完成[/]：解析 {len(chapters)} 章，"
        f"预扫 {digests}/{len(chapters)} 章，"
        f"全书概览{' 已生成' if analysis.get('book_synopsis') else ' 未生成'}。"
    )
    console.print(f"状态目录：[bold]{store.run_dir}[/]")
    console.print("运行 translate 并传入同一源文件即可继续完成全书翻译。")
    _print_usage({"usage": store.load_usage() or {}})


# ── NLP 標注修正（prepare-nlp / review-nlp，v12 閉環）────────────────────────
# occurrence 定位沿 SegmentRef.ref = ch{N}:text{M}:seg{K}（text=過濾後序、seg=章內原始 index）。
# v12：sidecar 只讀 raw；修正只寫 corrections.json（POS+NER 合一）；overlay 為消費端純函數。
_SENTENCE_REF_RE = re.compile(r"^ch(\d+):text(\d+):seg(\d+)$")

#: C1′（2026-08-14 主上定案 A）：不 gate、不警告。主上「我不信任 LLM or NLP」——
#: 信任綁機制（confidence 門檻 + 主上續修閉環），不綁 provider；任何 provider
#: 皆可跑 refine，LLM 產出僅草稿。`--force` 保留 P1-3 語意（強制重跑 refine）。


def _pack_chapter_paragraphs(store: RunStore, ci: int, budget: int) -> list[list]:
    """把一章 text_segments 依字元預算打包為連續塊（沿 _pack_contiguous）。"""
    from .pipeline.orchestrator import Orchestrator

    chapter = store.load_chapter(ci)
    return Orchestrator._pack_contiguous(chapter.text_segments, budget)


def _resolve_review_scope(
    store: RunStore,
    config: Config,
    *,
    chapter: int | None,
    sentence: str | None,
    paragraph: int | None,
) -> list[tuple[int, set[int] | None]]:
    """把 review-nlp 範圍參數解析為 ``(章號, 允許 segment index 集合或 None)``。

    --sentence（沿 SegmentRef.ref 格式）→ 單段；--paragraph → 章內連續塊
    （沿 _pack_contiguous）；兩者可與 --chapter 組合；缺省 = 全書。
    非法輸入拋 ValueError（CLI 轉 exit 2）。
    """
    manifest = store.load_manifest()
    indices = [item["index"] for item in manifest.get("chapters", [])]
    if sentence is not None and paragraph is not None:
        raise ValueError("--sentence 與 --paragraph 不能同時使用")
    if sentence is not None:
        match = _SENTENCE_REF_RE.match(sentence.strip())
        if not match:
            raise ValueError("--sentence 格式須為 ch{N}:text{M}:seg{K}（如 ch3:text15:seg17）")
        ref_chapter, ref_text, ref_seg = (int(match.group(i)) for i in (1, 2, 3))
        if chapter is not None and chapter != ref_chapter:
            raise ValueError(f"--sentence 指定章 {ref_chapter} 與 --chapter {chapter} 衝突")
        chapter = ref_chapter
        if chapter not in indices:
            raise ValueError(f"章节编号 {chapter} 不存在")
        chapter_obj = store.load_chapter(chapter)
        text_index = next(
            (i for i, seg in enumerate(chapter_obj.text_segments) if seg.index == ref_seg),
            None,
        )
        if text_index is None:
            raise ValueError(f"第 {chapter} 章無 segment index {ref_seg}")
        if text_index != ref_text:
            raise ValueError(f"--sentence 的 text 序不符：seg{ref_seg} 的 text 序為 {text_index}")
        return [(chapter, {ref_seg})]
    if paragraph is not None:
        targets = [chapter] if chapter is not None else indices
        budget = config.segment.max_chars_per_batch
        scopes: list[tuple[int, set[int] | None]] = []
        for ci in targets:
            if ci not in indices:
                raise ValueError(f"章节编号 {ci} 不存在")
            blocks = _pack_chapter_paragraphs(store, ci, budget)
            if not 0 <= paragraph < len(blocks):
                raise ValueError(f"第 {ci} 章段落塊數 {len(blocks)}，--paragraph 須在 0..{len(blocks) - 1}")
            scopes.append((ci, {seg.index for seg in blocks[paragraph]}))
        return scopes
    targets = [chapter] if chapter is not None else indices
    for ci in targets:
        if ci not in indices:
            raise ValueError(f"章节编号 {ci} 不存在")
    return [(ci, None) for ci in targets]


def _refine_nlp_flow(
    store: RunStore,
    client,
    config: Config,
    *,
    kinds: list[str],
    threshold: float,
    source: str,
    scopes: Sequence[tuple[int, set[int] | None]],
    skip_refined: bool,
    progress=None,
) -> dict:
    """共用 LLM refine 流程：逐章 refine → 寫 corrections.json（**不動 sidecar**）。

    v12：sidecar 只讀 raw（HanLP runner 唯一寫入者），本流程不 overlay
    寫回 sidecar；overlay 是消費端（translate）即時純函數。

    無 tok 段（表紙/目次等）跳過 LLM pass（sidecar 仍產、不寫 refined）；
    scope 限定（--sentence/--paragraph）不記錄 refined（不代表整章全書 pass）。
    """
    from .nlp import ledger, refine

    refiner = refine.PosNerRefiner(client, config)
    corrections = ledger.load_corrections(store.nlp_corrections_path)
    # NER dict_tags 的語境擴散要掃全書；錨仍由本次 LLM batch 決定。POS 不使用此資料。
    context_sidecars = [
        sidecar
        for item in store.load_manifest().get("chapters", [])
        if (sidecar := store.load_nlp_chapter(int(item["index"]))) is not None
    ]
    processed: list[int] = []
    skipped: list[int] = []
    applied_entries: list[dict] = []
    low_conf_entries: list[dict] = []
    ner_written = 0
    ner_conflict = 0
    total = len(scopes)
    for index, (ci, allowed) in enumerate(scopes):
        if progress:
            progress(index, total, f"NLP 修正：第 {ci} 章…")
        sidecar = store.load_nlp_chapter(ci)
        if sidecar is None:
            skipped.append(ci)
            continue
        # P1-2：refined 冪等綁 sidecar digest——源文變更（digest 變）→
        # is_refined 判 False → LLM refine 重跑；缺 digest 的舊 sidecar
        # 視為未 refined（其餘由 HanLP 層 digest 校驗觸發重標註）。
        digest_value = sidecar.get("source_digest")
        digest = digest_value if isinstance(digest_value, str) else ""
        try:
            chapter = store.load_chapter(ci)
        except (OSError, ValueError, KeyError, TypeError):
            skipped.append(ci)
            continue
        # T05 index 同構：以 index 值查 text_segments 序（禁用 sidecar 數組位置）
        segments = refine.annotate_text_indices(
            sidecar.get("segments") or [],
            [s.index for s in chapter.text_segments],
        )
        if allowed is not None:
            segments = [seg for seg in segments if seg.get("index") in allowed]
        if not any(seg.get("tok") for seg in segments):
            skipped.append(ci)
            continue
        if skip_refined and ledger.is_refined(corrections, ci, kinds, source_digest=digest):
            skipped.append(ci)
            continue
        # REDESIGN（契約 3/4）：refine 同時回 POS fixes 與 NER dict_tags，
        # 由本函式分流套用——POS 走既有 apply_fixes/upsert_pos；NER 走
        # upsert_ner_dict_tag（identity=tuple(tokens)；written/unchanged/
        # conflict 三態）。
        pos_fixes, ner_entries = refiner.refine_chapter_with_ner(
            chapter,
            {"chapter": ci, "segments": segments},
            kinds,
            threshold,
            context_sidecars=context_sidecars,
        )
        applied, low_conf = refine.apply_fixes(
            segments,
            pos_fixes,
            corrections,
            chapter=ci,
            kinds=kinds,
            confidence_upper=threshold,
            source=source,
            mark_refined=allowed is None,
            source_digest=digest,
        )
        applied_entries.extend(applied)
        low_conf_entries.extend(low_conf)
        for entry in ner_entries:
            status = ledger.upsert_ner_dict_tag(
                corrections, entry["tokens"], entry["tags"]
            )
            if status == "written":
                ner_written += 1
            elif status == "conflict":
                ner_conflict += 1
        processed.append(ci)
    if processed:
        ledger.write_corrections(store.nlp_corrections_path, corrections)
    return {
        "processed": processed,
        "skipped": skipped,
        "applied": applied_entries,
        "low_conf": low_conf_entries,
        "ner_written": ner_written,
        "ner_conflict": ner_conflict,
    }


def _print_low_confidence(store: RunStore, threshold: float) -> None:
    """列出 corrections.json 中低 confidence 修正（--show-low，COMMENT 機制）。"""
    from .nlp import ledger

    low = ledger.list_low_confidence(
        ledger.load_corrections(store.nlp_corrections_path), threshold
    )
    if not low:
        console.print("没有低 confidence 的 corrections 条目标注。")
        return
    for entry in low:
        line = Text()
        # REDESIGN（T05 結構 B）：pos 條目無 kind 欄位——頂層 `pos` 即 POS 通道
        line.append("  [pos] ", style="bold")
        # P2-9：動態值（target/comment/source 等）可能含 Rich markup，
        # 用 Text 物件關閉 markup 解讀，防終端輸出偽造。
        line.append(str(entry.get("target", "?")), style="bold")
        line.append(
            f" {entry.get('from')}→{entry.get('to')}"
            f"（confidence {entry.get('confidence')}，{entry.get('scope')}，"
            f"source {entry.get('source', '?')}）"
        )
        console.print(line)


def _raise_if_no_nlp_sidecar(store, config) -> None:
    """prepare-nlp 專用前置檢查：零 sidecar 產出 → 依 events 判因並明確報錯。

    背景（2026-08-15 主上真書實錘）：``_run_nlp_annotate`` 對 hanlp 缺失 /
    語言不支援是「記錄事件並跳過」（translate 語境容忍降級），但
    prepare-nlp 是**顯式 NLP 命令**——零 sidecar = 標注層完全沒做事，
    若靜默進入 refine 就是「处理 0 章」假成功。此處讀 events 尾端
    ``nlp_parse_skipped`` 的 error_type 給出可執行的錯誤訊息。
    """
    import glob as _glob

    sidecars = _glob.glob(os.path.join(store.nlp_dir, "ch*.nlp.json"))
    if sidecars:
        return
    # 零 sidecar：查最後一筆 nlp_parse_skipped 事件判因
    reason = "HanLP 標注未產出任何 sidecar"
    try:
        with open(os.path.join(store.run_dir, "events.jsonl"), encoding="utf-8") as f:
            for line in f:
                if '"nlp_parse_skipped"' not in line:
                    continue
                import json as _json

                ev = _json.loads(line)
                err_type = ev.get("error_type")
                if err_type == "RuntimeError":
                    reason = (
                        "未安裝 hanlp/torch：先執行 `uv sync --extra nlp`"
                        "（或改用已安裝 hanlp 的 conda 環境）再重跑"
                    )
                elif err_type == "UnsupportedLanguageError":
                    reason = f"源語言不支援 HanLP 標注：{ev.get('source_lang', '?')}"
    except OSError:
        pass
    raise RuntimeError(f"prepare-nlp 無法執行：{reason}")


def _prepare_nlp_impl(
    input_path: str,
    confidence: float | None = None,
    *,
    force: bool = False,
) -> None:
    """HanLP 標注源文後，用 LLM 全書修正 POS（寫 corrections.json；**不 overlay 寫回 sidecar**）。"""
    from .pipeline.orchestrator import Orchestrator

    try:
        _require_input_file(input_path)
        config = _load_config()
        orch = Orchestrator(config)
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as prog:
            task = prog.add_task("準備中…", total=None)

            def cb(done: int, total: int, label: str) -> None:
                """把階段進度同步到同一個 Rich 任務。"""
                nonlocal task
                if total > 0:
                    prog.update(task, completed=done, total=total, description=label)
                    return
                prog.remove_task(task)
                task = prog.add_task(label, total=None)

            store = orch.prepare_for_translation(input_path, nlp=True, progress=cb)
            # prepare-nlp 是顯式 NLP 命令：零 sidecar 產出 = 標注層失敗
            # （hanlp 缺失 / 語言不支援），必須明確報錯而非「处理 0 章」假成功。
            _raise_if_no_nlp_sidecar(store, config)
            if not config.nlp.refine_enabled:
                # 只標注、不跑 LLM 修正（refine_enabled: false）——省 provider 用量。
                console.print(
                    "[bold green]NLP 標注完成[/]（refine_enabled: false，跳過 LLM 修正）："
                    "标注重写 0 章"
                )
                console.print(f"状态目录：[bold]{store.run_dir}[/]")
                _print_usage({"usage": store.load_usage() or {}})
                return
            threshold = confidence if confidence is not None else config.nlp.confidence_upper
            manifest = store.load_manifest()
            scopes = [(int(item["index"]), None) for item in manifest.get("chapters", [])]
            with store.lock():
                summary = _refine_nlp_flow(
                    store,
                    orch.client,
                    config,
                    kinds=["pos"],
                    threshold=threshold,
                    source="prepare-nlp",
                    scopes=scopes,
                    # P1-3：--force 名實相符——同時強制重跑 refine（忽略 refined 冪等）
                    skip_refined=not force,
                    progress=cb,
                )
    except (IngestError, ImportError, OSError, ValueError, RuntimeError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    console.print(
        f"[bold green]NLP 標注修正完成[/]：处理 {len(summary['processed'])} 章，"
        f"套用 {len(summary['applied'])} 条 POS 修正，"
        f"低 confidence {len(summary['low_conf'])} 条留 corrections.json"
        f"（可用 review-nlp --show-low 檢視）。"
    )
    if summary["skipped"]:
        console.print(f"跳过（无 tok / 已修正 / 无 sidecar）：{len(summary['skipped'])} 章")
    console.print(f"状态目录：[bold]{store.run_dir}[/]")
    _print_usage({"usage": store.load_usage() or {}})


def _review_nlp_impl(
    input_path: str,
    *,
    chapter: int | None = None,
    sentence: str | None = None,
    paragraph: int | None = None,
    confidence: float | None = None,
    show_low: bool = False,
    force: bool = False,
) -> None:
    """範圍內用 LLM 審校 POS 標注（只寫 corrections.json，不碰 sidecar、chapters）。"""
    from .pipeline.orchestrator import Orchestrator

    try:
        config = _load_config()
        store = _runstore_for(config, input_path)
        if not store.exists():
            console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
            raise typer.Exit(1)
        _apply_store_languages(config, store)
        threshold = confidence if confidence is not None else config.nlp.confidence_upper
        if show_low:
            with store.lock():
                _print_low_confidence(store, threshold)
            return
        try:
            scopes = _resolve_review_scope(
                store, config, chapter=chapter, sentence=sentence, paragraph=paragraph
            )
        except ValueError as error:
            console.print(f"[red]错误：{error}[/]")
            raise typer.Exit(2) from None
        orch = Orchestrator(config)
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as prog:
            cb = _RichProgressBridge(prog, "準備 NLP 審校…")
            with store.lock():
                summary = _refine_nlp_flow(
                    store,
                    orch.client,
                    config,
                    # Oracle #4：review-nlp 修 pos+ner（T08 交付後恢復 NER）；
                    # prepare-nlp 維持 ["pos"]（只修 POS）。
                    kinds=["pos", "ner"],
                    threshold=threshold,
                    source="review-nlp",
                    scopes=scopes,
                    skip_refined=False,
                    progress=cb,
                )
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    console.print(
        f"[bold green]NLP 審校完成[/]：处理 {len(summary['processed'])} 章，"
        f"套用 {len(summary['applied'])} 条 POS 修正，"
        f"低 confidence {len(summary['low_conf'])} 条留 corrections.json。"
    )
    if summary.get("ner_written") or summary.get("ner_conflict"):
        # REDESIGN：NER dict_tags 全注入無門檻（無 confidence/occurrence 語意），
        # 只印 count（不印 POS diff 格式）。
        console.print(
            f"NER dict_tags：寫入 {summary['ner_written']} 條，"
            f"衝突 {summary['ner_conflict']} 條"
            f"（重跑 prepare-nlp 注入 sidecar 生效）。"
        )
    for entry in summary["applied"]:
        occ = entry["occurrences"][0] if entry.get("occurrences") else {}
        ref = f"ch{occ.get('chapter')}:text{occ.get('text_index')}:seg{occ.get('segment_index')}"
        comment = f"；{entry['comment']}" if entry.get("comment") else ""
        line = Text()
        # REDESIGN（T05 結構 B）：apply_fixes 只寫 POS——pos 條目無 kind
        line.append("  [pos] ", style="bold")
        # P2-9：動態值（target/comment 等）可能含 Rich markup，
        # 用 Text 物件關閉 markup 解讀，防終端輸出偽造。
        line.append(str(entry.get("target", "?")), style="bold")
        line.append(
            f" {entry.get('from')}→{entry.get('to')}"
            f"（confidence {entry.get('confidence')}，{entry.get('scope')}）@{ref}"
            f" token {occ.get('token')}{comment}"
        )
        console.print(line)
    if summary["skipped"]:
        console.print(f"跳过（无 tok / 无 sidecar）：{len(summary['skipped'])} 章")


def _fix_nlp_impl(
    book: str,
    *,
    chapter: int,
    stance: int,
    term: str,
    tag_type: str,
    token_index: int | None = None,
    tok: str | None = None,
    tok_split: str | None = None,
    pos: str | None = None,
    pos_tag: str | None = None,
) -> None:
    """人工 NER/tok/pos 修正：以錨段為消歧基準，寫三通道白名單 nlp_dict.manual.json。

    屬 T06 手動白名單通道的 CLI 入口（架構 C Q7-B 單檔
    ``state/<book>/nlp/nlp_dict.manual.json``，頂層三 key
    ``{"ner": [...], "tok": [...], "pos": [...]}``）。sidecar 只讀
    （寫入者仍僅 HanLP runner）——本命令只寫手動白名單，不碰 sidecar；
    寫入後需重跑 prepare-nlp 注入 sidecar 生效。

    通道（Q5 A+B 主上裁示，2026-08-15）：
    - ``--ner``（預設，T08 沿用）：錨段消歧 + 全書共享語境擴散，寫 ``ner``
      段；**同時自動推導 tok/pos 段**（Q1-A：一手動修正三通道連動）。
    - ``--tok X --split Y``（Q4-B 獨立 tok 通道）：錯切 N-gram → 期望切分，
      直接寫 ``tok`` 段（如 ``--tok 羽根田ゼミ --split 羽根田,ゼミ``）。
    - ``--pos X --tag T``（pos 通道）：實體 token → 詞性，寫 ``pos`` 段。

    NER 消歧語意（主上定案 2026-08-15）：錨段 = ``--chapter/--stance``
    指定的 segment（source segment index），``--term`` 在錨段 tok 中的出現
    是消歧錨；同段多次出現時以 ``--token-index``（0 起）定位錨（未指定 →
    明確錯誤）；``scan_shared_context_ngrams`` 全書掃描與錨共享相同 N-gram
    語境的出現，全部寫入手動白名單——有錨點才不會把混淆詞（如人名「未來」
    vs 語義「未來」）全書誤標。
    """
    from .nlp import ledger, refine

    try:
        config = _load_config()
        book_name = book.strip()
        if not book_name:
            raise ValueError("書目名稱不可為空")
        if book_name in (".", ".."):
            raise ValueError("書目名稱不可為 . 或 ..（路徑逃逸）")
        if os.path.basename(book_name) != book_name:
            raise ValueError("書目名稱不可含路徑分隔符")
        state_root = os.path.realpath(config.state_dir)
        book_dir = os.path.realpath(os.path.join(config.state_dir, book_name))
        if os.path.commonpath([book_dir, state_root]) != state_root:
            raise ValueError("書目目錄必須位於 state 目錄內")
        # 三通道互斥：NER / tok / pos 一次只走一條
        ner_mode = tag_type.strip() != ""
        tok_mode = tok is not None
        pos_mode = pos is not None
        if sum([ner_mode, tok_mode, pos_mode]) != 1:
            raise ValueError(
                "--type（ner）/ --tok+--split / --pos+--tag 三者擇一，不可混用"
            )
        if tok_mode:
            if tok_split is None or not tok_split.strip():
                raise ValueError("--split 不能為空（逗號分隔期望切分）")
            if pos is not None or pos_tag is not None or tag_type.strip():
                raise ValueError("--tok 通道不可同時指定 --type / --pos")
        if pos_mode:
            if pos_tag is None or not pos_tag.strip():
                raise ValueError("--tag 不能為空")
            if tok is not None or tok_split is not None or tag_type.strip():
                raise ValueError("--pos 通道不可同時指定 --type")
        if (not tok_mode and tok_split is not None) or (not pos_mode and pos_tag is not None):
            raise ValueError("--split 僅可搭配 --tok，--tag 僅可搭配 --pos")
        term = tok if tok_mode else pos if pos_mode else term
        if not term or not term.strip():
            raise ValueError("--term / --tok / --pos 不能為空")
        store = RunStore(book_dir, create=False)
        if not store.exists():
            console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
            raise typer.Exit(1)
    except (IngestError, ImportError, OSError, ValueError) as error:
        # P2-2：動態值（error 內含 user 輸入的 term/tag）可能含 Rich markup，
        # 用 Text() 關閉解讀，防終端輸出偽造。
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None

    # ── tok / pos 直寫通道（不需 sidecar 錨定）──────────────────────────────
    if tok_mode or pos_mode:
        manual_path = os.path.join(store.nlp_dir, ledger.MANUAL_DICT_FILE)
        with store.lock():
            try:
                manual = ledger.load_manual_dicts(manual_path)
            except ValueError as error:
                console.print(Text(f"错误：{error}", style="red"))
                raise typer.Exit(1) from None
            written_lines: list[str] = []
            if tok_mode:
                assert tok_split is not None
                split = [part.strip() for part in tok_split.split(",") if part.strip()]
                if len(split) < 2:
                    raise ValueError("--split 須至少 2 個期望切分（逗號分隔）")
                entry = {"tokens": [term], "split": split}
                if entry in (manual["tok"] or []):
                    console.print("[yellow]tok 白名單已有相同條目，未變更。[/]")
                    return
                manual["tok"] = list(manual["tok"] or []) + [entry]
                written_lines.append(f"tok: {term} → {split}")
            else:
                entry = {"tokens": [term], "tags": [pos_tag]}
                if entry in (manual["pos"] or []):
                    console.print("[yellow]pos 白名單已有相同條目，未變更。[/]")
                    return
                manual["pos"] = list(manual["pos"] or []) + [entry]
                written_lines.append(f"pos: {term} → {pos_tag}")
            ledger.write_manual_dicts(manual_path, manual)
        for line in written_lines:
            console.print(Text(f"  {line}", style="bold"))
        console.print(f"[bold green]fix-nlp 完成[/]：寫入 {len(written_lines)} 條。")
        line = Text()
        line.append("手動白名單：")
        # P2-2：動態值（manual_path 含 book 名）可能含 Rich markup
        line.append(manual_path, style="bold")
        console.print(line)
        console.print("重跑 prepare-nlp 注入 sidecar 生效。")
        return

    # ── NER 通道（T08 沿用：錨段消歧 + 全書語境擴散）────────────────────────
    tag = tag_type.strip()
    if not refine.is_valid_ner_tag(tag):
        console.print(Text(f"错误：--type 須為實體 IOBES 標注（如 S-PERSON / B-PERSON），收到：{tag}", style="red"))
        raise typer.Exit(2) from None
    anchor_sidecar = store.load_nlp_chapter(chapter)
    if anchor_sidecar is None:
        console.print(Text(f"错误：第 {chapter} 章無 nlp sidecar；先跑 prepare-nlp 產生標注", style="red"))
        raise typer.Exit(2) from None
    anchor_segment = next(
        (s for s in anchor_sidecar.get("segments") or [] if s.get("index") == stance),
        None,
    )
    if anchor_segment is None:
        console.print(Text(f"错误：第 {chapter} 章無 segment index {stance}", style="red"))
        raise typer.Exit(1) from None
    anchor_toks = anchor_segment.get("tok") or []
    occurrences = [i for i, token in enumerate(anchor_toks) if token == term]
    if not occurrences:
        console.print(Text(f"错误：錨段（第 {chapter} 章 seg{stance}）tok 中找不到「{term}」", style="red"))
        raise typer.Exit(2) from None
    if len(occurrences) > 1 and token_index is None:
        console.print(
            Text(
                f"错误：錨段 tok 中「{term}」出現 {len(occurrences)} 次，"
                "須指定 --token-index 定位（0 起）",
                style="red",
            )
        )
        raise typer.Exit(2) from None
    if token_index is not None and (
        token_index < 0
        or token_index >= len(anchor_toks)
        or anchor_toks[token_index] != term
    ):
        console.print(
            Text(
                f"错误：--token-index {token_index} 不是「{term}」在錨段 tok 中的出現位置",
                style="red",
            )
        )
        raise typer.Exit(2) from None

    # 全書 sidecar（缺檔章跳過）
    manifest = store.load_manifest()
    sidecars: list[dict] = []
    for item in manifest.get("chapters", []):
        sidecar = store.load_nlp_chapter(int(item["index"]))
        if sidecar is not None:
            sidecars.append(sidecar)
    if not sidecars:
        console.print("[red]错误：本書無任何 nlp sidecar；先跑 prepare-nlp 產生標注。[/]")
        raise typer.Exit(1)

    windows = refine.scan_shared_context_ngrams(
        sidecars, anchor_segment, term, anchor_token_index=token_index
    )
    if not windows:
        # 錨 N-gram 只有 term（無前後文）→ 寫入單 token dict 會覆蓋全書所有
        # 出現（混淆詞必誤標），拒絕安全擴散（主上「空想錯誤不參與決策」實證導向）。
        console.print("[yellow]未找到可安全擴散的共享語境。[/]")
        line = Text()
        line.append("可能原因：錨段「")
        # P2-2：動態值（term）可能含 Rich markup，用 Text 物件關閉解讀
        line.append(term, style="bold")
        line.append(
            "」無前後文（N-gram 只有 1 token）——寫入會覆蓋全書所有出現，"
            "請改選有前後文的錨段（--chapter/--stance）。"
        )
        console.print(line)
        return

    manual_path = os.path.join(store.nlp_dir, ledger.MANUAL_DICT_FILE)
    with store.lock():
        # P1-b（ora-1 二輪）：manual 檔 read/write 收斂至 ledger——逐條驗證
        # tokens/tags（畸形 [{}] 立即明確錯誤 Exit(1)，不延遲到 T06 注入才炸）。
        try:
            existing = ledger.load_manual_dicts(manual_path)
        except ValueError as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(1) from None
        by_key = {tuple(item["tokens"]): item for item in (existing["ner"] or [])}
        written: list[tuple[list[str], list[str]]] = []
        unchanged = 0
        conflicts = 0
        for window in windows:
            if window[0] == term:
                tags = [tag] + ["O"] * (len(window) - 1)  # suffix 形：term 在前
            else:
                tags = ["O"] * (len(window) - 1) + [tag]  # prefix 形：term 在後
            key = tuple(window)
            prior = by_key.get(key)
            if prior is not None:
                if tuple(prior.get("tags") or []) == tuple(tags):
                    unchanged += 1
                else:
                    conflicts += 1  # manual-over-generated：保留既有（人工白名單為最高權威）
                continue
            existing["ner"] = list(existing["ner"] or []) + [{"tokens": window, "tags": tags}]
            by_key[key] = existing["ner"][-1]
            written.append((window, tags))
        # Q1-A：NER 修正自動推導 tok/pos。tok 的 ``term → [term]`` dict_force
        # 規則讓單任務模型與 ja MTL 後處理都把該原文子串視為單一 token；pos
        # 以名詞類 NN 作實體的預設詞性。既有人工條目仍勝，不覆寫。
        tok_derived: list[tuple[list[str], list[str]]] = []
        pos_derived: list[tuple[list[str], list[str]]] = []
        if written:
            tok_entry = {"tokens": [term], "split": [term]}
            if tok_entry not in existing["tok"]:
                existing["tok"] = list(existing["tok"]) + [tok_entry]
                tok_derived.append(([term], [term]))
            pos_entry = {"tokens": [term], "tags": ["NN"]}
            if pos_entry not in existing["pos"]:
                existing["pos"] = list(existing["pos"]) + [pos_entry]
                pos_derived.append(([term], ["NN"]))
        ledger.write_manual_dicts(manual_path, existing)

    for window, tags in written:
        line = Text()
        line.append("  [ner] ", style="bold")
        # P2-9：動態值（token 序列）可能含 Rich markup，用 Text 物件關閉解讀
        line.append(" / ".join(window))
        line.append(" → " + " ".join(tags))
        console.print(line)
    if tok_derived:
        console.print(f"  [tok 推導] {len(tok_derived)} 條（錯切 N-gram → 期望切分）")
    if pos_derived:
        console.print(f"  [pos 推導] {len(pos_derived)} 條（實體 → 詞性）")
    console.print(
        f"[bold green]fix-nlp 完成[/]：寫入 {len(written)} 條共享語境 N-gram"
        f"（unchanged {unchanged}、conflict 保留 {conflicts}）。"
    )
    line = Text()
    line.append("手動白名單：")
    # P2-2：動態值（manual_path 含 book 名）可能含 Rich markup，用 Text 物件關閉解讀
    line.append(manual_path, style="bold")
    console.print(line)
    console.print("重跑 prepare-nlp 注入 sidecar 生效。")


def _print_usage(report: dict) -> None:
    """打印本书累计 token 用量与分档缓存命中率（无数据时静默跳过）。"""
    usage = report.get("usage") or {}
    totals = usage.get("totals") or {}
    if not totals.get("total_tokens"):
        return
    console.print(
        f"用量（本书累计）：{totals['total_tokens']:,} tok"
        f"（提示 {totals['prompt_tokens']:,} / 生成 {totals['completion_tokens']:,}），"
        f"缓存命中率 {totals.get('cache_hit_rate', 0.0):.1%}"
        f"（命中 {totals['cache_hit_tokens']:,} / 未命中 {totals['cache_miss_tokens']:,} tok）"
    )
    for tier, v in sorted(usage.get("by_tier", {}).items()):
        console.print(
            f"  · {tier}：{v['total_tokens']:,} tok，{v['calls']} 次调用，"
            f"缓存命中率 {v['cache_hit_rate']:.1%}"
        )
    for stage, v in sorted(
        (usage.get("by_stage") or {}).items(),
        key=lambda item: -item[1]["total_tokens"],
    ):
        console.print(
            f"  · 阶段 {stage}：{v['total_tokens']:,} tok"
            f"（提示 {v['prompt_tokens']:,} / 生成 {v['completion_tokens']:,}），"
            f"{v['calls']} 次调用，缓存命中率 {v['cache_hit_rate']:.1%}"
        )


# ── 一键完整流程 / 译前准备 ────────────────────────────────────────────────
@app.command(rich_help_panel="主要流程")
def translate(
    input: str = typer.Argument(
        ...,
        help="待翻译书籍（EPUB / FB2 / TXT / Markdown / HTML / PDF）",
    ),
    chapter: int | None = typer.Option(
        None,
        "--chapter",
        min=0,
        help="仅翻译并保存指定章节（从 0 起）；不执行审校、QA、报告和导出",
    ),
    fmt: str = typer.Option(
        "epub",
        "--format",
        help="最终导出格式：epub / txt / html / markdown / pdf",
    ),
    out: str | None = typer.Option(
        None,
        "--out",
        help="单语版输出路径；默认写入源文件旁的 output 目录",
    ),
    pdf_engine: str = typer.Option(
        "weasyprint",
        "--pdf-engine",
        help="PDF 渲染引擎：weasyprint（默认）/ fpdf2",
    ),
    review: bool | None = typer.Option(
        None,
        "--review/--no-review",
        help="覆盖 pipeline.review，控制全书翻译后是否执行最终审校",
    ),
    polish: bool | None = typer.Option(
        None,
        "--polish/--no-polish",
        help="覆盖 pipeline.polish，控制翻译批内是否内联润色（强档等长契约）",
    ),
    qa: bool | None = typer.Option(
        None,
        "--qa/--no-qa",
        help="覆盖 pipeline.consistency_qa，控制是否执行跨章一致性扫描",
    ),
    mono: bool | None = typer.Option(
        None,
        "--mono/--no-mono",
        help="覆盖 output.mono，控制是否生成单语版",
    ),
    bilingual: bool | None = typer.Option(
        None,
        "--bilingual/--no-bilingual",
        help="覆盖 output.bilingual，控制是否生成原文译文对照版",
    ),
):
    """一键完成准备、翻译、可选审校/QA、报告和导出；中断后原命令续跑。"""
    _translate_impl(
        input,
        chapter=chapter,
        fmt=fmt,
        out=out,
        pdf_engine=pdf_engine,
        review=review,
        polish=polish,
        qa=qa,
        mono=mono,
        bilingual=bilingual,
    )


@app.command(rich_help_panel="主要流程")
def prepare(
    input: str = typer.Argument(
        ...,
        help="待准备书籍（EPUB / FB2 / TXT / Markdown / HTML / PDF）",
    ),
    nlp: bool = typer.Option(
        False,
        "--nlp",
        help="用 HanLP 標註源文（tok/pos/ner，zh/ja；不支援語言或缺依賴時跳過）",
    ),
) -> None:
    """只解析书籍、识别语言、分析风格和术语并预扫全书，不翻译正文。"""
    _prepare_impl(input, nlp=nlp)


@app.command(rich_help_panel="NLP 標注")
def prepare_nlp(
    input: str = typer.Argument(
        ...,
        help="待处理书籍（与 translate / prepare 相同的源文件）",
    ),
    confidence: float | None = typer.Option(
        None,
        "--confidence",
        min=0.0,
        max=1.0,
        help="覆盖 config.nlp.confidence_upper 的修正回写门槛",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="强制重跑 refine（忽略 refined 幂等，P1-3）",
    ),
) -> None:
    """HanLP 标注源文后，用 LLM 全书修正 POS 标注（写 corrections.json；sidecar 只读，不覆写）。"""
    _prepare_nlp_impl(input, confidence, force=force)


@app.command(rich_help_panel="质量检查")
def review(
    input: str = typer.Argument(..., help="全书正文已经翻译完成的源文件"),
    chapter: int | None = typer.Option(
        None,
        "--chapter",
        min=0,
        help="仅审校指定章节（从 0 起）；证据索引仍为全书",
    ),
):
    """全量运行取证、影子修订与盲复审；不修改正式正文。可限定单章。"""
    from .pipeline.orchestrator import Orchestrator

    _require_input_file(input)
    config = _load_config()
    orch = Orchestrator(config)

    try:
        store = _runstore_for(config, input)
        if not store.exists():
            console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
            raise typer.Exit(1)
        if chapter is not None:
            _print_review_stale_hint(store, chapter)
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as prog:
            cb = _RichProgressBridge(prog, "准备全书审校…")
            result = orch.run_review(input, chapter=chapter, progress=cb)
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    review_result = result["review_result"]
    summary = review_result["summary"]
    scope = f"第 {chapter} 章 " if chapter is not None else ""
    console.print(
        f"[bold green]{scope}Agent 审校完成[/]：{review_result['termination']}，"
        f"仍有 {summary['issue_count']} 项问题，"
        f"生成 {summary['change_count']} 项修改建议。"
    )
    console.print("审校结果为只读建议，正式章节译文未修改。")
    console.print(f"审校目录：{result['review_dir']}")


@app.command(rich_help_panel="NLP 標注")
def review_nlp(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    chapter: int | None = typer.Option(
        None,
        "--chapter",
        min=0,
        help="仅审校指定章节（从 0 起）",
    ),
    sentence: str | None = typer.Option(
        None,
        "--sentence",
        help="仅审校单段，格式 ch{N}:text{M}:seg{K}（如 ch3:text15:seg17）",
    ),
    paragraph: int | None = typer.Option(
        None,
        "--paragraph",
        min=0,
        help="仅审校章内段落聚合块（可与 --chapter 组合）",
    ),
    confidence: float | None = typer.Option(
        None,
        "--confidence",
        min=0.0,
        max=1.0,
        help="覆盖 config.nlp.confidence_upper 的修正回写门槛",
    ),
    show_low: bool = typer.Option(
        False,
        "--show-low",
        help="列出 corrections.json 中低 confidence 修正（不跑 LLM）",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        help="强制重跑 refine（忽略 refined 幂等）",
    ),
    ) -> None:
    """范围内用 LLM 审校 POS/NER 标注（只写 corrections.json，不碰 sidecar/chapters），或列出低 confidence 修正。"""
    _review_nlp_impl(
        input,
        chapter=chapter,
        sentence=sentence,
        paragraph=paragraph,
        confidence=confidence,
        show_low=show_low,
        force=force,
    )


@app.command(rich_help_panel="NLP 標注")
def fix_nlp(
    book: str = typer.Argument(..., help="書目名稱（state/<book> 目錄名）"),
    chapter: int = typer.Option(
        ...,
        "--chapter",
        min=0,
        help="錨所在章節（從 0 起）",
    ),
    stance: int = typer.Option(
        ...,
        "--stance",
        "-s",
        min=0,
        help="錨所在段（source segment index，章內原始 index）",
    ),
    term: str = typer.Option(
        "",
        "--term",
        "-t",
        help="要修正的源文 token（錨段 tok 中實際存在；tok 通道可為錯切 N-gram）",
    ),
    tag_type: str = typer.Option(
        "",
        "--type",
        help="NER 目標 IOBES 標注（如 S-PERSON / B-PERSON）；tok/pos 通道留空",
    ),
    token_index: int | None = typer.Option(
        None,
        "--token-index",
        min=0,
        help="錨段 tok 中 term 的 token 位置（同段多次時必填；0 起）",
    ),
    tok: str | None = typer.Option(
        None,
        "--tok",
        help="tok 通道：錯切 N-gram（搭配 --split，如 --tok 羽根田ゼミ --split 羽根田,ゼミ）",
    ),
    tok_split: str | None = typer.Option(
        None,
        "--split",
        help="tok 通道：期望切分（逗號分隔，如 --split 羽根田,ゼミ；Q4-B 獨立 tok 白名單）",
    ),
    pos: str | None = typer.Option(
        None,
        "--pos",
        help="pos 通道：要標注詞性的 token（搭配 --tag）",
    ),
    pos_tag: str | None = typer.Option(
        None,
        "--tag",
        help="pos 通道：目標詞性標注（如 --tag NN；Q5 pos 白名單）",
    ),
) -> None:
    """人工 NER/tok/pos 修正：寫三通道白名單 nlp_dict.manual.json（Q5 A+B；NER 修正自動推導 tok/pos）。"""
    _fix_nlp_impl(
        book,
        chapter=chapter,
        stance=stance,
        term=term,
        tag_type=tag_type,
        token_index=token_index,
        tok=tok,
        tok_split=tok_split,
        pos=pos,
        pos_tag=pos_tag,
    )


@app.command(rich_help_panel="质量检查")
def polish(
    input: str = typer.Argument(..., help="全书正文已经翻译完成的源文件"),
    chapter: int = typer.Option(
        ...,
        "--chapter",
        min=0,
        help="要润色的章节（从 0 起）",
    ),
    mode: str = typer.Option(
        "polish",
        "--mode",
        help=(
            "润色模式："
            + " / ".join(POLISH_MODES)
            + "（等长契约；expand 段内扩充、drill 段内收紧）"
        ),
    ),
):
    """章节级润色（唯一写回正文的阶段）；只改写指定章译文，不改变段数/index/anchor/source。

    polish/expand/drill 均为等长契约；expand 段内多段以换行分隔（成稿渲染为段内换行）。
    每次运行前后把整章快照写入 polishes/ 目录，before 快照即回滚源。
    """
    from .pipeline.orchestrator import Orchestrator

    _require_input_file(input)
    config = _load_config()
    orch = Orchestrator(config)

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as prog:
            cb = _RichProgressBridge(prog, "准备章节润色…")
            result = orch.run_polish(input, chapter=chapter, mode=mode, progress=cb)
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    run_result = result.result
    summary = run_result["summary"]
    subject_digest = str((run_result.get("content_digests") or {}).get("subject") or "")[:12]
    console.print(
        f"[bold green]第 {chapter} 章 {mode} 润色完成[/]："
        f"{summary.get('segment_count', 0)} 段，"
        f"章节摘要 {subject_digest}"
    )
    console.print(f"润色目录：{result.run_dir}")
    store = _runstore_for(config, input)
    _print_review_stale_hint(store, chapter)


# ── 查询 / 细粒度命令 ──────────────────────────────────────────────────────
@app.command(rich_help_panel="状态与输出")
def status(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """查看各章进度与术语库统计。"""
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    m = store.load_manifest()
    console.print(f"《{m['title']}》（{m['fmt']}）  {m['source_lang']}→{m['target_lang']}")
    table = Table("", "#", "章节", "翻译")
    for c in m["chapters"]:
        mark = "✓" if c["status"] == STATUS_DONE else "·"
        table.add_row(
            mark,
            str(c["index"]),
            c["title"],
            c["status"],
        )
    console.print(table)
    g = GlossaryStore(store.glossary_path)
    console.print("术语库：", g.stats())
    g.close()


@glossary_app.command("list")
def glossary_list(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """列出当前书籍术语库中的固定译名和状态。"""
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    g = GlossaryStore(store.glossary_path)
    try:
        table = Table("原文", "译文", "类型", "状态")
        for term in g.all_terms():
            table.add_row(
                term.source,
                term.target,
                f"{term.type}{'/' + term.gender if term.gender else ''}",
                term.status,
            )
        console.print(table)
    finally:
        g.close()


@glossary_app.command("conflicts")
def glossary_conflicts(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """列出模型抽取过程中发现的未裁定译名冲突。"""
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    glossary = GlossaryStore(store.glossary_path)
    try:
        conflicts = glossary.open_conflicts()
        if not conflicts:
            console.print("没有待裁定的术语冲突。")
            return
        for conflict in conflicts:
            console.print(
                f"  {conflict['source']}: 现有「{conflict['existing_target']}」 vs "
                f"提议「{conflict['proposed_target']}」"
                f"（第 {conflict['chapter']} 章）"
            )
    finally:
        glossary.close()


@glossary_app.command("resolve")
def glossary_resolve(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    source: str = typer.Argument(..., help="需要裁定的原文术语"),
    target: str = typer.Argument(..., help="今后统一采用的目标语言译名"),
) -> None:
    """把一个已有术语裁定为指定译名，并关闭对应冲突。"""
    from .glossary import resolver
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    glossary = GlossaryStore(store.glossary_path)
    try:
        if not resolver.resolve(glossary, source, target):
            console.print(f"[red]术语不存在：{source}[/]")
            raise typer.Exit(1)
        console.print(f"已裁定 {source} → {target}")
    finally:
        glossary.close()


@glossary_app.command("set")
def glossary_set(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    term: str = typer.Argument(..., help="要修改的原文术语（必须已存在）"),
    field: str | None = typer.Option(
        None,
        "--field",
        help="要覆写的字段：target / reading / type / gender / note",
    ),
    value: str | None = typer.Option(
        None,
        "--value",
        help="新值（gender 值域：男/女/未知）",
    ),
    female: bool = typer.Option(
        False,
        "--female",
        help="gender 快捷：设定为「女」（等于 --field gender --value 女）",
    ),
    male: bool = typer.Option(
        False,
        "--male",
        help="gender 快捷：设定为「男」（等于 --field gender --value 男）",
    ),
    unknown: bool = typer.Option(
        False,
        "--unknown",
        help="gender 快捷：设定为「未知」（等于 --field gender --value 未知）",
    ),
) -> None:
    """人工显式覆写术语字段（Q6 2026-08-15：glossary set 命令）。

    与 upsert 的 COALESCE 合并语意不同：set 直接覆写字段（不合并、不冲突）。
    gender 可用 --female / --male / --unknown 快捷 flag（三者互斥，且不可
    与 --field/--value 并存）；无快捷时须给 --field + --value。
    修改后需手动重跑受影响章节（glossary 不在 nlp_digest 内，不自动触发
    重译；主上接受手动）。
    """
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    flags = [flag for flag, _name in ((female, "--female"), (male, "--male"), (unknown, "--unknown")) if flag]
    if len(flags) > 1:
        console.print(Text("错误：--female / --male / --unknown 三者互斥，不可同时使用", style="red"))
        raise typer.Exit(2)
    if flags:
        if field is not None or value is not None:
            console.print(Text("错误：gender 快捷 flag 不可与 --field / --value 并存", style="red"))
            raise typer.Exit(2)
        field, value = "gender", ("女" if female else "男" if male else "未知")
    elif field is None or value is None:
        console.print(Text("错误：须给 --field + --value，或 gender 快捷 flag（--female/--male/--unknown）", style="red"))
        raise typer.Exit(2)
    glossary = GlossaryStore(store.glossary_path)
    try:
        try:
            updated = glossary.set_term_field(term, field, value)
        except ValueError as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(2) from None
        if not updated:
            console.print(Text(f"术语不存在：{term}", style="red"))
            raise typer.Exit(1)
        console.print(Text(f"已覆写 {term} 的 {field} → {value}"))
        console.print("glossary 不在 nlp_digest 内——请手动重跑受影响章节使修改生效。")
    finally:
        glossary.close()


@glossary_app.command("refine")
def glossary_refine(
    input: str = typer.Option(
        ...,
        "--input",
        help="已建立翻译状态的源文件",
    ),
    source: str | None = typer.Option(
        None,
        "--source",
        help="要深度研究的原文术语；缺省列出未决冲突供挑选",
    ),
    target: str | None = typer.Option(
        None,
        "--target",
        help="预填目标译名（覆盖模型推荐，仅展示不改写 prompt）",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="跳过确认直接回写",
    ),
) -> None:
    """用 LLM 深度研究术语并把建议回写术语库（沿用冲突机制）。"""
    from .glossary.refiner import Refiner
    from .glossary.store import GlossaryStore
    from .llm.factory import build_client

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    glossary = GlossaryStore(store.glossary_path)
    try:
        if not source:
            conflicts = glossary.open_conflicts()
            if not conflicts:
                console.print("没有未决冲突；请用 --source 指定要研究的术语。")
                raise typer.Exit(2)
            console.print("未决冲突（可用 --source 指定其一）：")
            for conflict in conflicts:
                console.print(
                    f"  {conflict['source']}: 现有「{conflict['existing_target']}」 vs "
                    f"提议「{conflict['proposed_target']}」"
                    f"（第 {conflict['chapter']} 章）"
                )
            raise typer.Exit(2)
        assert source is not None  # 上方無 --source 時已列出衝突並退出

        existing_term = glossary.get_term(source)
        existing_text = ""
        if existing_term is not None:
            parts = [f"source: {existing_term.source}", f"target: {existing_term.target}"]
            if existing_term.reading:
                parts.append(f"reading: {existing_term.reading}")
            if existing_term.type:
                parts.append(f"type: {existing_term.type}")
            if existing_term.aliases:
                parts.append(f"aliases: {', '.join(existing_term.aliases)}")
            if existing_term.note:
                parts.append(f"note: {existing_term.note}")
            existing_text = "\n".join(parts)

        refiner = Refiner(build_client(config), config)
        suggestion = refiner.research(source, existing_text)
        if suggestion is None:
            console.print("[red]模型未能产出可用建议，请检查 LLM 配置后重试。[/]")
            raise typer.Exit(1)
        if target:
            suggestion = replace(suggestion, target=target)

        console.print(f"建议：{suggestion.source} → [bold]{suggestion.target}[/]")
        if suggestion.reading:
            console.print(f"读音：{suggestion.reading}")
        if suggestion.aliases:
            console.print(f"别名：{'、'.join(suggestion.aliases)}")
        if suggestion.note:
            console.print(f"说明：{suggestion.note}")
        if suggestion.rationale:
            console.print(f"理由：{suggestion.rationale}")
        if not yes:
            confirm = typer.confirm("回写术语库？", default=False)
            if not confirm:
                console.print("已取消，未写入。")
                raise typer.Exit(0)

        result = refiner.apply(glossary, suggestion)
        label = {
            "inserted": "已写入",
            "unchanged": "与现有译法一致，无需变更",
            "conflict": "与现有译法不同，已记录为未决冲突（用 glossary resolve 裁定）",
        }.get(result, result)
        console.print(f"[green]{label}[/]：{suggestion.source} → {suggestion.target}")
    finally:
        glossary.close()


@app.command(rich_help_panel="状态与输出")
def assemble(
    input: str = typer.Argument(..., help="已完成或部分完成翻译的源文件"),
    out: str | None = typer.Option(
        None,
        "--out",
        help="单语版输出路径；默认写入源文件旁的 output 目录",
    ),
    fmt: str = typer.Option(
        "epub",
        "--format",
        help="导出格式：epub / txt / html / markdown / pdf",
    ),
    pdf_engine: str = typer.Option(
        "weasyprint",
        "--pdf-engine",
        help="PDF 渲染引擎：weasyprint（默认）/ fpdf2",
    ),
    mono: bool | None = typer.Option(
        None,
        "--mono/--no-mono",
        help="覆盖 output.mono，控制是否生成单语版",
    ),
    bilingual: bool | None = typer.Option(
        None,
        "--bilingual/--no-bilingual",
        help="覆盖 output.bilingual，控制是否生成原文译文对照版",
    ),
):
    """从已有状态重新生成译文文件，不调用模型或重新翻译。"""
    from .assemble.writer import assemble as do_assemble
    from .assemble.writer import bilingual_out_path

    config = _load_config()
    fmt = _validate_output_format(fmt)
    pdf_engine = _validate_pdf_engine(pdf_engine)
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    do_mono = config.output.mono if mono is None else mono
    do_bilingual = config.output.bilingual if bilingual is None else bilingual
    if not do_mono and not do_bilingual:
        do_mono = True  # 兜底：至少产一个单语产物
    paths: list[str] = []
    if do_mono:
        paths.append(
            do_assemble(
                store,
                input,
                out_path=out,
                out_format=fmt,
                bilingual=False,
                about_page=config.output.about_page,
                pdf_engine=pdf_engine,
            )
        )
    if do_bilingual:
        bi_out = bilingual_out_path(out) if out else None
        paths.append(
            do_assemble(
                store,
                input,
                out_path=bi_out,
                out_format=fmt,
                bilingual=True,
                order=config.output.bilingual_order,
                preserve_source_style=(config.output.bilingual_preserve_source_style),
                about_page=config.output.about_page,
                pdf_engine=pdf_engine,
            )
        )
    for path in paths:
        console.print(f"已生成译文：[bold]{path}[/]")


@app.command(rich_help_panel="质量检查")
def qa(
    input: str = typer.Argument(..., help="已完成翻译的源文件"),
) -> None:
    """调用模型执行全书跨章一致性扫描，只报告问题而不修改正文。"""
    from .agents.consistency import ConsistencyChecker
    from .glossary.store import GlossaryStore
    from .llm.factory import build_client

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    _apply_store_languages(config, store)
    g = GlossaryStore(store.glossary_path)
    try:
        client = build_client(config)
        client.set_event_sink(store.log_event)
        issues = ConsistencyChecker(client, config).check(store, g)
    finally:
        g.close()
    console.print(f"一致性问题 {len(issues)} 项：")
    for it in issues:
        console.print(f"  [{it.get('type')}] {it.get('detail')}  ({it.get('where', '')})")


@app.command(rich_help_panel="状态与输出")
def report(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """根据当前章节和术语状态重新生成 report.json，不调用模型。"""
    from .assemble.report import build_report
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    g = GlossaryStore(store.glossary_path)
    rep = build_report(store, g)
    g.close()
    store.save_report(rep)
    s = rep["summary"]
    console.print(f"QA 报告已写入 {store.report_path}")
    console.print(
        f"  章节 {s['chapters_done']}/{s['chapters_total']}  术语 {s['terms']}  "
        f"待裁决冲突 {s['open_conflicts']}  回译疑点 {s['backtranslation_issues']}"
    )


app.add_typer(glossary_app, name="glossary", rich_help_panel="术语库")


def main() -> None:
    """启动 Typer 命令行应用。"""
    app()


if __name__ == "__main__":
    main()

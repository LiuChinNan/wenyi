"""命令行入口（Typer + Rich）。

``translate`` 保持一键完整流程并天然支持断点续跑；``prepare``、``review``、
``qa``、``report`` 与 ``assemble`` 提供可单独执行的阶段入口。
"""

from __future__ import annotations

import csv
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from importlib.metadata import version as package_version
from typing import Any, Protocol

import typer
from rich.cells import cell_len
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
    "apply-nlp",
    "assemble",
    "canonical",
    "fix-nlp",
    "glossary",
    "lexicon",
    "nlp-util",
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
canonical_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="查看与编辑 canonical 实体归一映射（canonical.json）。",
)
nlp_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="NLP 标注：术语出现位点（occurrence 级）查询与闭环。",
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
    # A2：prepare-nlp --apply 只做增量重標 + 套用 dict_tags（不跑 LLM refine）
    # ——不需 provider API key，豁免憑證檢查。
    apply_mode = command == "prepare-nlp" and "--apply" in sys.argv[1:]
    should_validate = (
        not _CONFIG.get("skip_api_check")
        and command is not None
        and command not in _API_CHECK_EXEMPT_COMMANDS
        and not apply_mode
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


def _resolve_output_format(input_path: str, explicit: str | None) -> str:
    """从输入路径推导输出格式；显式指定优先。

    测试契约（tests/test_docx.py）：``_resolve_output_format("a.docx", None)=="docx"``、
    ``_resolve_output_format("a.epub", None)=="epub"``、显式 ``"epub"`` 覆盖扩展名、
    未知扩展名回退显式值。
    """
    if explicit:
        return explicit.strip().lower()
    ext = os.path.splitext(input_path)[1].lower().lstrip(".")
    return ext or "epub"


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


def _parse_idx(idx: str) -> tuple[int, int, int]:
    """解析 ``--idx <章>/<段>/<token>``（0 起，A2 統一三通道）；非法拋 ValueError。"""
    parts = [part.strip() for part in idx.split("/")]
    if len(parts) != 3:
        raise ValueError("--idx 格式須為 <章>/<段>/<token>（0 起），如 4/199/12")
    try:
        values = tuple(int(part) for part in parts)
    except ValueError:
        raise ValueError("--idx 三個欄位須為整數（<章>/<段>/<token>）") from None
    if any(value < 0 for value in values):
        raise ValueError("--idx 欄位須 ≥ 0")
    return values  # type: ignore[return-value]


def _merge_occurrence_lists(existing: list[dict], incoming: list[dict]) -> list[dict]:
    """合併 occurrence 清單（去重，依 chapter/segment/occurrence 排序）。

    條目已由 ledger ``_validate_manual_ner_item`` 驗證為非負整數（occurrence
    1 起）；此處僅合併去重。
    """
    by_key: dict[tuple[int, int, int], dict] = {}
    for occ in existing:
        key = _occurrence_triple(occ)
        by_key[key] = occ
    for occ in incoming:
        key = _occurrence_triple(occ)
        by_key.setdefault(key, occ)
    return [by_key[key] for key in sorted(by_key)]


def _occurrence_triple(occ: dict) -> tuple[int, int, int]:
    """occurrence dict → (chapter, segment, occurrence) 三元 key（已驗證為整數）。"""
    from typing import cast

    return (
        cast(int, occ.get("chapter")),
        cast(int, occ.get("segment")),
        cast(int, occ.get("occurrence")),
    )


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

    # SRT 字幕走独立翻译路径，不经过 Orchestrator
    if input_path.lower().endswith(".srt"):
        from .srt.translate import translate_srt

        if fmt != "epub":
            raise ValueError(
                f"字幕翻译不支持 --format {fmt}：SRT 输出与原字幕同为 .srt，请去掉 --format"
            )
        result = translate_srt(input_path, config, out=out)
        console.print(f"[green]字幕翻译完成：{result['translated']} 条字幕[/]")
        _print_usage(result.get("usage") or {})
        return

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
        f"术语 {s['terms']}，一致性问题 {len(result.get('qa_issues', []))} 项。"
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

    from .pipeline.understanding import UnderstandingService

    manifest = store.load_manifest()
    chapters = manifest.get("chapters", [])
    analysis = store.load_analysis() or {}
    # F3：预扫分母 = 叙事章数（排除 _is_meta_chapter 章）；meta 章数附注说明。
    # 分子 digests 统计所有含非空 source_digest 的章（meta 章在 build() 路径
    # 不产 digest，正常情况分子 == 叙事章中已预扫数）。
    narrative_count = 0
    meta_count = 0
    digests = 0
    for item in chapters:
        ci = item.get("index")
        if ci is None:
            continue
        try:
            ch = store.load_chapter(ci)
        except (OSError, ValueError, KeyError, TypeError):
            continue  # 加载失败的章不中断报告（容错）
        if ch.meta.get("source_digest"):
            digests += 1
        if UnderstandingService._is_meta_chapter(ch):
            meta_count += 1
        else:
            narrative_count += 1
    if narrative_count > 0:
        denominator = narrative_count
        meta_note = f"（另 {meta_count} 个元文本章不参与预扫）" if meta_count else ""
    else:
        # 全书皆 meta → 分母回退为全部章数（对齐 _all_meta 兜底语义）
        denominator = len(chapters)
        meta_note = ""
    console.print(
        f"[bold green]准备完成[/]：解析 {len(chapters)} 章，"
        f"预扫 {digests}/{denominator} 章{meta_note}，"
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
                raise ValueError(
                    f"第 {ci} 章段落塊數 {len(blocks)}，--paragraph 須在 0..{len(blocks) - 1}"
                )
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
            status = ledger.upsert_ner_dict_tag(corrections, entry["tokens"], entry["tags"])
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

    low = ledger.list_low_confidence(ledger.load_corrections(store.nlp_corrections_path), threshold)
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
                        "未安裝 hanlp/torch：先執行 `uv sync`"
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
    apply: bool = False,
) -> None:
    """HanLP 標注源文後，用 LLM 全書修正 POS（寫 corrections.json；**不 overlay 寫回 sidecar**）。

    ``apply=True``（``--apply``，A2）：**增量重標 + 套用 dict_tags**——只重標
    manual dict 的 ``surface`` 在**原始正文** grep 命中的章節（主上定案
    2026-08-16），未命中章節跳過（沒命中就不需要）；**不跑 LLM refine**。
    寫入後再跑 ``apply-nlp`` 渲染 source_annotated。
    """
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

            if apply:
                _prepare_nlp_apply_flow(config, orch, input_path, progress=cb)
                return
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


def _prepare_nlp_apply_flow(
    config: Config,
    orch: Any,
    input_path: str,
    progress=None,
) -> None:
    """``prepare-nlp --apply`` 增量重標（A2）：只重標 manual dict surface 命中章。

    增量判定（主上定案 2026-08-16）：「by grep term over orig text」——
    manual dict ner 條目的 ``surface`` 在 **chapters/*.json source** grep，
    命中的章才重標；未命中章跳過（沒命中就不需要）。判定與重標由
    ``Orchestrator.apply_nlp_annotate`` 承擔（workflow 收斂重構，行為不變）；
    ``run_document`` 內部再以 analyzer_id/source_digest 校驗雙重保險。
    """
    store = _runstore_for(config, input_path)
    if not store.exists():
        console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    _apply_store_languages(config, store)
    with store.lock():
        result = orch.apply_nlp_annotate(store, progress=progress)
    affected = result["affected"]
    if not affected:
        if not result["surfaces"]:
            console.print("manual dict 無 ner 條目（先 fix-nlp --idx --to --tag）——無需 apply。")
        else:
            console.print("manual dict 的 surface 未命中任何章節 source——無需重標。")
        return
    _raise_if_no_nlp_sidecar(store, config)
    console.print(
        f"[bold green]NLP dict apply 完成[/]：命中 {len(affected)} 章"
        f"（{affected}）增量重標 + 套用 dict_tags；未命中章節跳過。"
    )
    console.print("重跑 apply-nlp 渲染 chapter.json source_annotated。")
    console.print(f"状态目录：[bold]{store.run_dir}[/]")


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
    idx: str | None,
    to: str,
    tag: str,
    tok: str | None,
    split: str | None,
    pos: str | None,
    extra: str | None = None,
) -> None:
    """人工 NER/tok/pos 修正（A2 重造）：``--idx`` 定位 + ``--to/--tag`` 掃描。

    - ner 通道（ja/zh/en）：``--idx <ch>/<stance>/<tokN> --to <surface>
      --tag <label>``——錨定位 + 全書錯切型態掃描（主上裁示 B）→ manual
      dict ner 段（``tokens/tags/surface/label/occurrences``）→
      ``ner_candidates.csv``（reviewed=true）；
    - tok 通道（zh/en；ja 移除）：``--idx ... --tok <錯切NG> --split a,b``；
    - pos 通道（zh/en；ja 移除）：``--idx ... --pos <token> --tag <POS>``；
    - 未審核待辦檢視改走 ``lexicon --side new``（主上裁示 C，2026-08-17）。

    book 參數契約 = 源檔路徑（與 prepare-nlp 相同，spec「書參數契約非資料夾」）：
    吃 ``*.epub`` 等原始書檔，``_runstore_for`` 從 epub metadata title /
    PDF 檔名推 state 目錄；不存在 → ``_require_input_file`` Exit 1。

    **reviewed SSOT = manual dict occurrences（主上裁示 A）**：fix-nlp 寫入
    ner 條目即 reviewed；nlp.json 形狀不改（consumer 讀取時比對）。sidecar
    只讀（寫入者仍僅 HanLP runner）——寫入後需重跑 ``prepare-nlp --apply``
    注入 sidecar，再跑 ``apply-nlp`` 渲染 source_annotated。
    """
    try:
        config = _load_config()
        # 源檔路徑契約：_runstore_for 內部 _require_input_file 驗證檔案存在
        # （Exit 1「输入文件不存在」），再從 epub title / PDF 檔名推 state 目錄。
        store = _runstore_for(config, book)
        if store is None or not store.exists():
            console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
            raise typer.Exit(1)
        ner_mode = to.strip() != ""
        tok_mode = tok is not None
        pos_mode = pos is not None
        if sum([ner_mode, tok_mode, pos_mode]) != 1:
            raise ValueError("--to（ner）/ --tok+--split / --pos+--tag 三者擇一，不可混用")
        if idx is None or not idx.strip():
            raise ValueError("--idx 必填（<章>/<段>/<token>，0 起）")
        ch, stance, tok_n = _parse_idx(idx)
        if tok_mode:
            if split is None or not split.strip():
                raise ValueError("--split 不能為空（逗號分隔期望切分）")
            if pos is not None or tag.strip():
                raise ValueError("--tok 通道不可同時指定 --tag / --pos")
            term = tok.strip()
            if not term:
                raise ValueError("--tok 不能為空")
        elif pos_mode:
            if tag is None or not tag.strip():
                raise ValueError("--tag 不能為空")
            if tok is not None or split is not None:
                raise ValueError("--pos 通道不可同時指定 --tok")
            term = pos.strip()
            if not term:
                raise ValueError("--pos 不能為空")
        else:
            term = to.strip()
            if not term:
                raise ValueError("--to 不能為空")
            if tag is None or not tag.strip():
                raise ValueError("--tag 不能為空（NER 自由 label，如 PERSON:FEMALE / BODY）")
        if (not tok_mode and split is not None) or (not pos_mode and tag.strip() and not ner_mode):
            raise ValueError("--split 僅可搭配 --tok，--tag 僅可搭配 --pos / --to")
        # ja：tok/pos 通道已移除（A2-4 + K2 分流）——ja NER 修正全走 dict_tags 直通
        manifest = store.load_manifest()
        source_lang = str(manifest.get("source_lang") or config.source_lang or "")
        lang = source_lang.lower().replace("_", "-").split("-", 1)[0]
        if lang == "ja" and (tok_mode or pos_mode):
            raise ValueError(
                "ja 的 tok/pos 通道已移除（A2-4）——ja NER 修正全走 --idx/--to/--tag dict_tags 直通"
            )
    except (IngestError, ImportError, OSError, ValueError) as error:
        # P2-2：動態值（error 內含 user 輸入的 term/tag）可能含 Rich markup，
        # 用 Text() 關閉解讀，防終端輸出偽造。
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None

    # ── tok / pos 直寫通道（不需 sidecar 錨定；--idx 語法統一但不用錨）──────
    if tok_mode or pos_mode:
        _fix_nlp_tok_pos(
            store, tok_mode=tok_mode, term=term, split=split, tag=tag, pos_mode=pos_mode
        )
        return
    extra_arg = extra.strip() if extra is not None else None
    _fix_nlp_ner(
        store,
        ch=ch,
        stance=stance,
        tok_n=tok_n,
        surface=term,
        label=tag.strip(),
        extra=extra_arg,
    )


def _fix_nlp_tok_pos(
    store: RunStore,
    *,
    tok_mode: bool,
    term: str,
    split: str | None,
    tag: str,
    pos_mode: bool,
) -> None:
    """tok/pos 通道直寫白名單（zh/en；A2 保留，--idx 語法統一）。"""
    from .nlp import ledger

    manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
    with store.lock():
        try:
            manual = ledger.load_manual_dicts(manual_path)
        except ValueError as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(1) from None
        written_lines: list[str] = []
        if tok_mode:
            assert split is not None
            parts = [part.strip() for part in split.split(",") if part.strip()]
            if len(parts) < 2:
                console.print(Text("错误：--split 須至少 2 個期望切分（逗號分隔）", style="red"))
                raise typer.Exit(2) from None
            entry = {"tokens": [term], "split": parts}
            if entry in (manual["tok"] or []):
                console.print("[yellow]tok 白名單已有相同條目，未變更。[/]")
                return
            manual["tok"] = list(manual["tok"] or []) + [entry]
            written_lines.append(f"tok: {term} → {parts}")
        else:
            entry = {"tokens": [term], "tags": [tag]}
            if entry in (manual["pos"] or []):
                console.print("[yellow]pos 白名單已有相同條目，未變更。[/]")
                return
            manual["pos"] = list(manual["pos"] or []) + [entry]
            written_lines.append(f"pos: {term} → {tag}")
        ledger.write_manual_dicts(manual_path, manual)
    for line in written_lines:
        console.print(Text(f"  {line}", style="bold"))
    console.print(f"[bold green]fix-nlp 完成[/]：寫入 {len(written_lines)} 條。")
    line = Text()
    line.append("手動白名單：")
    line.append(manual_path, style="bold")
    console.print(line)
    console.print("重跑 prepare-nlp --apply 注入 sidecar 生效。")


def _fix_nlp_ner(
    store: RunStore,
    *,
    ch: int,
    stance: int,
    tok_n: int,
    surface: str,
    label: str,
    extra: str | None = None,
) -> None:
    """NER 通道（A2）：錨定位 + 全書錯切型態掃描 → manual dict ner 段 + csv。

    ``--idx`` 錨 = ``--to`` surface 的 grep 錨（主上裁示）：錨段必須存在且
    ``tok_n`` 落在某次 surface 出現的 minimal covering 窗口內；全書掃描
    所有錯切型態（主上裁示 B：occurrence = 全書錯切出現清單，非只錨點）。
    """
    from .nlp import ledger, refine

    if not label or not refine.is_valid_ner_tag(f"S-{label}"):
        console.print(
            Text(
                f"错误：--tag 須為實體 label（如 PERSON:FEMALE / BODY），收到：{label}",
                style="red",
            )
        )
        raise typer.Exit(2) from None
    anchor_sidecar = store.load_nlp_chapter(ch)
    if anchor_sidecar is None:
        console.print(
            Text(f"错误：第 {ch} 章無 nlp sidecar；先跑 prepare-nlp 產生標注", style="red")
        )
        raise typer.Exit(2) from None
    anchor_segment = next(
        (s for s in anchor_sidecar.get("segments") or [] if s.get("index") == stance),
        None,
    )
    if anchor_segment is None:
        console.print(Text(f"错误：第 {ch} 章無 segment index {stance}", style="red"))
        raise typer.Exit(1) from None
    anchor_toks = anchor_segment.get("tok") or []
    if tok_n < 0 or tok_n >= len(anchor_toks):
        console.print(
            Text(f"错误：--idx token {tok_n} 越界（錨段 tok 長 {len(anchor_toks)}）", style="red")
        )
        raise typer.Exit(2) from None
    try:
        anchor_chapter = store.load_chapter(ch)
    except (OSError, ValueError, KeyError, TypeError):
        console.print(Text(f"错误：第 {ch} 章無 chapter JSON", style="red"))
        raise typer.Exit(1) from None
    anchor_src = next((s.source for s in anchor_chapter.segments if s.index == stance), "")
    spans = refine.segment_surface_spans(anchor_toks, anchor_src, surface)
    if not any(span["start_tok"] <= tok_n <= span["end_tok"] for span in spans):
        console.print(
            Text(
                f"错误：--idx {ch}/{stance}/{tok_n} 指定的 token 不在「{surface}」"
                "的錯切窗口內（錨段未命中；--to 須為錨段 source 中實際出現的實體字串）",
                style="red",
            )
        )
        raise typer.Exit(2) from None

    # 全書掃描（缺 sidecar 章跳過）
    manifest = store.load_manifest()
    chapters: list = []
    sidecars: list[dict] = []
    for item in manifest.get("chapters", []):
        ci = int(item["index"])
        try:
            chapters.append(store.load_chapter(ci))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        sidecar = store.load_nlp_chapter(ci)
        if sidecar is not None:
            sidecars.append(sidecar)
    variants = refine.collect_surface_variants(chapters, sidecars, surface)
    if not variants:
        console.print(f"[yellow]全書未找到「{surface}」的錯切出現。[/]")
        return

    manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
    with store.lock():
        try:
            manual = ledger.load_manual_dicts(manual_path)
        except ValueError as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(1) from None
        by_key = {
            (tuple(item["tokens"]), item.get("surface_offset", 0)): item
            for item in (manual["ner"] or [])
        }
        written: list[dict] = []
        unchanged = 0
        conflicts = 0
        csv_rows: list[dict] = []
        for variant in variants:
            tokens = variant["tokens"]
            tags = refine.bmeso_tags_for_surface(label, len(tokens))
            key = (tuple(tokens), variant.get("surface_offset", 0))
            prior = by_key.get(key)
            if prior is not None:
                if tuple(prior.get("tags") or []) == tuple(tags):
                    # 同條目（同 tokens + 同 surface_offset + 同 tags）：合併
                    # occurrences（reviewed SSOT 不變；新文字出現的錯切位置補進
                    # 清單，apply-nlp 全標）。
                    merged = _merge_occurrence_lists(
                        prior.get("occurrences") or [], variant["occurrences"]
                    )
                    if merged != (prior.get("occurrences") or []):
                        prior["occurrences"] = merged
                    # 既有無 offset 完整項（join==source）遇 offset=0 partial
                    # 同鍵碰撞（錯切段 surface 恰從窗口首 token 開頭）→ 升級補
                    # surface_offset，partial 才正確 render-only（不進 dict_tags、
                    # 渲染走 source.find）。不升級則 partial 進 dict_tags 且渲染
                    # join!=source 跳過（2026-08-16 復審發現）。
                    if variant.get("is_partial") and "surface_offset" not in prior:
                        prior["surface_offset"] = variant["surface_offset"]
                    # P1-1：merge 路徑同步 extra——None=不修改既有條目；
                    # ""=明確清空；其餘=更新為新值。CSV 必須與 dict 最終狀態一致。
                    if extra is not None:
                        prior["extra"] = extra
                    unchanged += 1
                    final_extra = extra if extra is not None else (prior.get("extra") or "")
                else:
                    conflicts += 1  # manual-over-generated：保留既有（人工白名單為最高權威）
                    final_extra = prior.get("extra") or ""
                for occ in variant["occurrences"]:
                    csv_rows.append(
                        {
                            "chapter": occ["chapter"],
                            "segment": occ["segment"],
                            "occurrence": occ["occurrence"],
                            "surface": surface,
                            "label": label,
                            "reviewed": True,
                            "extra": final_extra,
                        }
                    )
                continue
            entry = {
                "tokens": tokens,
                "tags": tags,
                "surface": surface,
                "label": label,
                "occurrences": variant["occurrences"],
                # extra 為 None 時寫 ""（保持 entry shape 穩定，渲染端
                # entry.get("extra") or "" 不受影響）。
                "extra": extra if extra is not None else "",
            }
            # partial 型態（段級 join != source 錯切段，如エピローグ標題缺
            # 結尾 【】）→ 帶 surface_offset = render-only entry（不進 HanLP
            # dict_tags，apply-nlp 直接對 source 找 occurrence 渲染）。
            # 判準是段級 join 錯切（variant["is_partial"]）、不是 surface_offset
            # > 0——型態 3「……羽根田」（join==source 但 offset=2）不帶 →
            # 既有 dict_tags 行為（flow-diagrams D2）；offset=0 的真 partial
            # （錯切段 surface 恰從窗口首 token 開頭）也帶 → 正確 render-only。
            if variant.get("is_partial"):
                entry["surface_offset"] = variant["surface_offset"]
            manual["ner"] = list(manual["ner"] or []) + [entry]
            by_key[key] = entry
            written.append(entry)
            for occ in variant["occurrences"]:
                csv_rows.append(
                    {
                        "chapter": occ["chapter"],
                        "segment": occ["segment"],
                        "occurrence": occ["occurrence"],
                        "surface": surface,
                        "label": label,
                        "reviewed": True,
                        "extra": entry["extra"],
                    }
                )
        ledger.write_manual_dicts(manual_path, manual)
        # 08-18-csv-glossary-ner：csv 是 reviewed SSOT（glossary 管線讀取源）。
        # 寫入前合併既有行——只取代當前 surface 的行（全書掃描重建），保留
        # 其他 surface 的行（多面修正不互相覆寫；否則 fix B 會清掉 A 的
        # reviewed 行，lexicon --side reviewed / extractor 丟失 A）。
        csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
        ledger.write_ner_candidates_csv(
            csv_path,
            ledger.merge_ner_candidates_rows(
                ledger.read_ner_candidates_csv(csv_path),
                csv_rows,
                drop_surfaces={surface},
            ),
        )
    for entry in written:
        line = Text()
        line.append("  [ner] ", style="bold")
        line.append(" / ".join(entry["tokens"]))
        line.append(" → " + " ".join(entry["tags"]))
        console.print(line)
    console.print(
        f"[bold green]fix-nlp 完成[/]：寫入 {len(written)} 條錯切型態"
        f"（unchanged {unchanged}、conflict 保留 {conflicts}）。"
    )
    line = Text()
    line.append("手動白名單：")
    line.append(manual_path, style="bold")
    console.print(line)
    console.print("重跑 prepare-nlp --apply 注入 sidecar，再跑 apply-nlp 渲染 source_annotated。")


def _lexicon_impl(book: str, *, side: str, kind: str) -> None:
    """lexicon 命令實作：聚合全書 lexical_evidence 四組，輸出指定側（純唯讀）。

    reviewed 判定 = ``ner_candidates.csv`` reviewed=true 行 surface 集合
    （08-18-csv-glossary-ner：csv 為 glossary 管線 reviewed SSOT，机制 B
    直取，不经 lexical_evidence 候选池；consumer 讀取時比對，不寫回
    nlp.json）。``--side new`` 另寫 ``ner_candidates.csv``（reviewed=false
    行，D7 欄位）供主上 review 校正（承接 fix-nlp ``--list-new`` 職責，
    主上裁示 C，2026-08-17）。

    book 參數契約 = 源檔路徑（與 fix-nlp / prepare-nlp 相同，spec「書參數
    契約非資料夾」）：吃 ``*.epub`` 等原始書檔，``_runstore_for`` 從 epub
    title 推 state 目錄——唯讀診斷命令吃源文件。
    """
    from .nlp import ledger, refine

    side_norm = side.strip().lower()
    kind_norm = kind.strip().lower()
    try:
        if side_norm not in ("new", "reviewed"):
            raise ValueError("--side 須為 new 或 reviewed")
        if kind_norm not in ("nouns", "entities", "all"):
            raise ValueError("--kind 須為 nouns / entities / all")
        config = _load_config()
        # 源檔路徑契約：book = 原始書檔（與 fix-nlp / prepare-nlp 相同，
        # ``_runstore_for`` 從 epub title 推 state 目錄）。
        store = _runstore_for(config, book)
        if store is None or not store.exists():
            console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
            raise typer.Exit(1)
        manual_path = os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE)
        try:
            # manual dict 仍保留（apply-nlp / HanLP dict_tags 路徑用）；本管線
            # 不再依賴它驅動 reviewed 拆分，但保留讀取作為畸形檔 fail-fast 驗證
            # 副作用（08-18-csv-glossary-ner：csv 才是 reviewed SSOT）。
            ledger.load_manual_dicts(manual_path)
        except ValueError as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(1) from None
        manifest = store.load_manifest()
        chapters: list = []
        sidecars: list[dict] = []
        lexical_list: list[dict] = []
        for item in manifest.get("chapters", []):
            ci = int(item["index"])
            try:
                chapters.append(store.load_chapter(ci))
            except (OSError, ValueError, KeyError, TypeError):
                continue
            sidecar = store.load_nlp_chapter(ci)
            if sidecar is None:
                continue
            sidecars.append(sidecar)
            lexical_list.append(sidecar.get("lexical_evidence") or {})
        csv_path = os.path.join(store.run_dir, "ner_candidates.csv")
        groups = ledger.aggregate_lexical_evidence(
            lexical_list,
            ledger.reviewed_surfaces_from_csv(
                ledger.read_ner_candidates_csv(csv_path),
                scope="all",
            ),
        )
    except (IngestError, ImportError, OSError, ValueError) as error:
        # P2-2：動態值（error 內含 user 輸入的 side/kind）可能含 Rich markup，
        # 用 Text() 關閉解讀，防終端輸出偽造。
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None

    side_key = "reviewed" if side_norm == "reviewed" else "noreview"
    entity_items = {e["surface"]: e for e in groups[f"entities_{side_key}"]}
    noun_items = {n["surface"]: n for n in groups[f"nouns_{side_key}"]}
    if kind_norm == "entities":
        noun_items = {}
    elif kind_norm == "nouns":
        entity_items = {}
    surfaces = sorted(set(entity_items) | set(noun_items))

    rows: list[dict] = []
    if side_norm == "new":
        for surface in surfaces:
            label = ""
            ent = entity_items.get(surface)
            if ent is not None and isinstance(ent.get("label"), str):
                label = ent["label"]
            for variant in refine.collect_surface_variants(chapters, sidecars, surface):
                for occ in variant["occurrences"]:
                    rows.append(
                        {
                            "chapter": occ["chapter"],
                            "segment": occ["segment"],
                            "occurrence": occ["occurrence"],
                            "surface": surface,
                            "label": label,
                            "reviewed": False,
                        }
                    )
        # 08-18-csv-glossary-ner：csv 是 reviewed SSOT（glossary 管線讀取源）。
        # --side new 只寫 noreview 行，寫入前合併既有 reviewed 行（保留，
        # 只加新 noreview 行）——否則整檔覆寫把已 fix 的 reviewed 行清掉，
        # 後續 --side reviewed / extractor 丟失 reviewed surface。
        ledger.write_ner_candidates_csv(
            os.path.join(store.run_dir, "ner_candidates.csv"),
            ledger.merge_ner_candidates_rows(
                ledger.read_ner_candidates_csv(os.path.join(store.run_dir, "ner_candidates.csv")),
                rows,
                keep_existing_reviewed=True,
            ),
        )

    if side_norm == "new":
        if not rows:
            console.print("[bold green]沒有 new 待辦（entities/nouns 皆已 review 或無標注）。[/]")
            return
    elif not surfaces:
        console.print("[bold yellow]沒有 reviewed surface（manual dict ner 無條目或無命中）。[/]")
        return
    header = "new 待辦" if side_norm == "new" else "reviewed"
    summary = f"[bold]entities/nouns {header}：{len(surfaces)} 個 surface"
    if side_norm == "new":
        summary += f"，{len(rows)} 個錯切出現"
    console.print(summary + "[/]")
    for surface in surfaces:
        line = Text()
        line.append("  [entity] " if surface in entity_items else "  [noun] ", style="bold")
        line.append(surface)
        label = entity_items.get(surface, {}).get("label", "")
        if label:
            line.append(f" / {label}")
        console.print(line)
    if side_norm == "new":
        line = Text()
        line.append("待辦清單：")
        line.append(os.path.join(store.run_dir, "ner_candidates.csv"), style="bold")
        console.print(line)
        console.print(
            "用 fix-nlp --idx ... --to <surface> --tag <label> 修正後重跑 lexicon --side new 驗證。"
        )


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


@app.command(rich_help_panel="主要流程")
def understand(
    input: str = typer.Argument(
        ...,
        help="待处理书籍（与 translate / prepare 相同的源文件）",
    ),
    chapters: str | None = typer.Option(
        None,
        "--chapters",
        help="逗号分隔章号（如 2,3,6,11,12）；不指定 = 全书",
    ),
) -> None:
    """独立可续跑的全书理解：逐章证据 + 圣经归并 + 全书概览。

    默认对 empty_confirmed 章重试（主上定案，无 --force 参数）。
    跑完整 build()（含 migrate/finalize/glossary 同步），非半截。
    """
    _understand_impl(input, chapters)


def _understand_impl(input_path: str, chapters: str | None) -> None:
    """执行 understand 命令：解析章号 → 调 Orchestrator.run_understanding。"""
    from .pipeline.orchestrator import Orchestrator

    try:
        _require_input_file(input_path)
        config = _load_config()
        orch = Orchestrator(config)
        # 解析 --chapters（逗号分隔章号）
        chapter_indices: list[int] | None = None
        if chapters:
            chapter_indices = [int(x.strip()) for x in chapters.split(",") if x.strip()]
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as prog:
            task = prog.add_task("全书理解中…", total=None)

            def cb(done: int, total: int, label: str) -> None:
                nonlocal task
                if total > 0:
                    prog.update(task, completed=done, total=total, description=label)
                    return
                prog.remove_task(task)
                task = prog.add_task(label, total=None)

            store = orch.run_understanding(input_path, chapters=chapter_indices, progress=cb)
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    analysis = store.load_analysis() or {}
    manifest = store.load_manifest()
    chapters_list = manifest.get("chapters", [])
    console.print(
        f"[bold green]全书理解完成[/]：{len(chapters_list)} 章，"
        f"全书概览{' 已生成' if analysis.get('book_synopsis') else ' 未生成'}。"
    )
    console.print(f"状态目录：[bold]{store.run_dir}[/]")
    _print_usage({"usage": store.load_usage() or {}})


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
    apply: bool = typer.Option(
        False,
        "--apply",
        help="A2 增量重标：只重标 manual dict surface 命中章节 + 套用 dict_tags（不跑 LLM refine）",
    ),
) -> None:
    """HanLP 标注源文后，用 LLM 全书修正 POS 标注（写 corrections.json；sidecar 只读，不覆写）。

    ``--apply``（A2）为增量重标模式：只重标 manual dict 的 surface 在原始
    正文 grep 命中的章节（未命中跳过），套用 dict_tags；不跑 LLM refine。
    """
    _prepare_nlp_impl(input, confidence, force=force, apply=apply)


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
    from .llm.factory import build_client
    from .pipeline.preparation import PreparationService
    from .pipeline.review_workflow import ReviewService
    from .pipeline.runtime import PipelineRuntime

    _require_input_file(input)
    config = _load_config()
    runtime = PipelineRuntime(config, client=build_client(config))
    preparation = PreparationService(runtime)
    service = ReviewService(runtime)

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
            with store.lock():
                preparation.activate(store)
                outcome = service.run_session(
                    store,
                    service.session_terms(store),
                    chapter=chapter,
                    progress=cb,
                )
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    review_result = outcome.result
    summary = review_result["summary"]
    scope = f"第 {chapter} 章 " if chapter is not None else ""
    console.print(
        f"[bold green]{scope}Agent 审校完成[/]：{review_result['termination']}，"
        f"仍有 {summary['issue_count']} 项问题，"
        f"生成 {summary['change_count']} 项修改建议。"
    )
    console.print("审校结果为只读建议，正式章节译文未修改。")
    console.print(f"审校目录：{outcome.run_dir}")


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
    book: str = typer.Argument(
        ...,
        help="待处理书籍（与 translate / prepare 相同的源文件，如 *.epub）",
    ),
    idx: str | None = typer.Option(
        None,
        "--idx",
        help="錨定位：<章>/<段>/<token>（0 起，三通道共用，如 4/199/12）",
    ),
    to: str = typer.Option(
        "",
        "--to",
        help="NER 通道：期望實體 surface（grep 錨，掃全書所有錯切型態；搭配 --tag）",
    ),
    tag: str = typer.Option(
        "",
        "--tag",
        help="NER 通道：完整自由 label（如 PERSON:FEMALE / BODY）；pos 通道：POS tag",
    ),
    tok: str | None = typer.Option(
        None,
        "--tok",
        help="tok 通道（zh/en；ja 已移除）：錯切 N-gram（搭配 --split，如 --tok 羽根田ゼミ --split 羽根田,ゼミ）",
    ),
    split: str | None = typer.Option(
        None,
        "--split",
        help="tok 通道：期望切分（逗號分隔，如 --split 羽根田,ゼミ）",
    ),
    pos: str | None = typer.Option(
        None,
        "--pos",
        help="pos 通道（zh/en；ja 已移除）：要標注詞性的 token（搭配 --tag）",
    ),
    extra: str | None = typer.Option(
        None,
        "--extra",
        help="NER 补充注解（自由文本，如 'full name' / 'family name;link to ...'）；仅用于渲染，不进 HanLP dict_tags。None=不修改既有条目；''=明确清空既有 extra",
    ),
) -> None:
    """人工 NER/tok/pos 修正：--idx 定位 + --to/--tag 掃描，寫三通道白名單 nlp_dict.manual.json（A2 重造）。

    ner 通道寫入即 reviewed（reviewed SSOT = manual dict occurrences）；
    寫入後重跑 prepare-nlp --apply 注入 sidecar，再跑 apply-nlp 渲染 source_annotated。
    未審核待辦檢視改走 lexicon --side new（主上裁示 C，2026-08-17）。

    ``--extra`` 語意：不指定（None）= 不修改既有條目的 extra；``--extra ""``
    = 明確清空既有 extra；``--extra X`` = 更新為 X（含 merge 路徑的既有條目）。
    """
    _fix_nlp_impl(
        book,
        idx=idx,
        to=to,
        tag=tag,
        tok=tok,
        split=split,
        pos=pos,
        extra=extra,
    )


@app.command(rich_help_panel="NLP 標注")
def lexicon(
    book: str = typer.Argument(
        ...,
        help="待处理书籍（与 translate / prepare 相同的源文件，如 *.epub）",
    ),
    side: str = typer.Option(
        ...,
        "--side",
        help="輸出側：new（未審核待辦）/ reviewed（已審核；manual dict surface 命中）",
    ),
    kind: str = typer.Option(
        "all",
        "--kind",
        help="詞彙種類：nouns / entities / all（缺省 all）",
    ),
) -> None:
    """列全書 lexical_evidence 四組（entities/nouns × new/reviewed），純唯讀。

    reviewed 判定 = manual dict ner 條目的 surface 集合（reviewed SSOT =
    manual dict occurrences，consumer 讀取時比對，不寫回 nlp.json）。
    ``--side new`` 另寫 ner_candidates.csv（reviewed=false 行，D7 欄位）
    承接 fix-nlp --list-new 職責（主上裁示 C，2026-08-17）。
    """
    _lexicon_impl(book, side=side, kind=kind)


@app.command(rich_help_panel="NLP 標注")
def apply_nlp(
    book: str = typer.Argument(
        ...,
        help="待处理书籍（与 translate / prepare 相同的源文件，如 *.epub）",
    ),
    chapter: int | None = typer.Option(
        None,
        "--chapter",
        min=0,
        help="僅渲染指定章節（缺省全書）",
    ),
) -> None:
    """REVIEWED NER → chapter.json source_annotated（source 直接 string replace 渲染）。

    讀 manual dict ner 條目（surface/label/occurrences = reviewed SSOT，
    主上裁示 A）；tokens-join length 定位（D2）；渲染為
    ``<X-NER type=... attr=...>surface</X-NER>``（F1 新格式，attr 缺省省略）；
    abs_off 降序逆向組裝（D5）。

    **全面重写**：每次執行從原始 source 全量重建 source_annotated——有命中
    的段渲染新格式，其餘所有段清空 source_annotated（主上刪除 NER 後舊標籤
    消失，translator 回退原始 source）。**不覆寫 source**。
    """
    _apply_nlp_impl(book, chapter=chapter)


def _apply_nlp_impl(book: str, *, chapter: int | None = None) -> None:
    """source string replace 渲染（主上裁示 2026-08-16；D1/D2/D3/D5）。

    book 參數契約 = 源檔路徑（2026-08-17 主上指令：全 repo 統一 book 參數
    契約——主上工作流必然用 epub 檔名）：吃原始書檔（``*.epub``），
    ``_runstore_for`` 推 state 目錄（與 lexicon/fix-nlp 共用）。
    渲染核心委託 ``nlp.apply.apply_manual_ner``（與 glossary review loop
    共用 SSOT，2026-09-02 check：禁止複製渲染迴圈）。
    """
    from .nlp.apply import apply_manual_ner, load_manual_ner_entries

    try:
        config = _load_config()
        store = _runstore_for(config, book)
        if store is None or not store.exists():
            console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
            raise typer.Exit(1)
        manifest = store.load_manifest()
        indices = [item["index"] for item in manifest.get("chapters", [])]
        if chapter is not None and chapter not in indices:
            available = sorted(index for index in indices if isinstance(index, int))
            valid_range = f"0–{available[-1]}" if available else "無章節"
            raise ValueError(f"章节编号 {chapter} 不存在；可用範圍：{valid_range}")
        try:
            entries = load_manual_ner_entries(store.run_dir)
        except ValueError as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(1) from None
    except (IngestError, ImportError, OSError, ValueError) as error:
        # P2-2：動態值（error 內含 book 名/chapter）可能含 Rich markup，
        # 用 Text() 關閉解讀，防終端輸出偽造。
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None

    if not entries:
        # 全面重写：manual dict 無 NER 條目時，所有段 source_annotated 仍須清空
        # （主上移除全部 NER 後舊標籤必須消失，source_annotated = manual dict 的精確投影）。
        console.print(
            "manual dict 無 reviewed NER 條目（先 fix-nlp --idx --to --tag）——將清空所有 source_annotated。"
        )
    targets = [chapter] if chapter is not None else None
    try:
        total_segments = apply_manual_ner(store, entries, targets=targets)
    except ValueError as error:
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None
    console.print(
        f"[bold green]apply-nlp 完成[/]：渲染 {total_segments} 段"
        f"（chapter.json segments[].source_annotated；source 未被覆寫）。"
    )
    if chapter is not None:
        console.print("（--chapter 單章渲染；重跑 apply-nlp 全書以涵蓋其餘章節）")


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
    full: bool = typer.Option(
        False,
        "--full",
        help="强制全章重润（忽略段级 polished 旗标，对全部段送 LLM）",
    ),
):
    """章节级润色（唯一写回正文的阶段）；只改写指定章译文，不改变段数/index/anchor/source。

    polish/expand/drill 均为等长契约；expand 段内多段以换行分隔（成稿渲染为段内换行）。
    每次运行前后把整章快照写入 polishes/ 目录，before 快照即回滚源。
    """
    from .llm.factory import build_client
    from .pipeline.polish import PolishService
    from .pipeline.runtime import PipelineRuntime

    _require_input_file(input)
    config = _load_config()
    runtime = PipelineRuntime(config, client=build_client(config))
    service = PolishService(runtime)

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
            result = service.run(input, chapter=chapter, mode=mode, full=full, progress=cb)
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


# ── nlp-util 共用（2026-08-17：--grep / --pos 通用顯示器）─────────────────────


def _nlp_pad_display(text: str, width: int) -> str:
    """以顯示寬度補齊空白（EAW 感知；``str.ljust`` 對日文寬字元會錯位）。

    tok 日文寬字元占 2 格、pos 英文窄字元占 1 格（unicodedata
    east_asian_width，經 rich ``cell_len``）。
    """
    return text + " " * max(width - cell_len(text), 0)


def _nlp_segment_search_text(seg: dict) -> str | None:
    """回傳段級檢索空間：``"".join(seg["sentences"])``（sentence == source 保真）。

    缺 sentences 的舊 sidecar（EOS 從未啟用 / 舊切句版）→ 回退 tok 串接
    （真書實錘 join(tok) == join(sentences) == source）；兩者皆無 → None（跳過）。
    """
    sentences = seg.get("sentences")
    if isinstance(sentences, list):
        return "".join(str(s) for s in sentences)
    tok = seg.get("tok")
    if isinstance(tok, list):
        return "".join(str(t) for t in tok)
    return None


def _nlp_tok_offsets(tok: list[str]) -> list[tuple[int, int]]:
    """tok 串接偏移表：tok[i] 佔 ``[start, end)``；空字串 tok 佔 0 偏移 ``[k, k)``。"""
    offsets: list[tuple[int, int]] = []
    pos = 0
    for t in tok:
        offsets.append((pos, pos + len(t)))
        pos += len(t)
    return offsets


def _nlp_find_ranges(text: str, pattern: str) -> list[tuple[int, int]]:
    """找 pattern 在 text 中的所有（重疊）出現範圍 ``[start, end)``。"""
    ranges: list[tuple[int, int]] = []
    start = 0
    while True:
        idx = text.find(pattern, start)
        if idx < 0:
            break
        ranges.append((idx, idx + len(pattern)))
        start = idx + 1  # 重疊偵測（空 pattern 已於命令層拒絕）
    return ranges


def _nlp_ranges_to_tok_indices(
    ranges: list[tuple[int, int]], offsets: list[tuple[int, int]]
) -> set[int]:
    """命中字元範圍 → 覆蓋的 tok index 集合（跨 tok 邊界命中 → 每個命中 tok 都算）。

    空字串 tok（``[k, k)``）不與非空命中範圍交疊 → 永不命中（佔 0 偏移，
    真書 ch5 seg 6 實錘有 16 個空 tok）。
    """
    hits: set[int] = set()
    walk = 0
    for rstart, rend in ranges:
        while walk < len(offsets) and offsets[walk][1] <= rstart:
            walk += 1
        j = walk
        while j < len(offsets) and offsets[j][0] < rend:
            hits.add(j)
            j += 1
    return hits


def _nlp_get_cached_translation(
    store: RunStore, ch_num: int, seg_idx: int, cache: dict[int, dict[int, str] | None]
) -> str | None:
    """取某段譯文（讀章檔建 index→target 映射並快取；缺章檔/JSON 畸形/段缺失/空 target 回 None）。

    同章多命中段共用一次章檔讀取（O(chapters) 次 I/O，非 O(hits)）；
    章檔缺失為常態（未翻譯），靜默跳過不報錯。
    """
    if ch_num not in cache:
        try:
            chapter = store.load_chapter(ch_num)
            cache[ch_num] = {
                seg.index: seg.target
                for seg in chapter.segments
                if isinstance(seg.target, str) and seg.target.strip()
            }
        except (OSError, ValueError):
            cache[ch_num] = None
    mapping = cache[ch_num]
    if mapping is None:
        return None
    target = mapping.get(seg_idx)
    if isinstance(target, str) and target.strip():
        return target
    return None


def _nlp_print_hit_segment(
    ch: str, seg: dict, hit_toks: set[int], before: int, after: int, translation: str | None = None
) -> bool:
    """對齊顯示一個命中段（段標頭 + tok 行 + pos 行 + 譯文行）；回傳是否印出。

    窗口 = 首命中前 ``before`` + 末命中後 ``after``（token 單位、限同段、
    clamp 到段邊界）；多命中同段顯示一次（窗口 = 並集）。命中 tok Rich
    反白（bold + yellow，P2-9 ``Text()`` 關閉 markup 解讀）；對齊 = EAW
    感知 padding（pos 行右對齊欄寬）。tok 空 → 不印（回 False）。
    """
    tok = [str(t) for t in (seg.get("tok") or [])]
    if not tok or not hit_toks:
        return False
    pos = seg.get("pos") or []
    first = min(hit_toks)
    last = max(hit_toks)
    lo = max(0, first - before)
    hi = min(len(tok) - 1, last + after)
    console.print(Text(f"[{ch}.nlp.json:{seg.get('index', '?')}]", style="bold"))
    tok_line = Text()
    pos_line = Text()
    for i in range(lo, hi + 1):
        col_width = cell_len(f"({i}) {tok[i]}")
        label = f"({i}) "
        tok_line.append(label)
        tok_line.append(tok[i], style="bold yellow" if i in hit_toks else None)
        tok_line.append(_nlp_pad_display("", col_width - cell_len(label) - cell_len(tok[i])))
        tok_line.append("  ")
        pos_value = str(pos[i]) if i < len(pos) else ""
        pos_line.append(_nlp_pad_display("", col_width - cell_len(pos_value)))
        pos_line.append(pos_value)
        pos_line.append("  ")
    console.print(tok_line)
    if pos:
        console.print(pos_line)
    if translation:
        console.print(Text(f"  → 譯文：{translation}"))
    console.print()
    return True


@app.command(rich_help_panel="NLP 標注")
def nlp_util(
    input: str = typer.Argument(..., help="已建立翻譯狀態的源文件"),
    grep: str | None = typer.Option(
        None, "--grep", help="檢索原文子字串（可跨 tok 邊界；與 --pos 互斥）"
    ),
    before: int = typer.Option(
        2, "--before", min=0, help="命中點前 N 個 tok（限同 segment，缺省 2）"
    ),
    after: int = typer.Option(
        2, "--after", min=0, help="命中點後 M 個 tok（限同 segment，缺省 2）"
    ),
    chapter: int | None = typer.Option(
        None, "--chapter", min=0, help="只掃指定章（0 起，缺省全書）"
    ),
    pos: list[str] = typer.Option(
        [],
        "--pos",
        help="篩選 POS tag（可重複 = OR、case-insensitive、任意 tag；與 --grep 互斥）",
    ),
    skip_reviewed: bool = typer.Option(
        False,
        "--skip-reviewed",
        help="（--grep 專用）跳過已審核段（命中段 (chapter, segment) ∈ manual dict ner occurrences）",
    ),
) -> None:
    """全文檢索 / POS 篩選 NLP 標注（純唯讀，不寫任何檔案）。

    ``--grep``：原文子字串檢索（檢索空間 = ``"".join(sentences)`` == source
    保真，舊切句版 sidecar 兼容；命中可跨 tok 邊界）；``--pos``：POS tag
    篩選（可重複 = OR、case-insensitive、任意 tag）。命中段多行對齊顯示
    （tok/pos 垂直對齊、EAW 感知、命中反白），含命中點前後上下文。
    兩者互斥；無任何條件 → 報錯退出。

    ``--skip-reviewed``（2026-08-17 主上定案 A，grep↔fix-nlp 閉環）：
    grep 找錯切 → fix-nlp 修（寫 manual dict ner 條目含 occurrences）→
    下次 grep --skip-reviewed 不再顯示已修段。reviewed SSOT = manual dict
    occurrences（fix-nlp 寫入即 reviewed），不寫回 nlp.json；無 manual
    dict → 全部顯示。
    """
    import glob as _glob
    import json as _json

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚無進度。先運行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    if grep is not None and pos:
        console.print(Text("错误：--grep 與 --pos 互斥，不可同時指定", style="red"))
        raise typer.Exit(2)
    if skip_reviewed and pos:
        console.print(
            Text("错误：--skip-reviewed 僅適用於 --grep（不可與 --pos 並用）", style="red")
        )
        raise typer.Exit(2)
    if grep is not None and grep == "":
        console.print(Text("错误：--grep 不可為空字串", style="red"))
        raise typer.Exit(2)
    if any(tag == "" for tag in pos):
        console.print(Text("错误：--pos 不可為空值", style="red"))
        raise typer.Exit(2)
    if grep is None and not pos:
        console.print("[yellow]未指定篩選條件；使用 --grep <子字串> 或 --pos <tag>。[/]")
        raise typer.Exit(1)
    sidecars = sorted(_glob.glob(os.path.join(store.nlp_dir, "ch*.nlp.json")))
    if not sidecars:
        console.print("[yellow]無 NLP sidecar。先運行 prepare --nlp。[/]")
        raise typer.Exit(1)
    # reviewed 集合（命令級建一次）：命中段 (chapter, segment) ∈ manual dict
    # ner occurrences → 已審核。缺檔 → load_manual_dicts 回空（全部顯示）；
    # 畸形 JSON → ledger fail-fast（主上人工續修入口，不靜默吞）。
    reviewed: set[tuple[int, int]] = set()
    if skip_reviewed:
        from .nlp import ledger

        try:
            manual = ledger.load_manual_dicts(os.path.join(store.run_dir, ledger.MANUAL_DICT_FILE))
        except ValueError as error:
            console.print(Text(f"错误：無法讀取手動白名單：{error}", style="red"))
            raise typer.Exit(1) from None
        for entry in manual["ner"]:
            for occurrence in entry.get("occurrences") or []:
                if (
                    isinstance(occurrence, dict)
                    and isinstance(occurrence.get("chapter"), int)
                    and isinstance(occurrence.get("segment"), int)
                ):
                    reviewed.add((occurrence["chapter"], occurrence["segment"]))
    pos_tags = {tag.lower() for tag in pos}
    hit_segments = 0
    translation_cache: dict[int, dict[int, str] | None] = {}
    for path in sidecars:
        ch = os.path.basename(path).partition(".nlp.json")[0]
        with open(path, encoding="utf-8") as f:
            data = _json.load(f)
        if chapter is not None and data.get("chapter") != chapter:
            continue
        for seg in data.get("segments", []):
            if not isinstance(seg, dict):
                continue
            if skip_reviewed and (data.get("chapter"), seg.get("index")) in reviewed:
                continue
            if grep is not None:
                search_text = _nlp_segment_search_text(seg)
                if search_text is None:
                    continue
                ranges = _nlp_find_ranges(search_text, grep)
                if not ranges:
                    continue
                tok = [str(t) for t in (seg.get("tok") or [])]
                hit_toks = _nlp_ranges_to_tok_indices(ranges, _nlp_tok_offsets(tok))
                if not hit_toks:
                    continue
            else:
                pos_list = seg.get("pos") or []
                hit_toks = {i for i, tag in enumerate(pos_list) if str(tag).lower() in pos_tags}
                if not hit_toks:
                    continue
            ch_num = data.get("chapter")
            seg_index = seg.get("index")
            translation = (
                _nlp_get_cached_translation(store, ch_num, seg_index, translation_cache)
                if isinstance(ch_num, int) and isinstance(seg_index, int)
                else None
            )
            if _nlp_print_hit_segment(ch, seg, hit_toks, before, after, translation):
                hit_segments += 1
    if hit_segments == 0:
        console.print("[yellow]無命中。[/]")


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
    flags = [
        flag
        for flag, _name in ((female, "--female"), (male, "--male"), (unknown, "--unknown"))
        if flag
    ]
    if len(flags) > 1:
        console.print(
            Text("错误：--female / --male / --unknown 三者互斥，不可同时使用", style="red")
        )
        raise typer.Exit(2)
    if flags:
        if field is not None or value is not None:
            console.print(Text("错误：gender 快捷 flag 不可与 --field / --value 并存", style="red"))
            raise typer.Exit(2)
        field, value = "gender", ("女" if female else "男" if male else "未知")
    elif field is None or value is None:
        console.print(
            Text(
                "错误：须给 --field + --value，或 gender 快捷 flag（--female/--male/--unknown）",
                style="red",
            )
        )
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


@glossary_app.command("export")
def glossary_export(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """导出术语候选 CSV（uniqued 工作清单，13 栏 + idx）。

    从 analysis/{character,term,canonical}.json + glossary.db 生成
    `glossary_candidates.csv`（13 栏 + idx 锚点列表），供人治术语闭环使用。
    """
    from .glossary.export import export_candidates

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"
    csv_path = export_candidates(store.run_dir, store.glossary_path, pair=pair)
    console.print(f"[green]已导出术语候选清单：{csv_path}[/]")


@nlp_app.command("grep")
def nlp_grep(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    term: str = typer.Argument(..., help="要搜索的术语（原文 surface）"),
    skip_reviewed: bool = typer.Option(
        True,
        "--skip-reviewed/--all",
        help="跳过已审核的 occurrence 位点（默认开启；--all 列全部）",
    ),
) -> None:
    """查看术语在全书章节中的出现位点（occurrence 级跳过已审）。

    纯只读预览；选号人审在 `nlp fix-all` 内完成（svn resolve 式 stdin 选号）。
    """
    from .nlp.grep import grep_term

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)

    occurrences = grep_term(term, store.run_dir, skip_reviewed=skip_reviewed)
    if not occurrences:
        console.print(f"「{term}」在源文中未找到出现。")
        raise typer.Exit(0)

    console.print(f"「{term}」共 {len(occurrences)} 处出现：")
    _print_occurrences(occurrences)


@nlp_app.command("fix-all")
def nlp_fix_all(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    term: str = typer.Argument(..., help="术语原文（source PK）"),
    type_: str = typer.Option("", "--type", help="术语类型（白名单 26 类）"),
    subtype: str = typer.Option("", "--subtype", help="受控子类型（自由字符串）"),
    note: str = typer.Option("", "--note", help="术语说明"),
    gender: str = typer.Option("", "--gender", help="性别：男/女/未知"),
    extra: str = typer.Option("", "--extra", help="补充注解（写入 <X-NER attr>，自由文本）"),
    alias_to: str = typer.Option("", "--alias-to", help="指向的 canonical 名"),
    label: str = typer.Option("", "--label", help="NER 标注 label（默认沿用术语 type）"),
    target: str = typer.Option("", "--target", help="译法（target 列，提供则覆盖 DB 原值）"),
    reading: str = typer.Option("", "--reading", help="读音（reading 列，提供则覆盖 DB 原值）"),
    aliases: str = typer.Option(
        "", "--aliases", help="别名（逗号/、| 分隔，提供则覆盖 DB 原 aliases）"
    ),
    status: str = typer.Option("", "--status", help="状态（status 列，提供则覆盖 DB 原值）"),
    provenance: str = typer.Option("human", "--provenance", help="来源标记（默认 human）"),
    to: str = typer.Option("", "--to", help="NER surface 覆盖（默认 = 术语原文）"),
    tag: str = typer.Option("", "--tag", help="NER 标签（label 优先，其次 tag，再否则术语 type）"),
    idx: str = typer.Option(
        "", "--idx", help="单锚点模式 <ch>/<seg>/<occ>（跳过 grep 直接标单处）"
    ),
    female: bool = typer.Option(False, "--female", help="性别快捷：女"),
    male: bool = typer.Option(False, "--male", help="性别快捷：男"),
    unknown_gender: bool = typer.Option(False, "--unknown", help="性别快捷：未知"),
    all_occurrences: bool = typer.Option(
        False,
        "--all",
        help="非交互批量：全選所有未審 occurrence（等價選號 a）",
    ),
    no_grep: bool = typer.Option(
        False,
        "--no-grep",
        help="跳过 occurrence 选号（只写术语字段，不标注源文）",
    ),
) -> None:
    """人治术语闭环（one command to rule them all）：grep 选号 → 写全链路。

    流程：`grep --skip-reviewed` 列 occurrence 位点 → stdin 选号
    （`1,2 3-5` / `a`=全选 / `r`=全拒）→ fix_all 闭环：
    validate_term_claim(manual) → upsert_term（target 查库直读，新词
    source_only）+ set_keep(1)（alias_to 时 canonical 条目同 keep=1）
    + upsert_canonical_alias（三闸）→ manual_dict ner 段（仅选集）
    → ner_candidates.csv reviewed 行 → apply-nlp 全量重写 source_annotated。
    """
    from .glossary.review_loop import fix_all
    from .glossary.store import GlossaryStore
    from .nlp.grep import grep_term, parse_selection

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)

    # 性别快捷标志 → gender 值（显式 --gender 提供时优先）
    if female and not gender:
        gender = "女"
    elif male and not gender:
        gender = "男"
    elif unknown_gender and not gender:
        gender = "未知"

    selected: list[dict] = []
    if idx:
        # 单锚点模式：解析 <ch>/<seg>/<occ>，跳过 grep 直接标单处（fix-nlp 风格）
        if all_occurrences:
            console.print("[red]错误：--idx 与 --all 互斥。[/]")
            raise typer.Exit(2)
        parts = idx.split("/")
        if len(parts) != 3:
            console.print(f"[red]错误：--idx 需为 <ch>/<seg>/<occ>，收到「{idx}」。[/]")
            raise typer.Exit(2)
        try:
            ch, seg, occ = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            console.print(f"[red]错误：--idx 需为整数 <ch>/<seg>/<occ>，收到「{idx}」。[/]")
            raise typer.Exit(2)
        # 存在性早退：--idx 锚点须在 NLP sidecar 实际存在（segment 索引 + occurrence 索引有效）
        if not _nlp_anchor_exists(store, ch, seg, occ, term):
            console.print(f"[red]错误：--idx 锚点 ch{ch}/seg{seg}/occ{occ} 在 NLP 侧不存在。[/]")
            raise typer.Exit(2)
        selected = [{"chapter": ch, "segment": seg, "occurrence": occ}]
        console.print(f"[green]--idx 单锚点：ch{ch}:seg{seg} occ{occ}。[/]")
    elif all_occurrences and no_grep:
        console.print("[red]错误：--all 与 --no-grep 互斥。[/]")
        raise typer.Exit(2)
    elif not no_grep:
        occurrences = grep_term(term, store.run_dir, skip_reviewed=True)
        if occurrences and all_occurrences:
            # 非交互批量：全選（prd「--yes --all 批量」）
            selected = [
                {
                    "chapter": occ.chapter,
                    "segment": occ.segment,
                    "occurrence": occ.occurrence,
                }
                for occ in occurrences
            ]
            console.print(f"[green]--all：全選 {len(selected)} 處未審出現。[/]")
        elif occurrences:
            console.print(f"「{term}」共 {len(occurrences)} 处出现（已审位点已跳过）：")
            _print_occurrences(occurrences)
            console.print("选号（如 1,2 3-5 / a=全选 / r=全拒；回车=全拒）：")
            raw = sys.stdin.readline().strip()
            chosen, accept_all, _reject_all = parse_selection(raw)
            if accept_all:
                chosen = set(range(1, len(occurrences) + 1))
            for sel_idx in sorted(chosen):
                if not 1 <= sel_idx <= len(occurrences):
                    console.print(f"[yellow]选号 {sel_idx} 超出范围，忽略。[/]")
                    continue
                occ = occurrences[sel_idx - 1]
                selected.append(
                    {
                        "chapter": occ.chapter,
                        "segment": occ.segment,
                        "occurrence": occ.occurrence,
                    }
                )
            if selected:
                console.print(f"[green]已选 {len(selected)} 处。[/]")
            else:
                console.print("[yellow]未选任何 occurrence（只写术语字段）。[/]")
        else:
            console.print(f"「{term}」在源文中未找到未审出现（先 fix 术语字段）。")

    pair = f"{config.source_lang}->{config.target_lang}"
    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        try:
            result = fix_all(
                gstore,
                term=term,
                type=type_,
                subtype=subtype,
                note=note,
                gender=gender,
                extra=extra,
                alias_to=alias_to,
                label=label,
                selected=selected,
                run_dir=store.run_dir,
                target=target,
                reading=reading,
                aliases=aliases,
                status=status,
                provenance=provenance,
                to=to,
                tag=tag,
            )
        except (OSError, ValueError) as error:
            console.print(Text(f"错误：{error}", style="red"))
            raise typer.Exit(2) from None
        console.print(
            f"[green]fix 完成[/]：{result.source} upsert={result.upsert_result} "
            f"keep_set={result.keep_set} canonical={result.canonical_updated} "
            f"occurrences={result.occurrences_written}"
        )
    finally:
        gstore.close()


def _nlp_anchor_exists(store, ch: int, seg: int, occ: int, term: str) -> bool:
    """校验 --idx 锚点在 NLP sidecar 实际存在（segment 索引 + occurrence 索引有效）。

    载入 `store.load_nlp_chapter(ch)`：sidecar 缺失 / segment 索引不存在 /
    段内 term 出现次数 < occ → 锚点不存在（早退，不写 term、不 keep=1）。
    """
    sidecar = store.load_nlp_chapter(ch)
    if sidecar is None:
        return False
    segs = {s.get("index"): s for s in (sidecar.get("segments") or [])}
    seg_data = segs.get(seg)
    if seg_data is None:
        return False
    source = "".join(seg_data.get("tok") or [])
    # 统计 term 在段内出现次数（1 起）；occ 须在 1..count 内。
    count = 0
    start = -1
    while True:
        start = source.find(term, start + 1)
        if start == -1:
            break
        count += 1
    return occ >= 1 and occ <= count


def _print_occurrences(occurrences: list) -> None:
    """列出 occurrence 位点（`[idx] ch:seg occ:N surface ...snippet...`）。"""
    for i, occ in enumerate(occurrences, 1):
        console.print(
            f"  [{i}] ch{occ.chapter}:seg{occ.segment} "
            f"occ{occ.occurrence} {occ.surface} "
            f"...{occ.snippet}..."
        )


@glossary_app.command("retire")
def glossary_retire(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """把 keep=0 的未审术语全部软删（status='retired'）。

    人治术语闭环最后一步：处理完所有 candidate term 后，
    把剩余未审条目标记停用。
    """
    from .glossary.review_loop import retire_unreviewed
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"
    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        count = retire_unreviewed(gstore)
        console.print(f"[green]已停用 {count} 条未审术语（status='retired'）。[/]")
    finally:
        gstore.close()


@glossary_app.command("mark-nonreviewed")
def glossary_mark_nonreviewed(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """人治术语闭环第一步：将所有术语置为未审（keep=0）。

    调用 `GlossaryStore.mark_all_nonreviewed`（store.py:936，`UPDATE keep=0`），
    返回被改行数；供 export 前重置所有条目为未审，便于逐条人审后 set_keep(1) 复活。
    """
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"
    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        count = gstore.mark_all_nonreviewed()
        console.print(f"[green]已将所有术语置为未审（keep=0）：{count} 条。[/]")
    finally:
        gstore.close()


def _parse_idx_list(idx: str) -> list[dict]:
    """解析候选 CSV 的 ``idx`` 栏位（``ch:seg:oc;ch:seg:oc``）→ occurrence 位点清单。

    每个位点 = ``{"chapter": ch, "segment": seg, "occurrence": oc}``；
    畸形片段（非 3 段 / 非整数）跳过，不炸。
    """
    out: list[dict] = []
    for part in idx.split(";"):
        part = part.strip()
        if not part:
            continue
        fields = part.split(":")
        if len(fields) != 3:
            continue
        try:
            ch, seg, oc = int(fields[0]), int(fields[1]), int(fields[2])
        except ValueError:
            continue
        out.append({"chapter": ch, "segment": seg, "occurrence": oc})
    return out


#: 候选 CSV 13 栏位（与 ``export.export_candidates`` 同序，供 import 写回一致）。
_CANDIDATE_FIELDNAMES = [
    "term",
    "target",
    "reading",
    "type",
    "subtype",
    "gender",
    "aliases",
    "note",
    "status",
    "extra",
    "alias_to",
    "keep",
    "idx",
]


def _import_candidates(rows: list[dict], run_dir: str, gstore) -> tuple[int, int]:
    """同书导入：逐行 upsert glossary.db（``validate_term_claim`` 不绕过）+ 按 idx 重套 NER。

    - 每行建 ``GlossaryTerm``（13 栏 → 字段映射，aliases 按 ``，、|`` 拆清单）
    - ``idx`` 非空 → 解析位点清单，经 ``_write_selected_occurrences`` 重套 NER
      （reentrant：重跑结果一致）
    回傳 ``(upserted, ner_applied)``。
    """
    from .glossary.review_loop import _apply_nlp_rerun, _write_selected_occurrences
    from .glossary.store import GlossaryTerm

    upserted = 0
    ner_applied = 0
    for row in rows:
        term = (row.get("term") or "").strip()
        if not term:
            continue
        aliases_str = row.get("aliases") or ""
        aliases = [a.strip() for a in re.split(r"[,、|]", aliases_str) if a.strip()]
        try:
            gt = GlossaryTerm(
                source=term,
                target=row.get("target") or "",
                reading=row.get("reading") or "",
                type=row.get("type") or "TERM",
                type_secondary=row.get("subtype") or "",
                gender=row.get("gender") or "",
                aliases=aliases,
                note=row.get("note") or "",
                status=row.get("status") or "ok",
                provenance="human",
            )
            validated = gstore.validate_term_claim(gt, writer="manual")
            result = gstore.upsert_term(validated)
            if result == "rejected":
                # pair 规则拒收（如 target 含 々/假名）：不写、不计数、不 set_keep
                console.print(f"[yellow]跳过被 pair 规则拒收的术语行 {term!r}[/]")
                continue
            gstore.set_keep(term, bool(int(row.get("keep") or 0)))
        except ValueError as error:
            # 批量导入：单行非法（如 target 含 々 被 pair 规则拒）不应中断整批
            console.print(f"[yellow]跳过无效术语行 {term!r}：{error}[/]")
            continue
        upserted += 1
        idx_str = (row.get("idx") or "").strip()
        if idx_str:
            selected = _parse_idx_list(idx_str)
            if selected:
                ner_applied += _write_selected_occurrences(
                    run_dir,
                    term,
                    selected,
                    label=row.get("type") or validated.type,
                    extra=row.get("extra") or "",
                    term_obj=validated,
                    alias_to=row.get("alias_to") or "",
                )
    # 重套 NER 后全量重渲染 source_annotated（与设计「重套 NER」一致，reentrant）
    if run_dir and ner_applied:
        _apply_nlp_rerun(run_dir)
    return upserted, ner_applied


def _merge_candidates_to_target(import_rows: list[dict], target_csv_path: str) -> int:
    """--to-candidate：合并进目标书候选清单（不写 db / 不标源文）。

    按 NFKC+casefold 归一 ``term`` 为 key：导入行覆盖既有行、新 term 追加；
    写回与 ``export.export_candidates`` 同序的 13 栏 CSV。回傳导入行数。
    """
    from .glossary.export import _normalize_key

    merged: dict[str, dict] = {}
    if os.path.isfile(target_csv_path):
        with open(target_csv_path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                merged[_normalize_key(row.get("term") or "")] = row
    for row in import_rows:
        merged[_normalize_key(row.get("term") or "")] = row
    with open(target_csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_CANDIDATE_FIELDNAMES)
        writer.writeheader()
        for row in merged.values():
            writer.writerow({col: (row.get(col) or "") for col in _CANDIDATE_FIELDNAMES})
    return len(import_rows)


@glossary_app.command("import")
def glossary_import(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    from_csv: str = typer.Option(
        "",
        "--from",
        help="要导入的候选 CSV 路径（默认 <run_dir>/glossary_candidates.csv）",
    ),
    to_candidate: bool = typer.Option(
        False,
        "--to-candidate",
        help="仅合并进目标书候选清单（不写 db / 不标源文）",
    ),
) -> None:
    """导入术语候选 CSV：同书默认 upsert db + 按 idx 重套 NER；--to-candidate 仅合并进目标书候选清单。

    同书导入（默认）：
    - 逐行 upsert glossary.db（``validate_term_claim(writer="manual")`` 不绕过）+ ``set_keep``
    - ``idx`` 非空时按 idx 重套 NER（``_write_selected_occurrences``，reentrant——重跑结果一致）

    --to-candidate：
    - 读目标书既有 ``glossary_candidates.csv``，按 NFKC+casefold 归一 term 合并
      （导入行覆盖既有行、新 term 追加），写回 13 栏 CSV
    - 不写 db、不碰 ``nlp_dict.manual.json`` / ``source_annotated`` / ``ner_candidates.csv``
    """
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"

    # 读取导入的候选 CSV（默认 <run_dir>/glossary_candidates.csv）
    import_path = from_csv or os.path.join(store.run_dir, "glossary_candidates.csv")
    if not os.path.isfile(import_path):
        console.print(f"[yellow]导入 CSV 不存在：{import_path}（先运行 glossary export）。[/]")
        raise typer.Exit(1)
    with open(import_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    if to_candidate:
        # 仅合并进目标书候选清单（不写 db / 不标源文）
        target_csv = os.path.join(store.run_dir, "glossary_candidates.csv")
        count = _merge_candidates_to_target(rows, target_csv)
        console.print(f"[green]已合并 {count} 行进目标书候选清单：{target_csv}（未写 db）。[/]")
        return

    # 同书导入：upsert db + 按 idx 重套 NER（reentrant）
    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        upserted, ner_applied = _import_candidates(rows, store.run_dir, gstore)
        console.print(f"[green]导入完成[/]：upsert {upserted} 条、重套 NER {ner_applied} 处。")
    except (OSError, ValueError) as error:
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None
    finally:
        gstore.close()


@app.command("glossary-set", rich_help_panel="术语库")
def glossary_set_target(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    source: str = typer.Argument(..., help="原文术语（不存在则新建）"),
    target: str = typer.Argument(..., help="要设定的台湾繁体中文译法；空串表示建 source_only 条目"),
) -> None:
    """手动直接设定术语 target（过语言对规则校验，失败报错不写）。

    空 target 建立 source_only 条目；非空 target 校验通过后写入（status=ok）。
    不调用 LLM。校验失败明确报错且不改动术语库。
    """
    from .glossary.store import GlossaryStore, GlossaryTerm

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"
    glossary = GlossaryStore(store.glossary_path, pair=pair)
    try:
        term = GlossaryTerm(
            source=source, target=target, status="source_only" if not target else "ok"
        )
        try:
            validated = glossary.validate_term_input(term, origin="manual")
        except ValueError as error:
            console.print(Text(f"错误：target 校验失败（{error}），未写入。", style="red"))
            raise typer.Exit(2) from None
        result = glossary.upsert_term(validated)
        if result == "rejected":
            console.print(Text(f"错误：target 违反语言对规则（{pair}），未写入。", style="red"))
            raise typer.Exit(2)
        console.print(f"已写入 {source} → {target or '（source_only）'}")
    finally:
        glossary.close()


def _term_chapter_context(store: Any, source: str, window: int = 80) -> str:
    """从 state 章节原文中摘取包含该术语的上下文窗口，供 glossary-refine 喂 prompt。

    找不到或读取失败则返回空串（不阻断 refine 主流程）。
    """
    try:
        chapters = store.load_chapters()
    except Exception:
        return ""
    for ch in chapters:
        full = " ".join(s.source for s in ch.text_segments)
        idx = full.find(source)
        if idx >= 0:
            start = max(0, idx - window)
            end = min(len(full), idx + len(source) + window)
            return full[start:end]
    return ""


@app.command("glossary-refine", rich_help_panel="术语库")
def glossary_refine_target(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    source: str = typer.Argument(..., help="要重译 target 的原文术语"),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="仅显示旧→新提案，不写入（默认行为）",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="将提案写入术语库（source_only 条目转 ok）",
    ),
) -> None:
    """用 LLM 重译单条术语的 target（重用 glossary refine prompt）。

    先读取条目与章节上下文，调用 LLM 给出新 target 提案，过语言对规则校验；
    --dry-run（默认）显示旧→新提案，--apply 才写入（source_only→ok）。
    """
    from .glossary.refiner import Refiner
    from .glossary.store import (
        GlossaryStore,
        GlossaryTerm,
        get_pair_rules,
        validate_target_for_pair,
    )

    if dry_run and apply:
        console.print(Text("错误：--dry-run 与 --apply 互斥。", style="red"))
        raise typer.Exit(2)
    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 translate 或 prepare。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"
    glossary = GlossaryStore(store.glossary_path, pair=pair)
    try:
        existing = glossary.get_term(source)
        if existing is None:
            console.print(Text(f"术语不存在：{source}", style="red"))
            raise typer.Exit(1)
        parts = [f"source: {existing.source}", f"target: {existing.target}"]
        if existing.reading:
            parts.append(f"reading: {existing.reading}")
        if existing.type:
            parts.append(f"type: {existing.type}")
        if existing.aliases:
            parts.append(f"aliases: {', '.join(existing.aliases)}")
        if existing.note:
            parts.append(f"note: {existing.note}")
        existing_text = "\n".join(parts)
        # 6a：从 state 章节原文摘取该术语的上下文句，喂给 refine prompt，
        # 让 LLM 重译时拿到发生语境（而非孤立词条）。
        ctx = _term_chapter_context(store, existing.source)
        if ctx:
            existing_text += "\n【原文上下文】" + ctx

        from .llm.factory import build_client

        client = build_client(config)
        client.set_event_sink(store.log_event)
        refiner = Refiner(client, config)
        suggestion = refiner.research(source, existing_text)
        if suggestion is None:
            console.print("[red]模型未能产出可用建议，请检查 LLM 配置后重试。[/]")
            raise typer.Exit(1)
        new_target = suggestion.target
        reason = validate_target_for_pair(new_target, get_pair_rules(pair))
        if reason is not None:
            console.print(
                Text(f"错误：提案 target 违反语言对规则（{reason}），未写入。", style="red")
            )
            raise typer.Exit(2)
        console.print(f"旧：{existing.source} → {existing.target or '（source_only）'}")
        console.print(f"新提案：{suggestion.source} → [bold]{new_target}[/]")
        if not apply:
            console.print("（dry-run：未写入；加 --apply 才写入）")
            return
        # 6b：写入前过完整字段校验（长度 / 控制字符 / 语言对规则），与
        # validate_term_input 共用入口，避免绕过写路径不变量。
        candidate = GlossaryTerm(
            source=existing.source,
            target=new_target,
            reading=suggestion.reading or existing.reading,
            type=existing.type,
            type_secondary=existing.type_secondary,
            gender=existing.gender,
            aliases=suggestion.aliases or existing.aliases,
            first_chapter=existing.first_chapter,
            note=suggestion.note or existing.note,
            status="ok",
            provenance="human",
            keep=existing.keep,
        )
        try:
            glossary.validate_term_input(candidate, origin="manual")
        except ValueError as error:
            console.print(Text(f"错误：提案 target 校验失败（{error}），未写入。", style="red"))
            raise typer.Exit(2) from None
        # 人工显式覆写（与 glossary set --field target 同语义）：resolve_term 直接
        # 覆写 target 并把 status 转正为 ok、provenance 标 human，不触发 conflict 保护。
        glossary.resolve_term(source, new_target)
        if suggestion.reading:
            glossary.set_term_field(source, "reading", suggestion.reading)
        console.print(f"[green]已写入[/]：{source} → {new_target}")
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


def _run_glossary_review(
    store: Any,
    run_dir: str,
    *,
    apply: bool,
    batch_size: int,
    keep_sources: set[str] | None = None,
    source_text: str | None = None,
) -> dict[str, Any]:
    """分批审校术语库；dry-run 写报告不改库，--apply 把 noise 条目标记 retired。

    verdict 由确定性规则引擎输出（08-26-term-write-boundary-sanitize v2 R3）：
    target 违反语言对不变量 / type 不在白名单 → noise（带机器可读原因）；
    否则 keep。不再调用 LLM reviewer（内容品质由人工判断）。

    ``keep_sources`` 为人工白名单：命中条目无条件判 keep（覆盖规则判定），
    并清除其 merge_into / suggested_target 建议。

    ``source_text`` 为全书源文（用於 C：審校時把 `xxx(yyy)` 污染源重鍵為
    ``xxx``，mapping source first 才拆；不傳則不拆分）。

    返回 summary（total/keep/noise/applied/split）与报告路径。
    """
    import json as _json
    from datetime import datetime

    from .glossary.store import GlossaryTerm, review_term_verdict, split_parenthetical_source

    terms = store.terms_active()
    total = len(terms)
    if total == 0:
        console.print("[yellow]术语库为空，无需审校。[/]")
        return {"total": 0, "keep": 0, "noise": 0, "applied": 0, "report_path": ""}

    # 确定性规则 verdict（无 LLM）：逐条判定 keep/noise 并附原因。
    reviews_by_source: dict[str, dict[str, Any]] = {}
    for t in terms:
        verdict, reason = review_term_verdict(t, pair=store.pair, source_evidence=source_text)
        reviews_by_source[t.source] = {
            "source": t.source,
            "verdict": verdict,
            "reason": reason,
            "suggested_type": None,
            "merge_into": None,
            "suggested_target": None,
        }

    records: list[dict[str, Any]] = []
    keep = noise = 0
    overridden = 0
    # 白名单 SSOT 在库中（glossary.keep=1），由 --keep/--unkeep 持久标记。
    whitelist = {t.source for t in terms if t.keep} | (keep_sources or set())
    for t in terms:
        r = reviews_by_source[t.source]
        if t.source in whitelist:
            # 人工白名单无条件覆盖为 keep，并清除合并/改写建议。
            if r is not None and r["verdict"] == "noise":
                overridden += 1
            verdict = "keep"
            reason = (
                f"人工白名单覆盖（规则判定 {r['verdict']}：{r['reason']}）"
                if r is not None
                else "人工白名单"
            )
            suggested = None
            merge_into = None
            suggested_target = None
        else:
            verdict = r["verdict"]
            reason = r["reason"]
            suggested = r["suggested_type"]
            merge_into = r.get("merge_into")
            suggested_target = r.get("suggested_target")
        if verdict == "noise":
            noise += 1
        else:
            keep += 1
        records.append(
            {
                "source": t.source,
                "target": t.target,
                "type": t.type,
                "verdict": verdict,
                "reason": reason,
                "suggested_type": suggested,
                "merge_into": merge_into,
                "suggested_target": suggested_target,
                "keep": bool(t.keep),
            }
        )

    applied = 0
    split = 0
    dead = 0
    if apply:
        for rec in records:
            if rec["verdict"] == "noise":
                if store.retire_term(rec["source"]):
                    applied += 1
                continue
            # C（08-26-glossary-parenthetical-cleanup）：keep 條目若 source 為 `xxx(yyy)`
            # 且內層命中源文（mapping source first），重鍵為 source=xxx + target=yyy。
            if source_text is not None and rec["verdict"] == "keep":
                _s = split_parenthetical_source(rec["source"], source_text)
                if _s is not None:
                    inner, outer = _s
                    old_source = rec["source"]
                    old = store.get_term(old_source)
                    if old is not None:
                        new_target = old.target or outer
                        if store.get_term(inner) is not None:
                            # 內層已存在乾淨條目 → 直接丟棄污染條目（重複）。
                            store.delete_term(old_source)
                        else:
                            new_term = GlossaryTerm(
                                source=inner,
                                target=new_target,
                                reading=old.reading,
                                type=old.type,
                                type_secondary=old.type_secondary,
                                gender=old.gender,
                                aliases=list(old.aliases),
                                first_chapter=old.first_chapter,
                                note=old.note,
                                status="ok",
                                provenance=old.provenance,
                                keep=old.keep,
                            )
                            store.delete_term(old_source)
                            store.upsert_term(new_term)
                        split += 1
                        rec["source"] = inner
                        rec["split_from"] = old_source
                else:
                    # 死條目過濾（08-26 後續）：keep 但 source（含 alias）未命中全書源文
                    # → 視為污染/無用，停用（grep 過濾，不依賴模型判定）。
                    # 跳過 provisional 草稿與人工白名單（keep=1）。
                    old = store.get_term(rec["source"])
                    if (
                        old is not None
                        and old.status != "provisional"
                        and not old.keep
                        and not store.terms_in([old], source_text)
                    ):
                        if store.retire_term(rec["source"]):
                            applied += 1
                            dead += 1
                            keep -= 1
                            rec["verdict"] = "dead"
                            rec["reason"] = "源文未命中（grep 過濾）：術語原文不出現於全書源文"

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_dir = os.path.join(run_dir, "glossary_review")
    os.makedirs(report_dir, exist_ok=True)
    report_path = os.path.join(report_dir, f"{timestamp}.json")
    report = {
        "generated_at": timestamp,
        "summary": {
            "total": total,
            "keep": keep,
            "noise": noise,
            "applied": applied,
            "split": split,
            "dead": dead,
            "whitelist_overridden": overridden,
        },
        "reviews": records,
    }
    with open(report_path, "w", encoding="utf-8") as f:
        _json.dump(report, f, ensure_ascii=False, indent=2)

    return {
        "total": total,
        "keep": keep,
        "noise": noise,
        "applied": applied,
        "split": split,
        "dead": dead,
        "whitelist_overridden": overridden,
        "report_path": report_path,
    }


@app.command(rich_help_panel="质量检查")
def glossary_review(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="将 noise 条目标记 retired（默认 dry-run，仅写报告不改库）",
    ),
    batch_size: int = typer.Option(
        100,
        "--batch-size",
        min=1,
        help="每批送审术语数（复用 segment 批次配置）",
    ),
) -> None:
    """审校术语库噪音：LLM 逐条判定 keep/noise，dry-run 写报告不改库；--apply 停用 noise 条目。

    白名单 SSOT 在库中（glossary.keep 欄位）：先用 ``glossary-keep`` 标记，
    之后每次审校自动生效。
    """
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    gstore = GlossaryStore(store.glossary_path)
    source_text = "\n".join(getattr(ch, "source", "") for ch in store.load_chapters())
    try:
        summary = _run_glossary_review(
            gstore,
            store.run_dir,
            apply=apply,
            batch_size=batch_size,
            source_text=source_text,
        )
    finally:
        gstore.close()
    scope = "（已应用）" if apply else "（dry-run）"
    line = (
        f"[bold green]术语噪音审校完成 {scope}[/]：共 {summary['total']} 条，"
        f"keep {summary['keep']}，noise {summary['noise']}"
    )
    if apply:
        line += f"，已停用 {summary['applied']}"
        if summary.get("split"):
            line += f"，已拆分 {summary['split']}"
    console.print(line)
    if summary["report_path"]:
        console.print(f"报告：{summary['report_path']}")


@app.command(rich_help_panel="质量检查")
def glossary_keep(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    sources: list[str] = typer.Argument(..., help="要标记的白名单 source（可多个）"),
    remove: bool = typer.Option(
        False,
        "--remove",
        help="清除白名单标记（写 glossary.keep=0）而非设置",
    ),
) -> None:
    """人工白名单标记（纯 DB 操作，不调 LLM）：标记后 glossary-review 自动无条件判 keep。

    白名单 SSOT 在库中（glossary.keep 欄位）。建议在 glossary-review 之前
    先把确定要保留的条目标记好。
    """
    from .glossary.store import GlossaryStore

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    gstore = GlossaryStore(store.glossary_path)
    marked = missing = 0
    try:
        for source in sources:
            if gstore.set_keep(source, not remove):
                marked += 1
            else:
                missing += 1
                console.print(
                    f"[yellow]库里没有「{source}」，未{'清除' if remove else '标记'}。[/]"
                )
    finally:
        gstore.close()
    action = "清除白名单" if remove else "白名单标记"
    line = f"[bold green]{action}完成[/]：{marked} 条"
    if missing:
        line += f"，未找到 {missing} 条"
    console.print(line)


def _run_glossary_merge(
    store: Any,
    merger: Any,
    run_dir: str,
    *,
    apply: bool,
    batch_size: int,
) -> dict[str, Any]:
    """两阶段合并术语：零 LLM 预分组 + LLM 裁決；dry-run 写报告不改库，--apply 应用。

    返回 summary（groups/planned/dropped/applied）与报告路径；任一组协议错误会
    向上抛出（GlossaryMergeError），此时尚未调用 merge_absorb/retire_term。
    ``batch_size`` 为保留参数（合併为每組一次 LLM 裁決，不跨组批处理）。
    """
    from .glossary.merge import apply_merge_plan, pre_group_terms

    terms = store.terms_active()
    groups = pre_group_terms(terms)
    plans: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    for group in groups:
        decision = merger.merge_group(group)
        if decision is None:
            last = merger.dropped[-1] if merger.dropped else ("unknown", "")
            dropped.append({"group": [t.source for t in group], "reason": f"{last[0]}:{last[1]}"})
            continue
        plans.append(decision)

    records = [
        {
            "canonical": p["canonical"],
            "members": p["members"],
            "target": p["target"],
            "reading": p["reading"],
            "aliases": p["aliases"],
            "note": p["note"],
        }
        for p in plans
    ]

    applied = 0
    if apply:
        for p in plans:
            apply_merge_plan(store, p)
            applied += 1

    import json as _json
    from datetime import datetime

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_dir = os.path.join(run_dir, "glossary_merge")
    os.makedirs(report_dir, exist_ok=True)
    report_path = os.path.join(report_dir, f"{timestamp}.json")
    report = {
        "generated_at": timestamp,
        "summary": {
            "groups": len(groups),
            "planned": len(plans),
            "dropped": len(dropped),
            "applied": applied,
        },
        "merges": records,
        "dropped": dropped,
    }
    with open(report_path, "w", encoding="utf-8") as f:
        _json.dump(report, f, ensure_ascii=False, indent=2)

    return {
        "groups": len(groups),
        "planned": len(plans),
        "dropped": len(dropped),
        "applied": applied,
        "report_path": report_path,
    }


@app.command(rich_help_panel="质量检查")
def glossary_merge(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="应用合并：canonical 吸收成员、成员 retired（默认 dry-run，仅写报告不改库）",
    ),
    batch_size: int = typer.Option(
        100,
        "--batch-size",
        min=1,
        help="保留参数（合併为每组一次 LLM 裁決）",
    ),
) -> None:
    """合并同实体重述术语：零 LLM 预分组 + LLM 裁決 canonical，dry-run 写报告不改库；--apply 吸收成员并停用。"""
    from .agents.glossary_reviewer import GlossaryMerger
    from .glossary.store import GlossaryStore
    from .llm.factory import build_client

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    gstore = GlossaryStore(store.glossary_path)
    try:
        client = build_client(config)
        client.set_event_sink(store.log_event)
        merger = GlossaryMerger(client, config)
        summary = _run_glossary_merge(
            gstore, merger, store.run_dir, apply=apply, batch_size=batch_size
        )
    finally:
        gstore.close()
    scope = "（已应用）" if apply else "（dry-run）"
    line = (
        f"[bold green]术语合并完成 {scope}[/]：候选组 {summary['groups']}，"
        f"通过 {summary['planned']}，丢弃 {summary['dropped']}"
    )
    if apply:
        line += f"，已应用 {summary['applied']}"
    console.print(line)
    if summary["report_path"]:
        console.print(f"报告：{summary['report_path']}")


@canonical_app.command("list")
def canonical_list(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """列出 canonical 映射（实体→别名，标注 manual）与冲突。"""
    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    canonical = store.load_canonical()
    if not canonical:
        console.print("尚无 canonical 映射。")
        return
    table = Table("类型", "canonical", "别名", "manual")
    for field, label in (("characters", "角色"), ("terms", "术语")):
        for c, entry in (canonical.get(field) or {}).items():
            if not isinstance(entry, dict):
                continue
            aliases = "、".join(entry.get("aliases", [])) or "（无）"
            manual = "✓" if entry.get("manual") else ""
            table.add_row(label, str(c), aliases, manual)
    console.print(table)
    conflicts = canonical.get("conflicts") or []
    if conflicts:
        console.print("\n[bold]冲突：[/]")
        for c in conflicts:
            console.print(
                f"  {c.get('canonical', '?')} / {c.get('key', '?')}: "
                f"{c.get('values')} → {c.get('resolved')} ({c.get('reason')})"
            )


@canonical_app.command("edit")
def canonical_edit(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    source: str = typer.Argument(..., help="要改挂的原文 source"),
    canonical_name: str = typer.Option(..., "--canonical", help="目标 canonical 名"),
    aliases: list[str] = typer.Option([], "--alias", help="附加别名（可重复）"),
    type_: str = typer.Option("auto", "--type", help="character|term|auto"),
) -> None:
    """把 source 改挂到 canonical_name（manual:true），触发重 merge。"""
    if type_ not in ("auto", "character", "term"):
        raise typer.BadParameter("--type 須為 character|term|auto")
    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    canon = store.load_canonical() or {
        "version": 1,
        "characters": {},
        "terms": {},
        "conflicts": [],
    }
    if type_ == "auto":
        if source in (canon.get("characters") or {}) or any(
            source in (e.get("aliases", []) if isinstance(e, dict) else [])
            for e in (canon.get("characters") or {}).values()
        ):
            type_ = "character"
        else:
            type_ = "term"
    field = "characters" if type_ == "character" else "terms"
    # 从其他 canonical 移除该 source（含别名）
    for grp in ("characters", "terms"):
        for c, e in list((canon.get(grp) or {}).items()):
            if isinstance(e, dict) and source in e.get("aliases", []):
                e["aliases"] = [a for a in e["aliases"] if a != source]
    # 确保目标 canonical 条目存在并强制 manual
    target = canon.setdefault(field, {}).setdefault(canonical_name, {"aliases": [], "manual": True})
    target["manual"] = True
    new_aliases = list(target.get("aliases", []))
    if source not in new_aliases:
        new_aliases.append(source)
    for a in aliases:
        if a not in new_aliases:
            new_aliases.append(a)
    target["aliases"] = new_aliases
    store.save_canonical(canon)
    console.print(
        f"[green]已更新 {field} canonical「{canonical_name}」，manual:true；"
        f"重 merge 将在下次归并触发。[/]"
    )


app.add_typer(glossary_app, name="glossary", rich_help_panel="术语库")
app.add_typer(canonical_app, name="canonical", rich_help_panel="术语库")
app.add_typer(nlp_app, name="nlp", rich_help_panel="NLP 標注")


def main() -> None:
    """启动 Typer 命令行应用。"""
    app()


if __name__ == "__main__":
    main()

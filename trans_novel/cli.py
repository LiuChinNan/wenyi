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
    "character",
    "glossary",
    "lexicon",
    "nlp-fix",
    "nlp-util",
    "regional-build",
    "report",
    "speech",
    "status",
    "web",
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
speech_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="角色語用：對話歸屬人工複核（segment 級 speaker 標記）。",
)
nlp_fix_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="nlp-fix 匯出/匯入：同書 fix 包回放 + 跨書 term 斷言合併。",
)
character_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="角色身份（analysis.json SSOT）：merge。",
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
    allowed = {"epub", "txt", "html", "markdown", "pdf", "docx"}
    if normalized not in allowed:
        console.print(
            f"[red]不支持的输出格式：{fmt}（可选 epub / txt / html / markdown / pdf / docx）[/]"
        )
        raise typer.Exit(2)
    return normalized


def _resolve_output_format(input_path: str, explicit: str | None) -> str:
    """用户未指定 --format 时：.docx 默认出 docx，其余默认 epub；显式值经白名单校验。

    测试契约（tests/test_docx.py）：``_resolve_output_format("a.docx", None)=="docx"``、
    ``_resolve_output_format("a.epub", None)=="epub"``、显式 ``"epub"`` 覆盖扩展名、
    显式非法值经 :func:`_validate_output_format` 拒收。
    """
    if explicit is not None and str(explicit).strip():
        return _validate_output_format(str(explicit))
    if os.path.splitext(input_path)[1].lower() == ".docx":
        return "docx"
    return "epub"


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
    notes: bool | None = None,
    polish: bool | None = None,
    polish_force: bool = False,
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
            notes=notes,
            polish=polish,
            polish_force=polish_force,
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
    notes: bool | None = None,
    polish: bool | None = None,
    polish_force: bool = False,
    qa: bool | None = None,
    mono: bool | None = None,
    bilingual: bool | None = None,
) -> None:
    """执行翻译并保留原异常，由 ``_translate_impl`` 转为 CLI 错误。"""
    from .pipeline.orchestrator import Orchestrator

    _require_input_file(input_path)
    fmt = _resolve_output_format(input_path, fmt)
    pdf_engine = _validate_pdf_engine(pdf_engine)
    config = _load_config()
    if review is not None:
        config.pipeline.review = review
    if notes is not None:
        config.editor_notes = notes
    if polish is not None:
        config.pipeline.polish = polish
    # --polish-force 只清段級旗標、不自行潤色：潤色關閉時它會把已潤色段永久
    # 標成待潤而無人接手，故 fail fast（PRD R1）。
    if polish_force and not config.pipeline.polish:
        raise ValueError(
            "--polish-force 需要润色开启：请加 --polish 或在配置中开启 pipeline.polish"
        )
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
        if notes is not None:
            ignored.append("--notes/--no-notes")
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
        if polish_force:
            raise ValueError("字幕翻译不支持 --polish-force：SRT 无章节目录与 polished 旗标")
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
                store = orch.run(
                    input_path,
                    only_chapter=chapter,
                    progress=cb,
                    polish_force=polish_force,
                )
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
            polish_force=polish_force,
        )

    s = result["report"]["summary"]
    console.print(
        f"[bold green]完成[/]：{s['chapters_done']}/{s['chapters_total']} 章，"
        f"术语 {s['terms']}，一致性问题 {len(result.get('qa_issues', []))} 项。"
    )
    notes = result.get("editor_notes") or {}
    if notes.get("enabled"):
        console.print(
            "编者注记："
            f"{notes.get('notes_written', 0)} 条"
            f"（{len(notes.get('chapters') or [])} 章，替换 {notes.get('notes_replaced', 0)} 条）"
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
            console.print("manual dict 無 ner 條目（先 nlp fix --type）——無需 apply。")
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


def _lexicon_impl(book: str, *, side: str, kind: str) -> None:
    """lexicon 命令實作：聚合全書 lexical_evidence 四組，輸出指定側（純唯讀）。

    reviewed 判定 = ``ner_candidates.csv`` reviewed=true 行 surface 集合
    （08-18-csv-glossary-ner：csv 為 glossary 管線 reviewed SSOT，机制 B
    直取，不经 lexical_evidence 候选池；consumer 讀取時比對，不寫回
    nlp.json）。``--side new`` 另寫 ``ner_candidates.csv``（reviewed=false
    行，D7 欄位）供主上 review 校正（承接 nlp fix 職責，
    主上裁示 C，2026-08-17）。

    book 參數契約 = 源檔路徑（與 nlp fix / prepare-nlp 相同，spec「書參數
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
        # 源檔路徑契約：book = 原始書檔（與 nlp fix / prepare-nlp 相同，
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
        console.print("用 nlp fix --idx ... --type <type> 修正後重跑 lexicon --side new 驗證。")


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
    fmt: str | None = typer.Option(
        None,
        "--format",
        help="最终导出格式：epub / txt / html / markdown / pdf / docx；默认随输入（.docx→docx，其余→epub）",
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
    notes: bool | None = typer.Option(
        None,
        "--notes/--no-notes",
        help="覆盖 language.editor_notes，控制是否产生编者注记（在审校之前执行）",
    ),
    polish: bool | None = typer.Option(
        None,
        "--polish/--no-polish",
        help="覆盖 pipeline.polish，控制翻译批内是否内联润色（强档等长契约）",
    ),
    polish_force: bool = typer.Option(
        False,
        "--polish-force",
        help="润色前把 run scope 内的段级 polished 旗标清零（原子落盘），强制全书/该章重润；需润色开启",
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
        notes=notes,
        polish=polish,
        polish_force=polish_force,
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
    extract: bool | None = typer.Option(
        None,
        "--extract/--no-extract",
        help="是否执行逐章证据提取（digest + chapter_analysis）",
    ),
    dialog: bool | None = typer.Option(
        None,
        "--dialog/--no-dialog",
        help="是否执行对话预填（说话人归属）",
    ),
    reduce: bool | None = typer.Option(
        None,
        "--reduce/--no-reduce",
        help="是否执行终局归并（canonical + bible + glossary + synopsis）",
    ),
    clear: bool = typer.Option(
        False,
        "--clear",
        help="先清除范围内章的 digest/state 再重抽取（既有 digest 会让这些章被跳过）",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="与 --clear 合用：跳过数量提示，直接清除（未带 = 预览零 LLM）",
    ),
) -> None:
    """独立可续跑的全书理解：逐章证据 + 圣经归并 + 全书概览。

    默认对 empty_confirmed 章重试（主上定案，无 --force 参数）。
    跑完整 build()（含 migrate/finalize/glossary 同步），非半截。
    `--clear` 用于「prompt 契约改了、要重打 digest/state」：清掉 source_digest/
    source_state（不動 chapter_analysis，走 digest-only 分支较便宜）。
    """
    if extract is False and dialog is False and reduce is False:
        console.print("[red]错误：--no-extract --no-dialog --no-reduce 全关，无步骤可执行。[/]")
        raise typer.Exit(2)
    _understand_impl(
        input, chapters, extract, dialog, reduce, clear=clear, assume_yes=yes
    )


def _editor_notes_impl(
    input_path: str,
    chapter: int | None = None,
    clear: bool = False,
    assume_yes: bool = False,
) -> None:
    """执行 editor-notes 命令：调 Orchestrator.run_editor_notes 并打印逐章摘要。"""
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
            task = prog.add_task("產生編者註記…", total=None)

            def cb(done: int, total: int, label: str) -> None:
                """把逐章進度同步到同一個 Rich 任務。"""
                nonlocal task
                if total > 0:
                    prog.update(task, completed=done, total=total, description=label)
                    return
                prog.remove_task(task)
                task = prog.add_task(label, total=None)

            result = orch.run_editor_notes(
                input_path, chapter=chapter, progress=cb,
                clear=clear, assume_yes=assume_yes,
            )
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    store = result["store"]
    summary = result.get("summary") or {}
    preview = summary.get("clear_preview")
    if preview is not None:
        # --clear 預覽閘：未帶 --yes，不呼叫任何模型、不改狀態。
        by_kind = preview.get("by_kind") or {}
        rows = "\n".join(f"    {kind}: {n}" for kind, n in sorted(by_kind.items()))
        console.print(
            f"[bold]--clear 預覽[/]（章數 {preview.get('chapters', 0)}，"
            f"將清除 [red]{preview.get('total', 0)}[/] 條既有編者註記）：\n{rows or '    （無）'}"
        )
        preserved = preview.get("preserved", 0)
        if preserved:
            console.print(f"    另有 {preserved} 條非啟用 kind／無效條目**不會**被清除（保留）。")
        console.print(
            "[yellow]未執行任何清除與生成（0 次模型呼叫）。[/]"
            "確認要整個回爐（含同 kind 無法辨識的 legacy 付費註記、"
            "重跑成本≈首次全書註記）後，補 [bold]--yes[/] 重跑本命令。"
        )
        console.print(f"状态目录：[bold]{store.run_dir}[/]")
        return
    if not summary.get("enabled"):
        console.print(
            "[yellow]編者註記層未啟用[/]（language.editor_notes 為 no 或 preset 全關），"
            "未呼叫任何模型。"
        )
        console.print(f"状态目录：[bold]{store.run_dir}[/]")
        return

    kinds = "、".join(summary.get("kinds") or [])
    chapter_rows = summary.get("chapters") or []
    table = Table(title=f"編者註記（{kinds}）", show_lines=False)
    table.add_column("章", justify="right")
    table.add_column("掃描段", justify="right")
    table.add_column("候選段", justify="right")
    table.add_column("寫入", justify="right")
    table.add_column("替換", justify="right")
    for row in chapter_rows:
        table.add_row(
            str(row.get("chapter", "")),
            str(row.get("segments", 0)),
            str(row.get("candidates", 0)),
            str(row.get("notes_written", 0)),
            str(row.get("notes_replaced", 0)),
        )
    if chapter_rows:
        console.print(table)
    console.print(
        f"[bold green]編者註記完成[/]：{len(chapter_rows)} 章，"
        f"掃描 {summary.get('segments_scanned', 0)} 段，"
        f"寫入 {summary.get('notes_written', 0)} 條，"
        f"替換 {summary.get('notes_replaced', 0)} 條"
        + (
            f"，跳過 {summary['chapters_failed']} 章（讀取失敗）"
            if summary.get("chapters_failed")
            else ""
        )
    )
    console.print(f"状态目录：[bold]{store.run_dir}[/]")
    _print_usage({"usage": store.load_usage() or {}})


def _understand_impl(
    input_path: str,
    chapters: str | None,
    extract: bool | None = None,
    dialog: bool | None = None,
    reduce: bool | None = None,
    *,
    clear: bool = False,
    assume_yes: bool = False,
) -> None:
    """执行 understand 命令：解析章号 → （可选）清 digest/state → 调 run_understanding。

    ``clear``（2026-10-31）：既有 ``source_digest`` 会让章在 ``ensure_understanding``
    被跳过（``ca_complete and has_digest``），prompt 契约改了就必须先清。未带
    ``assume_yes`` 时为**预览**：只统计将清除的章数，零 LLM、零状态变更。
    """
    from .pipeline.orchestrator import Orchestrator
    from .pipeline.understanding import clear_chapter_state, count_chapter_state

    try:
        _require_input_file(input_path)
        config = _load_config()
        orch = Orchestrator(config)
        # 解析 --chapters（逗号分隔章号）
        chapter_indices: list[int] | None = None
        if chapters:
            chapter_indices = [int(x.strip()) for x in chapters.split(",") if x.strip()]

        if clear:
            store = _runstore_for(config, input_path)
            if chapter_indices is None:
                manifest = store.load_manifest()
                indices = [
                    item["index"]
                    for item in manifest.get("chapters", [])
                    if isinstance(item.get("index"), int)
                ]
            else:
                indices = chapter_indices
            cleared_total = 0
            by_key: dict[str, int] = {}
            for ci in indices:
                try:
                    chapter = store.load_chapter(ci)
                except (OSError, ValueError):
                    continue
                counts = count_chapter_state(chapter)
                if assume_yes and counts:
                    clear_chapter_state(chapter)
                    store.save_chapter(chapter)
                for key, value in counts.items():
                    by_key[key] = by_key.get(key, 0) + value
                    cleared_total += value
            if not assume_yes:
                console.print(
                    "[yellow]--clear 预览[/]："
                    f"{len(indices)} 章范围内将清除 {cleared_total} 个键"
                    f"（{by_key or '无'}）；加 --yes 才会真的清除并重抽取。"
                )
                return
            console.print(
                f"[green]已清除[/]：{cleared_total} 个键（{by_key or '无'}），开始重抽取…"
            )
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

            extract_eff = extract if extract is not None else True
            dialog_eff = dialog if dialog is not None else True
            reduce_eff = reduce if reduce is not None else True
            store = orch.run_understanding(
                input_path,
                chapters=chapter_indices,
                progress=cb,
                extract=extract_eff,
                dialog=dialog_eff,
                reduce=reduce_eff,
            )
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
    ran, skipped = [], []
    if extract_eff:
        ran.append("逐章证据提取")
    else:
        skipped.append("逐章证据提取")
    if dialog_eff:
        ran.append("对话预填")
    else:
        skipped.append("对话预填")
    if reduce_eff:
        ran.append("终局归并")
    else:
        skipped.append("终局归并")
    parts = []
    if ran:
        parts.append(f"已执行：{'、'.join(ran)}")
    if skipped:
        parts.append(f"已跳过：{'、'.join(skipped)}")
    if parts:
        console.print("步骤状态：" + "，".join(parts))
    _print_usage({"usage": store.load_usage() or {}})


@app.command("editor-notes", rich_help_panel="主要流程")
def editor_notes_command(
    input: str = typer.Argument(
        ...,
        help="已翻译完成的书籍（与 translate / prepare 相同的源文件）",
    ),
    chapter: int | None = typer.Option(
        None,
        "--chapter",
        min=0,
        help="只处理指定章节（从 0 起）；不填则全书逐章处理",
    ),
    clear: bool = typer.Option(
        False,
        "--clear",
        help="先清除范围内既有编者注记再整轮重生成（旧注记不会被探测 revisited 时的唯一出路）",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        help="与 --clear 合用：跳过数量提示确认闸，直接执行清除+重跑",
    ),
) -> None:
    """產生編者註記層（editor notes）：平行於譯文的段尾註記，不改動正文。

    需在 config 開 `language.editor_notes: yes` 並啟用至少一個
    `language.editor_presets.<preset>: yes`；總閘關閉時本命令不呼叫任何模型
    （直接回報未啟用）。重跑幂等：已啟用 kind 的舊註記換新、其他 kind 保留。

    `--clear`：先清除範圍內**啟用 kind** 的既有註記再重生成（偵測決定論性下，
    舊註記唯一的 revisit 路徑）。**先清後跑＝明示資料損失**：清除後生成失敗不
    自動回復。未帶 `--yes` 時為預覽：只列印將清除的數量（含同 kind 無法辨識的
    legacy 付費註記）並以 0 次模型呼叫退出；確認後補 `--yes` 才真的執行。
    """
    _editor_notes_impl(input, chapter, clear, yes)


@app.command(rich_help_panel="状态与输出")
def web(
    input: str = typer.Argument(
        ...,
        help="已建立翻译状态的源文件（EPUB / FB2 / TXT / Markdown / HTML / PDF）",
    ),
    no_browser: bool = typer.Option(False, "--no-browser", help="不自动打开浏览器"),
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="监听地址（默认 127.0.0.1 loopback；传 0.0.0.0 对外，LAN/Tailscale 可达）",
    ),
    port: int = typer.Option(
        # 字面量 4569：与 speech_web.DEFAULT_WEB_PORT 同值；decorator 默认值在 def 时求值，
        # 无法引用函数内懒 import，故写死（改端口时两处同改）。
        4569,
        "--port",
        help="监听端口（默认 4569，硬编码复用；被占用时直接报错，不另找端口）",
    ),
) -> None:
    """启动本地审校 Web UI（Workbench：dialog + glossary 双面板）。

    默认绑定 127.0.0.1（loopback）；`--host 0.0.0.0` 对外监听，
    控制台打印 LAN + Tailscale 候选 URL。端口默认 4569 固定复用。
    复用 `_runstore_for()` 推导唯一书籍；
    缺 `web_static/index.html` 时给出 `pnpm install && pnpm build` 指引且不监听。
    """
    from .glossary.refiner import Refiner
    from .llm.factory import build_client
    from .speech_web import _candidate_urls, start_speech_web

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)

    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web_static")
    index_path = os.path.join(static_dir, "index.html")
    if not os.path.isfile(index_path):
        console.print(
            "[yellow]未找到已构建的前端静态资产（trans_novel/web_static/index.html 缺失）。[/]\n"
            "请先构建前端：\n"
            "  pnpm --dir frontend install && pnpm --dir frontend build\n"
            "构建产物会写入 trans_novel/web_static/，再重新运行本命令。"
        )
        raise typer.Exit(1)

    client = build_client(config)
    refiner = Refiner(client, config)
    # R5：refine I/O 審計——flag 開時啟動時一次性把全量 LLM I/O 審計接進既有鏈
    if config.llm.log_llm_io:
        client.set_io_sink(store.log_llm_io)
    # B 案（2026-10-22 vote-replay-memoize）：配置開時綁定位元組級 replay 緩存
    # （state/<book>/llm_replay_cache.json）。
    if config.llm.replay_cache:
        from .llm.replay_cache import LLMReplayCache

        client.set_replay_cache(LLMReplayCache(store.replay_cache_path))

    # 非 loopback 时默认不开浏览器
    is_loopback = host in ("127.0.0.1", "localhost")
    should_open = not no_browser and is_loopback

    server, url = None, ""
    try:
        server, url = start_speech_web(
            store,
            static_dir,
            port=port,
            open_browser=should_open,
            refiner=refiner,
            host=host,
        )
    except OSError:
        console.print(
            f"[red]端口 {port} 被占用。[/]换端口重试：`--port <空闲端口>` "
            f"（默认 {port}，硬编码复用，不自动另找）。"
        )
        raise typer.Exit(1)
    actual_port = server.server_address[1]
    console.print(f"[green]本地审校服务已启动[/]：{url}")

    # 对外监听时打印候选 URL
    if host == "0.0.0.0":
        for ip, label in _candidate_urls(actual_port):
            tag = "Tailscale" if label == "tailscale" else "LAN"
            console.print(f"  [{tag}] http://{ip}:{actual_port}")
        console.print("[dim]安全提示：API 无鉴权，仅对受信网络/Tailnet 开放。[/]")

    console.print("[dim]按 Ctrl+C 停止服务。[/]")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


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


#: 終端列舉「來源 Review 未解問題」的行數上限（完整清單在
#: ``applies/<id>/result.json`` 的 ``summary.unresolved_issues``）。
MAX_UNRESOLVED_DISPLAY = 10


@app.command(rich_help_panel="质量检查")
def review_apply(
    input: str = typer.Argument(..., help="全书正文已经翻译完成的源文件"),
    review_id: str | None = typer.Option(
        None,
        "--review-id",
        help="来源 Review 目录名或时间戳（单源直通：跳过来源菜单，行选号照走）",
    ),
    chapter: int | None = typer.Option(
        None,
        "--chapter",
        min=0,
        help="只套用该章的修改建议（从 0 起）；全书 Review 视为覆盖该章",
    ),
    chapters: str | None = typer.Option(
        None,
        "--chapters",
        help="只套用多个章（从 0 起，逗号/范围，如 2-5,7）；与 --chapter 互斥",
    ),
    apply_all: bool = typer.Option(
        False,
        "--all",
        help="非交互：合并全部可用 review 并全选建议（跳过来源菜单与行选号）",
    ),
    salvage: bool = typer.Option(
        False,
        "--salvage",
        help="纳入中断 review（changes 为空）的抢救建议（chunks/rounds 残料，未经 fix 阶段）",
    ),
):
    """把 Review 的影子修改建议写回正式章节（纯落盘、零 LLM；附 before/after 快照）。

    只改 `segment.target`，不动 `polished`/`source`/段拓扑；来源只要含修改建议
    即可套用（**任何 status**，running/failed 同样可列可选，菜单会标「未完成」）。
    新鲜度**按段**核（每条建议的 `base_target` vs 当前译文）：
    正文已被人工改过的段静默跳过并计入「过期跳过」（其中被较新建议取代者另计），
    其余段照常可套。
    旧格式记录（无 `base_target`）的基线由 `applies/` 快照链回推，推不出才计过期。
    `segment.polished` 不会被改写——套用不等於重润。

    来源选择（2026-10-26 起不再「默认取最新」）：缺省先出来源菜单（可用 review
    全列，被剔除者附原因），可单选/多选合并（`1` / `1,2` / `a`=全部合并 /
    `r`=取消）；`--review-id` 单源直通；`--all` 非交互合并全部可用来源。

    `--chapter`/`--chapters`：前者单章，后者可写范围（`2-5,7`，含头含尾）；两者
    互斥。范围只过滤章，逐段三态闸与来源覆盖检查照旧（未覆盖章一次全列）。

    `--salvage`：中断的 review（running/failed）永远拿不到 fix 后的 changes，但
    chunks/rounds 里留有带完整改写文本的 issues——显式加此旗标即把它们升格成
    可套用建议（`applied[].review_result == "salvaged"`）。交互菜单本就会列出
    这些来源（选号即同意）。

    套用後終端列出的「未解問題」是來源 Review 最終輪沒拿到改寫的項（fixer 未產出
    ``suggested_target``）：本命令無從下手，要修得重跑 ``review``。
    """
    from .llm.factory import build_client
    from .nlp.grep import parse_selection
    from .pipeline.review_apply import ReviewApplyService, parse_chapter_ranges
    from .pipeline.runtime import PipelineRuntime

    _require_input_file(input)
    if review_id and apply_all:
        console.print("[red]错误：--review-id 与 --all 互斥，请择一使用。[/]")
        raise typer.Exit(1)
    if chapter is not None and chapters is not None:
        console.print("[red]错误：--chapter 与 --chapters 互斥，请择一使用。[/]")
        raise typer.Exit(1)
    chapter_set = None
    if chapters is not None:
        try:
            chapter_set = parse_chapter_ranges(chapters)
        except ValueError as error:
            console.print(f"[red]错误：{error}[/]")
            raise typer.Exit(1) from None
    config = _load_config()
    runtime = PipelineRuntime(config, client=build_client(config))
    service = ReviewApplyService(runtime)

    def _line(prefix: str, body: str, *, style: str | None = None) -> Text:
        """P2-9：正文/理由可能含 Rich markup，一律用 Text 物件拼（防终端伪造）。"""
        text = Text(prefix, style="bold")
        text.append(body, style=style)
        return text

    def _pick(rows: list[dict[str, Any]], prompt: str) -> set[int]:
        """stdin 选号（`1,2 3-5 -11 / a / r / 回车`），越界忽略。"""
        console.print(prompt)
        raw = sys.stdin.readline().strip()
        chosen, accept_all, reject_all, excluded = parse_selection(raw)
        if reject_all:
            return set()
        if accept_all:
            chosen = set(range(1, len(rows) + 1))
        chosen -= excluded
        out_of_range = sorted(n for n in chosen if not 1 <= n <= len(rows))
        if out_of_range:
            console.print(f"[yellow]选号 {out_of_range} 超出范围，忽略。[/]")
        return {n for n in chosen if 1 <= n <= len(rows)}

    def _select_reviews(
        rows: list[dict[str, Any]],
        excluded: list[dict[str, str]],
    ) -> set[int]:
        """来源菜单（R1）：可多选合并；`r`/回车=取消（零写入零目录）。"""
        for number, row in enumerate(rows, 1):
            head = Text()
            head.append(f"[{number}] ")
            head.append(str(row.get("review_id") or ""), style="bold")
            scope = row.get("scope_chapter")
            head.append("  ")
            head.append("全书" if scope is None else f"第 {scope} 章", style="cyan")
            head.append(f"  {row.get('termination') or 'unknown'}  ")
            if row.get("status") not in (None, "", "completed"):
                head.append(f"[状态 {row.get('status')}·未完成] ", style="yellow")
            if not row.get("change_count") and row.get("salvageable_count"):
                head.append(f"[可抢救 {row.get('salvageable_count')} 条] ", style="yellow")
            head.append(
                f"问题 {row.get('issue_count', 0)} 项 · 建议 {row.get('change_count', 0)} 项",
                style="dim",
            )
            console.print(head)
        for row in excluded:
            line = Text("  排除 ", style="yellow")
            line.append(str(row.get("name") or ""))
            line.append(f"：{row.get('reason') or ''}", style="dim")
            console.print(line)
        return _pick(rows, "选号（如 1 / 1,2 / a=全部合并 / r=取消；回车=取消）：")

    def _select(rows: list[dict[str, Any]]) -> set[int]:
        """行选号（R6）：原文 / 旧译 / 新译 / 理由四要素全展示，不分页。"""
        for number, row in enumerate(rows, 1):
            head = Text()
            head.append(f"[{number}] ")
            head.append(f"ch{row['chapter']} seg{row['segment_index']} ")
            source_ids = [str(item) for item in (row.get("source_ids") or []) if item]
            if source_ids:
                head.append("來自 " + "、".join(source_ids), style="cyan")
            reasons = list(row.get("reasons") or [])
            if reasons:
                counts: dict[str, int] = {}
                for reason in reasons:
                    label = str(reason.get("type") or "issue")
                    counts[label] = counts.get(label, 0) + 1
                head.append(
                    "（" + "、".join(f"{label}×{name}" for label, name in counts.items()) + "）",
                    style="dim",
                )
            console.print(head)
            console.print(_line("    原文：", str(row.get("source") or "")))
            console.print(_line("    舊譯：", str(row.get("current") or ""), style="dim"))
            console.print(_line("    新譯：", str(row.get("suggested") or ""), style="bold"))
            for reason in reasons:
                detail = str(reason.get("detail") or "")
                suggestion = str(reason.get("suggestion") or "")
                body = Text("    理由：")
                body.append(detail)
                if suggestion:
                    body.append("；建議：")
                    body.append(suggestion)
                console.print(body)
            remaining = int(row.get("reason_total") or 0) - len(reasons)
            if remaining > 0:
                console.print(Text(f"    理由：…等 {remaining} 條", style="dim"))
        return _pick(rows, "选号（如 1,2 3-5 -11 / a=全选 / r=全拒；回车=全拒）：")

    try:
        # 无 LLM、无长任务：不挂 Progress（spinner 会与 stdin 选号交错输出）。
        outcome = service.run(
            input,
            review_id=review_id,
            chapter=chapter,
            chapters=chapter_set,
            apply_all=apply_all,
            salvage=salvage,
            select_reviews=None if (apply_all or review_id) else _select_reviews,
            select=None if apply_all else _select,
        )
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None

    applied_result = outcome.result
    if applied_result.get("status") == "cancelled":
        console.print("已取消：未套用任何建议（未创建 apply 目录）。")
        return

    applied_summary = applied_result["summary"]
    sources = applied_summary.get("source_reviews") or [applied_result["source_review_id"]]
    merge_note = ""
    if applied_summary.get("superseded_count") or applied_summary.get("folded_count"):
        merge_note = (
            f" · 合并覆盖 {applied_summary.get('superseded_count', 0)} 行"
            f" / 折叠 {applied_summary.get('folded_count', 0)} 行"
        )
    applied_rows = applied_result.get("applied") or []
    written_chapters = sorted({int(row["chapter"]) for row in applied_rows if "chapter" in row})
    chapter_note = "、".join(f"ch{ci}" for ci in written_chapters) or "无变更"
    stale_skipped = int(applied_summary.get("stale_skipped") or 0)
    stale_superseded = int(applied_summary.get("stale_superseded") or 0)
    stale_note = ""
    if stale_skipped:
        superseded_hint = (
            f"（其中 {stale_superseded} 段已被较新建议取代）" if stale_superseded else ""
        )
        stale_note = f"，过期跳过 {stale_skipped} 段{superseded_hint}"
    salvaged = int(applied_summary.get("salvaged_count") or 0)
    salvage_note = f"，含抢救建议 {salvaged} 条（未经 fix 阶段）" if salvaged else ""
    salvage_skipped = int(applied_summary.get("salvage_skipped") or 0)
    unresolved_rows = [
        row for row in (applied_summary.get("unresolved_issues") or []) if isinstance(row, dict)
    ]
    unresolved_total = int(applied_summary.get("unresolved_issue_count") or 0)
    console.print(
        f"[bold green]审校建议套用完成[/]：已写回 chapters/（{chapter_note}）"
        f"共 {applied_summary['applied']} 段，幂等跳过 {applied_summary['skipped_idempotent']} 段"
        f"{stale_note}{salvage_note} · "
        f"来源 review {'、'.join(str(item) for item in sources)}{merge_note}"
    )
    console.print(f"套用目录：{outcome.run_dir}（回滚快照，非数据主源）")
    if salvage_skipped:
        console.print(
            f"[yellow]另跳过 {salvage_skipped} 个可抢救来源（中断记录；加 --salvage 纳入）[/]"
        )
    if unresolved_total:
        # 这批 issue 在來源 Review 就没拿到改写（fixer 未產出 suggested_target），
        # 不是套用跳過：套用純落盤、零 LLM，無從下手，故與「過期跳過」分開措辭。
        console.print(
            f"[yellow]另有 {unresolved_total} 项问题在来源 Review 就没拿到改写"
            "（不是本次套用跳过）：重跑 review 才会修[/]"
        )
        for row in unresolved_rows[:MAX_UNRESOLVED_DISPLAY]:
            chapter, seg = row.get("chapter"), row.get("segment_index")
            where = f"ch{chapter} seg{seg} " if chapter is not None and seg is not None else ""
            label = f"{where}[{row.get('type') or 'issue'}] "
            console.print(_line(label, str(row.get("detail") or ""), style="yellow"))
            suggestion = str(row.get("suggestion") or "")
            if suggestion:
                console.print(_line("      建議：", suggestion, style="dim"))
        if len(unresolved_rows) > MAX_UNRESOLVED_DISPLAY:
            extra = len(unresolved_rows) - MAX_UNRESOLVED_DISPLAY
            console.print(
                Text(f"      …另有 {extra} 项，完整清单见 applies/ 的 result.json", style="dim")
            )
    console.print(
        "output/ 导出物（epub/txt…）仍是上次文本：重跑 assemble 重建后才会带上"
        "本次修改——不影响已写回的 chapters/。"
    )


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
    承接 nlp fix 職責（主上裁示 C，2026-08-17）。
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
    ``<X-NER type=... extra=... alias-to=...>surface</X-NER>``（2026-09-03 新 schema，空屬性省略）；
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
    ``_runstore_for`` 推 state 目錄（與 lexicon/nlp fix 共用）。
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
            "manual dict 無 reviewed NER 條目（先 nlp fix --type）——將清空所有 source_annotated。"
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


# ── nlp-util 共用輔助已搬遷至 ``trans_novel/nlp/util.py``（2026-09-12 nlp-refactor R1）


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

    ``--skip-reviewed``（2026-08-17 主上定案 A，grep↔nlp fix 閉環）：
    grep 找錯切 → nlp fix 修（寫 manual dict ner 條目含 occurrences）→
    下次 grep --skip-reviewed 不再顯示已修段。reviewed SSOT = manual dict
    occurrences（nlp fix 寫入即 reviewed），不寫回 nlp.json；無 manual
    dict → 全部顯示。
    """
    from .nlp import util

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
    try:
        util.nlp_util_scan(store, grep=grep, pos=pos, chapter=chapter, before=before, after=after, skip_reviewed=skip_reviewed)
    except ValueError as error:
        console.print(Text(f"错误：無法讀取手動白名單：{error}", style="red"))
        raise typer.Exit(1) from None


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
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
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

        # 構造器注入 run 目錄，使 refine 能構造出現文脈（SSOT 構造器 build_occurrence_context）
        client = build_client(config)
        # R5：refine I/O 審計——flag 開時把全量 LLM I/O 審計接進既有鏈（llm_request_logs.jsonl）
        if config.llm.log_llm_io:
            client.set_io_sink(store.log_llm_io)
        # B 案（2026-10-22 vote-replay-memoize）：配置開時綁定位元組級 replay 緩存
        # （state/<book>/llm_replay_cache.json 原子持久化）。
        if config.llm.replay_cache:
            from .llm.replay_cache import LLMReplayCache

            client.set_replay_cache(LLMReplayCache(store.replay_cache_path))
        refiner = Refiner(client, config, run_dir=store.run_dir)
        suggestion = refiner.research(source, existing_text, store=glossary)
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

    纯只读预览；选号人审在 `nlp fix` 内完成（svn resolve 式 stdin 选号）。
    """
    from .nlp import util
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
    util.print_occurrences(occurrences, store, term, 3, 3)


@nlp_fix_app.command("export")
def nlp_fix_export(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    all_terms: bool = typer.Option(
        False, "--all", help="導出全量（含未審 analysis 原始抽取）；默認僅已審"
    ),
) -> None:
    """匯出同書 nlp-fix 包（`nlp_fix_pack.csv`，含 idx occurrence）。

    默認僅導出已審 term（glossary.db 非 retired 條目 + no_db 聲明）；
    `--all` 導出全量（含未審 analysis 原始抽取，等同 `glossary export` 工作清單）。
    供同書跨 session / prompt 更新後回放。
    """
    from .glossary.export import export_candidates

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"
    csv_path = export_candidates(
        store.run_dir,
        store.glossary_path,
        pair=pair,
        filename="nlp_fix_pack.csv",
        reviewed_only=not all_terms,
    )
    console.print(f"[green]已匯出 nlp-fix 包：{csv_path}[/]")


@nlp_fix_app.command("import")
def nlp_fix_import(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    from_csv: str = typer.Option(
        "",
        "--from",
        help="要匯入的 nlp-fix 包路徑（默認 <run_dir>/nlp_fix_pack.csv）",
    ),
    candidate: bool = typer.Option(
        False,
        "--candidate",
        help="跨書模式：丟棄 occurrence（忽略 idx/grep_count），只把 term 斷言合併進目標書 glossary_candidates.csv",
    ),
) -> None:
    """同書回放 / 跨書 term 斷言合併。

    同書（默認）：upsert glossary.db + 按 idx 重套 NER（reentrant，冪等）。
    --candidate：把來源包 term 斷言合併進目標書 `glossary_candidates.csv`
    （14 欄寫回含 `no_db`，不開 Store、不碰 db/annotation/manual_dict）。
    """
    import csv as csv_mod

    from .nlp.fix_io import import_pack, merge_pack_to_candidates

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    pair = f"{config.source_lang}->{config.target_lang}"

    import_path = from_csv or os.path.join(store.run_dir, "nlp_fix_pack.csv")
    if not os.path.isfile(import_path):
        console.print(f"[yellow]匯入 CSV 不存在：{import_path}（先運行 nlp-fix export）。[/]")
        raise typer.Exit(1)
    with open(import_path, encoding="utf-8", newline="") as f:
        rows = list(csv_mod.DictReader(f))

    if candidate:
        target_csv = os.path.join(store.run_dir, "glossary_candidates.csv")
        count = merge_pack_to_candidates(rows, target_csv)
        console.print(f"[green]已合併 {count} 行進目標書候選清單：{target_csv}（未寫 db）。[/]")
        return

    from .glossary.store import GlossaryStore

    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        upserted, ner_applied, no_db_claims, collisions, skipped = import_pack(
            rows, store.run_dir, gstore
        )
        msg = (
            f"[green]匯入完成[/]：upsert {upserted} 條、重套 NER {ner_applied} 處、"
            f"skipped {skipped} 條"
        )
        if no_db_claims:
            msg += f"、no-DB claim {no_db_claims} 條"
        if collisions:
            msg += f"、collision {collisions}（DB-backed wins）"
        console.print(msg)
    except (OSError, ValueError) as error:
        console.print(Text(f"錯誤：{error}", style="red"))
        raise typer.Exit(2) from None
    finally:
        gstore.close()


@nlp_fix_app.command("fix")
def nlp_fix_fix(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    term: str = typer.Argument("", help="术语原文（source PK；--no-db 下可选）"),
    type_: str = typer.Option(
        "", "--type", help="术语类型（白名单见 store.TERM_TYPE_PRIMARY_ORDER）"
    ),
    subtype: str = typer.Option("", "--subtype", help="受控子类型（自由字符串）"),
    note: str = typer.Option("", "--note", help="术语说明"),
    gender: str = typer.Option("", "--gender", help="性别：男/女/未知"),
    extra: str = typer.Option("", "--extra", help="补充注解（写入 <X-NER extra>，自由文本）"),
    alias_to: str = typer.Option("", "--alias-to", help="指向的 canonical 名"),
    target: str = typer.Option("", "--target", help="译法（target 列，提供则覆盖 DB 原值）"),
    reading: str = typer.Option("", "--reading", help="读音（reading 列，提供则覆盖 DB 原值）"),
    aliases: str = typer.Option(
        "", "--aliases", help="别名（逗号/、| 分隔，提供则覆盖 DB 原 aliases）"
    ),
    status: str = typer.Option("", "--status", help="状态（status 列，提供则覆盖 DB 原值）"),
    provenance: str = typer.Option("human", "--provenance", help="来源标记（默认 human）"),
    idx: str = typer.Option(
        "",
        "--idx",
        help="单锚点模式 <ch>:<seg>:<occ>（冒号或斜杠均可；跳过 grep 直接标单处）",
    ),
    before: int = typer.Option(3, "--before", min=0, help="命中点前 N 个 tok（限同 segment，缺省 3）"),
    after: int = typer.Option(3, "--after", min=0, help="命中点后 M 个 tok（限同 segment，缺省 3）"),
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
    no_db: bool = typer.Option(
        False,
        "--no-db",
        help="no-DB 模式：跳過 glossary DB 更新，只寫 sidecar / manual dict；不寫身份合併（canonical.json / analysis.json 零 diff）",
    ),
    canonical: bool = typer.Option(
        False,
        "--canonical",
        help="把 term 自為 canonical master（寫入 canonical.json，manual=true）",
    ),
) -> None:
    """人治术语闭环（one command to rule them all）：grep 选号 → 写全链路。

    流程：`grep --skip-reviewed` 列 occurrence 位点 → stdin 选号
    （`1,2 3-5` / `a`=全选 / `r`=全拒）→ fix_all 闭环：
    validate_term_claim(manual) → upsert_term（target 查库直读，新词
    source_only；保存只写术语字段、不设 keep——人工确认走独立端点，§17 状态机）
    + set_canonical_mapping（canonical / alias_to；冲突/未注册报错）→ manual_dict ner 段（仅选集）
    → ner_candidates.csv reviewed 行 → apply-nlp 全量重写 source_annotated。
    """
    from .glossary.review_loop import fix_all
    from .glossary.store import GlossaryStore
    from .nlp import util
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
    # --no-db 下 term 可選：空 term 跳過 grep/選號，直接寫 claim
    if no_db and not term.strip():
        if idx:
            # --idx 綁 anchor 必須有 term；靜默忽略會讓使用者以為已標注
            console.print("[red]错误：--no-db 未指定 term 时不可用 --idx。[/]")
            raise typer.Exit(2)
    elif idx:
        # 单锚点模式：解析 <ch>:<seg>:<occ>（冒号或斜杠均可），跳过 grep 直接标单处
        if all_occurrences:
            console.print("[red]错误：--idx 与 --all 互斥。[/]")
            raise typer.Exit(2)
        parts = re.split(r"[/:]", idx)
        if len(parts) != 3:
            console.print(f"[red]错误：--idx 需为 <ch>:<seg>:<occ>（冒号或斜杠均可），收到「{idx}」。[/]")
            raise typer.Exit(2)
        try:
            ch, seg, occ = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            console.print(f"[red]错误：--idx 需为整数 <ch>:<seg>:<occ>（冒号或斜杠均可），收到「{idx}」。[/]")
            raise typer.Exit(2)
        # 存在性早退：--idx 锚点须在 NLP sidecar 实际存在（segment 索引 + occurrence 索引有效）
        if not util.anchor_exists(store, ch, seg, occ, term):
            console.print(f"[red]错误：--idx 锚点 {ch}:{seg}:{occ} 在 NLP 侧不存在。[/]")
            raise typer.Exit(2)
        selected = [{"chapter": ch, "segment": seg, "occurrence": occ}]
        console.print(f"[green]--idx 单锚点：{ch}:{seg}:{occ}。[/]")
    elif all_occurrences and no_grep:
        console.print("[red]错误：--all 与 --no-grep 互斥。[/]")
        raise typer.Exit(2)
    elif not no_grep:
        if not term.strip():
            console.print("[yellow]未指定 term（--no-db 下 term 可选，只写术语字段）。[/]")
        else:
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
                util.print_occurrences(occurrences, store, term, before, after)
                console.print("选号（如 1,2 3-5 / a=全选 / r=全拒；回车=全拒）：")
                raw = sys.stdin.readline().strip()
                chosen, accept_all, _reject_all, excluded = parse_selection(raw)
                if accept_all:
                    chosen = set(range(1, len(occurrences) + 1))
                chosen -= excluded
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

    # --no-db 路徑：跳過 glossary DB，只寫 sidecar / manual dict
    if no_db:
        from .nlp.apply import apply_manual_ner, load_manual_ner_entries
        from .nlp.fix_io import validate_pack_row
        from .nlp.ledger import MANUAL_DICT_FILE, load_manual_dicts, write_manual_dicts

        # 校驗（免 store）
        pack_row = {
            "term": term,
            "target": target,
            "reading": reading,
            "type": type_,
            "subtype": subtype,
            "gender": gender,
            "aliases": aliases,
            "note": note,
            "status": status,
            "extra": extra,
            "alias_to": alias_to,
        }
        reason = validate_pack_row(pack_row)
        if reason:
            console.print(Text(f"錯誤：{reason}", style="red"))
            raise typer.Exit(2)

        # --all cap 200
        if all_occurrences and len(selected) > 200:
            console.print(
                f"[yellow]--all 選中 {len(selected)} 處（cap 200），請分批 --idx。[/]"
            )
            raise typer.Exit(2)

        manual_path = os.path.join(store.run_dir, MANUAL_DICT_FILE)
        manual = load_manual_dicts(manual_path)

        # canonical / alias_to 互斥檢查（--no-db 下跳過 set_canonical_mapping，零身份合併）
        if canonical and alias_to:
            console.print("[red]错误：--canonical 与 --alias-to 互斥。[/]")
            raise typer.Exit(2)
        canonical_updated = False
        # --no-db：不寫身份合併（glossary.db / analysis.json / canonical.json 零 diff）

        if selected:
            # 有 anchor → 寫 NER entry（no_db=true）+ reviewed CSV + rerender
            from .glossary.review_loop import _write_selected_occurrences
            from .glossary.store import GlossaryTerm
            gt = GlossaryTerm(
                source=term,
                target=target,
                reading=reading,
                type=type_ or "TERM",
                type_secondary=subtype,
                gender=gender,
                note=note,
                status=status or "ok",
                provenance="human",
            )
            occurrences_written = _write_selected_occurrences(
                store.run_dir,
                term,
                selected,
                extra=extra,
                term_obj=gt,
                alias_to=alias_to,
            )
            # 標記 no_db=true 到 manual dict ner 條目
            for entry in manual.get("ner") or []:
                if entry.get("surface") == term:
                    entry["no_db"] = True
            write_manual_dicts(manual_path, manual)
            # rerender
            entries = load_manual_ner_entries(store.run_dir)
            apply_manual_ner(store, entries)
            console.print(
                f"[green]fix --no-db 完成[/]：{term} occurrences={occurrences_written} "
                f"canonical={canonical_updated}"
            )
        else:
            # 無 anchor（--no-grep 或無 occurrence）→ 只寫 claim 到 no_db_terms
            claim = {
                "term": term,
                "target": target,
                "reading": reading,
                "type": type_ or "TERM",
                "subtype": subtype,
                "gender": gender,
                "aliases": aliases,
                "note": note,
                "status": status or "ok",
                "extra": extra,
                "alias_to": alias_to,
                "no_db": True,
            }
            terms = manual.setdefault("no_db_terms", [])
            # partial override：同名 claim 覆蓋
            for i, existing in enumerate(terms):
                if (existing.get("term") or "").strip() == term:
                    terms[i] = claim
                    break
            else:
                terms.append(claim)
            write_manual_dicts(manual_path, manual)
            # 仍做 canonical + rerender
            entries = load_manual_ner_entries(store.run_dir)
            apply_manual_ner(store, entries)
            console.print(
                f"[green]fix --no-db 完成[/]：{term} claim 已存 no_db_terms "
                f"canonical={canonical_updated}"
            )
        return

    # 既有 DB 路徑
    if not term.strip():
        console.print("[red]错误：未指定术语原文（--no-db 模式下可省略）。[/]")
        raise typer.Exit(2)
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
                selected=selected,
                run_dir=store.run_dir,
                target=target,
                reading=reading,
                aliases=aliases,
                status=status,
                provenance=provenance,
                canonical=canonical,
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


@speech_app.command("fix")
def speech_fix(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    chapter: int = typer.Option(-1, "--chapter", help="章节索引（0 起）"),
    idx: str = typer.Option("", "--idx", help="单锚点模式 <ch>/<seg>（跳过列表直接标单段）"),
    speaker: str = typer.Option("", "--speaker", help="说话人名称（--idx 模式必填）"),
    no_grep: bool = typer.Option(
        False,
        "--no-grep",
        help="跳过选号（只列段，不交互）",
    ),
) -> None:
    """角色語音人工複核：列該章 dialog 段，stdin 選號或 --idx 單錨定 speaker。

    流程：`--chapter N` 列 dialog 段（seg id + 原文頭 + AI 歸屬 + conf + status）
    → stdin 選號定 speaker → 寫回 `chapters/ch{n}.json`（`meta.status=confirmed`，
    provenance=human）。`--idx <ch>/<seg>` 單錨直標，跳過列表。
    `confirmed` 段不被 AI 預填覆蓋；重跑冪等。
    """
    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)
    # --speaker 僅在 --idx 單錨模式生效；列表模式由 stdin 逐段輸入，早退防靜默忽略。
    if speaker.strip() and not idx:
        console.print("[red]错误：--speaker 仅在 --idx 模式生效；列表模式请在交互中输入。[/]")
        raise typer.Exit(2)
    from .nlp.grep import parse_selection

    if idx:
        # 單錨點模式
        if no_grep:
            console.print("[red]错误：--idx 与 --no-grep 互斥。[/]")
            raise typer.Exit(2)
        if chapter >= 0:
            console.print("[red]错误：--idx 与 --chapter 互斥。[/]")
            raise typer.Exit(2)
        parts = idx.split("/")
        if len(parts) != 2:
            console.print(f"[red]错误：--idx 需为 <ch>/<seg>，收到「{idx}」。[/]")
            raise typer.Exit(2)
        try:
            ch, seg = int(parts[0]), int(parts[1])
        except ValueError:
            console.print(f"[red]错误：--idx 需为整数 <ch>/<seg>，收到「{idx}」。[/]")
            raise typer.Exit(2)
        speaker = speaker.strip()
        if not speaker:
            console.print("[red]错误：--idx 模式必须提供 --speaker。[/]")
            raise typer.Exit(2)
        # 锁内读改写（对齐 store.lock() 状态变更惯例，防并发章节文件对冲）
        with store.lock():
            # 校驗章/段存在
            try:
                ch_obj = store.load_chapter(ch)
            except (OSError, ValueError, KeyError):
                console.print(f"[red]错误：章 {ch} 不存在。[/]")
                raise typer.Exit(2)
            if seg < 0 or seg >= len(ch_obj.segments):
                console.print(
                    f"[red]错误：seg {seg} 超出范围（该章共 {len(ch_obj.segments)} 段）。[/]"
                )
                raise typer.Exit(2)
            # 寫回：逐鍵合併 meta（保留 dialog 預填寫入的其他鍵，不整包替換）
            ch_obj.segments[seg].meta["speaker"] = speaker
            ch_obj.segments[seg].meta["conf"] = 1.0
            ch_obj.segments[seg].meta["status"] = "confirmed"
            store.save_chapter(ch_obj)
            store.log_event(
                "speech_fix",
                chapter=ch,
                segment=seg,
                speaker=speaker,
                provenance="human",
            )
        console.print(
            f"[green]speech fix 完成[/]：ch{ch} seg{seg} speaker={speaker} status=confirmed"
        )
        return

    # --chapter 列表模式
    if chapter < 0:
        console.print("[red]错误：请提供 --chapter N 或 --idx <ch>/<seg>。[/]")
        raise typer.Exit(2)
    try:
        ch_obj = store.load_chapter(chapter)
    except (OSError, ValueError, KeyError):
        console.print(f"[red]错误：章 {chapter} 不存在。[/]")
        raise typer.Exit(2)

    # 篩選 dialog 段（有 meta.speaker 或 meta.status 的段）
    dialog_segs = [
        (i, seg)
        for i, seg in enumerate(ch_obj.segments)
        if isinstance(seg.meta, dict) and ("speaker" in seg.meta or "status" in seg.meta)
    ]

    if not dialog_segs:
        console.print(f"[yellow]章 {chapter} 無可審 dialog 段。[/]")
        return

    # 列出
    console.print(f"章 {chapter} 共 {len(dialog_segs)} 個 dialog 段：")
    for i, (seg_idx, seg) in enumerate(dialog_segs, 1):
        speaker = seg.meta.get("speaker", "")
        conf = seg.meta.get("conf", 0)
        status = seg.meta.get("status", "auto")
        source_head = seg.source[:30]
        console.print(
            f"  [{i}] seg{seg_idx} {source_head}… speaker={speaker} conf={conf} status={status}"
        )

    if no_grep:
        return

    # stdin 選號
    console.print("选号（如 1,2 3-5 / a=全选 / 回车=全拒）：")
    raw = sys.stdin.readline().strip()
    chosen, accept_all, _reject_all, excluded = parse_selection(raw)
    if accept_all:
        chosen = set(range(1, len(dialog_segs) + 1))
    chosen -= excluded
    selected = []
    for sel_idx in sorted(chosen):
        if not 1 <= sel_idx <= len(dialog_segs):
            console.print(f"[yellow]选号 {sel_idx} 超出范围，忽略。[/]")
            continue
        seg_idx = dialog_segs[sel_idx - 1][0]
        selected.append(seg_idx)

    if not selected:
        console.print("[yellow]未选任何段（不寫回）。[/]")
        return

    # 逐段確認 speaker（可更正 AI 預填的誤判，複用 --idx 原子寫入語義）
    speaker_overrides: dict[int, str] = {}
    for seg_idx in selected:
        current = ch_obj.segments[seg_idx].meta.get("speaker", "")
        console.print(f"seg{seg_idx} 當前 speaker={current}，要改嗎？(輸入新 speaker 或回車保留)")
        new_speaker = sys.stdin.readline().strip()
        if new_speaker:
            speaker_overrides[seg_idx] = new_speaker

    # 寫回：選中段 status=confirmed。锁内重新加载（stdin 等待期间章节文件
    # 可能被 AI 预填/翻译更新，避免用过期快照整档对冲）；逐鍵合併 meta。
    # 有 override 的段複用 --idx 語義：speaker + conf=1.0 + status=confirmed + provenance=human。
    with store.lock():
        ch_obj = store.load_chapter(chapter)
        for seg_idx in selected:
            ch_obj.segments[seg_idx].meta["status"] = "confirmed"
            if seg_idx in speaker_overrides:
                ch_obj.segments[seg_idx].meta["speaker"] = speaker_overrides[seg_idx]
                ch_obj.segments[seg_idx].meta["conf"] = 1.0
        store.save_chapter(ch_obj)
        for seg_idx in selected:
            store.log_event(
                "speech_fix",
                chapter=chapter,
                segment=seg_idx,
                speaker=ch_obj.segments[seg_idx].meta.get("speaker", ""),
                provenance="human",
            )
    console.print(f"[green]speech fix 完成[/]：已確認 {len(selected)} 段（status=confirmed）")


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
    """解析候选 CSV 的 ``idx`` 栏位（薄 wrapper，委派 fix_io.parse_idx_list）。"""
    from .nlp.fix_io import parse_idx_list

    return parse_idx_list(idx)


# 候选 CSV 13 栏位现由 fix_io.CANDIDATE_FIELDNAMES 持有（单一来源）。


def _import_candidates(rows: list[dict], run_dir: str, gstore) -> tuple[int, int, int, int]:
    """同书导入（薄 wrapper，委派 fix_io.import_pack）。"""
    from .nlp.fix_io import import_pack

    return import_pack(rows, run_dir, gstore)


def _merge_candidates_to_target(import_rows: list[dict], target_csv_path: str) -> int:
    """--to-candidate（薄 wrapper，委派 fix_io.merge_pack_to_candidates）。"""
    from .nlp.fix_io import merge_pack_to_candidates

    return merge_pack_to_candidates(import_rows, target_csv_path)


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
    """[DEPRECATED] 导入术语候选 CSV（shim，委派 nlp-fix import 逻辑）。

    同书导入（默认）：
    - 逐行 upsert glossary.db（``validate_term_claim(writer="manual")`` 不绕过）+ ``set_keep``
    - ``idx`` 非空时按 idx 重套 NER（``_write_selected_occurrences``，reentrant——重跑结果一致）

    --to-candidate：
    - 读目标书既有 ``glossary_candidates.csv``，按 NFKC+casefold 归一 term 合并
      （导入行覆盖既有行、新 term 追加），写回 13 栏 CSV
    - 不写 db、不碰 ``nlp_dict.manual.json`` / ``source_annotated`` / ``ner_candidates.csv``

    .. deprecated:: 使用 ``nlp-fix import`` 代替；本命令保留為 shim，行為不變。
    """
    from .glossary.store import GlossaryStore
    from .nlp.fix_io import import_pack, merge_pack_to_candidates

    console.print("[yellow]glossary import 已棄用，建議改用 nlp-fix import。[/]")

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
        count = merge_pack_to_candidates(rows, target_csv)
        console.print(f"[green]已合并 {count} 行进目标书候选清单：{target_csv}（未写 db）。[/]")
        return

    # 同书导入：upsert db + 按 idx 重套 NER（reentrant）
    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        upserted, ner_applied, no_db_claims, collisions, skipped = import_pack(
            rows, store.run_dir, gstore
        )
        msg = (
            f"[green]导入完成[/]：upsert {upserted} 条、重套 NER {ner_applied} 处、"
            f"skipped {skipped} 条"
        )
        if no_db_claims:
            msg += f"、no-DB claim {no_db_claims} 条"
        if collisions:
            msg += f"、collision {collisions}（DB-backed wins）"
        console.print(msg)
    except (OSError, ValueError) as error:
        console.print(Text(f"错误：{error}", style="red"))
        raise typer.Exit(2) from None
    finally:
        gstore.close()


@glossary_app.command("pick-names")
def glossary_pick_names(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="应用选名结果：经 validate_term_claim 收敛写入（默认 dry-run 只出报告）",
    ),
) -> None:
    """对既有 glossary PERSON 条目重跑 lookup→cache→pick→validate 选名。

    默认 dry-run：输出报告（source / old_target / picked_target / reason / action），
    glossary.db 零写入；name_lookup_cache 快照照常补全（聯網 memo，供離線重跑）。
    --apply：经 ``validate_term_claim(writer="manual")`` 收敛写入；
    存量 ok 条目 target 分歧记 conflict 不覆写；manual 条目（provenance=human 或 keep=1）跳过。
    纯 Python 零 LLM；仅 JA 源语言触发。
    """
    from .glossary.lookup_names_ja import (
        MAX_LOOKUP_REQUESTS_PER_RUN,
        load_lookup_cache,
        lookup_ja_reading,
        merge_lookup_cache,
        write_lookup_cache,
    )
    from .glossary.picker import check, pick
    from .glossary.store import GlossaryStore, GlossaryTerm

    config = _load_config()
    store = _runstore_for(config, input)
    if not store.exists():
        console.print("[yellow]尚无进度。先运行 prepare 或 translate。[/]")
        raise typer.Exit(1)

    manifest = store.load_manifest()
    source_lang = manifest.get("source_lang") or config.source_lang
    if source_lang != "ja":
        console.print(f"[yellow]仅 JA 源语言支持 pick-names（当前 source_lang={source_lang}）。[/]")
        return

    pair = f"{config.source_lang}->{config.target_lang}"
    gstore = GlossaryStore(store.glossary_path, pair=pair)
    try:
        # 1) 加载/补全书级 name_lookup_cache（caller-owns-lock：本命令持锁）
        cache_path = os.path.join(store.run_dir, "name_lookup_cache.json")
        with store.lock():
            cache = load_lookup_cache(str(cache_path))
            # 收集 glossary 中 PERSON 条目带 reading 的条目（retired 噪音條目
            # 不參與——pick-names 不得把已停用條目復活為 conflict）
            terms = [
                t
                for t in gstore.all_terms()
                if t.type == "PERSON" and t.reading and t.status != "retired"
            ]
            # 对 cache 中缺失的 reading 跑联网查询
            reading_gender: dict[str, str] = {}
            for t in terms:
                reading_gender.setdefault(t.reading, "m" if t.gender == "男" else "f")
            pending = sorted(r for r in reading_gender if r not in cache)
            fetched = 0
            for reading in pending:
                if fetched >= MAX_LOOKUP_REQUESTS_PER_RUN:
                    store.log_event(
                        "lookup_budget_capped",
                        host="pon-navi.net",
                        cap=MAX_LOOKUP_REQUESTS_PER_RUN,
                        pending=len(pending) - fetched,
                    )
                    break
                result = lookup_ja_reading(reading, gender=reading_gender[reading])
                fetched += 1
                if result.status == "unavailable":
                    store.log_event(
                        "lookup_unavailable",
                        host="pon-navi.net",
                        status="unavailable",
                        reason=result.reason,
                    )
                else:
                    cache = merge_lookup_cache(cache, reading, result)
            write_lookup_cache(str(cache_path), cache)

        # 2) 逐条 pick + check
        report_rows: list[dict[str, str]] = []
        for term in terms:
            # 从 cache 取 candidates
            cache_entry = cache.get(term.reading) or {}
            lookup_hits = (
                cache_entry.get("candidates", []) if cache_entry.get("status") == "hit" else []
            )
            picked_target, reason = pick(
                term.source, term.reading, term.type, lookup_hits, lang="ja"
            )
            # check：用 cache 证据校验既有 target
            decision = {
                "source": term.source,
                "reading": term.reading,
                "target": picked_target,
                "candidates": lookup_hits,
            }
            flags = check(decision, term.target)

            # 判定 action
            if term.keep or term.provenance == "human":
                action = "manual-wins"
            elif not picked_target:
                action = "keep"
            elif picked_target == term.target:
                action = "keep"
            elif term.status == "ok":
                action = "conflict"
            else:
                action = "replaced" if term.status == "provisional" else "inserted"

            row = {
                "source": term.source,
                "old_target": term.target,
                "picked_target": picked_target,
                "reason": reason,
                "action": action,
            }
            if flags:
                row["flags"] = ",".join(flags)
            report_rows.append(row)

        # 3) 输出报告
        if not apply:
            table = Table(title="术语选名报告（dry-run）")
            for col in ("source", "old_target", "picked_target", "reason", "action", "flags"):
                table.add_column(col)
            for row in report_rows:
                table.add_row(
                    row["source"],
                    row["old_target"],
                    row["picked_target"],
                    row["reason"],
                    row["action"],
                    row.get("flags", ""),
                )
            console.print(table)
            console.print(
                f"[dim]共 {len(report_rows)} 条 PERSON 条目"
                f"（dry-run：glossary.db 零写入；name_lookup_cache 快照已更新）。[/]"
            )
            return

        # 4) --apply：经 validate_term_claim 收敛写入
        applied = 0
        for term in terms:
            if term.keep or term.provenance == "human":
                continue  # manual 永远赢
            cache_entry = cache.get(term.reading) or {}
            lookup_hits = (
                cache_entry.get("candidates", []) if cache_entry.get("status") == "hit" else []
            )
            picked_target, _reason = pick(
                term.source, term.reading, term.type, lookup_hits, lang="ja"
            )
            if not picked_target or picked_target == term.target:
                continue  # 无变化
            # 构建待写入 term
            new_term = GlossaryTerm(
                source=term.source,
                target=picked_target,
                reading=term.reading,
                type=term.type,
                type_secondary=term.type_secondary,
                gender=term.gender,
                aliases=term.aliases,
                first_chapter=term.first_chapter,
                note=term.note,
                status="ok",
                provenance=term.provenance,
            )
            try:
                validated = gstore.validate_term_claim(new_term, writer="manual")
            except ValueError as e:
                store.log_event(
                    "pick_names_rejected",
                    source=term.source,
                    reason=str(e),
                )
                continue
            if term.status == "provisional":
                result = gstore.upsert_term(validated, replace_provisional=True)
            else:
                result = gstore.upsert_term(validated)
            if result in ("replaced", "inserted", "conflict"):
                applied += 1
            store.log_event(
                "pick_names_applied",
                source=term.source,
                old_target=term.target,
                new_target=picked_target,
                result=result,
            )
        console.print(f"[green]pick-names --apply 完成[/]：处理 {applied} 条。")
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
    fmt: str | None = typer.Option(
        None,
        "--format",
        help="导出格式：epub / txt / html / markdown / pdf / docx；默认随输入（.docx→docx，其余→epub）",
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
    fmt = _resolve_output_format(input, fmt)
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
    note_kinds = config.enabled_editor_note_kinds()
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
                editor_note_kinds=note_kinds,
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
                editor_note_kinds=note_kinds,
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
    from .glossary.review_loop import build_canonical_update
    try:
        # canonical edit 是顯式改掛工具（衝突解鈴 + 可新建 master）：
        # 沿用舊語義，不套 nlp-fix fix 的衝突/未註冊閘。
        # 單一 build_canonical_update 調用（含 extra_aliases），不再二次 load/append。
        canon = store.load_canonical() or {
            "version": 1,
            "characters": {},
            "terms": {},
            "conflicts": [],
        }
        built = build_canonical_update(
            canon,
            source,
            canonical_name,
            type_,
            error_on_conflict=False,
            require_registered=False,
            extra_aliases=aliases,
        )
        store.save_canonical(built)
    except ValueError as e:
        console.print(f"[red]错误：{e}[/]")
        raise typer.Exit(2)

    console.print(
        f"[green]已更新 canonical「{canonical_name}」，manual:true；"
        f"重 merge 将在下次归并触发。[/]"
    )


@character_app.command("merge")
def character_merge(
    input: str = typer.Argument(..., help="已建立翻译状态的源文件"),
) -> None:
    """重跑角色/术语终局归并（reduce），刷新 analysis.json 角色圣经。

    仅跑 reduce（extract/dialog 关），不重跑逐章提取与对话预填。
    """
    from .pipeline.orchestrator import Orchestrator

    _require_input_file(input)
    config = _load_config()
    orch = Orchestrator(config)
    try:
        store = orch.run_understanding(
            input,
            extract=False,
            dialog=False,
            reduce=True,
        )
    except (IngestError, ImportError, OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None
    analysis = store.load_analysis() or {}
    console.print(
        f"[green]角色归并完成：{len(analysis.get('characters') or [])} 个角色，"
        f"{len(analysis.get('terms') or [])} 个术语。[/]"
    )


@app.command("regional-build", rich_help_panel="术语库")
def regional_build(
    vendor: str | None = typer.Option(
        None,
        "--vendor",
        help="localization-tw 目錄；預設 LOCALIZATION_TW_PATH 或相鄰 repo",
    ),
    db: str | None = typer.Option(
        None,
        "--db",
        help="要重建的單一 regional sqlite；預設 config regional.db_path 或 state/regional_reference.db",
    ),
) -> None:
    """從 vendor 離線文件重建 regional 參考詞庫（不做網路下載）。"""
    from pathlib import Path

    from .regional.store import seed_from_vendor

    config = _load_config() if (vendor is None or db is None) else None
    regional_cfg = config.regional if config is not None else None
    vendor_path = (
        vendor
        or (regional_cfg.vendor_path if regional_cfg is not None else "")
        or os.environ.get("LOCALIZATION_TW_PATH")
    )
    if not vendor_path:
        vendor_path = str(
            Path(__file__).resolve().parents[1].parent
            / "github.ai.translate.localization-tw"
        )
    db_path = db or (
        regional_cfg.db_path if regional_cfg is not None else "state/regional_reference.db"
    )
    try:
        counts = seed_from_vendor(db_path, vendor_path)
    except (OSError, ValueError) as error:
        console.print(f"[red]错误：{error}[/]")
        raise typer.Exit(1) from None
    pairs = "、".join(f"{pair}: {count}" for pair, count in counts.items()) or "0"
    console.print(f"[green]regional DB 已重建[/]：{db_path}（{pairs}）")


app.add_typer(glossary_app, name="glossary", rich_help_panel="术语库")
app.add_typer(canonical_app, name="canonical", rich_help_panel="术语库")
app.add_typer(character_app, name="character", rich_help_panel="角色身份")
app.add_typer(nlp_app, name="nlp", rich_help_panel="NLP 標注")
app.add_typer(nlp_fix_app, name="nlp-fix", rich_help_panel="nlp-fix 匯出/匯入")
app.add_typer(speech_app, name="speech", rich_help_panel="角色語用")


def main() -> None:
    """启动 Typer 命令行应用。"""
    app()


if __name__ == "__main__":
    main()

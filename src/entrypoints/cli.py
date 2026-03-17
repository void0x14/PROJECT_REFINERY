import argparse
import logging
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import List, Tuple

from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table
from rich.text import Text

from src.domain.model import ConfigValidationError, RefineryConfig
from src.domain.service import RefineryService
from src.infrastructure.analyzer import SystemVideoAnalyzer
from src.infrastructure.database import SqliteVideoRepository
from src.infrastructure.file_manager import NativeFileManager


def setup_logging(config: RefineryConfig, console: Console) -> logging.Logger:
    """Configure logging with RichHandler."""
    logger = logging.getLogger("refinery")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    rich_handler = RichHandler(
        console=console,
        show_time=False,
        show_path=False,
        rich_tracebacks=True,
        level=logging.WARNING,
    )
    rich_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(rich_handler)

    if config.LOG_FILE:
        try:
            from logging.handlers import RotatingFileHandler

            file_handler = RotatingFileHandler(config.LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=3)
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
            logger.addHandler(file_handler)
        except (IOError, OSError) as exc:
            logger.warning(f"Could not create log file: {exc}")

    return logger


def check_dependencies() -> Tuple[bool, List[str]]:
    """Check FFmpeg/FFprobe availability."""
    errors = []
    for tool in ["ffmpeg", "ffprobe"]:
        try:
            result = subprocess.run(
                [tool, "-version"],
                capture_output=True,
                timeout=5,
                encoding="utf-8",
                errors="ignore",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            if result.returncode != 0:
                errors.append(f"{tool} returned error")
        except FileNotFoundError:
            errors.append(f"{tool} not found in PATH")
        except subprocess.TimeoutExpired:
            errors.append(f"{tool} check timed out")
        except subprocess.SubprocessError as exc:
            errors.append(f"{tool} check failed: {exc}")
    return (len(errors) == 0, errors)


def format_bytes(byte_count: int) -> str:
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if byte_count < 1024:
            return f"{byte_count:.2f} {unit}"
        byte_count /= 1024
    return f"{byte_count:.2f} PB"


def create_stats_panel(stats: dict) -> Panel:
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("📁 Files Indexed", str(stats.get("files_indexed", 0)))
    table.add_row("👻 Missing Files", str(stats.get("missing_files", 0)))
    table.add_row("🔍 Exact Duplicates", str(stats.get("exact_duplicates", 0)))
    table.add_row("🎬 Visual Duplicates", str(stats.get("visual_duplicates", 0)))
    table.add_row("⚠️ Broken Files", str(stats.get("broken_files", 0)))
    table.add_row("❌ Processing Errors", str(stats.get("processing_errors", 0)))
    table.add_row("💾 Space Reclaimed", format_bytes(stats.get("space_reclaimed", 0)))
    table.add_row("📂 Files Organized", str(stats.get("files_organized", 0)))
    return Panel(table, title="[bold yellow]📊 Statistics", border_style="yellow")


def main() -> int:
    console = Console()

    parser = argparse.ArgumentParser(
        description="THE REFINERY v0.1.0 - Video Deduplication Tool (Hexagonal)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m src.entrypoints.cli --path /videos                    # Dry-run (safe)
  python -m src.entrypoints.cli --path /videos --no-dry-run       # LIVE mode
        """,
    )

    parser.add_argument("--path", "-p", type=str, required=True, help="Video directory")
    parser.add_argument("--db", "-d", type=str, default=None, help="Database path")
    parser.add_argument("--log", "-l", type=str, default=None, help="Log file")
    parser.add_argument("--no-dry-run", action="store_true", default=False, help="LIVE mode")
    parser.add_argument("--threshold", type=int, default=10, help="pHash threshold")

    args = parser.parse_args()

    try:
        config = RefineryConfig(
            LOG_FILE=args.log,
            DRY_RUN=not args.no_dry_run,
            PHASH_THRESHOLD=args.threshold,
            MAX_WORKERS=os.cpu_count() or 4,
        )
        config.validate()
    except ConfigValidationError as exc:
        console.print(f"[red]Config error: {exc}[/]")
        return 1

    logger = setup_logging(config, console)

    console.print("[dim]Checking dependencies...[/]")
    deps_ok, dep_errors = check_dependencies()
    if not deps_ok:
        console.print("[red]Dependency check failed:[/]")
        for err in dep_errors:
            console.print(f"  [red]• {err}[/]")
        return 1
    console.print("[green]✓ Dependencies OK[/]\n")

    source_dir = Path(args.path).resolve()
    if not source_dir.exists() or not source_dir.is_dir():
        console.print(f"[red]Error: Invalid path: {source_dir}[/]")
        return 1

    db_path = args.db or str(source_dir / "refinery.db")

    mode = "[bold red]🔴 LIVE MODE[/]" if not config.DRY_RUN else "[bold yellow]🔒 DRY-RUN MODE[/]"
    console.print(
        Panel.fit(
            f"[bold cyan]THE REFINERY v0.1.0 (Hexagonal)[/]\n[dim]Video Deduplication Tool[/]\n{mode}",
            border_style="cyan",
        )
    )
    console.print()

    if config.DRY_RUN:
        console.print("[yellow]⚠️ Dry-run: No files modified. Use --no-dry-run for live mode.[/]\n")

    shutdown_flag = threading.Event()
    repo = None

    def signal_handler(sig, frame):
        if shutdown_flag.is_set():
            return
        shutdown_flag.set()
        console.print("\n[bold red]Interrupted! Closing database safely...[/]")
        if repo:
            try:
                repo.close()
            except Exception:
                pass
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    if sys.platform != "win32":
        signal.signal(signal.SIGTERM, signal_handler)

    try:
        repo = SqliteVideoRepository(
            db_path,
            config.BATCH_SIZE,
            config.SQLITE_CACHE_SIZE,
            config.SQLITE_BUSY_TIMEOUT,
            logger,
        )
        analyzer = SystemVideoAnalyzer(config.FFMPEG_TIMEOUT)
        fs = NativeFileManager(str(source_dir), config, logger)
        service = RefineryService(config, repo, analyzer, fs, logger)

        pipeline_aborted = False
        abort_message = "Pipeline aborted during pre-checks."

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=console,
            expand=True,
        ) as progress:
            task_mapping = {}
            active_phase = None

            for event in service.run_pipeline(str(source_dir)):
                if shutdown_flag.is_set():
                    break

                phase = event["phase"]
                status = event["status"]
                msg = event["message"]

                if status == "abort":
                    pipeline_aborted = True
                    abort_message = msg
                    break

                phase_colors = {"1": "cyan", "2": "yellow", "3": "magenta", "4": "blue", "5": "cyan"}
                color = phase_colors.get(phase, "white")

                if active_phase is not None and active_phase != phase and active_phase in task_mapping:
                    progress.update(
                        task_mapping[active_phase],
                        completed=100,
                        total=100,
                        description=f"[green]Phase {active_phase} Completed ✓",
                    )
                active_phase = phase

                desc = f"[{color}]Phase {phase}: {msg}"
                if len(desc) > 80:
                    desc = desc[:77] + "..."

                if status == "start":
                    total = event.get("total")
                    task_mapping[phase] = progress.add_task(desc, total=total)
                elif status == "progress":
                    task_id = task_mapping.get(phase)
                    if task_id is not None:
                        completed = event.get("completed", 0)
                        total = event.get("total")
                        progress.update(task_id, completed=completed, total=total, description=desc)
                elif status == "done":
                    task_id = task_mapping.get(phase)
                    if task_id is not None:
                        progress.update(
                            task_id,
                            completed=100,
                            total=100,
                            description=f"[green]Phase {phase}: {msg} ✓",
                        )

        if pipeline_aborted:
            console.print(f"[bold red]{abort_message}[/]")
            return 1

        console.print()
        console.print(create_stats_panel(service.stats))

        total_dupes = service.stats.get("exact_duplicates", 0) + service.stats.get("visual_duplicates", 0)
        summary = Text()
        summary.append("\n✅ Refinement Complete!\n", style="bold green")
        summary.append(f"   • {total_dupes} duplicates ", style="dim")
        summary.append("would be " if config.DRY_RUN else "", style="dim")
        summary.append("eliminated\n", style="dim")
        summary.append(f"   • {format_bytes(service.stats.get('space_reclaimed', 0))} ", style="dim")
        summary.append("would be " if config.DRY_RUN else "", style="dim")
        summary.append("reclaimed\n", style="dim")

        if config.DRY_RUN:
            summary.append("\n[yellow]💡 Run with --no-dry-run to apply changes.[/]\n", style="yellow")

        console.print(Panel(summary, border_style="green"))
        return 0

    except KeyboardInterrupt:
        console.print("\n\n[yellow]Cancelled. Progress saved.[/]")
        return 0
    except Exception as exc:
        logger.error(f"Fatal: {exc}", exc_info=True)
        console.print(f"[red]Error: {exc}[/]")
        return 1
    finally:
        if repo and not shutdown_flag.is_set():
            try:
                repo.close()
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())

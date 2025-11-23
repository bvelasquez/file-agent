"""CLI interface for file agent."""

import os
import sys
import signal
import logging
from pathlib import Path
from datetime import datetime

import click
import yaml
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn, TimeElapsedColumn
from rich.panel import Panel
from rich.table import Table

from .agent import FileOrganizerAgent
from .database import FileMetadataCache
from .file_scanner import FileScanner
from .organizer import FileOrganizer
from .reporter import ReportGenerator

console = Console()

# Global flag for cancellation
_cancelled = False


def signal_handler(signum, frame):
    """Handle Ctrl+C (SIGINT) to cancel operations gracefully."""
    global _cancelled
    _cancelled = True
    console.print("\n[yellow]⚠ Cancellation requested. Finishing current operation and exiting...[/yellow]")
    raise KeyboardInterrupt("Operation cancelled by user")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)


def load_settings(settings_path: str) -> dict:
    """
    Load settings from YAML file.
    
    Args:
        settings_path: Path to settings YAML file
    
    Returns:
        Settings dictionary
    """
    settings_file = Path(settings_path)
    if not settings_file.exists():
        raise FileNotFoundError(f"Settings file not found: {settings_path}")
    
    with open(settings_file, 'r') as f:
        settings = yaml.safe_load(f)
    
    # Get API key from environment if not in settings
    if 'groq_api_key' not in settings or settings['groq_api_key'] == "your-groq-api-key-here":
        api_key = os.getenv('GROQ_API_KEY')
        if not api_key:
            raise ValueError(
                "Groq API key not found. Set it in settings.yaml or GROQ_API_KEY environment variable."
            )
        settings['groq_api_key'] = api_key
    
    return settings


def organize_folder(folder_config: dict, settings: dict, force_reindex: bool, dry_run: bool, verbose: bool, test: bool = False):
    """
    Organize a single folder.
    
    Args:
        folder_config: Folder configuration dictionary
        settings: Global settings dictionary
        force_reindex: Whether to force re-indexing
        dry_run: Whether to only preview changes
        verbose: Whether to print verbose output
    """
    global _cancelled
    
    if _cancelled:
        return
    
    folder_path = folder_config.get('path')
    if not folder_path:
        print(f"Error: No path specified in folder config")
        return
    
    folder_path = Path(folder_path).resolve()
    if not folder_path.exists():
        print(f"Error: Folder does not exist: {folder_path}")
        return
    
    # Show folder info
    skip_subfolders = folder_config.get('skip_subfolders', False)
    folder_desc = f"[bold cyan]Organizing:[/bold cyan] {folder_path}"
    if skip_subfolders:
        folder_desc += "\n[yellow]⚠ Root folder only (subfolders skipped)[/yellow]"
    console.print(Panel(folder_desc, border_style="cyan"))
    
    # Initialize cache
    cache = FileMetadataCache(str(folder_path))
    
    # Check if cache exists and should be cleared
    cache_file = Path(cache.cache_path)
    if force_reindex and cache_file.exists():
        with console.status("[yellow]Clearing cache...", spinner="dots"):
            cache.clear_cache()
        console.print("[green]✓[/green] Cache cleared")
    
    # Scan files with progress
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("[cyan]Scanning files...", total=None)
        scanner = FileScanner(str(folder_path), cache, folder_config)
        files, folder_groups = scanner.scan_folder(force_reindex=force_reindex)
        
        # Test mode: limit to first 100 files
        if test:
            original_count = len(files)
            files = files[:100]
            console.print(f"[yellow]⚠ TEST MODE: Processing only {len(files)} of {original_count} files[/yellow]")
        
        progress.update(task, completed=True, description=f"[green]✓[/green] Found {len(files)} files")
        
        if folder_groups:
            console.print(f"[dim]Detected {len(folder_groups)} grouped folder(s) that will stay together[/dim]")
    
    if not files:
        console.print("[yellow]No files to organize.[/yellow]")
        cache.close()
        return
    
    # Initialize agent
    with console.status("[cyan]Initializing AI agent...", spinner="dots"):
        try:
            agent = FileOrganizerAgent(
                groq_api_key=settings['groq_api_key'],
                cache=cache,
                model_name=settings.get('model'),
            )
        except Exception as e:
            console.print(f"[red]Error initializing agent: {e}[/red]")
            cache.close()
            return
    
    console.print("[green]✓[/green] AI agent ready")
    
    # Analyze files and create organization plan
    console.print("\n[bold cyan]Analyzing files with AI...[/bold cyan]")
    
    if _cancelled:
        console.print("[yellow]Operation cancelled[/yellow]")
        cache.close()
        return
    
    try:
        plan_result = agent.analyze_and_categorize_files(
            files, 
            folder_groups=folder_groups,
            progress_callback=console if not verbose else None
        )
        
        if _cancelled:
            console.print("[yellow]Operation cancelled[/yellow]")
            cache.close()
            return
        
        organization_plan = plan_result.get('organization_plan', [])
        folder_structure = plan_result.get('folder_structure', [])
    except KeyboardInterrupt:
        console.print("[yellow]Operation cancelled by user[/yellow]")
        cache.close()
        raise
    except Exception as e:
        console.print(f"[red]Error creating organization plan: {e}[/red]")
        cache.close()
        return
    
    console.print(f"[green]✓[/green] Created organization plan for {len(organization_plan)} files")
    console.print(f"[dim]Folders to create: {', '.join(folder_structure[:10])}{'...' if len(folder_structure) > 10 else ''}[/dim]")
    
    if dry_run:
        console.print("\n[bold yellow]⚠ DRY RUN MODE - No changes will be made[/bold yellow]\n")
    
    # Execute organization with progress
    console.print("\n[bold cyan]Organizing files...[/bold cyan]")
    organizer = FileOrganizer(str(folder_path), cache)
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
    ) as progress:
        task = progress.add_task("[cyan]Processing files...", total=len(organization_plan))
        
        if _cancelled:
            console.print("[yellow]Operation cancelled[/yellow]")
            cache.close()
            return
        
        try:
            stats = organizer.organize_files(
                organization_plan, 
                dry_run=dry_run, 
                progress_callback=lambda: progress.update(task, advance=1) if not verbose and not _cancelled else None
            )
            if not _cancelled:
                progress.update(task, completed=True, description="[green]✓[/green] Organization complete")
        except KeyboardInterrupt:
            console.print("[yellow]Operation cancelled by user[/yellow]")
            cache.close()
            raise
    
    # Show summary table
    summary_table = Table(title="Organization Summary", show_header=True, header_style="bold cyan")
    summary_table.add_column("Metric", style="cyan")
    summary_table.add_column("Count", justify="right", style="green")
    
    summary_table.add_row("Files Processed", str(stats['total_files']))
    summary_table.add_row("Files Moved", str(stats['moved']))
    summary_table.add_row("Files Renamed", str(stats['renamed']))
    summary_table.add_row("Duplicates Found", str(stats['duplicates']))
    summary_table.add_row("Copied to Deletions", str(stats.get('copied_to_deletions', 0)))
    if stats['errors'] > 0:
        summary_table.add_row("Errors", f"[red]{stats['errors']}[/red]")
    
    console.print("\n")
    console.print(summary_table)
    
    # Generate reports
    if not dry_run:
        with console.status("[cyan]Generating reports...", spinner="dots"):
            reporter = ReportGenerator(str(folder_path))
            operations_log = organizer.get_operations_log()
            md_content, html_content = reporter.generate_report(
                stats,
                operations_log,
                organization_plan,
            )
            reporter.save_reports(md_content, html_content)
        console.print("[green]✓[/green] Reports generated")
    
    cache.close()
    
    console.print(f"\n[bold green]✓ Completed organizing: {folder_path}[/bold green]")


def build_yaml_from_path(base_path: str, output_dir: str = None) -> str:
    """
    Build a YAML settings file from all subdirectories in the given path.
    
    Args:
        base_path: Path to scan for subdirectories
        output_dir: Directory to save the YAML file (defaults to current directory)
    
    Returns:
        Path to the created YAML file
    """
    base_path = Path(base_path).resolve()
    
    if not base_path.exists():
        raise FileNotFoundError(f"Path does not exist: {base_path}")
    
    if not base_path.is_dir():
        raise ValueError(f"Path is not a directory: {base_path}")
    
    # Get all subdirectories
    subdirs = [d for d in base_path.iterdir() if d.is_dir()]
    
    if not subdirs:
        console.print(f"[yellow]⚠ No subdirectories found in {base_path}[/yellow]")
        return None
    
    # Sort subdirectories by name
    subdirs.sort(key=lambda x: x.name)
    
    # Create folders list with default configuration
    folders = []
    for subdir in subdirs:
        folders.append({
            'path': str(subdir),
            'ignore_file_types': [".tmp", ".log", ".cache"],
            'ignore_list': [".git", ".DS_Store"],
            'extensions_to_ignore': [".bak", ".old", ".swp"]
        })
    
    # Create YAML structure
    yaml_data = {
        'folders': folders,
        'groq_api_key': "",
        # Optional: Model configuration
        # 'model': "openai/gpt-oss-120b",
        # 'temperature': 0.7
    }
    
    # Generate filename with timestamp
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    filename = f"{timestamp}.settings.yaml"
    
    # Determine output directory
    if output_dir:
        output_path = Path(output_dir) / filename
    else:
        output_path = Path.cwd() / filename
    
    # Write YAML file
    with open(output_path, 'w') as f:
        f.write("# File Agent Settings Configuration\n")
        f.write("# Each folder to be organized should have its own configuration\n")
        f.write("# Generated automatically from subdirectories\n\n")
        yaml.dump(yaml_data, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
    
    console.print(f"[green]✓[/green] Created YAML file: {output_path}")
    console.print(f"[dim]Found {len(folders)} subdirectories[/dim]")
    
    return str(output_path)


@click.command()
@click.argument('settings', type=click.Path(exists=True), required=False)
@click.option('--build-yaml', is_flag=True, help='Build a YAML file from subdirectories in the given path')
@click.option('--path', type=click.Path(exists=True), help='Path to scan for subdirectories (required with --build-yaml)')
@click.option('--force-reindex', is_flag=True, help='Clear cache and re-index all files')
@click.option('--dry-run', is_flag=True, help='Preview changes without executing')
@click.option('--verbose', '-v', is_flag=True, help='Show verbose output')
@click.option('--test', is_flag=True, help='Test mode: Only process first 100 files for faster testing')
@click.option('--debug', is_flag=True, help='Enable debug logging')
def main(settings: str, build_yaml: bool, path: str, force_reindex: bool, dry_run: bool, verbose: bool, test: bool, debug: bool):
    """
    File Agent - AI-powered file organization tool.
    
    Organizes files in folders specified in SETTINGS YAML file.
    
    Use --build-yaml with --path to generate a YAML file from subdirectories.
    """
    global _cancelled
    _cancelled = False
    
    # Set up signal handler for Ctrl+C
    signal.signal(signal.SIGINT, signal_handler)
    
    # Set logging level
    if debug:
        logging.getLogger().setLevel(logging.DEBUG)
        logging.getLogger('file_agent').setLevel(logging.DEBUG)
    else:
        logging.getLogger().setLevel(logging.INFO)
        logging.getLogger('file_agent').setLevel(logging.INFO)
    
    # Handle build-yaml mode
    if build_yaml:
        if not path:
            console.print("[red]Error: --path is required when using --build-yaml[/red]")
            sys.exit(1)
        
        try:
            output_file = build_yaml_from_path(path)
            if output_file:
                console.print(f"\n[bold green]✓ YAML file created successfully![/bold green]")
                console.print(f"[dim]You can now edit {output_file} and use it with the file agent[/dim]")
            else:
                sys.exit(1)
        except Exception as e:
            console.print(f"[red]Error building YAML file: {e}[/red]")
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)
        return
    
    # Normal operation mode - requires settings file
    if not settings:
        console.print("[red]Error: SETTINGS file is required (or use --build-yaml with --path)[/red]")
        sys.exit(1)
    
    try:
        # Load settings
        if verbose:
            print(f"Loading settings from: {settings}")
        
        settings_dict = load_settings(settings)
        
        # Get folders to organize
        folders = settings_dict.get('folders', [])
        if not folders:
            print("Error: No folders specified in settings.yaml")
            sys.exit(1)
        
        if verbose:
            print(f"Found {len(folders)} folder(s) to organize\n")
        
        # Organize each folder
        for i, folder_config in enumerate(folders, 1):
            if len(folders) > 1:
                console.print(f"\n[bold cyan]Folder {i} of {len(folders)}[/bold cyan]")
            
            if _cancelled:
                console.print("[yellow]Operation cancelled by user[/yellow]")
                break
            
            try:
                organize_folder(
                    folder_config,
                    settings_dict,
                    force_reindex,
                    dry_run,
                    verbose,
                    test,
                )
            except KeyboardInterrupt:
                console.print("[yellow]Operation cancelled by user[/yellow]")
                _cancelled = True
                break
            except Exception as e:
                console.print(f"[red]Error organizing folder: {e}[/red]")
                if verbose:
                    import traceback
                    traceback.print_exc()
                continue
        
        if not _cancelled:
            console.print("\n[bold green]✓ File organization complete![/bold green]")
        else:
            console.print("\n[yellow]⚠ Operation was cancelled[/yellow]")
            sys.exit(130)  # Standard exit code for SIGINT
    
    except KeyboardInterrupt:
        console.print("\n[yellow]⚠ Operation cancelled by user[/yellow]")
        sys.exit(130)  # Standard exit code for SIGINT
    except Exception as e:
        print(f"Error: {e}")
        if verbose:
            import traceback
            traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()


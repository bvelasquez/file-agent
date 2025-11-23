# File Agent

AI-powered file organization tool using Agno framework and Groq API. Automatically categorizes, organizes, and renames files based on intelligent analysis.

## Features

- 🤖 **AI-Powered Organization**: Uses Groq LLM to intelligently categorize files
- 📁 **Smart Categorization**: Automatically organizes files into logical folders (Documents, Images, Videos, Receipts, etc.)
- 🔄 **Duplicate Detection**: Identifies duplicate files using MD5 hashing
- 📝 **File Renaming**: Suggests and applies better, descriptive filenames
- 💾 **Efficient Caching**: SQLite cache for fast lookups and incremental updates
- 📊 **Detailed Reports**: Generates both Markdown and HTML reports
- ⚙️ **Flexible Configuration**: YAML-based settings with per-folder configuration
- 🚀 **Fast Setup**: Uses `uv` for quick dependency management

## Requirements

- Python 3.10 or higher
- `uv` package manager ([Installation Guide](https://docs.astral.sh/uv/))
- Groq API key ([Get one here](https://console.groq.com/))

## Installation

1. **Install uv** (if not already installed):
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. **Clone or navigate to the project**:
   ```bash
   cd file-agent
   ```

3. **Install dependencies**:
   ```bash
   uv sync
   ```

4. **Activate the virtual environment**:
   ```bash
   source .venv/bin/activate  # On macOS/Linux
   # or
   .venv\Scripts\activate  # On Windows
   ```

## Configuration

1. **Copy the settings template**:
   ```bash
   cp settings.yaml settings.local.yaml
   ```

2. **Edit `settings.local.yaml`**:
   ```yaml
   folders:
     - path: "/path/to/organize"
       ignore_file_types: [".tmp", ".log"]
       ignore_list: ["folder_to_ignore", "file.txt"]
       extensions_to_ignore: [".bak", ".old"]
   
   groq_api_key: "your-groq-api-key-here"
   ```

   Or set the API key via environment variable:
   ```bash
   export GROQ_API_KEY="your-api-key"
   ```

## Usage

### Basic Usage

After installation, you can run the file agent using `uv run`:

```bash
uv run file-agent settings.yaml
```

Or activate the virtual environment first:

```bash
source .venv/bin/activate  # On macOS/Linux
file-agent settings.yaml
```

### Options

- `--force-reindex`: Clear cache and re-index all files
- `--dry-run`: Preview changes without executing
- `--verbose` or `-v`: Show detailed output

### Examples

**Preview changes before organizing**:
```bash
uv run file-agent settings.yaml --dry-run --verbose
```

**Force re-index a folder**:
```bash
uv run file-agent settings.yaml --force-reindex
```

**Organize with verbose output**:
```bash
uv run file-agent settings.yaml --verbose
```

**Organize multiple folders**:
```yaml
folders:
  - path: "/Users/barry/Documents/Downloads"
    ignore_list: [".DS_Store"]
  - path: "/Users/barry/Desktop"
    extensions_to_ignore: [".tmp"]
```

## How It Works

1. **Scanning**: Scans the specified folder and extracts file metadata (name, size, type, hash)
2. **Caching**: Stores metadata in SQLite cache (one cache per folder in parent directory)
3. **Analysis**: Uses Groq LLM to analyze files and create organization plan
4. **Organization**: Creates folders, moves files, renames files, handles duplicates
5. **Reporting**: Generates Markdown and HTML reports in the organized folder

## Cache Management

- Each folder has its own cache file: `.file_agent_cache_{folder_name}.db`
- Cache is stored in the parent folder of the organized folder
- Deleting a cache file will cause that folder to be re-indexed on next run
- Use `--force-reindex` to clear cache and re-index

## Settings Reference

### Folder Configuration

- `path`: Path to the folder to organize (required)
- `ignore_file_types`: List of file type patterns to ignore
- `ignore_list`: List of file/folder names to ignore (blacklist)
- `extensions_to_ignore`: List of file extensions to ignore

### Global Configuration

- `groq_api_key`: Your Groq API key (or use `GROQ_API_KEY` env var)
- `model`: Optional Groq model name (default: "openai/gpt-oss-120b" - Groq 120)

## Project Structure

```
file-agent/
├── pyproject.toml          # Project configuration
├── settings.yaml           # Settings template
├── README.md
├── src/
│   └── file_agent/
│       ├── __init__.py
│       ├── cli.py          # CLI entry point
│       ├── agent.py        # Agno agent implementation
│       ├── file_scanner.py # File metadata extraction
│       ├── database.py     # SQLite cache management
│       ├── organizer.py    # File organization logic
│       ├── reporter.py     # Report generation
│       └── utils.py        # Utility functions
└── tests/
```

## Troubleshooting

### "file-agent: command not found"

Use `uv run` to execute the command:
```bash
uv run file-agent settings.yaml
```

Or activate the virtual environment:
```bash
source .venv/bin/activate
file-agent settings.yaml
```

### "Agno framework is required" error

Make sure dependencies are installed:
```bash
uv sync
uv pip install -e .
```

### "failed to find libmagic" error

On macOS, install libmagic using Homebrew:
```bash
brew install libmagic
```

The tool will still work without libmagic, but MIME type detection will be limited to extension-based detection.

### "Groq API key not found" error

Set your API key in `settings.yaml` or environment variable:
```bash
export GROQ_API_KEY="your-api-key"
```

### Cache issues

Delete the cache file to force re-indexing:
```bash
rm /path/to/parent/.file_agent_cache_*.db
```

Or use the `--force-reindex` flag.

### File permission errors

Ensure you have read/write permissions for the folders you're organizing.

## License

MIT License

## Contributing

Contributions welcome! Please open an issue or submit a pull request.


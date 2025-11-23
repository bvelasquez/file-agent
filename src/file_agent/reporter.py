"""Report generator for file organization results."""

import markdown
from datetime import datetime
from pathlib import Path
from typing import Dict, List


class ReportGenerator:
    """Generates markdown and HTML reports."""
    
    def __init__(self, folder_path: str):
        """
        Initialize report generator.
        
        Args:
            folder_path: Path to the organized folder
        """
        self.folder_path = Path(folder_path).resolve()
    
    def generate_report(
        self,
        stats: Dict,
        operations_log: List[Dict],
        organization_plan: List[Dict],
    ) -> tuple[str, str]:
        """
        Generate markdown and HTML reports.
        
        Args:
            stats: Organization statistics dictionary
            operations_log: List of operations performed
            organization_plan: Original organization plan
        
        Returns:
            Tuple of (markdown_content, html_content)
        """
        md_content = self._generate_markdown(stats, operations_log, organization_plan)
        html_content = self._markdown_to_html(md_content)
        
        return md_content, html_content
    
    def _generate_markdown(
        self,
        stats: Dict,
        operations_log: List[Dict],
        organization_plan: List[Dict],
    ) -> str:
        """Generate markdown report content."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        md = f"""# File Organization Report

**Generated:** {timestamp}  
**Folder:** {self.folder_path}

---

## Summary

- **Total Files Processed:** {stats.get('total_files', 0)}
- **Files Moved:** {stats.get('moved', 0)}
- **Files Renamed:** {stats.get('renamed', 0)}
- **Duplicates Found:** {stats.get('duplicates', 0)}
- **Duplicates Copied to Deletions Folder:** {stats.get('copied_to_deletions', 0)}
- **Errors:** {stats.get('errors', 0)}

---

## Category Breakdown

"""
        
        # Count files by category
        category_counts = {}
        for item in organization_plan:
            category = item.get('category', 'Unknown')
            category_counts[category] = category_counts.get(category, 0) + 1
        
        md += "| Category | File Count |\n"
        md += "|----------|------------|\n"
        for category, count in sorted(category_counts.items()):
            md += f"| {category} | {count} |\n"
        
        md += "\n---\n\n## File Operations\n\n"
        
        # Group operations by type
        moved_files = [op for op in operations_log if op.get('operation') == 'move' and op.get('status') == 'success']
        renamed_files = [op for op in operations_log if op.get('operation') == 'rename' and op.get('status') == 'success']
        duplicates_copied = [op for op in operations_log if op.get('operation') == 'copy_to_deletions' and op.get('status') == 'success']
        duplicates = [op for op in operations_log if op.get('duplicate') is True]
        errors = [op for op in operations_log if op.get('status') == 'error']
        
        if moved_files:
            md += "### Files Moved\n\n"
            md += "| Original Path | New Location | Category |\n"
            md += "|--------------|-------------|----------|\n"
            for op in moved_files[:50]:  # Limit to first 50 for readability
                source = Path(op.get('source', '')).name
                dest = Path(op.get('destination', '')).name
                category = op.get('category', '')
                md += f"| {source} | {dest} | {category} |\n"
            if len(moved_files) > 50:
                md += f"\n*... and {len(moved_files) - 50} more files*\n"
            md += "\n"
        
        if renamed_files:
            md += "### Files Renamed\n\n"
            md += "| Old Name | New Name |\n"
            md += "|----------|----------|\n"
            for op in renamed_files[:50]:
                source = Path(op.get('source', '')).name
                dest = Path(op.get('destination', '')).name
                md += f"| {source} | {dest} |\n"
            if len(renamed_files) > 50:
                md += f"\n*... and {len(renamed_files) - 50} more files*\n"
            md += "\n"
        
        if duplicates_copied:
            md += "### Duplicate Files (Copied to Deletions Folder)\n\n"
            md += "**Note:** Duplicate files are copied to the 'deletions' folder for safety. Original files are still organized normally and are NOT deleted.\n\n"
            md += "| File Path | Copied To |\n"
            md += "|-----------|-----------|\n"
            for op in duplicates_copied[:50]:
                source = Path(op.get('source', '')).name
                dest = Path(op.get('destination', '')).name
                md += f"| {source} | deletions/{dest} |\n"
            if len(duplicates_copied) > 50:
                md += f"\n*... and {len(duplicates_copied) - 50} more duplicates copied*\n"
            md += "\n"
        
        if errors:
            md += "### Errors\n\n"
            md += "| File | Error |\n"
            md += "|------|-------|\n"
            for op in errors:
                source = Path(op.get('source', '')).name
                error_msg = op.get('error', 'Unknown error')
                md += f"| {source} | {error_msg} |\n"
            md += "\n"
        
        md += "---\n\n"
        md += "*Report generated by File Agent*\n"
        
        return md
    
    def _markdown_to_html(self, markdown_content: str) -> str:
        """Convert markdown to HTML."""
        html = markdown.markdown(
            markdown_content,
            extensions=['tables', 'fenced_code'],
        )
        
        # Wrap in HTML document
        html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>File Organization Report</title>
    <style>
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, Cantarell, sans-serif;
            line-height: 1.6;
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
            color: #333;
        }}
        h1 {{
            color: #2c3e50;
            border-bottom: 3px solid #3498db;
            padding-bottom: 10px;
        }}
        h2 {{
            color: #34495e;
            margin-top: 30px;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 20px 0;
        }}
        th, td {{
            border: 1px solid #ddd;
            padding: 12px;
            text-align: left;
        }}
        th {{
            background-color: #3498db;
            color: white;
        }}
        tr:nth-child(even) {{
            background-color: #f2f2f2;
        }}
        code {{
            background-color: #f4f4f4;
            padding: 2px 6px;
            border-radius: 3px;
            font-family: 'Courier New', monospace;
        }}
        .summary {{
            background-color: #ecf0f1;
            padding: 15px;
            border-radius: 5px;
            margin: 20px 0;
        }}
    </style>
</head>
<body>
{html}
</body>
</html>
"""
        return html_doc
    
    def save_reports(self, markdown_content: str, html_content: str):
        """
        Save markdown and HTML reports to the folder.
        
        Args:
            markdown_content: Markdown report content
            html_content: HTML report content
        """
        md_path = self.folder_path / "organization_report.md"
        html_path = self.folder_path / "organization_report.html"
        
        with open(md_path, 'w', encoding='utf-8') as f:
            f.write(markdown_content)
        
        with open(html_path, 'w', encoding='utf-8') as f:
            f.write(html_content)
        
        print(f"Reports saved:")
        print(f"  - {md_path}")
        print(f"  - {html_path}")


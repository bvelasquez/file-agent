"""Detect if files in a folder belong together and should stay grouped."""

from pathlib import Path
from typing import Dict, List, Set, Optional
from collections import defaultdict


class GroupDetector:
    """Detects if files in folders belong together (installers, archives, projects, etc.)."""
    
    # Common installer/package patterns
    INSTALLER_PATTERNS = {
        'setup', 'install', 'installer', 'setup.exe', 'install.exe',
        'uninstall', 'uninstaller', 'readme', 'readme.txt', 'readme.md',
        'license', 'license.txt', 'eula', 'changelog', 'version',
        'app', '.app', '.dmg', '.pkg', '.deb', '.rpm', '.msi',
    }
    
    # Archive extraction patterns
    ARCHIVE_PATTERNS = {
        'extract', 'extracted', 'unzip', 'untar',
    }
    
    # Project file indicators
    PROJECT_INDICATORS = {
        'package.json', 'requirements.txt', 'setup.py', 'pom.xml',
        'build.gradle', 'cargo.toml', 'go.mod', 'composer.json',
        'package.xml', 'project.json', '.git', '.gitignore',
        'makefile', 'cmakelists.txt', 'dockerfile', '.dockerignore',
        'pom.xml', 'build.xml', 'gradlew', 'gradlew.bat',
    }
    
    # Application bundle indicators
    APP_BUNDLE_INDICATORS = {
        '.app', '.exe', '.dmg', '.pkg', 'contents', 'macos', 'info.plist',
    }
    
    @staticmethod
    def detect_grouped_folder(folder_path: Path, files_in_folder: List[Dict]) -> Optional[Dict]:
        """
        Detect if a folder contains files that should stay together.
        
        Args:
            folder_path: Path to the folder
            files_in_folder: List of file metadata dictionaries in this folder
        
        Returns:
            Dictionary with grouping info if detected, None otherwise
        """
        if not files_in_folder:
            return None
        
        folder_name_lower = folder_path.name.lower()
        file_names = [f.get('name', '').lower() for f in files_in_folder]
        file_extensions = [f.get('extension', '').lower() for f in files_in_folder]
        
        # Check for installer/package patterns
        if GroupDetector._is_installer_package(folder_name_lower, file_names, file_extensions):
            return {
                'type': 'installer',
                'reason': 'Contains installer files (setup, install, readme, license, etc.)',
                'keep_together': True,
            }
        
        # Check for extracted archive
        if GroupDetector._is_extracted_archive(folder_name_lower, file_names):
            return {
                'type': 'archive',
                'reason': 'Appears to be extracted archive contents',
                'keep_together': True,
            }
        
        # Check for project folder
        if GroupDetector._is_project_folder(file_names):
            return {
                'type': 'project',
                'reason': 'Contains project files (package.json, requirements.txt, etc.)',
                'keep_together': True,
            }
        
        # Check for application bundle
        if GroupDetector._is_app_bundle(folder_name_lower, file_names, file_extensions):
            return {
                'type': 'application',
                'reason': 'Appears to be an application bundle',
                'keep_together': True,
            }
        
        # Check for common file grouping patterns
        if GroupDetector._has_grouping_indicators(file_names, len(files_in_folder)):
            return {
                'type': 'grouped',
                'reason': 'Files appear to belong together based on naming patterns',
                'keep_together': True,
            }
        
        return None
    
    @staticmethod
    def _is_installer_package(folder_name: str, file_names: List[str], extensions: List[str]) -> bool:
        """Check if folder contains installer/package files."""
        # Check folder name
        if any(pattern in folder_name for pattern in GroupDetector.INSTALLER_PATTERNS):
            return True
        
        # Check for installer file patterns
        installer_count = sum(1 for name in file_names if any(pattern in name for pattern in GroupDetector.INSTALLER_PATTERNS))
        if installer_count >= 2:  # Multiple installer-related files
            return True
        
        # Check for installer extensions
        installer_extensions = {'.exe', '.msi', '.dmg', '.pkg', '.deb', '.rpm', '.app'}
        if any(ext in installer_extensions for ext in extensions):
            # If has installer extension + readme/license, likely installer
            has_readme = any('readme' in name or 'license' in name for name in file_names)
            if has_readme:
                return True
        
        return False
    
    @staticmethod
    def _is_extracted_archive(folder_name: str, file_names: List[str]) -> bool:
        """Check if folder appears to be extracted archive contents."""
        # Check folder name
        if any(pattern in folder_name for pattern in GroupDetector.ARCHIVE_PATTERNS):
            return True
        
        # Check for archive-like structure (many files, no clear organization)
        # This is a heuristic - if folder has many files and no clear project structure
        if len(file_names) > 5:
            # Check if it looks like extracted content (mixed file types, no project files)
            has_project_files = any(
                any(indicator in name for indicator in GroupDetector.PROJECT_INDICATORS)
                for name in file_names
            )
            if not has_project_files:
                # Could be extracted archive
                return True
        
        return False
    
    @staticmethod
    def _is_project_folder(file_names: List[str]) -> bool:
        """Check if folder contains project files."""
        for name in file_names:
            if any(indicator in name for indicator in GroupDetector.PROJECT_INDICATORS):
                return True
        return False
    
    @staticmethod
    def _is_app_bundle(folder_name: str, file_names: List[str], extensions: List[str]) -> bool:
        """Check if folder is an application bundle."""
        # macOS .app bundles
        if folder_name.endswith('.app'):
            return True
        
        # Check for app bundle structure
        if any(indicator in folder_name.lower() or any(indicator in name for name in file_names) 
               for indicator in GroupDetector.APP_BUNDLE_INDICATORS):
            return True
        
        return False
    
    @staticmethod
    def _has_grouping_indicators(file_names: List[str], file_count: int) -> bool:
        """Check for common patterns that indicate files belong together."""
        if file_count < 2:
            return False
        
        # Check for versioned files (same base name, different versions)
        base_names = defaultdict(list)
        for name in file_names:
            # Remove extension and common suffixes
            base = Path(name).stem.lower()
            # Try to extract base name (remove version numbers, etc.)
            base_names[base].append(name)
        
        # If multiple files share similar base names, they might be related
        if len(base_names) < file_count * 0.7:  # At least 30% share base names
            return True
        
        # Check for common grouping patterns
        grouping_keywords = ['part1', 'part2', 'disc1', 'disc2', 'vol1', 'vol2', 
                            'chapter', 'episode', 'season', 'series']
        if any(any(keyword in name for keyword in grouping_keywords) for name in file_names):
            return True
        
        return False
    
    @staticmethod
    def group_files_by_folder(files: List[Dict]) -> Dict[str, List[Dict]]:
        """
        Group files by their parent folder.
        
        Args:
            files: List of file metadata dictionaries
        
        Returns:
            Dictionary mapping folder paths to lists of files in those folders
        """
        folder_groups = defaultdict(list)
        
        for file_info in files:
            file_path = Path(file_info.get('file_path', ''))
            parent_folder = file_path.parent
            
            # Only group files that are in subfolders (not root)
            if parent_folder != file_path:  # Has a parent
                folder_groups[str(parent_folder)].append(file_info)
        
        return dict(folder_groups)



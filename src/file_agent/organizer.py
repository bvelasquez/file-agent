"""File organizer that executes the organization plan."""

import os
import shutil
import logging
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

from .database import FileMetadataCache
from .utils import safe_move_file, safe_rename_file, safe_copy_file

# Set up logging
logger = logging.getLogger(__name__)


class FileOrganizer:
    """Executes file organization plan."""
    
    def __init__(self, folder_path: str, cache: FileMetadataCache):
        """
        Initialize file organizer.
        
        Args:
            folder_path: Path to the folder being organized
            cache: FileMetadataCache instance
        """
        self.folder_path = Path(folder_path).resolve()
        self.cache = cache
        self.operations_log: List[Dict] = []
    
    def create_folder_structure(self, folders: List[str]) -> Dict[str, Path]:
        """
        Create folder structure for organization.
        
        Args:
            folders: List of folder names/paths to create
        
        Returns:
            Dictionary mapping folder names to Path objects
        """
        created_folders = {}
        
        for folder_name in folders:
            # Handle nested folders (e.g., "Documents/Invoices")
            folder_path = self.folder_path / folder_name
            folder_path.mkdir(parents=True, exist_ok=True)
            created_folders[folder_name] = folder_path
            
            self.operations_log.append({
                "operation": "create_folder",
                "path": str(folder_path),
                "status": "success",
            })
        
        return created_folders
    
    def organize_files(self, organization_plan: List[Dict], dry_run: bool = False, progress_callback=None) -> Dict:
        """
        Execute the organization plan.
        
        Args:
            organization_plan: List of file organization instructions
            dry_run: If True, only preview changes without executing
        
        Returns:
            Dictionary with organization statistics
        """
        stats = {
            "total_files": len(organization_plan),
            "moved": 0,
            "renamed": 0,
            "duplicates": 0,
            "copied_to_deletions": 0,
            "errors": 0,
        }
        
        # Create folder structure first
        folders_to_create = set()
        for plan_item in organization_plan:
            folder = plan_item.get("folder", "")
            if folder:
                folders_to_create.add(folder)
        
        created_folders = self.create_folder_structure(list(folders_to_create))
        
        # Separate grouped files from individual files
        grouped_files = defaultdict(list)
        ungrouped_files = []
        
        for plan_item in organization_plan:
            if plan_item.get("keep_together", False):
                # Find the folder this file belongs to
                file_path = Path(plan_item.get("original_path", ""))
                parent_folder = str(file_path.parent)
                grouped_files[parent_folder].append(plan_item)
            else:
                ungrouped_files.append(plan_item)
        
        # Process grouped files first (move entire folders as units)
        for folder_path_str, group_items in grouped_files.items():
            if progress_callback and callable(progress_callback):
                progress_callback()
            
            source_folder = Path(folder_path_str)
            if not source_folder.exists() or not source_folder.is_dir():
                continue
            
            # Skip if trying to move the root folder being organized
            if source_folder.resolve() == self.folder_path.resolve():
                continue
            
            # Skip if source folder is the parent of the folder being organized (would create circular reference)
            try:
                if self.folder_path.resolve().is_relative_to(source_folder.resolve()):
                    continue
            except (ValueError, AttributeError):
                # Fallback check
                try:
                    self.folder_path.resolve().relative_to(source_folder.resolve())
                    continue
                except ValueError:
                    pass
            
            # Determine destination based on the category of files in the group
            categories = [item.get("category", "Other") for item in group_items]
            most_common_category = max(set(categories), key=categories.count) if categories else "Grouped"
            
            # Use folder from plan if specified, otherwise use category
            folder = group_items[0].get("folder", "")
            if folder and folder != "keep_in_place":
                dest_folder_name = folder
            else:
                dest_folder_name = f"{most_common_category}/Grouped"
            
            dest_folder = self.folder_path / dest_folder_name
            dest_folder.mkdir(parents=True, exist_ok=True)
            dest_path = dest_folder / source_folder.name
            
            # Handle existing destination by appending a number
            if dest_path.exists():
                base_name = source_folder.name
                counter = 1
                while dest_path.exists():
                    dest_path = dest_folder / f"{base_name}_{counter}"
                    counter += 1
                logger.info(f"  Destination exists, using: {dest_path}")
            
            # Prevent moving folder into itself
            try:
                if dest_path.resolve().is_relative_to(source_folder.resolve()):
                    logger.warning(f"  SKIP: Cannot move {source_folder} into itself at {dest_path}")
                    continue
            except (ValueError, AttributeError):
                # Fallback check
                try:
                    dest_path.resolve().relative_to(source_folder.resolve())
                    logger.warning(f"  SKIP: Cannot move {source_folder} into itself at {dest_path}")
                    continue
                except ValueError:
                    pass  # OK, not inside itself
            
            if dry_run:
                self.operations_log.append({
                    "operation": "move_folder_group",
                    "source": folder_path_str,
                    "destination": str(dest_path),
                    "file_count": len(group_items),
                    "category": most_common_category,
                    "status": "dry_run",
                })
                stats["moved"] += len(group_items)
            else:
                if source_folder.resolve() != dest_path.resolve():
                    try:
                        # Check if source still exists (might have been moved already)
                        if not source_folder.exists():
                            logger.warning(f"  SKIP: Source folder no longer exists: {source_folder}")
                            continue
                        
                        shutil.move(str(source_folder), str(dest_path))
                        logger.info(f"  ✓ Moved folder group: {source_folder.name} -> {dest_path}")
                        stats["moved"] += len(group_items)
                        
                        # Update cache for all files in the group
                        for item in group_items:
                            original_path = item.get("original_path", "")
                            new_path = str(dest_path / Path(original_path).name)
                            self.cache.update_organized_path(original_path, new_path, item.get("category", ""))
                        
                        self.operations_log.append({
                            "operation": "move_folder_group",
                            "source": folder_path_str,
                            "destination": str(dest_path),
                            "file_count": len(group_items),
                            "category": most_common_category,
                            "status": "success",
                        })
                    except Exception as e:
                        error_msg = str(e)
                        logger.error(f"  ✗ ERROR moving folder group: {error_msg}")
                        
                        # Check for specific error types
                        if "into itself" in error_msg.lower():
                            logger.warning(f"  SKIP: Circular move detected for {source_folder}")
                            continue
                        elif "already exists" in error_msg.lower():
                            # Try with a numbered suffix
                            logger.info(f"  Destination exists, trying with number suffix...")
                            base_name = source_folder.name
                            counter = 1
                            new_dest_path = dest_folder / f"{base_name}_{counter}"
                            while new_dest_path.exists():
                                counter += 1
                                new_dest_path = dest_folder / f"{base_name}_{counter}"
                            
                            try:
                                shutil.move(str(source_folder), str(new_dest_path))
                                logger.info(f"  ✓ Moved folder group with suffix: {source_folder.name} -> {new_dest_path}")
                                stats["moved"] += len(group_items)
                                # Update cache
                                for item in group_items:
                                    original_path = item.get("original_path", "")
                                    new_path = str(new_dest_path / Path(original_path).name)
                                    self.cache.update_organized_path(original_path, new_path, item.get("category", ""))
                                self.operations_log.append({
                                    "operation": "move_folder_group",
                                    "source": folder_path_str,
                                    "destination": str(new_dest_path),
                                    "file_count": len(group_items),
                                    "category": most_common_category,
                                    "status": "success",
                                })
                                continue
                            except Exception as e2:
                                logger.error(f"  ✗ ERROR: Retry also failed: {e2}")
                        
                        stats["errors"] += len(group_items)
                        self.operations_log.append({
                            "operation": "move_folder_group",
                            "source": folder_path_str,
                            "status": "error",
                            "error": error_msg,
                        })
        
        # Track which folders were moved as groups (to skip individual files in those folders)
        moved_group_folders = {Path(folder_path_str) for folder_path_str in grouped_files.keys()}
        
        # Process each ungrouped file
        for idx, plan_item in enumerate(ungrouped_files):
            if progress_callback and callable(progress_callback):
                progress_callback()
            
            original_path = plan_item.get("original_path", "")
            category = plan_item.get("category", "")
            suggested_name = plan_item.get("suggested_name", "")
            folder = plan_item.get("folder", "")
            is_duplicate = plan_item.get("duplicate", False)
            
            logger.info(f"Processing file {idx+1}/{len(ungrouped_files)}: {original_path}")
            logger.debug(f"  Category: {category}, Folder: {folder}, Suggested name: {suggested_name}, Duplicate: {is_duplicate}")
            
            if not original_path:
                logger.warning(f"  SKIP: No original_path provided")
                continue
            
            source_path = Path(original_path)
            
            # ALWAYS skip files/folders starting with . (hidden/system files)
            # This includes .git, .DS_Store, .file_agent_cache_*.db, .env, etc.
            if source_path.name.startswith('.'):
                logger.info(f"  SKIP: Hidden/system file (starts with .) - never organize: {source_path.name}")
                continue
            
            # Skip if this file's parent folder was already moved as a group
            if source_path.parent in moved_group_folders:
                logger.info(f"  SKIP: Parent folder {source_path.parent} was already moved as a group")
                continue
            
            if not source_path.exists():
                # File might have been moved already or doesn't exist
                # Check if it was moved by looking at cache
                cached = self.cache.get_file(original_path)
                if cached and cached.get('organized_path'):
                    logger.info(f"  SKIP: File was already organized to: {cached.get('organized_path')}")
                    continue
                else:
                    logger.warning(f"  SKIP: File not found (may have been deleted or moved): {original_path}")
                    # Don't count as error if file doesn't exist - it might have been manually moved/deleted
                    continue
            
            # Resolve source path to absolute and check it's actually a file
            try:
                source_path = source_path.resolve()
                logger.debug(f"  Resolved source path: {source_path}")
            except Exception as e:
                logger.error(f"  ERROR: Cannot resolve path: {e}")
                stats["errors"] += 1
                self.operations_log.append({
                    "operation": "move",
                    "source": original_path,
                    "status": "error",
                    "error": f"Cannot resolve path: {e}",
                })
                continue
            
            # Skip if source is a directory (should only process files)
            if source_path.is_dir():
                logger.info(f"  SKIP: Source is a directory, not a file")
                continue  # Silently skip directories
            
            # Skip if source is not a file
            if not source_path.is_file():
                logger.warning(f"  SKIP: Source is not a file: {source_path}")
                continue
            
            try:
                
                # Determine destination
                if folder:
                    # Sanitize folder name - remove any references to the parent folder name
                    folder_name = folder.replace(self.folder_path.name, "").strip("/").strip("\\")
                    # Also remove any path separators and clean up
                    folder_name = folder_name.replace("\\", "/").strip("/")
                    if not folder_name or folder_name == self.folder_path.name:
                        logger.warning(f"  Folder name '{folder}' sanitized to 'Other' (contained parent folder name)")
                        folder_name = "Other"
                    
                    dest_folder = created_folders.get(folder, self.folder_path / folder_name)
                    logger.debug(f"  Destination folder: {dest_folder} (from plan folder: '{folder}')")
                else:
                    dest_folder = self.folder_path
                    logger.debug(f"  No folder specified, using root: {dest_folder}")
                
                # Resolve destination folder to absolute
                dest_folder = dest_folder.resolve()
                logger.debug(f"  Resolved destination folder: {dest_folder}")
                
                # Ensure destination is a subfolder of the folder being organized
                try:
                    if not dest_folder.resolve().is_relative_to(self.folder_path.resolve()):
                        logger.warning(f"  SKIP: Destination {dest_folder} is outside organized folder {self.folder_path}")
                        continue
                except (ValueError, AttributeError):
                    # Fallback check
                    try:
                        dest_folder.resolve().relative_to(self.folder_path.resolve())
                    except ValueError:
                        logger.warning(f"  SKIP: Destination {dest_folder} is outside organized folder {self.folder_path}")
                        continue
                
                # Only skip if destination is the root AND source is also in root (no move needed)
                if dest_folder.resolve() == self.folder_path.resolve() and source_path.parent.resolve() == self.folder_path.resolve():
                    logger.info(f"  SKIP: File already in root and staying in root (no move needed)")
                    continue
                
                # Use suggested name or keep original
                if suggested_name:
                    dest_file = dest_folder / suggested_name
                    logger.debug(f"  Using suggested name: {suggested_name}")
                else:
                    dest_file = dest_folder / source_path.name
                    logger.debug(f"  Using original name: {source_path.name}")
                
                # Resolve destination file to absolute
                dest_file = dest_file.resolve()
                logger.info(f"  Move: {source_path} -> {dest_file}")
                
                # Skip if source and destination are the same
                if source_path.resolve() == dest_file.resolve():
                    logger.info(f"  SKIP: Source and destination are the same")
                    continue
                
                # Handle duplicates - copy to deletions folder instead of moving
                # NEVER delete files - always copy duplicates to deletions folder
                if is_duplicate:
                    stats["duplicates"] += 1
                    # Ensure deletions folder exists (for duplicates that would be deleted)
                    deletions_folder = self.folder_path / "deletions"
                    deletions_folder.mkdir(exist_ok=True)
                    deletions_dest = deletions_folder / source_path.name
                    
                    # Copy duplicate to deletions folder (don't move - keep original)
                    if not dry_run:
                        if safe_copy_file(str(source_path), str(deletions_dest)):
                            stats["copied_to_deletions"] += 1
                            self.operations_log.append({
                                "operation": "copy_to_deletions",
                                "source": str(source_path),
                                "destination": str(deletions_dest),
                                "category": category,
                                "duplicate": True,
                                "status": "success",
                            })
                    
                    # Still organize the original file normally (don't move it to duplicates)
                    # The copy in deletions folder is just a backup
                
                if dry_run:
                    # Just log what would happen
                    if is_duplicate:
                        # Log the copy to deletions folder
                        deletions_folder = self.folder_path / "deletions"
                        deletions_dest = deletions_folder / source_path.name
                        self.operations_log.append({
                            "operation": "copy_to_deletions",
                            "source": str(source_path),
                            "destination": str(deletions_dest),
                            "category": category,
                            "duplicate": True,
                            "status": "dry_run",
                        })
                    
                    self.operations_log.append({
                        "operation": "move" if str(source_path) != str(dest_file) else "keep",
                        "source": str(source_path),
                        "destination": str(dest_file),
                        "category": category,
                        "duplicate": is_duplicate,
                        "status": "dry_run",
                    })
                    stats["moved"] += 1
                else:
                    # Actually move/rename the file
                    if str(source_path) != str(dest_file):
                        # Double-check file still exists (might have been moved already)
                        if not source_path.exists():
                            logger.warning(f"  SKIP: File no longer exists (may have been moved already): {source_path}")
                            continue
                        
                        logger.info(f"  Attempting to move file...")
                        # Note: Moving iCloud/Google Drive files will trigger download if not already cached
                        # This is expected behavior - macOS will download the file when accessed
                        if safe_move_file(str(source_path), str(dest_file)):
                            logger.info(f"  ✓ SUCCESS: File moved successfully")
                            stats["moved"] += 1
                            
                            # Update cache
                            self.cache.update_organized_path(
                                str(source_path),
                                str(dest_file),
                                category,
                            )
                            
                            self.operations_log.append({
                                "operation": "move",
                                "source": str(source_path),
                                "destination": str(dest_file),
                                "category": category,
                                "duplicate": is_duplicate,
                                "status": "success",
                            })
                        else:
                            logger.error(f"  ✗ FAILED: safe_move_file returned False")
                            stats["errors"] += 1
                            self.operations_log.append({
                                "operation": "move",
                                "source": str(source_path),
                                "destination": str(dest_file),
                                "status": "error",
                                "error": "Move failed",
                            })
                    else:
                        logger.info(f"  SKIP: Source and destination paths are the same string")
                    
                    # Rename if needed
                    if suggested_name and dest_file.name != suggested_name:
                        final_path = safe_rename_file(str(dest_file), suggested_name)
                        if final_path != str(dest_file):
                            stats["renamed"] += 1
                            self.operations_log.append({
                                "operation": "rename",
                                "source": str(dest_file),
                                "destination": final_path,
                                "status": "success",
                            })
                            
                            # Update cache again
                            self.cache.update_organized_path(
                                str(dest_file),
                                final_path,
                                category,
                            )
            
            except Exception as e:
                logger.error(f"  ✗ ERROR: {e}")
                stats["errors"] += 1
                self.operations_log.append({
                    "operation": "organize",
                    "source": original_path,
                    "status": "error",
                    "error": str(e),
                })
        
        # Remove empty folders as final step
        if not dry_run:
            logger.info("Cleaning up empty folders...")
            self._remove_empty_folders(self.folder_path)
        
        return stats
    
    def _remove_empty_folders(self, folder_path: Path):
        """
        Recursively remove empty folders.
        
        Args:
            folder_path: Path to start cleaning from
        """
        try:
            # Walk bottom-up to remove empty folders
            for root, dirs, files in os.walk(folder_path, topdown=False):
                root_path = Path(root)
                
                # Skip the root folder being organized and special folders
                if root_path.resolve() == self.folder_path.resolve():
                    continue
                
                # Skip special folders we created
                if root_path.name in ['deletions']:
                    continue
                
                # Check if folder is empty
                try:
                    items = list(root_path.iterdir())
                    if not items:
                        logger.debug(f"  Removing empty folder: {root_path}")
                        root_path.rmdir()
                        self.operations_log.append({
                            "operation": "remove_empty_folder",
                            "path": str(root_path),
                            "status": "success",
                        })
                except OSError:
                    # Folder might have been removed already or has permissions issue
                    pass
        except Exception as e:
            logger.warning(f"Error removing empty folders: {e}")
    
    def get_operations_log(self) -> List[Dict]:
        """
        Get the log of all operations performed.
        
        Returns:
            List of operation dictionaries
        """
        return self.operations_log


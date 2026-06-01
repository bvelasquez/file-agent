"""File scanner for extracting metadata and calculating hashes."""

import os
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

try:
    import magic
    MAGIC_AVAILABLE = True
except ImportError:
    MAGIC_AVAILABLE = False
    magic = None

try:
    from tinytag import TinyTag
    TINYTAG_AVAILABLE = True
except ImportError:
    TINYTAG_AVAILABLE = False

import logging

from .database import FileMetadataCache
from .group_detector import GroupDetector
from .utils import calculate_md5, is_ignored, extract_google_drive_metadata, extract_document_content

logger = logging.getLogger(__name__)


class FileScanner:
    """Scans files and extracts metadata."""
    
    def __init__(self, folder_path: str, cache: FileMetadataCache, settings: Dict):
        """
        Initialize file scanner.
        
        Args:
            folder_path: Path to scan
            cache: FileMetadataCache instance
            settings: Settings dictionary for this folder
        """
        self.folder_path = Path(folder_path).resolve()
        self.cache = cache
        self.settings = settings
        self.ignore_list = settings.get('ignore_list', [])
        self.extensions_to_ignore = settings.get('extensions_to_ignore', [])
        self.ignore_file_types = settings.get('ignore_file_types', [])
        # If skip_subfolders is True, only organize files in root folder (not subfolders)
        self.skip_subfolders = settings.get('skip_subfolders', False)
        
        # Initialize python-magic
        if MAGIC_AVAILABLE and magic:
            try:
                self.mime_detector = magic.Magic(mime=True)
            except Exception:
                # Fallback if python-magic is not available
                self.mime_detector = None
        else:
            self.mime_detector = None
    
    def get_mime_type(self, file_path: str) -> Optional[str]:
        """
        Get MIME type of a file.
        
        Args:
            file_path: Path to the file
        
        Returns:
            MIME type string or None
        """
        if self.mime_detector:
            try:
                return self.mime_detector.from_file(file_path)
            except Exception:
                pass
        
        # Fallback to extension-based detection
        ext = Path(file_path).suffix.lower()
        mime_map = {
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.png': 'image/png',
            '.gif': 'image/gif',
            '.pdf': 'application/pdf',
            '.doc': 'application/msword',
            '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
            '.mp4': 'video/mp4',
            '.mp3': 'audio/mpeg',
            '.txt': 'text/plain',
        }
        return mime_map.get(ext)
    
    def extract_media_metadata(self, file_path: str) -> Optional[Dict]:
        """
        Extract metadata from media files (audio/video).
        
        Args:
            file_path: Path to the media file
        
        Returns:
            Dictionary with media metadata or None
        """
        if not TINYTAG_AVAILABLE:
            return None
        
        try:
            tag = TinyTag.get(file_path)
            metadata = {}
            
            if tag.title:
                metadata['title'] = tag.title
            if tag.artist:
                metadata['artist'] = tag.artist
            if tag.album:
                metadata['album'] = tag.album
            if tag.duration:
                metadata['duration'] = tag.duration
            if tag.genre:
                metadata['genre'] = tag.genre
            if tag.year:
                metadata['year'] = tag.year
            
            return metadata if metadata else None
        except Exception:
            return None
    
    def scan_file(self, file_path: str) -> Optional[Dict]:
        """
        Scan a single file and extract metadata.
        
        Args:
            file_path: Path to the file
        
        Returns:
            Dictionary with file metadata or None if file should be ignored
        """
        path_obj = Path(file_path)
        
        # Check if file should be ignored (includes . files, cache files, etc.)
        if is_ignored(
            file_path,
            self.ignore_list,
            self.extensions_to_ignore,
            self.ignore_file_types,
        ):
            return None
        
        # Check if file exists and is a file (not directory)
        if not path_obj.is_file():
            return None
        
        try:
            # Get basic file info
            # Note: stat() works with iCloud Drive and Google Drive files even when not downloaded
            # It returns metadata without triggering download (works with cloud-synced files)
            stat = path_obj.stat()
            name = path_obj.name
            size = stat.st_size
            extension = path_obj.suffix.lower()
            
            # Get timestamps
            created_at = datetime.fromtimestamp(stat.st_ctime)
            modified_at = datetime.fromtimestamp(stat.st_mtime)
            
            # Get MIME type (may trigger iCloud/Google Drive download if file not cached)
            mime_type = None
            try:
                mime_type = self.get_mime_type(file_path)
            except (OSError, IOError) as e:
                # File might be in iCloud Drive or Google Drive and not downloaded yet
                # Use extension-based MIME type as fallback
                logger.debug(f"Could not read MIME type for {file_path}: {e}")
                # Will be None, which is acceptable
            
            # Calculate hash (WILL trigger iCloud/Google Drive download if file not cached)
            # This is necessary for duplicate detection
            hash_value = None
            try:
                hash_value = calculate_md5(file_path)
            except (OSError, IOError, ValueError) as e:
                # File might be in iCloud Drive or Google Drive and not downloaded, or download failed
                logger.warning(f"Could not calculate hash for {file_path} (may be cloud file not downloaded): {e}")
                # Hash will be None - file will still be organized but won't be checked for duplicates
            
            # Extract media metadata if applicable (WILL trigger iCloud/Google Drive download if file not cached)
            metadata_json = None
            if mime_type and (mime_type.startswith('audio/') or mime_type.startswith('video/')):
                try:
                    metadata_json = self.extract_media_metadata(file_path)
                except (OSError, IOError) as e:
                    # File might be in iCloud Drive or Google Drive and not downloaded yet
                    logger.debug(f"Could not extract media metadata for {file_path}: {e}")
                    # Metadata will be None, which is acceptable
            
            # Check if this is a Google Drive file (.gdoc, .gsheet, .gslides)
            # Extract metadata and optionally content for better naming
            google_drive_metadata = None
            try:
                # Try to extract Google Drive metadata (doesn't require API)
                google_drive_metadata = extract_google_drive_metadata(file_path, use_api=False)
                
                # If it's a Google Drive file, optionally try to get content via API
                # This requires Google Drive API credentials to be set up
                if google_drive_metadata:
                    # Check if API should be used (could be a setting in the future)
                    # For now, we'll try to get content but fail gracefully if API not configured
                    try:
                        gdrive_with_content = extract_google_drive_metadata(file_path, use_api=True)
                        if gdrive_with_content and gdrive_with_content.get('has_content'):
                            google_drive_metadata = gdrive_with_content
                            logger.debug(f"Fetched Google Drive content for {file_path}")
                    except Exception as e:
                        logger.debug(f"Could not fetch Google Drive content (API may not be configured): {e}")
                        # Continue without content - doc_id is still useful
            except Exception as e:
                logger.debug(f"Could not parse Google Drive file {file_path}: {e}")
            
            # Extract document content for text files, PDFs, and Word documents
            # This helps the LLM suggest better filenames based on content
            document_content = None
            if not google_drive_metadata:  # Don't extract if it's a Google Drive file (handled separately)
                try:
                    document_content = extract_document_content(file_path, mime_type, max_chars=5000)
                    if document_content:
                        logger.debug(f"Extracted {len(document_content)} characters from {file_path}")
                except Exception as e:
                    logger.debug(f"Could not extract document content for {file_path}: {e}")
            
            file_info = {
                'file_path': str(path_obj.resolve()),
                'name': name,
                'size': size,
                'extension': extension,
                'mime_type': mime_type,
                'hash': hash_value,
                'created_at': created_at,
                'modified_at': modified_at,
                'metadata_json': metadata_json,
            }
            
            # Add Google Drive metadata if available
            if google_drive_metadata:
                file_info['google_drive'] = google_drive_metadata
                # If content is available, add it to metadata_json for LLM to use
                if google_drive_metadata.get('has_content') and google_drive_metadata.get('content'):
                    if metadata_json is None:
                        metadata_json = {}
                    metadata_json['google_drive_content'] = google_drive_metadata['content']
                    file_info['metadata_json'] = metadata_json
            
            # Add document content to metadata if available
            if document_content:
                if metadata_json is None:
                    metadata_json = {}
                metadata_json['document_content'] = document_content
                file_info['metadata_json'] = metadata_json
            
            # Store in cache
            self.cache.upsert_file(**file_info)
            
            return file_info
        except (OSError, IOError, ValueError) as e:
            print(f"Error scanning file {file_path}: {e}")
            return None
    
    def scan_folder(self, force_reindex: bool = False) -> tuple[List[Dict], Dict[str, Dict]]:
        """
        Scan folder and subfolders recursively.
        
        Args:
            force_reindex: If True, clear cache and re-index everything
        
        Returns:
            Tuple of (list of file metadata dictionaries, folder grouping info)
        """
        if force_reindex:
            self.cache.clear_cache()
        else:
            # Clean up cache entries for files that no longer exist
            removed_count = self.cache.remove_missing_files()
            if removed_count > 0:
                logger.info(f"Cleaned up {removed_count} cache entries for deleted files")
        
        scanned_files = []
        folder_groups = {}  # Track which folders contain grouped files
        
        # First pass: scan all files
        if self.skip_subfolders:
            # Only scan files in the root folder, not subfolders
            root = str(self.folder_path)
            try:
                files = [f for f in os.listdir(root) if (self.folder_path / f).is_file()]
                for file_name in files:
                    file_path = os.path.join(root, file_name)
                    # Check cache first
                    cached = self.cache.get_file(file_path)
                    if cached and not force_reindex:
                        # Check if file was modified
                        path_obj = Path(file_path)
                        if path_obj.exists():
                            stat = path_obj.stat()
                            cached_modified = datetime.fromisoformat(cached['modified_at'])
                            current_modified = datetime.fromtimestamp(stat.st_mtime)
                            
                            if cached_modified >= current_modified:
                                scanned_files.append(cached)
                                continue
                    
                    # Scan file
                    file_info = self.scan_file(file_path)
                    if file_info:
                        scanned_files.append(file_info)
            except OSError as e:
                logger.error(f"Error scanning root folder: {e}")
        else:
            # Scan recursively (original behavior)
            for root, dirs, files in os.walk(self.folder_path):
                # Filter out ignored directories
                dirs[:] = [
                    d for d in dirs
                    if not is_ignored(
                        os.path.join(root, d),
                        self.ignore_list,
                        self.extensions_to_ignore,
                        self.ignore_file_types,
                    )
                ]
                
                for file_name in files:
                    file_path = os.path.join(root, file_name)
                    
                    # Check cache first
                    cached = self.cache.get_file(file_path)
                    if cached and not force_reindex:
                        # Check if file was modified
                        path_obj = Path(file_path)
                        if path_obj.exists():
                            stat = path_obj.stat()
                            cached_modified = datetime.fromisoformat(cached['modified_at'])
                            current_modified = datetime.fromtimestamp(stat.st_mtime)
                            
                            if cached_modified >= current_modified:
                                scanned_files.append(cached)
                                continue
                    
                    # Scan file
                    file_info = self.scan_file(file_path)
                    if file_info:
                        scanned_files.append(file_info)
        
        # Second pass: detect grouped folders
        # Only check subfolders, not the root folder being organized
        folder_file_map = GroupDetector.group_files_by_folder(scanned_files)
        
        for folder_path_str, files_in_folder in folder_file_map.items():
            folder_path = Path(folder_path_str)
            
            # Skip if this is the root folder being organized - don't group files in root
            if folder_path.resolve() == self.folder_path.resolve():
                continue
            
            grouping_info = GroupDetector.detect_grouped_folder(folder_path, files_in_folder)
            
            if grouping_info:
                folder_groups[folder_path_str] = grouping_info
                # Add grouping info to each file in the folder
                for file_info in files_in_folder:
                    file_info['folder_group'] = grouping_info
                    file_info['keep_with_folder'] = True
        
        return scanned_files, folder_groups


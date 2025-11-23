"""SQLite database cache management for file metadata."""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from .utils import get_cache_path


class FileMetadataCache:
    """Manages SQLite cache for file metadata."""
    
    def __init__(self, folder_path: str):
        """
        Initialize cache for a specific folder.
        
        Args:
            folder_path: Path to the folder being organized
        """
        self.folder_path = Path(folder_path).resolve()
        self.cache_path = get_cache_path(str(self.folder_path))
        self.conn: Optional[sqlite3.Connection] = None
        self._initialize_db()
    
    def _initialize_db(self):
        """Initialize the database schema if it doesn't exist."""
        # Ensure parent directory exists
        Path(self.cache_path).parent.mkdir(parents=True, exist_ok=True)
        
        self.conn = sqlite3.connect(self.cache_path)
        self.conn.row_factory = sqlite3.Row
        
        cursor = self.conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS file_metadata (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                size INTEGER NOT NULL,
                extension TEXT,
                mime_type TEXT,
                hash TEXT,
                created_at TIMESTAMP,
                modified_at TIMESTAMP,
                metadata_json TEXT,
                organized_path TEXT,
                category TEXT,
                last_indexed TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        
        # Create index for faster lookups
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_hash ON file_metadata(hash)
        """)
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_category ON file_metadata(category)
        """)
        
        self.conn.commit()
    
    def upsert_file(
        self,
        file_path: str,
        name: str,
        size: int,
        extension: Optional[str] = None,
        mime_type: Optional[str] = None,
        hash: Optional[str] = None,
        created_at: Optional[datetime] = None,
        modified_at: Optional[datetime] = None,
        metadata_json: Optional[Dict] = None,
        organized_path: Optional[str] = None,
        category: Optional[str] = None,
    ):
        """
        Insert or update file metadata in cache.
        
        Args:
            file_path: Full path to the file
            name: File name
            size: File size in bytes
            extension: File extension
            mime_type: MIME type
            hash: MD5 hash
            created_at: Creation timestamp
            modified_at: Modification timestamp
            metadata_json: Additional metadata as dict
            organized_path: Path after organization
            category: File category
        """
        cursor = self.conn.cursor()
        
        metadata_str = json.dumps(metadata_json) if metadata_json else None
        
        cursor.execute("""
            INSERT OR REPLACE INTO file_metadata (
                file_path, name, size, extension, mime_type, hash,
                created_at, modified_at, metadata_json, organized_path,
                category, last_indexed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            file_path,
            name,
            size,
            extension,
            mime_type,
            hash,
            created_at.isoformat() if created_at else None,
            modified_at.isoformat() if modified_at else None,
            metadata_str,
            organized_path,
            category,
            datetime.now().isoformat(),
        ))
        
        self.conn.commit()
    
    def get_file(self, file_path: str) -> Optional[Dict]:
        """
        Get file metadata from cache.
        
        Args:
            file_path: Path to the file
        
        Returns:
            Dictionary with file metadata or None if not found
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT * FROM file_metadata WHERE file_path = ?
        """, (file_path,))
        
        row = cursor.fetchone()
        if row:
            result = dict(row)
            if result.get('metadata_json'):
                result['metadata_json'] = json.loads(result['metadata_json'])
            return result
        return None
    
    def get_duplicates(self, hash_value: str) -> List[Dict]:
        """
        Find all files with the same hash (duplicates).
        
        Args:
            hash_value: MD5 hash to search for
        
        Returns:
            List of file metadata dictionaries
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT * FROM file_metadata WHERE hash = ? AND hash IS NOT NULL
        """, (hash_value,))
        
        rows = cursor.fetchall()
        results = []
        for row in rows:
            result = dict(row)
            if result.get('metadata_json'):
                result['metadata_json'] = json.loads(result['metadata_json'])
            results.append(result)
        
        return results
    
    def get_all_files(self) -> List[Dict]:
        """
        Get all files in cache.
        
        Returns:
            List of all file metadata dictionaries
        """
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM file_metadata")
        
        rows = cursor.fetchall()
        results = []
        for row in rows:
            result = dict(row)
            if result.get('metadata_json'):
                result['metadata_json'] = json.loads(result['metadata_json'])
            results.append(result)
        
        return results
    
    def update_organized_path(self, file_path: str, organized_path: str, category: Optional[str] = None):
        """
        Update the organized path and category for a file.
        
        Args:
            file_path: Original file path
            organized_path: New path after organization
            category: File category
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            UPDATE file_metadata
            SET organized_path = ?, category = ?
            WHERE file_path = ?
        """, (organized_path, category, file_path))
        
        self.conn.commit()
    
    def clear_cache(self):
        """Clear all cached file metadata."""
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM file_metadata")
        self.conn.commit()
    
    def remove_missing_files(self):
        """
        Remove cache entries for files that no longer exist.
        This cleans up the cache when files/folders are deleted.
        
        Returns:
            Number of entries removed
        """
        cursor = self.conn.cursor()
        all_files = self.get_all_files()
        removed_count = 0
        
        for file_info in all_files:
            file_path = file_info.get('file_path')
            organized_path = file_info.get('organized_path')
            
            # Check both original path and organized path
            paths_to_check = [file_path]
            if organized_path and organized_path != file_path:
                paths_to_check.append(organized_path)
            
            # If neither path exists, remove from cache
            exists = any(Path(p).exists() for p in paths_to_check if p)
            
            if not exists:
                cursor.execute("DELETE FROM file_metadata WHERE file_path = ?", (file_path,))
                removed_count += 1
        
        self.conn.commit()
        return removed_count
    
    def close(self):
        """Close the database connection."""
        if self.conn:
            self.conn.close()
            self.conn = None
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.close()


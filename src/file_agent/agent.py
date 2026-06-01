"""Agno agent implementation for file organization using Groq API."""

import json
from typing import Dict, List, Optional

try:
    from agno.agent import Agent
    from agno.models.groq import Groq
    AGNO_AVAILABLE = True
except ImportError:
    AGNO_AVAILABLE = False
    # Fallback classes for when Agno is not available
    class Agent:
        pass
    class Groq:
        pass

from .database import FileMetadataCache


class FileOrganizerAgent:
    """Agent for organizing files using LLM analysis."""
    
    def __init__(self, groq_api_key: str, cache: FileMetadataCache, model_name: Optional[str] = None):
        """
        Initialize the file organizer agent.
        
        Args:
            groq_api_key: Groq API key
            cache: FileMetadataCache instance
            model_name: Optional model name (default: "llama-3.1-70b-versatile")
        """
        if not AGNO_AVAILABLE:
            raise ImportError("Agno framework is required. Install with: pip install agno")
        
        self.cache = cache
        self.model_name = model_name or "openai/gpt-oss-120b"
        self.groq_api_key = groq_api_key
        
        # Initialize Groq model for tool-based queries
        self.model_with_tools = Groq(
            id=self.model_name,
            api_key=groq_api_key,
        )
        
        # Initialize separate Groq model for JSON responses (without tools)
        # JSON mode cannot be combined with tool/function calling
        self.model_json = Groq(
            id=self.model_name,
            api_key=groq_api_key,
            request_params={"response_format": {"type": "json_object"}},
        )
        
        # Create agent with tools for general queries
        self.agent_with_tools = Agent(
            name="FileOrganizer",
            model=self.model_with_tools,
            tools=[
                self.get_file_metadata_tool,
                self.check_duplicates_tool,
                self.get_all_files_tool,
            ],
            markdown=True,
        )
        
        # Create agent without tools for JSON responses
        self.agent_json = Agent(
            name="FileOrganizerJSON",
            model=self.model_json,
            markdown=False,  # No markdown for pure JSON
        )
    
    def get_file_metadata_tool(self, file_path: str) -> Dict:
        """
        Tool for agent to query file metadata from cache.
        
        Args:
            file_path: Path to the file
        
        Returns:
            File metadata dictionary
        """
        metadata = self.cache.get_file(file_path)
        if metadata:
            return {
                "status": "found",
                "metadata": metadata,
            }
        return {
            "status": "not_found",
            "message": f"File {file_path} not found in cache",
        }
    
    def check_duplicates_tool(self, hash_value: str) -> List[Dict]:
        """
        Tool for agent to check for duplicate files by hash.
        
        Args:
            hash_value: MD5 hash to search for
        
        Returns:
            List of duplicate file metadata
        """
        return self.cache.get_duplicates(hash_value)
    
    def get_all_files_tool(self) -> List[Dict]:
        """
        Tool for agent to get all files in cache.
        
        Returns:
            List of all file metadata
        """
        return self.cache.get_all_files()
    
    def analyze_and_categorize_files(self, files: List[Dict], folder_groups: Dict = None, progress_callback=None) -> Dict:
        """
        Use LLM to analyze files and create organization plan.
        Processes files in batches to handle large numbers of files.
        
        Args:
            files: List of file metadata dictionaries
        
        Returns:
            Organization plan dictionary
        """
        if not files:
            return {"organization_plan": [], "folder_structure": []}
        
        # Process files in batches (100 files per batch to stay within token limits)
        batch_size = 100
        all_plans = []
        all_folders = set()
        
        total_batches = (len(files) + batch_size - 1) // batch_size
        
        for batch_idx in range(0, len(files), batch_size):
            batch_files = files[batch_idx:batch_idx + batch_size]
            batch_num = (batch_idx // batch_size) + 1
            
            if progress_callback and hasattr(progress_callback, 'print'):
                progress_callback.print(f"[cyan]Processing batch {batch_num}/{total_batches}[/cyan] ({len(batch_files)} files)...")
            else:
                print(f"Processing batch {batch_num}/{total_batches} ({len(batch_files)} files)...")
            
            # Prepare file summary for LLM
            file_summary = []
            for file_info in batch_files:
                summary = {
                    "path": file_info.get("file_path", ""),
                    "name": file_info.get("name", ""),
                    "size": file_info.get("size", 0),
                    "extension": file_info.get("extension", ""),
                    "mime_type": file_info.get("mime_type", ""),
                    "hash": file_info.get("hash", ""),
                }
                if file_info.get("metadata_json"):
                    summary["metadata"] = file_info["metadata_json"]
                
                # Add Google Drive information if available
                if file_info.get("google_drive"):
                    summary["google_drive"] = file_info["google_drive"]
                    # Note: content is also in metadata_json for easy access
                
                # Add grouping information if available
                if file_info.get("folder_group"):
                    summary["folder_group"] = file_info["folder_group"]
                    summary["keep_with_folder"] = True
                
                file_summary.append(summary)
            
            # Create prompt for LLM
            prompt = f"""You are a file organization assistant. Analyze the following files and create an organization plan.

Files to organize in this batch ({len(batch_files)} files, batch {batch_num} of {total_batches}, {len(files)} total files):
{json.dumps(file_summary, indent=2)}

Your task:
1. Categorize each file into appropriate categories (e.g., Documents, Images, Videos, Receipts, Music, etc.)
2. Suggest better file names that are descriptive and organized
3. Identify duplicate files (files with the same hash)
4. Create a folder structure that makes sense
5. **CRITICAL: Preserve file groupings** - If a file has "folder_group" or "keep_with_folder" set to true, it means files in that folder belong together (installer packages, extracted archives, project folders, application bundles). These files MUST stay together - either keep them in their original folder structure or move the entire folder as a unit. DO NOT separate files that belong to the same installer, archive, project, or application bundle.

SPECIAL HANDLING:
- **Google Drive files** (.gdoc, .gsheet, .gslides): If a file has "google_drive" metadata with "content", use that content to suggest a better filename based on the document's actual title and content. The content field contains the document title and text content to help you create descriptive filenames.
- **Document files** (PDFs, Word docs, text files): If a file has "metadata" with "document_content", use that content to suggest a better filename. Read the first few lines or paragraphs to understand what the document is about, then create a descriptive filename based on the content. For example, if a PDF contains a resume, name it "Resume_JohnDoe.pdf" or if a text file contains meeting notes, name it "MeetingNotes_2024-01-15.txt".
- **Files with metadata**: Use any available metadata (title, artist, album for media files; content for Google Drive files and documents) to suggest better filenames.

For each file, provide:
- category: The category name (e.g., "Documents", "Images", "Videos", "Receipts", "Applications", "Archives", "Projects")
- suggested_name: A better, descriptive filename (only if safe to rename - don't rename files in grouped folders unless the whole group is renamed). For Google Drive files and document files (PDFs, Word docs, text files), use the document content to create a meaningful filename. Read the content to understand what the file is about, then suggest a descriptive name. For example: "Resume_JohnDoe.pdf", "MeetingNotes_2024-01-15.txt", "ProjectProposal_Q1.pdf", etc.
- folder: The subfolder name where it should be moved. For grouped files, use the same folder for all files in the group, or use "keep_in_place" to leave them where they are.
- keep_together: Set to true if this file is part of a group that must stay together

For duplicates, mark them with duplicate: true. Duplicates will be copied to a "deletions" folder for safety, but the original file will still be organized normally. NEVER recommend deleting files - always copy duplicates to deletions folder instead.

IMPORTANT GROUPING RULES:
- Files with "folder_group" must stay in the same folder or be moved as a complete unit
- Installer packages (setup.exe, readme.txt, license.txt together) must stay together
- Extracted archives must stay together
- Project folders (with package.json, requirements.txt, etc.) must stay together
- Application bundles (.app, .dmg, etc.) must stay together
- If unsure whether files belong together, err on the side of keeping them together

Return your response as a JSON object with this structure:
{{
  "organization_plan": [
    {{
      "original_path": "full/path/to/file",
      "category": "category_name",
      "suggested_name": "better_filename.ext",
      "folder": "subfolder_name",
      "duplicate": false,
      "keep_together": false
    }}
  ],
  "folder_structure": ["folder1", "folder2/subfolder"]
}}

IMPORTANT: You must respond with valid JSON only. Do not include any markdown formatting, code blocks, or explanatory text. Return only the JSON object.

Focus on:
- Logical categorization based on file type and content
- Descriptive, clean filenames based on actual document content when available
- Use document content to understand what the file is about and name it accordingly
- For documents with content, read the first part to understand the topic/subject and create a meaningful filename
- Efficient folder structure
- Proper duplicate handling
"""
            
            # Get response from agent using JSON mode (no tools)
            try:
                response = self.agent_json.run(prompt)
            except Exception as e:
                print(f"Error getting response from agent for batch {batch_num}: {e}")
                # Use fallback for this batch
                batch_plan = self._create_fallback_plan(batch_files)
                all_plans.extend(batch_plan.get("organization_plan", []))
                all_folders.update(batch_plan.get("folder_structure", []))
                continue
            
            # Parse response (should be pure JSON now with response_format)
            try:
                # Get response content
                response_text = response.content if hasattr(response, 'content') else str(response)
                
                # With response_format: {"type": "json_object"}, response should be pure JSON
                # But sometimes there might be whitespace, so we'll try to extract JSON
                response_text = response_text.strip()
                
                # Try to find JSON object in the response
                json_start = response_text.find('{')
                json_end = response_text.rfind('}') + 1
                
                if json_start >= 0 and json_end > json_start:
                    json_str = response_text[json_start:json_end]
                    batch_plan = json.loads(json_str)
                else:
                    # Fallback: try to parse entire response as JSON
                    batch_plan = json.loads(response_text)
                
                # Merge batch plan into overall plan
                batch_org_plan = batch_plan.get("organization_plan", [])
                all_plans.extend(batch_org_plan)
                all_folders.update(batch_plan.get("folder_structure", []))
                
            except json.JSONDecodeError as e:
                # If JSON parsing fails, create a basic plan for this batch
                print(f"Warning: Could not parse LLM response as JSON for batch {batch_num}: {e}")
                try:
                    response_text = response.content if hasattr(response, 'content') else str(response)
                    print(f"Response preview: {response_text[:300]}")
                except:
                    pass
                batch_plan = self._create_fallback_plan(batch_files)
                all_plans.extend(batch_plan.get("organization_plan", []))
                all_folders.update(batch_plan.get("folder_structure", []))
        
        # If we got plans from LLM but some files are missing, use fallback for remaining files
        planned_paths = {item.get("original_path") for item in all_plans}
        missing_files = [f for f in files if f.get("file_path") not in planned_paths]
        
        if missing_files:
            msg = f"Adding fallback plan for {len(missing_files)} files not in LLM response..."
            if progress_callback and hasattr(progress_callback, 'print'):
                progress_callback.print(f"[yellow]{msg}[/yellow]")
            else:
                print(msg)
            fallback_plan = self._create_fallback_plan(missing_files)
            all_plans.extend(fallback_plan.get("organization_plan", []))
            all_folders.update(fallback_plan.get("folder_structure", []))
        
        return {
            "organization_plan": all_plans,
            "folder_structure": list(all_folders),
        }
    
    def _create_fallback_plan(self, files: List[Dict]) -> Dict:
        """
        Create a fallback organization plan based on file extensions.
        
        Args:
            files: List of file metadata
        
        Returns:
            Basic organization plan
        """
        category_map = {
            '.pdf': 'Documents',
            '.doc': 'Documents',
            '.docx': 'Documents',
            '.txt': 'Documents',
            '.jpg': 'Images',
            '.jpeg': 'Images',
            '.png': 'Images',
            '.gif': 'Images',
            '.mp4': 'Videos',
            '.avi': 'Videos',
            '.mov': 'Videos',
            '.mp3': 'Music',
            '.wav': 'Music',
            '.xls': 'Documents',
            '.xlsx': 'Documents',
        }
        
        organization_plan = []
        folders = set()
        
        # Check for duplicates
        hash_counts = {}
        for file_info in files:
            hash_value = file_info.get('hash')
            if hash_value:
                hash_counts[hash_value] = hash_counts.get(hash_value, 0) + 1
        
        for file_info in files:
            ext = file_info.get('extension', '').lower()
            category = category_map.get(ext, 'Other')
            folders.add(category)
            
            hash_value = file_info.get('hash')
            is_duplicate = hash_counts.get(hash_value, 0) > 1
            
            # Duplicates are copied to deletions folder, but still organized normally
            # So we don't change the folder for duplicates
            folder = category
            
            organization_plan.append({
                "original_path": file_info.get('file_path', ''),
                "category": category,
                "suggested_name": file_info.get('name', ''),
                "folder": folder,
                "duplicate": is_duplicate,
            })
        
        return {
            "organization_plan": organization_plan,
            "folder_structure": list(folders),
        }
    
    def suggest_file_name(self, file_info: Dict, context: Optional[str] = None) -> str:
        """
        Use LLM to suggest a better filename for a file.
        
        Args:
            file_info: File metadata dictionary
            context: Optional context about the file
        
        Returns:
            Suggested filename
        """
        prompt = f"""Suggest a better, descriptive filename for this file:

Current name: {file_info.get('name', '')}
File type: {file_info.get('mime_type', '')}
Size: {file_info.get('size', 0)} bytes
{('Context: ' + context) if context else ''}

Provide only the filename with extension, no path. Make it descriptive and clean.
"""
        
        try:
            # Use the JSON agent for filename suggestions (no tools needed)
            response = self.agent_json.run(prompt)
            suggested_name = response.content if hasattr(response, 'content') else str(response)
        except Exception as e:
            print(f"Error getting filename suggestion: {e}")
            # Fallback to original name
            return file_info.get('name', '')
        
        # Clean up the response
        suggested_name = suggested_name.strip().strip('"').strip("'")
        
        # Ensure it has an extension
        original_ext = file_info.get('extension', '')
        if original_ext and not suggested_name.endswith(original_ext):
            suggested_name += original_ext
        
        return suggested_name



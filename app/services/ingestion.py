from .projects import ProjectFilesService
from app.core.config import Settings, get_settings
from app.core.enums.processing import ProcessingEnum
import os
import re
from typing import Optional
import unicodedata

from langchain_community.document_loaders import PyMuPDFLoader
from langchain_community.document_loaders import TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter


class DocumentIngestionService:
    def __init__(self, project_id: str, settings: Optional[Settings] = None):
        self.project_id = project_id
        self.settings = settings or get_settings()
        self.project_path = ProjectFilesService().get_project_path(project_id=project_id)
        self.unicode_form = self.settings.INGESTION_UNICODE_NORMALIZATION
        self.strip_pattern = (
            re.compile(self.settings.INGESTION_STRIP_PATTERN)
            if self.settings.INGESTION_STRIP_PATTERN
            else None
        )
        self.url_pattern = (
            re.compile(self.settings.INGESTION_URL_PATTERN)
            if self.settings.INGESTION_URL_PATTERN
            else None
        )
        self.regex_replacements = [
            (re.compile(pattern), replacement)
            for pattern, replacement in (self.settings.INGESTION_REGEX_REPLACEMENTS or [])
        ]
        self.text_replacements = dict(self.settings.INGESTION_TEXT_REPLACEMENTS or {})

    def clean_text(self, text: str) -> str:
        """Apply configured Unicode normalization, strip patterns, and text replacements."""
        cleaned = (
            unicodedata.normalize(self.unicode_form, text or "")
            if self.unicode_form
            else (text or "")
        )
        if self.strip_pattern:
            cleaned = self.strip_pattern.sub("", cleaned)
        for pattern, replacement in self.regex_replacements:
            cleaned = pattern.sub(replacement, cleaned)
        for old, new in self.text_replacements.items():
            cleaned = cleaned.replace(old, new)
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned.strip()

    def extract_urls(self, text: str) -> list[str]:
        """Extract unique URLs matching the configured URL pattern."""
        if not self.url_pattern:
            return []
        seen = []
        for match in self.url_pattern.findall(text or ""):
            url = match.rstrip(".,;")
            if url not in seen:
                seen.append(url)
        return seen

    def get_file_extension(self,file_id:str)->str:
        return os.path.splitext(file_id)[-1]
    
    # using langchain to create chunks
    def get_file_loader(self,file_id:str)->object:
        file_ext=self.get_file_extension(file_id=file_id)
        file_path = os.path.join(self.project_path,file_id)

        if file_ext == ProcessingEnum.TXT.value:
            return TextLoader(file_path,encoding="utf-8")
        
        if file_ext == ProcessingEnum.PDF.value:
            return PyMuPDFLoader(file_path)
        
        return None #else
    
    # inside Loader() there is load() two objects document,metadata
    def get_file_content(self,file_id:str)->list:
        loader = self.get_file_loader(file_id=file_id)
        return loader.load()

    # inside Loader().load().textsplitter() textsplitter means=>chunks there are two objects document,metadata
    def process_file_content(self,file_content:list,file_id:str,chunk_size:int=100,chunk_overlap:int=20)->str:
        
        text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap = chunk_overlap,
            length_function=len
        )
        
        #we have chunks now but there are two objects document,metadata in each chunk
        file_contnet_texts=[
            self.clean_text(rec.page_content)
            for rec in file_content
        ]

        file_contnet_metadata=[
            {
                **rec.metadata,
                "urls": self.extract_urls(rec.page_content),
            }
            for rec in file_content
        ]

        # select each text with its metadata 
        chunks=text_splitter.create_documents(
            file_contnet_texts,
            metadatas=file_contnet_metadata
        )

        return chunks

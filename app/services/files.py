from app.core.config import Settings, get_settings
from app.core.paths import generate_random_string
from .projects import ProjectFilesService
from fastapi import UploadFile
from app.core.enums.responses import ResponseSignal
import hashlib
import os
import re

class FileService:
    def __init__(self, app_settings: Settings | None = None) -> None:
        self.app_settings = app_settings or get_settings()

        self.size_scale = 1024 * 1024  # FILE_MAX_SIZE is measured in MiB.

    # validate the uploaded file
    def validate_uploaded_file(self, file: UploadFile)->tuple:
        
        if file.content_type not in self.app_settings.FILE_ALLOWED_TYPE:
            return False,ResponseSignal.FILE_TYPE_NOT_SUPPORTED
        
        if file.size is None or file.size > self.app_settings.FILE_MAX_SIZE * self.size_scale:
            return False,ResponseSignal.FILE_SIZE_NOT_ALLWOEDT
        return True ,ResponseSignal.FILL_Success_upload

    async def sha256_upload(self, file: UploadFile) -> str:
        """Hash an upload incrementally, then rewind it for the actual file write."""
        digest = hashlib.sha256()
        await file.seek(0)
        while chunk := await file.read(self.app_settings.FILE_DEFAULT_CHUNK_SIZE):
            digest.update(chunk)
        await file.seek(0)
        return digest.hexdigest()

    @staticmethod
    def sha256_path(file_path: str) -> str:
        digest = hashlib.sha256()
        with open(file_path, "rb") as file_handle:
            while chunk := file_handle.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()
    
    # generate random string with file name 
    def generate_unique_filename(self,orig_file_name:str,project_id:str) -> tuple:
        randome_key: str = generate_random_string()
        project_dir: str = ProjectFilesService().get_project_path(project_id=project_id)

        cleaned_file_name: str= self.get_clean_file_name(orig_file_name=orig_file_name)

        new_file_path: str=os.path.join(
            project_dir,
            randome_key+"_"+cleaned_file_name
        )

        # check if file is exist to create new file name
        while os.path.exists(new_file_path):
            randome_key = generate_random_string()
            new_file_path=os.path.join(
            project_dir,
            randome_key+"_"+cleaned_file_name
        )

        return new_file_path,randome_key+"_"+cleaned_file_name
    
    # remove any special characters, except underscores using regular expression
    def get_clean_file_name(self, orig_file_name: str) -> str:

        # remove any special characters, except underscores using regular expression
        cleaned_file_name: str = re.sub(r'[^\w.]', '', orig_file_name.strip())

        # replace spaces with underscore
        cleaned_file_name = cleaned_file_name.replace(" ", "_")

        return cleaned_file_name

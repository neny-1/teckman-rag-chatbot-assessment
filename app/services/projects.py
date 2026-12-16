from app.core.paths import get_project_upload_dir


class ProjectFilesService:
    """Resolve filesystem locations for a project's uploaded documents."""

    def get_project_path(self, project_id: str) -> str:
        return str(get_project_upload_dir(project_id))

# storage_service.py
"""
Storage Service.
Handles interactions with Supabase Storage for uploading, signing, retrieving, and deleting document files.
"""
import logging

from supabase import Client, create_client

from app.core.config import settings

logger = logging.getLogger(__name__)


class StorageService:
    """
    Service responsible for interacting with Supabase Storage.
    """

    def __init__(self) -> None:
        """
        Initializes the Supabase client and checks/creates the private storage bucket.
        """
        self.bucket_name = "documents"

        # Don't try to initialize if keys are missing (useful for mock tests)
        if not settings.SUPABASE_URL or not settings.SUPABASE_SERVICE_ROLE_KEY:
            self.client = None
            logger.warning("Supabase credentials missing. StorageService initialized in mock mode.")
            return

        self.client: Client = create_client(
            settings.SUPABASE_URL,
            settings.SUPABASE_SERVICE_ROLE_KEY
        )
        self._ensure_bucket_exists()

    def _normalize_object_path(self, file_path: str) -> str:
        """Strip leading bucket prefix when callers pass 'documents/<path>'."""
        prefix = f"{self.bucket_name}/"
        if file_path.startswith(prefix):
            return file_path[len(prefix):]
        return file_path.lstrip("/")

    def _ensure_bucket_exists(self) -> None:
        """
        Helper to check if the 'documents' bucket exists, creating it if not.
        """
        if not self.client:
            return
        try:
            buckets = self.client.storage.list_buckets()
            exists = any(b.name == self.bucket_name for b in buckets)
            if not exists:
                self.client.storage.create_bucket(self.bucket_name, options={"public": False})
        except Exception as e:
            logger.warning("Bucket check/creation warning: %s", e)

    def upload_file(self, file_data: bytes, file_path: str, content_type: str) -> str:
        """
        Upload raw file bytes to Supabase storage.
        """
        clean_path = self._normalize_object_path(file_path)
        if not self.client:
            logger.info("StorageService in mock mode. Skipping upload.")
            return f"{self.bucket_name}/{clean_path}"

        file_options = {
            "content-type": content_type,
            "x-upsert": "true"
        }

        self.client.storage.from_(self.bucket_name).upload(
            path=clean_path,
            file=file_data,
            file_options=file_options
        )
        logger.info("Successfully uploaded file to storage: %s", clean_path)

        return f"{self.bucket_name}/{clean_path}"

    def get_signed_url(self, file_path: str, expires_in: int = 3600) -> str | None:
        """
        Generate a short-lived signed URL for a file stored in the private bucket.
        Returns None in mock mode or when signing fails so callers can fall back to authenticated download.
        """
        clean_path = self._normalize_object_path(file_path)
        if not self.client:
            return None
        try:
            res = self.client.storage.from_(self.bucket_name).create_signed_url(clean_path, expires_in)
            if isinstance(res, dict):
                return res.get("signedURL") or res.get("signedUrl") or res.get("signed_url")
            return getattr(res, "signed_url", None) or getattr(res, "signedURL", None)
        except Exception as e:
            logger.warning("Caught warning creating signed URL for %s: %s", clean_path, e)
            return None

    def get_public_url(self, file_path: str) -> str:
        """
        Get public URL for a file in Supabase storage (legacy helper retained for compatibility).
        """
        clean_path = self._normalize_object_path(file_path)
        if not self.client:
            return f"/storage/v1/object/public/{self.bucket_name}/{clean_path}"
        try:
            return self.client.storage.from_(self.bucket_name).get_public_url(clean_path)
        except Exception as e:
            logger.warning("Caught warning retrieving public URL for %s: %s", clean_path, e)
            return f"/storage/v1/object/public/{self.bucket_name}/{clean_path}"

    def delete_file(self, file_path: str | None) -> bool:
        """
        Delete an object from Supabase Storage. Safe no-op in mock mode or when file_path is empty.
        """
        if not file_path:
            return False
        clean_path = self._normalize_object_path(file_path)
        if not self.client:
            logger.info("StorageService in mock mode. Skipping delete for %s.", clean_path)
            return True
        try:
            self.client.storage.from_(self.bucket_name).remove([clean_path])
            logger.info("Deleted object from Supabase storage: %s", clean_path)
            return True
        except Exception as e:
            logger.warning("Failed to delete object from Supabase storage (%s): %s", clean_path, e)
            return False

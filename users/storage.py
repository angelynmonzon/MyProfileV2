import os
from django.core.files.storage import Storage
from django.core.files.storage import FileSystemStorage
from django.core.files.base import ContentFile
from django.conf import settings
import uuid

from users.image_utils import convert_to_webp, should_encode_upload, webp_name


class SupabaseStorage(Storage):
    """
    Custom Django storage backend for Supabase Storage.
    Falls back to FileSystemStorage if Supabase is not configured or fails to initialize.
    """
    
    def __init__(self, bucket_name=None):
        self.bucket_name = bucket_name or getattr(settings, 'SUPABASE_STORAGE_BUCKET', 'images')
        self.supabase = None
        self.use_supabase = False
        self.fallback_storage = FileSystemStorage(location=getattr(settings, 'MEDIA_ROOT'))
        
        try:
            from supabase import create_client
            supabase_url = getattr(settings, 'SUPABASE_URL')
            supabase_key = getattr(settings, 'SUPABASE_SERVICE_ROLE_KEY')

            if supabase_url and supabase_key:
                self.supabase = create_client(supabase_url, supabase_key)
                self.use_supabase = True
                print(f"[Supabase] Storage initialized OK, bucket='{self.bucket_name}'")
            else:
                print("[Supabase] Credentials not set, using local storage")
        except Exception as e:
            print(f"[Supabase] Failed to initialize: {e}")
            self.use_supabase = False
    
    def _save(self, name, content):
        """
        Save file to Supabase Storage or fallback storage.
        """
        print(f"[Supabase] _save called: name={name}, use_supabase={self.use_supabase}")
        # Generate unique filename if needed
        if not name:
            name = f"{uuid.uuid4()}.{content.name.split('.')[-1]}"
        name = name.replace('\\', '/')

        # Read file content
        content.seek(0)
        file_content = content.read()
        content_type = getattr(content, 'content_type', None) or 'image/jpeg'

        # Store every raster upload as WebP at WEBP_QUALITY (40%), whichever
        # backend ends up holding it. Uploaded .webp files are re-encoded too.
        if should_encode_upload(name):
            try:
                file_content = convert_to_webp(file_content)
                new_name = webp_name(name)
                if new_name != name:
                    new_name = self.get_available_name(new_name)
                name = new_name
                content_type = 'image/webp'
                content = ContentFile(file_content, name=os.path.basename(name))
            except Exception as e:
                print(f"[Supabase] WebP conversion skipped for '{name}': {e}")

        if not self.use_supabase:
            print(f"[Supabase] Falling back to local storage for: {name}")
            return self.fallback_storage._save(name, content)
        print(f"[Supabase] Uploading '{name}' to bucket '{self.bucket_name}' ({len(file_content)} bytes, type={content_type})")
        try:
            result = self.supabase.storage.from_(self.bucket_name).upload(
                path=name,
                file=file_content,
                file_options={
                    'content-type': content_type,
                    'upsert': 'true'
                }
            )
            print(f"[Supabase] Upload SUCCESS: {name}")
            return name
        except Exception as e:
            import traceback
            print(f"[Supabase] Upload FAILED: {e}")
            print(f"[Supabase] Traceback: {traceback.format_exc()}")
            return self.fallback_storage._save(name, content)
    
    def url(self, name):
        """
        Get public URL for the file.
        """
        if not self.use_supabase:
            return self.fallback_storage.url(name)
        
        name = name.replace('\\', '/')
        try:
            supabase_url = getattr(settings, 'SUPABASE_URL', '').rstrip('/')
            result = f"{supabase_url}/storage/v1/object/public/{self.bucket_name}/{name}"
            return result
        except Exception:
            # If public URL fails, try signed URL
            try:
                result = self.supabase.storage.from_(self.bucket_name).create_signed_url(
                    name,
                    expires_in=3600  # 1 hour
                )
                return result['signedURL']
            except Exception:
                # Fall back to local storage URL
                return self.fallback_storage.url(name)
    
    def exists(self, name):
        """
        Check if file exists in Supabase Storage.
        """
        if not self.use_supabase:
            return self.fallback_storage.exists(name)
        
        try:
            self.supabase.storage.from_(self.bucket_name).download(name)
            return True
        except Exception:
            return False
    
    def delete(self, name):
        """
        Delete file from Supabase Storage.
        """
        if not self.use_supabase:
            return self.fallback_storage.delete(name)
        
        try:
            self.supabase.storage.from_(self.bucket_name).remove([name])
        except Exception:
            pass
    
    def size(self, name):
        """
        Get file size from Supabase Storage.
        """
        if not self.use_supabase:
            return self.fallback_storage.size(name)
        
        try:
            result = self.supabase.storage.from_(self.bucket_name).get_metadata(name)
            return result.get('metadata', {}).get('size', 0)
        except Exception:
            return 0
    
    def deconstruct(self):
        return ('users.storage.SupabaseStorage', [], {})

    def get_available_name(self, name, max_length=None):
        """
        Generate a unique filename if the file already exists.
        """
        if self.exists(name):
            base, ext = os.path.splitext(name)
            name = f"{base}_{uuid.uuid4().hex[:8]}{ext}"
        return name

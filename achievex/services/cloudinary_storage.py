import cloudinary
import cloudinary.uploader
from cloudinary.utils import cloudinary_url


class StorageNotConfiguredError(RuntimeError):
    pass


def configure_storage(app):
    name = app.config.get("CLOUDINARY_CLOUD_NAME")
    key = app.config.get("CLOUDINARY_API_KEY")
    secret = app.config.get("CLOUDINARY_API_SECRET")
    if not all((name, key, secret)):
        return False
    cloudinary.config(cloud_name=name, api_key=key, api_secret=secret, secure=True)
    return True


def upload_certificate(file_storage, user_id, file_format, configured):
    if not configured:
        raise StorageNotConfiguredError("Cloudinary is not configured.")

    resource_type = "raw" if file_format == "pdf" else "image"
    result = cloudinary.uploader.upload(
        file_storage.stream,
        folder=f"achievex/{user_id}",
        resource_type=resource_type,
        type="authenticated",
        use_filename=False,
        unique_filename=True,
        overwrite=False,
    )
    return {
        "public_id": result["public_id"],
        "secure_url": result["secure_url"],
        "resource_type": resource_type,
        "file_format": file_format,
    }


def signed_asset_url(public_id, resource_type, file_format):
    url, _ = cloudinary_url(
        public_id,
        resource_type=resource_type,
        type="authenticated",
        sign_url=True,
        secure=True,
        format=file_format if resource_type == "image" else None,
    )
    return url


def delete_asset(public_id, resource_type):
    return cloudinary.uploader.destroy(
        public_id,
        resource_type=resource_type,
        type="authenticated",
        invalidate=True,
    )

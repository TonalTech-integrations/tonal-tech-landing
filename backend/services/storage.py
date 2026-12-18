from datetime import timedelta

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from backend.config import Settings, get_settings

settings = get_settings()


def build_s3_client(config: Settings):
    """Crea el cliente S3 usando el rol de ejecucion cuando no hay claves estaticas."""
    kwargs = {"region_name": config.aws_region}
    if config.aws_access_key_id and config.aws_secret_access_key:
        kwargs["aws_access_key_id"] = config.aws_access_key_id
        kwargs["aws_secret_access_key"] = config.aws_secret_access_key
    return boto3.client("s3", **kwargs)


s3_client = build_s3_client(settings)


def get_presigned_upload_url(object_key: str, content_type: str = "video/mp4", expires_in: int = 900) -> str:
    try:
        url = s3_client.generate_presigned_url(
            ClientMethod="put_object",
            Params={
                "Bucket": settings.aws_s3_bucket,
                "Key": object_key,
                "ContentType": content_type,
            },
            ExpiresIn=expires_in,
        )
        return url
    except (BotoCoreError, ClientError) as error:
        raise RuntimeError(f"Failed to create upload URL: {error}")


def get_presigned_download_url(object_key: str, expires_in: int = 900) -> str:
    try:
        url = s3_client.generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": settings.aws_s3_bucket,
                "Key": object_key,
            },
            ExpiresIn=expires_in,
        )
        return url
    except (BotoCoreError, ClientError) as error:
        raise RuntimeError(f"Failed to create download URL: {error}")

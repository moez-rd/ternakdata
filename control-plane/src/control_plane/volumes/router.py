import posixpath
from collections.abc import Sequence
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Request, status
from fastapi.responses import StreamingResponse

from control_plane.catalogs.models import Catalog
from control_plane.deps import VolumeServiceDep
from control_plane.ports import VolumeEntry, VolumePart
from control_plane.settings import MAX_PARTS
from control_plane.volumes.models import Volume, VolumeUpload
from control_plane.volumes.paths import logical_path
from control_plane.volumes.schemas import (
    EntryRead,
    FolderDeleted,
    FolderListing,
    UploadCreate,
    UploadRead,
    VolumeCreate,
    VolumeRead,
    VolumeUpdate,
)
from control_plane.volumes.service import SeenVolume
from control_plane.volumes.uploads import part_count

router = APIRouter(
    prefix="/projects/{project_id}/catalogs/{catalog_name}/volumes", tags=["volumes"]
)
VOLUME = "/{namespace}/{name}"

# Paths go in the query, relative to the volume, so they need no escaping in the URL path.
FilePath = Annotated[str, Query(description="The file's path in the volume, such as a/b.csv")]
FolderPath = Annotated[
    str, Query(description="The folder's path in the volume, such as a/b; empty for the volume")
]
UPLOAD = VOLUME + "/uploads/{upload_id}"

# The only types a browser may show in its window; every other file is downloaded. A file
# is served as its extension says, never as it claims to be.
INLINE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}
# On every download: the browser must not guess another type, and a page opened from it
# runs no script and reaches nothing as the console's origin.
DOWNLOAD_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "sandbox",
    "Accept-Ranges": "bytes",
    "Cache-Control": "private, no-cache",
}


@router.get("")
async def list_volumes(
    project_id: str,
    catalog_name: str,
    service: VolumeServiceDep,
    namespace: Annotated[str | None, Query(description="Only the volumes of this one")] = None,
) -> list[VolumeRead]:
    """The volumes that the caller may read. Any other is not found, here and below."""
    return [_volume(seen) for seen in await service.list(project_id, catalog_name, namespace)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_volume(
    project_id: str, catalog_name: str, data: VolumeCreate, service: VolumeServiceDep
) -> VolumeRead:
    return _volume(await service.create(project_id, catalog_name, data))


@router.get(VOLUME)
async def get_volume(
    project_id: str, catalog_name: str, namespace: str, name: str, service: VolumeServiceDep
) -> VolumeRead:
    return _volume(await service.get(project_id, catalog_name, namespace, name))


@router.patch(VOLUME)
async def rename_volume(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    data: VolumeUpdate,
    service: VolumeServiceDep,
) -> VolumeRead:
    return _volume(await service.rename(project_id, catalog_name, namespace, name, data))


@router.delete(VOLUME, status_code=status.HTTP_204_NO_CONTENT)
async def delete_volume(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    confirm_name: Annotated[str, Query(description="Must equal the name, as a safety check")],
    service: VolumeServiceDep,
) -> None:
    """Deletes the volume and every file in it."""
    await service.delete(project_id, catalog_name, namespace, name, confirm_name)


@router.get(VOLUME + "/folders")
async def list_folder(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    service: VolumeServiceDep,
    path: FolderPath = "",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> FolderListing:
    """One level of the folder: the folders and files directly in it."""
    catalog, volume, listing = await service.list_folder(
        project_id, catalog_name, namespace, name, path, cursor, limit
    )
    return FolderListing(
        entries=[_entry(catalog, volume, entry) for entry in listing.entries],
        cursor=listing.cursor,
    )


@router.delete(VOLUME + "/folders")
async def delete_folder(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    path: FolderPath,
    service: VolumeServiceDep,
) -> FolderDeleted:
    """Deletes every file under the folder, in its subfolders too."""
    deleted = await service.delete_folder(project_id, catalog_name, namespace, name, path)
    return FolderDeleted(deleted_files=deleted)


@router.get(VOLUME + "/files")
async def get_file(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    path: FilePath,
    service: VolumeServiceDep,
) -> EntryRead:
    """The file's details, not its content."""
    return _entry(*await service.head(project_id, catalog_name, namespace, name, path))


@router.get(
    VOLUME + "/files/content",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"application/octet-stream": {}}, "description": "The file"},
        206: {"content": {"application/octet-stream": {}}, "description": "The range asked for"},
        416: {"description": "The range starts past the end of the file"},
    },
)
async def download_file(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    path: FilePath,
    service: VolumeServiceDep,
    range_: Annotated[
        str | None, Header(alias="Range", description="One byte range, such as bytes=0-1023")
    ] = None,
) -> StreamingResponse:
    """The file's content. PNG, JPEG, WebP and PDF files show in the browser; every other
    file is downloaded."""
    download = await service.download(project_id, catalog_name, namespace, name, path, range_)
    filename = posixpath.basename(path)
    media_type = INLINE_TYPES.get(posixpath.splitext(filename)[1].lower())
    headers = DOWNLOAD_HEADERS | {
        "Content-Disposition": _disposition("inline" if media_type else "attachment", filename),
        "Content-Length": str(download.length),
        "ETag": f'"{download.etag}"',
        "Last-Modified": download.modified_at.strftime("%a, %d %b %Y %H:%M:%S GMT"),
    }
    if download.content_range is not None:
        headers["Content-Range"] = download.content_range
    return StreamingResponse(
        download.body,
        status_code=status.HTTP_206_PARTIAL_CONTENT
        if download.content_range
        else status.HTTP_200_OK,
        media_type=media_type or "application/octet-stream",
        headers=headers,
    )


@router.post(VOLUME + "/uploads", status_code=status.HTTP_201_CREATED)
async def start_upload(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    data: UploadCreate,
    service: VolumeServiceDep,
) -> UploadRead:
    """Start uploading a file in parts. Send every part, then complete the upload; the
    file replaces the one at its path then. An upload not completed within 24 hours is
    aborted."""
    catalog, volume, upload = await service.start_upload(
        project_id, catalog_name, namespace, name, data
    )
    return _upload(catalog, volume, upload, [])


@router.get(UPLOAD)
async def get_upload(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    upload_id: UUID,
    service: VolumeServiceDep,
) -> UploadRead:
    """The upload and the parts it has received: to resume it, send the others."""
    return _upload(*await service.get_upload(project_id, catalog_name, namespace, name, upload_id))


@router.put(
    UPLOAD + "/parts/{number}",
    status_code=status.HTTP_204_NO_CONTENT,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def send_part(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    upload_id: UUID,
    number: Annotated[int, Path(ge=1, le=MAX_PARTS, description="From 1")],
    request: Request,
    content_length: Annotated[int, Header(ge=0)],
    service: VolumeServiceDep,
) -> None:
    """Send part `number` as the raw body: `part_size` bytes, the last part the rest.
    Sending a part again replaces it."""
    await service.send_part(
        project_id,
        catalog_name,
        namespace,
        name,
        upload_id,
        number,
        content_length,
        request.stream(),
    )


@router.post(UPLOAD + "/complete")
async def complete_upload(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    upload_id: UUID,
    service: VolumeServiceDep,
) -> EntryRead:
    """Join the parts into the file. Fails, naming them, while parts are missing."""
    return _entry(
        *await service.complete_upload(project_id, catalog_name, namespace, name, upload_id)
    )


@router.delete(UPLOAD, status_code=status.HTTP_204_NO_CONTENT)
async def abort_upload(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    upload_id: UUID,
    service: VolumeServiceDep,
) -> None:
    """Abort the upload and drop the parts sent."""
    await service.abort_upload(project_id, catalog_name, namespace, name, upload_id)


@router.delete(VOLUME + "/files", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    project_id: str,
    catalog_name: str,
    namespace: str,
    name: str,
    path: FilePath,
    service: VolumeServiceDep,
) -> None:
    await service.delete_file(project_id, catalog_name, namespace, name, path)


def _volume(seen: SeenVolume) -> VolumeRead:
    volume, catalog = seen.volume, seen.volume.catalog
    return VolumeRead(
        id=volume.id,
        catalog=catalog.sql_name,
        namespace=volume.namespace,
        name=volume.name,
        path=logical_path(catalog.sql_name, volume.namespace, volume.name, ""),
        created_at=volume.created_at,
        updated_at=volume.updated_at,
        may_write=seen.may_write,
        may_manage=seen.may_manage,
    )


def _entry(catalog: Catalog, volume: Volume, entry: VolumeEntry) -> EntryRead:
    last = entry.path.removesuffix("/").rsplit("/", 1)[-1]
    return EntryRead(
        name=last + "/" if entry.folder else last,
        path=logical_path(catalog.sql_name, volume.namespace, volume.name, entry.path),
        folder=entry.folder,
        size=entry.size,
        modified_at=entry.modified_at,
        etag=entry.etag,
    )


def _upload(
    catalog: Catalog, volume: Volume, upload: VolumeUpload, received: Sequence[VolumePart]
) -> UploadRead:
    return UploadRead(
        id=upload.id,
        path=logical_path(catalog.sql_name, volume.namespace, volume.name, upload.path),
        size=upload.size,
        part_size=upload.part_size,
        parts=part_count(upload.size, upload.part_size),
        received=[part.number for part in received],
        expires_at=upload.expires_at,
    )


def _disposition(kind: str, filename: str) -> str:
    """The filename in UTF-8 (RFC 6266), and an ASCII one for clients that cannot read it."""
    fallback = "".join(
        c if c.isascii() and c.isprintable() and c not in '"\\' else "_" for c in filename
    )
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(filename, safe='')}"

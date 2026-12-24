from collections import defaultdict
from itertools import batched
from typing import Iterable

from website.auth.permissions import ResourceRef, ResourceType
from website.config import MAX_FILES_IN_FOLDER
from website.core.errors import ResourceNotFoundError
from website.models import File, Folder, FolderLockScope
from website.queries.resource_loader import ResourceLoader


FOLDER_DISPLAY_FIELDS = (
    "id", "owner_id", "parent_id", "name", "created_at", "last_modified_at",
    "trashed_at",
)
FILE_DISPLAY_FIELDS = (
    "id", "name", "in_trash", "state", "parent_id", "owner_id", "is_locked",
    "lock_from_id", "lock_from_name", "is_dir", "type", "size", "created_at",
    "last_modified_at", "encryption_method", "in_trash_since", "extension",
    "parent_id", "crc", "subs_count", "has_photo_metadata", "has_raw_metadata",
    "thumbnail_cache_id", "has_video_metadata", "iv", "key",
    "frontend_id", "end_to_end_encryption", "e2ee_salt", "e2ee_counter", "e2ee_verifier",
)
_LOCK_FIELDS = {"is_locked", "lock_from_id", "lock_from_name"}
FILE_QUERY_FIELDS = tuple(field for field in FILE_DISPLAY_FIELDS if field not in _LOCK_FIELDS)


def _add_lock_fields(rows: list[dict], resource_type: ResourceType, inherited_folder_state=None) -> list[dict]:
    if inherited_folder_state is not None:
        if resource_type != ResourceType.FOLDER:
            raise ValueError("Inherited folder state can only be used for folder displays")
        direct_locks = {
            str(folder_id)
            for folder_id in FolderLockScope.objects.filter(
                owner_id__in={row["owner_id"] for row in rows},
                folder_id__in=(row["id"] for row in rows),
            ).values_list("folder_id", flat=True)
        }
        for row in rows:
            row_id = str(row["id"])
            direct_lock = row_id in direct_locks
            row.update(
                is_locked=direct_lock or inherited_folder_state.lock_id is not None,
                lock_from_id=row_id if direct_lock else inherited_folder_state.lock_id,
                lock_from_name=row["name"] if direct_lock else inherited_folder_state.lock_name,
            )
        return rows

    by_owner = defaultdict(list)
    by_id = {str(row["id"]): row for row in rows}
    for row in rows:
        by_owner[row["owner_id"]].append(str(row["id"]))
    loader = ResourceLoader()
    for owner_id, ids in by_owner.items():
        for batch in batched(dict.fromkeys(ids), MAX_FILES_IN_FOLDER + 1):
            contexts = loader.resolve_many(
                tuple(ResourceRef(resource_type, resource_id) for resource_id in batch), owner_id,
            )
            for context in contexts:
                by_id[context.resource_id].update(
                    is_locked=context.is_locked,
                    lock_from_id=context.effective_lock_scope_id,
                    lock_from_name=context.effective_lock_scope_name,
                )
    return rows


def _display_queryset(model, owner_id: int, ids: Iterable[str]):
    queryset = model.objects.filter(owner_id=owner_id, id__in=ids)
    if model is File:
        queryset = queryset.annotate(**File.get_display_annotate())
    return queryset


def _load_displays(resources: Iterable, model, fields, resource_type: ResourceType, inherited_folder_state=None) -> list[dict]:
    resources = tuple(resources)
    if not resources:
        return []
    by_owner = defaultdict(list)
    for resource in resources:
        by_owner[resource.owner_id].append(resource.id)
    rows = []
    for owner_id, ids in by_owner.items():
        rows.extend(_display_queryset(model, owner_id, ids).values(*fields))
    _add_lock_fields(rows, resource_type, inherited_folder_state)
    by_id = {str(row["id"]): row for row in rows}
    return [by_id[str(resource.id)] for resource in resources if str(resource.id) in by_id]


def load_file_displays(files: Iterable[File]) -> list[dict]:
    return _load_displays(files, File, FILE_QUERY_FIELDS, ResourceType.FILE)


def load_folder_displays(folders: Iterable[Folder], inherited_state=None) -> list[dict]:
    """Load folder display rows, optionally inheriting the already-authorized parent state."""
    return _load_displays(
        folders, Folder, FOLDER_DISPLAY_FIELDS, ResourceType.FOLDER,
        inherited_folder_state=inherited_state,
    )


def _load_display(resource_id: str, owner_id: int, model, fields, resource_type: ResourceType) -> dict:
    row = _display_queryset(model, owner_id, [resource_id]).values(*fields).first()
    if row is None:
        raise ResourceNotFoundError()
    return _add_lock_fields([row], resource_type)[0]


def load_file_display(file_id: str, owner_id: int) -> dict:
    return _load_display(file_id, owner_id, File, FILE_QUERY_FIELDS, ResourceType.FILE)


def load_folder_display(folder_id: str, owner_id: int) -> dict:
    return _load_display(folder_id, owner_id, Folder, FOLDER_DISPLAY_FIELDS, ResourceType.FOLDER)

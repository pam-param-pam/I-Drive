import uuid
import secrets

from django.contrib.auth.models import User
from django.db import models
from django.db.models import Q
from django.db.models.fields.json import KeyTextTransform
from django.utils import timezone


class NamespaceOperation(models.Model):
    class State(models.TextChoices):
        PENDING = "pending"
        FAILED = "failed"

    class Action(models.TextChoices):
        MOVE = "move"
        TRASH = "trash"
        RESTORE = "restore"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    action = models.CharField(max_length=8, choices=Action.choices)
    destination_id = models.CharField(max_length=64, null=True, blank=True)
    request_context = models.JSONField()
    refs = models.JSONField()
    cursor = models.PositiveIntegerField(default=0)
    state = models.CharField(max_length=8, choices=State.choices, default=State.PENDING)
    last_error = models.CharField(max_length=500, blank=True, default="")
    next_attempt_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "next_attempt_at"])]
        constraints = [
            models.UniqueConstraint(
                KeyTextTransform("user_id", "request_context"),
                KeyTextTransform("request_id", "request_context"),
                name="namespace_operation_unique_request",
            ),
            models.CheckConstraint(condition=Q(state__in=["pending", "failed"]),
                                   name="namespace_operation_valid_state"),
            models.CheckConstraint(
                condition=(Q(action="move", destination_id__isnull=False)
                           | Q(action__in=["trash", "restore"], destination_id__isnull=True)),
                name="namespace_operation_valid_action",
            ),
        ]


def generate_folder_event_key() -> str:
    return secrets.token_hex(32)


class FolderLockScope(models.Model):
    folder = models.OneToOneField("Folder", on_delete=models.CASCADE, primary_key=True, related_name="lock_scope")
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="folder_lock_scopes")
    password = models.TextField()
    event_key = models.CharField(max_length=64, default=generate_folder_event_key, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)


class FolderHashWork(models.Model):
    folder = models.OneToOneField("Folder", on_delete=models.CASCADE, primary_key=True, related_name="hash_work")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)


class FolderHeightRepair(models.Model):
    folder = models.OneToOneField("Folder", on_delete=models.CASCADE, primary_key=True, related_name="height_repair")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

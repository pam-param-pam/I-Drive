from django.conf import settings


def _trusted_client_ip(request) -> str:
    if settings.BEHIND_NGINX:
        return request.META.get("HTTP_X_REAL_IP", "").strip()
    return request.META.get("REMOTE_ADDR", "")

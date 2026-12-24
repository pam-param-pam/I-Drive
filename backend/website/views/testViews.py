from django.http import JsonResponse
from rest_framework.decorators import api_view, throttle_classes, permission_classes
from rest_framework.permissions import AllowAny

from website.auth.permissions import AllowedNetwork
from website.auth.throttle import defaultAuthUserThrottle
from website.core.helpers import get_ip


@api_view(['GET'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([AllowAny & AllowedNetwork])
def your_ip(request):
    ip, from_nginx = get_ip(request)
    return JsonResponse({"ip": ip, "nginx": from_nginx})

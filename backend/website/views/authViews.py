from django.http import JsonResponse, HttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.decorators import throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.permissions import IsAuthenticated

from website.auth.permissions import PrincipalFactory
from website.auth.throttle import LoginThrottle, RegisterThrottle, PasswordChangeThrottle, defaultAuthUserThrottle
from website.core.Serializers import DeviceTokenSerializer
from website.core.helpers import extract_key
from website.models import PerDeviceToken
from website.services import auth_service, two_factor_service
from website.services import user_service


@api_view(['GET'])
@throttle_classes([])
@permission_classes([AllowAny])
def healthcheck_view(request):
    return HttpResponse(status=204)

@api_view(['POST'])
@throttle_classes([LoginThrottle])
@permission_classes([AllowAny])
def login_per_device_view(request):
    username = extract_key(request.data, "username")
    password = extract_key(request.data, "password")

    result = auth_service.login_device(request, username, password, code=request.data.get("code"))
    if isinstance(result, dict):
        return JsonResponse(result, status=200)
    raw_token, token_obj = result
    auth_data = {"auth_token": raw_token, "device_id": token_obj.device_id}
    return JsonResponse(auth_data, status=200)


@api_view(['POST'])
@throttle_classes([LoginThrottle])
@permission_classes([IsAuthenticated])
def logout_per_device_view(request):
    auth_service.logout_device(request, request.user, request.auth.device_id)
    return HttpResponse(status=204)


@api_view(['POST'])
@throttle_classes([RegisterThrottle])
@permission_classes([AllowAny])
def register_user_view(request):
    username = extract_key(request.data, "username")
    password = extract_key(request.data, "password")

    raw_token, token_obj = auth_service.register_user(request, username, password)
    auth_data = {"auth_token": raw_token, "device_id": token_obj.device_id}
    return JsonResponse(auth_data, status=200)


@api_view(['PATCH'])
@throttle_classes([PasswordChangeThrottle])
@permission_classes([IsAuthenticated])
def change_password_view(request):
    current_password = extract_key(request.data, "current_password")
    new_password = extract_key(request.data, "new_password")

    auth_service.change_password(
        request,
        PrincipalFactory.from_authenticated_request(request),
        current_password,
        new_password,
        code=request.data.get("code"),
    )
    return HttpResponse(status=204)


@api_view(['POST'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([IsAuthenticated])
def two_factor_enroll_view(request):
    return JsonResponse(two_factor_service.begin_enrollment(request, request.data.get("current_password")), status=200)


@api_view(['POST'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([IsAuthenticated])
def two_factor_enroll_confirm_view(request):
    codes = two_factor_service.confirm_enrollment(request, request.data.get("code"))
    return JsonResponse({"recovery_codes": codes}, status=200)


@api_view(['POST'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([IsAuthenticated])
def two_factor_disable_view(request):
    two_factor_service.disable(request, request.data.get("current_password"), request.data.get("code"), request.data.get("recovery_code"))
    return HttpResponse(status=204)


@api_view(['POST'])
@throttle_classes([LoginThrottle])
@permission_classes([AllowAny])
def get_qr_session_view(request):
    session_id, expire_at = auth_service.create_qr_session(request)
    auth_dict = {"session_id": session_id, "expire_at": expire_at}
    return JsonResponse(auth_dict, status=200)


@api_view(['PATCH'])
@throttle_classes([LoginThrottle])
@permission_classes([IsAuthenticated])
def authenticate_qr_session_view(request, session_id):
    long_lived = request.data.get("long_lived", False)
    auth_service.authenticate_qr_session(
        request,
        session_id,
        long_lived=long_lived,
        code=request.data.get("code"),
        recovery_code=request.data.get("recovery_code"),
    )
    return HttpResponse(status=204)


@api_view(['GET'])
@throttle_classes([LoginThrottle])
@permission_classes([IsAuthenticated])
def get_qr_session_device_info_view(request, session_id):
    session_data = auth_service.get_qr_session_device_info(request.user, session_id)
    return JsonResponse(session_data, status=200)


@api_view(['DELETE'])
@throttle_classes([LoginThrottle])
@permission_classes([IsAuthenticated])
def cancel_pending_qr_session_view(request, session_id):
    auth_service.cancel_pending_qr_session(session_id)
    return HttpResponse(status=204)


@api_view(['GET'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([IsAuthenticated])
def list_active_devices_view(request):
    user_service.authorize_user(PrincipalFactory.from_authenticated_request(request), "read")
    tokens = PerDeviceToken.objects.get_active_for_user(user=request.user)
    data = DeviceTokenSerializer.serialize_objects(tokens)
    return JsonResponse(data, safe=False)


@api_view(['POST'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([IsAuthenticated])
def logout_all_devices_view(request):
    auth_service.logout_all_devices_for_user(request, request.user, code=request.data.get("code"))
    return HttpResponse(status=204)


@api_view(['DELETE'])
@throttle_classes([defaultAuthUserThrottle])
@permission_classes([IsAuthenticated])
def revoke_device_view(request, device_id):
    auth_service.revoke_device_for_user(request, request.user, device_id, code=request.data.get("code"))
    return HttpResponse(status=204)

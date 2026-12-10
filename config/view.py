from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from nightwatch.engine import manager
from nightwatch.validation import Invalid, decode


@require_GET
async def health_check(request):
    return JsonResponse({"status": "ok"})


@csrf_exempt
@require_POST
async def decide(request):
    try:
        raw, canonical = decode(request.body)
        status, body = await manager.dispatch(raw, canonical)
    except RequestDataTooBig:
        status, body = 400, {"error": "MALFORMED_JSON"}
    except Invalid as exc:
        status, body = 400, {"error": str(exc)}
    return JsonResponse(body, status=status)


def bad_request(request, exception):
    return JsonResponse({"error": "INVALID_FIELD"}, status=400)

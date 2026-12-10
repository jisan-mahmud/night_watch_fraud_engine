from django.urls import path

from .view import decide, health_check, bad_request

urlpatterns = [path("health", health_check), path("decide", decide)]
handler400 = bad_request

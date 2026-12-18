from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.shortcuts import redirect
from django.urls import include, path


def root_redirect(request):
    if request.user.is_authenticated:
        return redirect("dashboard:panel")
    return redirect("accounts:login")


urlpatterns = [
    path("", root_redirect, name="root"),
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("core/", include("core.urls")),
    path("panel/", include("dashboard.urls")),
    path("inventario/", include("inventory.urls")),
    path("produccion/", include("production.urls")),
    path("comercial/", include("sales.urls")),
    path("tesoreria/", include("treasury.urls")),
    path("contabilidad/", include("accounting.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

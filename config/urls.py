from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "HIPOS Administration"
admin.site.site_title = "HIPOS Admin"
admin.site.index_title = "System management"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("", include("core.urls")),
]

# Custom error handlers are displayed when DEBUG=False.
handler404 = "config.views.custom_404"
handler500 = "config.views.custom_500"

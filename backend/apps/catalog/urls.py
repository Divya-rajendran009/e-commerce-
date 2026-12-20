from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .views import AdminCategoryViewSet, AdminProductViewSet, CategoryViewSet, ListScanView, ProductViewSet, dashboard
from .images import product_image

router = DefaultRouter()
router.register("categories", CategoryViewSet, basename="category")
router.register("products", ProductViewSet, basename="product")
admin_router = DefaultRouter()
admin_router.register("products", AdminProductViewSet, basename="admin-product")
admin_router.register("categories", AdminCategoryViewSet, basename="admin-category")

urlpatterns = [
    path("products/<int:pk>/image/", product_image, name="catalogue-image"),
    path("list-scan/", ListScanView.as_view(), name="list-scan"),
    path("", include(router.urls)),
    path("admin/", include(admin_router.urls)),
    path("admin/dashboard/", dashboard),
]

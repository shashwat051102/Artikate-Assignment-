from django.urls import path

from . import views

urlpatterns = [
    path("summary/", views.summary, name="order-summary"),
    path("summary/broken/", views.broken_summary, name="broken-order-summary"),
]

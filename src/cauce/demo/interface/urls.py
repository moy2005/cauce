from django.urls import path

from cauce.demo.interface import views

app_name = "demo"

urlpatterns = [path("demo/", views.demo, name="start")]

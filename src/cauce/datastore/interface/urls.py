from django.urls import URLPattern, URLResolver, include, path

from cauce.datastore.interface import views

app_name = "datastore"

workspace_patterns: list[URLPattern | URLResolver] = [
    path("tablas/", views.table_list, name="tables"),
    path("tablas/nueva/", views.new_table, name="new"),
    path("tablas/<uuid:table_id>/", views.table_detail, name="table"),
    path("tablas/<uuid:table_id>/filas/", views.add_row, name="add-row"),
    path(
        "tablas/<uuid:table_id>/filas/<uuid:row_id>/borrar/",
        views.delete_row,
        name="delete-row",
    ),
    path("tablas/<uuid:table_id>/borrar/", views.delete_table, name="delete"),
]

urlpatterns = [path("e/<slug:slug>/", include(workspace_patterns))]

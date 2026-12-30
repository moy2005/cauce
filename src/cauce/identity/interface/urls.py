from django.urls import path

from cauce.identity.interface import views

app_name = "identity"

urlpatterns = [
    path("entrar/", views.sign_in, name="login"),
    path("entrar/verificacion/", views.second_factor, name="second_factor"),
    path("registro/", views.sign_up, name="signup"),
    path("recuperar/", views.forgot_password, name="forgot_password"),
    path("recuperar/codigo/", views.reset_code, name="reset_code"),
    path("recuperar/<slug:token>/", views.reset_password, name="reset_password"),
    path("cuenta/correo/", views.resend_verification, name="resend_verification"),
    path("cuenta/correo/codigo/", views.verify_code, name="verify_code"),
    path("cuenta/correo/<str:token>/", views.verify_email, name="verify_email"),
    path("salir/", views.sign_out, name="logout"),
    path("cuenta/", views.account, name="account"),
    path("cuenta/contrasena/", views.change_password, name="change_password"),
    path("cuenta/verificacion/activar/", views.enable_second_factor, name="enable_2fa"),
    path("cuenta/verificacion/desactivar/", views.disable_second_factor, name="disable_2fa"),
    path("cuenta/verificacion/codigos/", views.regenerate_backup_codes, name="regenerate_codes"),
]

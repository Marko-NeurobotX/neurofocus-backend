from django.urls import path

from . import views

urlpatterns = [
    path("auth/csrf/", views.CsrfView.as_view(), name="auth-csrf"),
    path("auth/register/", views.RegisterView.as_view(), name="auth-register"),
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("auth/password/", views.PasswordChangeView.as_view(), name="auth-password"),
    path("auth/password-reset/", views.PasswordResetRequestView.as_view(), name="auth-password-reset"),
    path("auth/password-reset/confirm/", views.PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("me/", views.MeView.as_view(), name="me"),
    path("me/data/", views.MyDataView.as_view(), name="me-data"),
    path("me/profile/", views.ProfileView.as_view(), name="me-profile"),
    path("me/preferences/", views.PreferencesView.as_view(), name="me-preferences"),
    path("me/export/", views.ExportView.as_view(), name="me-export"),
    path("me/state/", views.StateView.as_view(), name="me-state"),
    path("me/consent/", views.ConsentView.as_view(), name="me-consent"),
]

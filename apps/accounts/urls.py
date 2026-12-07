from django.urls import path

from .api import (
    AccountOrganizationsView,
    CSRFView,
    LoginView,
    LogoutView,
    MeView,
    PasswordChangeView,
    RegisterView,
    RevokeSessionsView,
    SecurityEventListView,
)

app_name = "accounts"
urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("csrf/", CSRFView.as_view(), name="csrf"),
    path("login/", LoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("me/", MeView.as_view(), name="me"),
    path("organizations/", AccountOrganizationsView.as_view(), name="organizations"),
    path("password/change/", PasswordChangeView.as_view(), name="password-change"),
    path("sessions/revoke-all/", RevokeSessionsView.as_view(), name="revoke-sessions"),
    path("security-events/", SecurityEventListView.as_view(), name="security-events"),
]

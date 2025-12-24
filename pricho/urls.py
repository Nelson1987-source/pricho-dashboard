from django.contrib import admin
from django.urls import path, include
from django.contrib.auth import views as auth_views
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth import logout
from django.shortcuts import redirect
from core import views as core_views

# -------------------- Custom GET/POST logout --------------------
@csrf_exempt
@never_cache
def custom_logout(request):
    """
    Custom logout view that supports GET/POST requests (no CSRF required)
    and safely redirects to login page after logging out.
    """
    if request.user.is_authenticated:
        logout(request)
    return redirect('login')

# -------------------- URL patterns --------------------
urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),

    # Login view (never cached)
    path(
        'login/',
        never_cache(auth_views.LoginView.as_view(template_name='registration/login.html')),
        name='login'
    ),

    # Logout view (GET/POST allowed, never cached)
    path(
        'logout/',
        custom_logout,
        name='logout'
    ),

    # Password reset/change URLs (under root)
    path(
        'password_change/',
        auth_views.PasswordChangeView.as_view(template_name='registration/password_change_form.html'),
        name='password_change'
    ),
    path(
        'password_change/done/',
        auth_views.PasswordChangeDoneView.as_view(template_name='registration/password_change_done.html'),
        name='password_change_done'
    ),
    path(
        'password_reset/',
        auth_views.PasswordResetView.as_view(template_name='registration/password_reset_form.html'),
        name='password_reset'
    ),
    path(
        'password_reset/done/',
        auth_views.PasswordResetDoneView.as_view(template_name='registration/password_reset_done.html'),
        name='password_reset_done'
    ),
    path(
        'reset/<uidb64>/<token>/',
        auth_views.PasswordResetConfirmView.as_view(template_name='registration/password_reset_confirm.html'),
        name='password_reset_confirm'
    ),
    path(
        'reset/done/',
        auth_views.PasswordResetCompleteView.as_view(template_name='registration/password_reset_complete.html'),
        name='password_reset_complete'
    ),

    # Core app URLs: dashboard, projects, reports, etc.
    path('', include('core.urls')),  # Root path
]

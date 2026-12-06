"""Account registration, authentication, and logout views."""

from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect, render, resolve_url
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from ..forms import LoginForm, RegisterForm

AUTH_VARIANTS = {
    'signin': {
        'eyebrow': 'Welcome back',
        'title': 'Sign in',
        'lede': 'Pick up where your group left off.',
        'submit': 'Sign in',
        'alt_text': 'New to Trip Sync?',
        'alt_link': 'Create an account',
    },
    'signup': {
        'eyebrow': 'Get started',
        'title': 'Create an account',
        'lede': 'Plan trips with friends: vote, build the days, split the costs.',
        'submit': 'Create account',
        'alt_text': 'Already have an account?',
        'alt_link': 'Sign in',
    },
}


def _safe_next(request):
    """The page to return to after signing in, if it is one of ours."""
    target = request.POST.get('next') or request.GET.get('next') or ''
    if url_has_allowed_host_and_scheme(
        target,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return target
    return ''


def _account_form(request, mode):
    """The bound sign-in or sign-up form for this request."""
    data = request.POST if request.method == 'POST' else None
    if mode == 'signup':
        return RegisterForm(data)
    return LoginForm(request, data)


def _complete_account(request, form, mode):
    """Create or authenticate the user behind a valid form and log them in."""
    user = form.save() if mode == 'signup' else form.user
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    return user


def _auth_page(request, mode):
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)

    form = _account_form(request, mode)
    next_url = _safe_next(request)
    if request.method == 'POST' and form.is_valid():
        _complete_account(request, form, mode)
        return redirect(next_url or resolve_url(settings.LOGIN_REDIRECT_URL))

    alt = reverse('web:register' if mode == 'signin' else 'web:login')
    if next_url:
        alt += '?' + urlencode({'next': next_url})
    return render(
        request,
        'web/accounts/auth.html',
        {
            'form': form,
            'mode': mode,
            'variant': AUTH_VARIANTS[mode],
            'next': next_url,
            'alt_url': alt,
        },
    )


@login_not_required
def login_view(request):
    """Sign in with email and password (FR-02)."""
    return _auth_page(request, 'signin')


@login_not_required
def register_view(request):
    """Create an account (FR-01) and sign straight in."""
    return _auth_page(request, 'signup')


@require_POST
def logout_view(request):
    logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)

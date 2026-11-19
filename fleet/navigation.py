from django.utils.http import url_has_allowed_host_and_scheme


def safe_page(request, value):
    if not value or not value.startswith("/") or value.startswith("//"):
        return ""
    if value.split("?", 1)[0] in ("/login/", "/logout/"):
        return ""
    return value if url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}, require_https=request.is_secure()) else ""


class RememberActivePage:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (request.method == "GET" and request.user.is_authenticated and response.status_code == 200
                and response.get("Content-Type", "").startswith("text/html") and not request.path.startswith("/assets/")):
            page = safe_page(request, request.get_full_path())
            if page:
                request.session["last_active_page"] = page
                if not request.path.startswith("/account/"):
                    request.session.pop("post_auth_page", None)
        return response


def logout_and_remember(request):
    from django.contrib.auth import logout
    page = safe_page(request, request.POST.get("return_to", "")) or safe_page(request, request.session.get("last_active_page", ""))
    if not page and request.method == "GET":
        page = safe_page(request, request.get_full_path())
    user_id = str(request.user.pk) if request.user.is_authenticated else ""
    logout(request)
    if page:
        request.session["resume_page"] = page
        request.session["resume_user"] = user_id

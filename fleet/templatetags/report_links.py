from django import template
from django.urls import reverse
register = template.Library()

@register.simple_tag
def summary_model_url(request, model, purpose):
    params = request.GET.copy()
    for key in ("page", "format", "kind", "purpose_of_use", "model"):
        params.pop(key, None)
    params["kind"] = "register"
    params["model"] = "" if model == "Model not recorded" else model
    params["purpose_of_use"] = "" if purpose == "Purpose not assigned" else purpose
    return reverse("reports") + "?" + params.urlencode()

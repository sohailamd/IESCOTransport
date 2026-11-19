from base64 import b64decode, b64encode
from io import BytesIO

from django import forms
from PIL import Image, UnidentifiedImageError

from .security import setting

DEFAULT_NAME = "IESCO Transport"


class BrandingForm(forms.Form):
    software_name = forms.CharField(max_length=80, label="Software name")
    logo = forms.FileField(required=False, widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg"}))
    remove_logo = forms.BooleanField(required=False)

    def clean_logo(self):
        upload = self.cleaned_data["logo"]
        if not upload:
            return None
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Choose an image under 2 MB.")
        try:
            with Image.open(upload, formats=["PNG", "JPEG"]) as image:
                if image.width * image.height > 16_000_000:
                    raise ValueError("Image too large")
                image.thumbnail((480, 240))
                output = BytesIO()
                image.convert("RGBA").save(output, format="PNG")
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
            raise forms.ValidationError("Choose a valid PNG or JPEG image.")
        return b64encode(output.getvalue()).decode("ascii")

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("logo") and cleaned.get("remove_logo"):
            raise forms.ValidationError("Choose either a replacement logo or Remove logo.")
        return cleaned


def branding(request):
    return {"software_name": setting("software_name", DEFAULT_NAME), "software_logo": setting("software_logo", ""), "ai_search_enabled": bool(setting("ai_enabled", False) and setting("ai_consent", False))}


def logo_stream(logo):
    return BytesIO(b64decode(logo))

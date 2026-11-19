from django.conf import settings

DATE_FORMAT = "d/M/Y"
DATETIME_FORMAT = DATE_FORMAT
DATE_INPUT_FORMATS = [settings.DISPLAY_DATE_FORMAT, "%Y-%m-%d"]

from django import forms
from .security import setting

FORMATS = {"d/M/Y": ("%d/%b/%Y", "DD/MMM/YYYY", "dd/mmm/yyyy"), "d/m/Y": ("%d/%m/%Y", "DD/MM/YYYY", "dd/mm/yyyy"), "m/d/Y": ("%m/%d/%Y", "MM/DD/YYYY", "mm/dd/yyyy"), "Y-m-d": ("%Y-%m-%d", "YYYY-MM-DD", "yyyy-mm-dd")}

def date_format():
    return FORMATS.get(setting("date_format", "d/M/Y"), FORMATS["d/M/Y"])

def display_date(value):
    return value.strftime(date_format()[0]) if value else ""

class DateFormatMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        fmt, placeholder, _ = date_format()
        for field in self.fields.values():
            if isinstance(field, forms.DateField) and not isinstance(field, forms.DateTimeField):
                field.input_formats = [fmt, "%Y-%m-%d", "%d/%b/%Y"]
                field.widget = forms.DateInput(format=fmt, attrs={"type":"text", "data-date-calendar":"", "data-date-format":fmt, "placeholder":placeholder})

from django import template
from fleet.dates import display_date
register = template.Library()
register.filter("system_date", display_date)

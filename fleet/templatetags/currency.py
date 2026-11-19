from django import template
from fleet.money import money

register = template.Library()
register.filter("money", money)

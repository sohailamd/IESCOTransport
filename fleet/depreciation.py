from decimal import Decimal, localcontext
from datetime import date
from django.utils import timezone
from .models import DepreciationPolicy
from .money import money
from .dates import display_date


def vehicle_depreciation(vehicle, as_of=None, *, policies=None):
    as_of = as_of or timezone.localdate()
    if policies is None:
        policies = list(DepreciationPolicy.objects.filter(effective_from__lte=as_of).order_by("-effective_from", "-created_at"))
    effective = [policy for policy in policies if policy.effective_from <= as_of]
    policy = next((policy for policy in effective if policy.category == "*"), None)
    if policy is None:
        policy = next((policy for policy in effective if policy.category.casefold() == vehicle.category.casefold()), None)
    global_policy = policy is not None and policy.category == "*"
    missing = []
    if policy is None:
        missing.append("No effective depreciation policy matches category " + vehicle.category + ".")
    basis = vehicle.opening_book_value if vehicle.opening_book_value is not None else vehicle.purchase_price
    start = vehicle.depreciation_start_date
    if start is None and vehicle.purchase_date:
        start = date(vehicle.purchase_date.year + 1, 1, 1)
    if basis is None:
        missing.append("Enter a purchase price or opening book value.")
    if vehicle.opening_book_value is not None and not vehicle.depreciation_start_date:
        start = None
    if start is None:
        missing.append("Enter the purchase date to start depreciation on 1 January of the following year, or enter an explicit depreciation start date.")
    if missing:
        return {"ready": False, "missing": missing}
    method = policy.method if global_policy else vehicle.depreciation_method or policy.method
    life = policy.useful_life_months if global_policy else vehicle.useful_life_months or policy.useful_life_months
    if method == "slm" and not life:
        return {"ready": False, "missing": ["Set useful life in months for straight-line depreciation."]}
    if method == "wdv" and (policy.wdv_rate is None or not 0 <= policy.wdv_rate <= 100):
        return {"ready": False, "missing": ["Set a valid annual written-down value rate."]}
    if basis < 0:
        return {"ready": False, "missing": ["The starting value cannot be negative."]}
    salvage = None if global_policy else vehicle.salvage_value
    if salvage is None:
        salvage = (basis * (policy.salvage_value or 0) / 100 if policy.salvage_rule == "percent" else
                   policy.salvage_value or Decimal(0) if policy.salvage_rule == "fixed" else Decimal(0))
    if not 0 <= salvage <= basis:
        return {"ready": False, "missing": ["Salvage value must be between zero and the starting value."]}
    # Apply the selected policy from the configured depreciation commencement date.
    months = max(0, (as_of.year-start.year)*12 + as_of.month-start.month - (as_of.day < start.day))
    with localcontext() as context:
        context.prec = 28
        if method == "slm":
            monthly = (basis-salvage)/life
            book = max(salvage, basis-monthly*min(months,life))
        else:
            monthly = None
            book = max(salvage, basis * ((Decimal(1)-policy.wdv_rate/100) ** (Decimal(months)/12))) if months else basis
    book = book.quantize(Decimal("0.01"))
    return {"ready": True, "scope": "All vehicles" if global_policy else policy.category, "life": life, "method": "Straight-line" if method == "slm" else "Written-down value",
            "basis": money(basis), "salvage": money(salvage), "book": money(book), "depreciation": money(basis-book),
            "monthly": money(monthly) if monthly is not None else "", "months": months,
            "start": display_date(start), "as_of": display_date(as_of), "policy_date": display_date(policy.effective_from)}

from decimal import Decimal
from django import forms
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone
from .dates import DateFormatMixin, display_date
from .depreciation import vehicle_depreciation
from .models import DepreciationPolicy
from .security import audit
from .views import filtered

class ValuationFilterForm(DateFormatMixin, forms.Form):
    q = forms.CharField(required=False, label="Search vehicle", max_length=120)
    as_of = forms.DateField(required=False, label="Calculate as of")
    result_status = forms.ChoiceField(required=False, choices=[("","All vehicles"),("ready","Calculated"),("missing","Missing inputs")])


def depreciation_report(request):
    form = ValuationFilterForm(request.GET or None, initial={"as_of":timezone.localdate()})
    valid = not request.GET or form.is_valid()
    data = form.cleaned_data if request.GET and valid else {}
    as_of = data.get("as_of") or timezone.localdate()
    policies = list(DepreciationPolicy.objects.filter(effective_from__lte=as_of).order_by("-effective_from","-created_at"))
    rows = []
    if valid:
        for vehicle in filtered(request).select_related("office").order_by("registration_key"):
            result = vehicle_depreciation(vehicle,as_of,policies=policies)
            if data.get("result_status") == "ready" and not result["ready"]: continue
            if data.get("result_status") == "missing" and result["ready"]: continue
            rows.append({"vehicle":vehicle,"result":result})
    ready = [row for row in rows if row["result"]["ready"]]
    total_book = sum((Decimal(row["result"]["book"].replace(",","")) for row in ready),Decimal(0))
    total_depreciation = sum((Decimal(row["result"]["depreciation"].replace(",","")) for row in ready),Decimal(0))
    params = request.GET.copy(); params.pop("page",None); params.pop("format",None)
    if request.GET.get("format") in ("pdf","xlsx","csv") and valid:
        from .data_tools import export_table
        headers = ["Registration", "Model year", "Category", "Office", "Policy", "Method", "Start date", "Starting value (PKR)", "Depreciation (PKR)", "Book value (PKR)", "Result"]
        values = []
        for row in rows:
            vehicle,result=row["vehicle"],row["result"]
            values.append([vehicle.registration_no, vehicle.model_year, vehicle.category, vehicle.office.name, result.get("scope",""),result.get("method",""),result.get("start",""),*[Decimal(result[key].replace(",","")) if result["ready"] else None for key in ("basis","depreciation","book")],"Calculated" if result["ready"] else " ".join(result["missing"])])
        audit(request,"Export depreciation calculations",new={"format":request.GET["format"],"vehicles":len(rows),"as_of":as_of.isoformat()})
        return export_table(request,request.GET["format"],"vehicle-depreciation","Depreciation calculations",["As of "+display_date(as_of),f"Vehicles: {len(rows)}; calculated: {len(ready)}"],headers,values,wide_pdf=True, inline_pdf_header=True)
    return render(request,"depreciation_report.html",{"title":"Depreciation calculations","page":"depreciation_calculations","form":form,"rows":Paginator(rows,100).get_page(request.GET.get("page")),"total":len(rows),"calculated":len(ready),"missing":len(rows)-len(ready),"total_book":total_book,"total_depreciation":total_depreciation,"as_of":as_of,"params":params.urlencode(),"filters":params.urlencode()})

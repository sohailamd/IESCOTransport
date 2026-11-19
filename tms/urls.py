from fleet.depreciation_report import depreciation_report
from fleet.ai_search import ai_search, ai_connection
from fleet.bulk_transfers import bulk_transfer, bulk_transfer_step
from fleet.detail_settings import detail_settings
from django.urls import path
from fleet import views as v
from fleet import data_tools as d
from fleet import user_admin, auctions

urlpatterns=[
    path("depreciation/", depreciation_report, name="depreciation_calculations"),
    path("ai-search/", ai_search, name="ai_search"),
    path("settings/ai-connection/", ai_connection, name="ai_connection"),
    path("settings/vehicle-options/", detail_settings, {"dropdowns": True}, name="vehicle_dropdown_settings"),
    path("settings/section/<str:section>/", v.setup, name="setup_section"),
    path("transfers/bulk/new/", bulk_transfer, name="bulk_transfer"),
    path("transfers/bulk/action/", bulk_transfer_step, name="bulk_transfer_step"),
    path("settings/vehicle-details/", detail_settings, name="vehicle_detail_settings"),
    path("",v.dashboard,name="dashboard"),path("login/",v.signin,name="signin"),path("logout/",v.signout,name="signout"),
    path("account/password/",v.password,name="password"),path("account/mfa/",v.mfa,name="mfa"),path("account/mfa/qr/",v.mfa_qr,name="mfa_qr"),
    path("assets/<str:name>",v.assets,name="assets"),
    path("vehicles/",v.vehicle_list,name="vehicle_list"),path("vehicles/bulk-edit/",v.vehicle_bulk_edit,name="vehicle_bulk_edit"),path("vehicles/new/",v.vehicle_edit,name="vehicle_new"),
    path("vehicles/<uuid:pk>/",v.vehicle,name="vehicle"),path("vehicles/<uuid:pk>/edit/",v.vehicle_edit,name="vehicle_edit"),
    path("vehicles/<uuid:pk>/archive/",v.archive,name="archive"),path("vehicles/<uuid:pk>/actions/<str:action>/",v.vehicle_action,name="vehicle_action"),
    path("auctions/new/",auctions.auction_select,name="auction_select"),
    path("auctions/",auctions.auction_list,name="auction_list"),
    path("vehicles/<uuid:pk>/auction/",auctions.auction_edit,name="auction_edit"),
    path("files/<uuid:pk>/",v.attachment,name="attachment"),path("search/",v.search,name="search"),
    path("offices/",v.offices,name="offices"),path("offices/new/",v.office_edit,name="office_new"),path("offices/<uuid:pk>/",v.office_edit,name="office_edit"),
    path("transfers/",v.transfers,name="transfers"),path("transfers/<uuid:pk>/<str:step>/",v.transfer_step,name="transfer_step"),
    path("reminders/",v.reminders,name="reminders"),path("reminders/<uuid:pk>/complete/",v.complete,name="complete"),
    path("settings/",v.setup,name="setup"),path("settings/<str:kind>/new/",v.policy,name="policy_new"),path("settings/<str:kind>/<uuid:pk>/",v.policy,name="policy"),
    path("audit/",v.audits,name="audits"),
    path("users/",user_admin.users,name="users"),
    path("users/<int:pk>/",user_admin.edit_user,name="edit_user"),
    path("reports/",d.reports,name="reports"),path("data/import/",d.import_data,name="import_data"),path("data/template/",d.workbook,name="workbook"),
    path("data/backup/",d.backup_page,name="backup"),
]

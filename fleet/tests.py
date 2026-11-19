import csv
import io
import os
import tempfile
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django_otp.oath import TOTP
from PIL import Image
from .data_tools import HEADERS, backup_bytes
from .forms import SetupForm
from .models import Assignment, Attachment, Audit, DepreciationPolicy, LoginAttempt, Office, SecurityProfile, Setting, TaxRate, Transfer, Vehicle
from .security import decrypt, encrypt

class FleetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.password="Valid!Transport456"
        cls.admin=get_user_model().objects.create_superuser("operator",password=cls.password)
        cls.off=Office.objects.create(code="HQ",name="Head Office",office_type="Circle")
        cls.dest=Office.objects.create(code="N",name="North Division",office_type="Division",parent=cls.off)
        cls.car=Vehicle.objects.create(registration_no="ABC-1234",registration_key="ABC1234",chassis_no="C100",engine_no="E100",make="Toyota",model="Hilux",category="Pickup",office=cls.off)

    def setUp(self):
        key=patch.dict(os.environ,{"TMS_DATA_KEY":Fernet.generate_key().decode()})
        key.start()
        self.addCleanup(key.stop)

    def operator(self):
        Setting.objects.update_or_create(key="mfa",defaults={"value":"off"})
        self.client.force_login(self.admin)

    def test_vehicle_option_inline_save(self):
        self.operator()
        self.client.get(reverse("setup"))
        response = self.client.post(reverse("setup"), {
            "action": "vehicle_option", "option_field": "model_year", "option_value": "2027",
        }, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["message"], "Saved 2027 to Model year.")
        self.assertIn(2027, response.json()["values"])
        self.assertContains(self.client.get(reverse("vehicle_new")), 'value="2027"')

    def test_account_two_factor_setting(self):
        self.operator()
        url = reverse("password")
        self.assertContains(self.client.get(url), "Save 2FA setting")
        self.client.post(url, {"action":"mfa_policy", "mfa":"admin", "current_password":"wrong"})
        self.assertEqual(Setting.objects.get(key="mfa").value, "off")
        response = self.client.post(url, {"action":"mfa_policy", "mfa":"admin", "current_password":self.password})
        self.assertRedirects(response, reverse("mfa"))
        self.assertEqual(Setting.objects.get(key="mfa").value, "admin")
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("mfa"))
        self.client.post(url, {"action":"mfa_policy", "mfa":"off", "current_password":self.password})
        self.assertEqual(Setting.objects.get(key="mfa").value, "off")
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertNotContains(Client().get(reverse("signin")), 'name="code"')
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.admin)
        self.assertEqual(csrf.post(url, {"action":"mfa_policy", "mfa":"admin", "current_password":self.password}).status_code, 403)

    def test_branded_office_exports_include_only_the_selection(self):
        self.operator()
        logo = io.BytesIO()
        Image.new("RGB", (32, 32), "orange").save(logo, "PNG")
        response = self.client.post(reverse("setup"), {
            "action": "branding", "software_name": "Fleet Test",
            "logo": SimpleUploadedFile("logo.png", logo.getvalue(), content_type="image/png"),
        })
        self.assertRedirects(response, reverse("setup_section", args=["branding"]))
        data = {"office": str(self.dest.pk), "column": "trail"}
        preview = self.client.post(reverse("offices"), {**data, "format": "print"})
        self.assertContains(preview, "Fleet Test")
        self.assertContains(preview, "North Division")
        self.assertNotContains(preview, "<th>Code</th>")
        self.assertContains(preview, "data:image/png;base64,")
        for fmt, signature in (("pdf", b"%PDF"), ("xlsx", b"PK")):
            result = self.client.post(reverse("offices"), {**data, "format": fmt})
            self.assertTrue(b"".join(result.streaming_content).startswith(signature))
        result = self.client.post(reverse("offices"), {**data, "format": "csv"})
        self.assertEqual(list(csv.reader(io.StringIO(result.content.decode())))[1:], [
            ["Office hierarchy"], ["Head Office \u203a North Division"],
        ])

    def test_remove_audit_entry_preserves_original(self):
        self.operator()
        entry = Audit.objects.create(user="operator", action="Example audit entry")
        url = reverse("audits")
        self.assertContains(self.client.get(url), "Example audit entry")
        self.assertRedirects(self.client.post(url, {"entry": str(entry.pk)}), url)
        self.assertNotContains(self.client.get(url), "Example audit entry")
        self.assertTrue(Audit.objects.filter(pk=entry.pk, action="Example audit entry").exists())
        self.assertTrue(Audit.objects.filter(action="Remove audit entries from view").exists())

    def test_every_private_route_redirects(self):
        pk=uuid4()
        routes=[("dashboard",[]),("signout",[]),("password",[]),("mfa",[]),("mfa_qr",[]),("vehicle_list",[]),("vehicle_new",[]),
                ("vehicle",[pk]),("vehicle_edit",[pk]),("archive",[pk]),("vehicle_action",[pk,"assignment"]),("attachment",[pk]),("search",[]),
                ("offices",[]),("office_new",[]),("office_edit",[pk]),("transfers",[]),("transfer_step",[pk,"dispatch"]),("reminders",[]),
                ("complete",[pk]),("setup",[]),("policy_new",["tax"]),("policy",["tax",pk]),("audits",[]),("reports",[]),("import_data",[]),("workbook",[]),("backup",[])]
        for name,args in routes:
            with self.subTest(name=name):
                self.assertRedirects(self.client.get(reverse(name,args=args)),"/login/",fetch_redirect_response=False)
                self.assertRedirects(self.client.post(reverse(name,args=args)),"/login/",fetch_redirect_response=False)
        for query in ("?format=pdf","?format=xlsx","?format=csv"):
            self.assertEqual(self.client.get("/reports/"+query).url,"/login/")

    def test_user_roles_enforce_read_and_write_access(self):
        self.operator()
        user_page = reverse("users")
        password = "Strong-Pass!348"
        response = self.client.post(user_page, {
            "username": "readtester", "password1": password, "password2": password, "role": "viewer",
        })
        self.assertRedirects(response, user_page)
        member = get_user_model().objects.get(username="readtester")
        self.assertFalse(member.is_superuser)
        viewer = Client()
        self.assertRedirects(viewer.post(reverse("signin"), {"username": member.username, "password": password}), "/")
        vehicle_url = reverse("vehicle", args=[self.car.pk])
        self.assertContains(viewer.get(vehicle_url), self.car.registration_no)
        self.assertEqual(viewer.get(user_page).status_code, 403)
        self.assertEqual(viewer.post(reverse("password"), {"action": "mfa_policy", "mfa": "off"}).status_code, 403)
        fuel = reverse("vehicle_action", args=[self.car.pk, "inspection"])
        self.assertContains(viewer.get(fuel), "Inspection history")
        self.assertEqual(viewer.post(fuel).status_code, 403)
        edit_url = reverse("edit_user", args=[member.pk])
        self.assertRedirects(self.client.post(edit_url, {"role": "editor", "is_active": "on"}), user_page)
        self.assertRedirects(viewer.get(fuel), "/login/")
        viewer.post(reverse("signin"), {"username": member.username, "password": password})
        self.assertContains(viewer.get(fuel), "Latest odometer reading")
        self.assertEqual(viewer.get(reverse("setup")).status_code, 403)
        self.assertRedirects(self.client.post(edit_url, {"role": "editor"}), user_page)
        self.assertRedirects(viewer.get(fuel), "/login/")

    def test_report_print_uses_selected_columns(self):
        self.operator()
        response = self.client.post(reverse("reports"), {
            "format": "print", "scope": "selected", "column": ["0"], "vehicle": [str(self.car.pk)],
        })
        self.assertContains(response, "<th>Registration no</th>")
        self.assertContains(response, self.car.registration_no)
        self.assertNotContains(response, "<th>Office</th>")

    def test_each_vehicle_history_has_print_and_pdf(self):
        self.operator()
        histories = {"status": "Status history", "assignment": "Assignment history",
                     "transfer": "Transfer history", "file": "Attachments", "reminder": "Vehicle reminders",
                     "inspection": "Inspection history"}
        for action, heading in histories.items():
            with self.subTest(action=action):
                url = reverse("vehicle_action", args=[self.car.pk, action])
                page = self.client.get(url)
                self.assertContains(page, "?format=print")
                self.assertContains(page, "?format=pdf")
                preview = self.client.get(url + "?format=print")
                self.assertContains(preview, heading)
                self.assertContains(preview, self.car.registration_no)
                pdf = self.client.get(url + "?format=pdf")
                self.assertEqual(pdf["Content-Type"], "application/pdf")
                self.assertTrue(b"".join(pdf.streaming_content).startswith(b"%PDF"))

    def test_operator_boundary_and_missing_id(self):
        member=get_user_model().objects.create_user("viewer",password=self.password)
        self.client.force_login(member)
        self.assertEqual(self.client.get(reverse("vehicle",args=[self.car.pk])).url,"/login/")
        self.operator()
        self.assertEqual(self.client.get(reverse("vehicle",args=[uuid4()])).status_code,404)
        self.assertEqual(self.client.get(reverse("attachment",args=[uuid4()])).status_code,404)

    def test_views_and_exports(self):
        self.operator()
        for route in ["dashboard","vehicle_list","offices","transfers","reminders","setup","audits","reports","import_data","backup"]:
            with self.subTest(route=route):
                response=self.client.get(reverse(route))
                self.assertEqual(response.status_code,200)
                self.assertIn("frame-ancestors",response.headers["Content-Security-Policy"])
        self.assertContains(self.client.get(reverse("vehicle",args=[self.car.pk])),"ABC-1234")
        results=self.client.get("/search/?q=ABC1234").json()["results"]
        self.assertEqual(results[0]["id"],str(self.car.pk))
        for kind,magic in (("csv",b"TMS-"),("xlsx",b"PK"),("pdf",b"%PDF")):
            response=self.client.get(f"/reports/?format={kind}")
            content=b"".join(response.streaming_content) if response.streaming else response.content
            self.assertTrue(content.startswith(magic))
        self.assertEqual(Audit.objects.filter(action="Export report").count(),3)

    def test_settings_save_and_validate_registration_policy(self):
        self.operator()
        data={name:field.initial for name,field in SetupForm.base_fields.items()}
        data.update(mfa="off",fiscal_start=4,plate_format="letters3",plate_separator="none")
        self.assertRedirects(self.client.post(reverse("setup"),data),"/settings/")
        self.assertEqual(Setting.objects.get(key="fiscal_start").value,4)
        vehicle={"registration_no":"xyz-216","make":"Suzuki","model":"Bolan","category":"Van","office":self.off.pk,"chassis_no":"C333","engine_no":"E333","odometer_km":0}
        response=self.client.post(reverse("vehicle_new"),vehicle)
        self.assertEqual(response.status_code,302)
        self.assertEqual(Vehicle.objects.get(chassis_no="C333").registration_no,"XYZ216")
        bad={**vehicle,"registration_no":"XYZ-2165","chassis_no":"C444","engine_no":"E444"}
        self.assertContains(self.client.post(reverse("vehicle_new"),bad),"does not match")

    def test_financial_policy_settings(self):
        self.operator()
        today=timezone.localdate().isoformat()
        depreciation={"category":"Pickup","method":"wdv","salvage_rule":"percent","salvage_value":"10","wdv_rate":"15","effective_from":today}
        tax={"jurisdiction":"ICT","category":"Pickup","period":"annual","basis":"flat","amount":3400,"due_date_rule":"Registration anniversary","late_fee_type":"flat","late_fee_amount":100,"grace_days":7,"effective_from":today,"source_reference":"Example test entry"}
        for key,data,model in (("depreciation",depreciation,DepreciationPolicy),("tax",tax,TaxRate)):
            self.assertRedirects(self.client.post(reverse("policy_new",args=[key]),data),reverse("setup_section", args=["depreciation" if key == "depreciation" else "tax-rates"]))
            self.assertEqual(model.objects.count(),1)
        self.assertEqual(Audit.objects.filter(action="Settings change").count(),2)

    def test_office_cycle_and_assignment_transfer(self):
        self.operator()
        response=self.client.post(reverse("office_edit",args=[self.off.pk]),{"code":"HQ","name":"Head Office","office_type":"Circle","parent":self.dest.pk,"is_active":True})
        self.assertContains(response,"own ancestor")
        today=timezone.localdate().isoformat()
        assignment_url=reverse("vehicle_action",args=[self.car.pk,"assignment"])
        self.assertEqual(self.client.post(assignment_url,{"name":"Fleet Operator","start_date":today,"handover_odometer":100,"cnic":"1234512345671","phone":"03331234567"}).status_code,302)
        entry=Assignment.objects.get(vehicle=self.car)
        self.assertNotIn("1234512345671",entry.cnic)
        self.assertEqual(decrypt(entry.cnic),"1234512345671")
        self.assertEqual(entry.cnic_last4,"5671")
        response=self.client.post(reverse("vehicle_action",args=[self.car.pk,"transfer"]),{"destination":self.dest.pk,"reason":"Reallocation"})
        self.assertEqual(response.status_code,302)
        move=Transfer.objects.get(vehicle=self.car)
        self.assertEqual(self.client.post(reverse("transfer_step",args=[move.pk,"dispatch"])).status_code,302)
        self.assertContains(self.client.post(assignment_url,{"name":"Other Person","start_date":today,"handover_odometer":100}),"Receive or cancel")
        self.assertEqual(self.client.post(reverse("transfer_step",args=[move.pk,"receive"])).status_code,302)
        self.car.refresh_from_db()
        entry.refresh_from_db()
        self.assertEqual(self.car.office,self.dest)
        self.assertEqual(self.car.status,"On Road")
        self.assertIsNotNone(entry.end_date)
        self.assertEqual(self.client.post(reverse("transfer_step",args=[move.pk,"dispatch"])).status_code,409)

    def test_vehicle_fuel_and_inspection_history(self):
        self.operator()
        inspection_url = reverse("vehicle_action", args=[self.car.pk, "inspection"])
        today = timezone.localdate().isoformat()
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            image = io.BytesIO()
            Image.new("RGB", (32, 32), "orange").save(image, "PNG")
            data = {"inspected_on": today, "inspector": "Fleet inspector", "location": "Depot",
                    "odometer_km": 200, "outcome": "follow_up", "notes": "Check left tyre",
                    "photos": [SimpleUploadedFile(name, image.getvalue()) for name in ("front.png", "rear.png")]}
            self.assertRedirects(self.client.post(inspection_url, data), inspection_url)
            self.assertContains(self.client.get(inspection_url), "Check left tyre")
            self.assertEqual(Attachment.objects.filter(inspection__vehicle=self.car).count(), 2)
            for photo in Attachment.objects.filter(inspection__vehicle=self.car):
                self.assertNotContains(self.client.get(reverse("vehicle", args=[self.car.pk])), str(photo.pk))
        self.car.refresh_from_db()
        self.assertEqual(self.car.odometer_km, 200)

    def test_legacy_fuel_route_does_not_change_saved_readings(self):
        self.operator()
        self.car.odometer_km = 110
        self.car.save(update_fields=["odometer_km"])
        entry = self.car.fuellog_set.create(recorded_on=timezone.localdate(), odometer_km=110)
        url = reverse("vehicle_action", args=[self.car.pk, "fuel"])
        target = reverse("vehicle_action", args=[self.car.pk, "inspection"])
        self.assertRedirects(self.client.post(url, {"action": "delete_fuel"}), target)
        self.car.refresh_from_db()
        self.assertEqual(self.car.odometer_km, 110)
        self.assertTrue(self.car.fuellog_set.filter(pk=entry.pk).exists())

    def test_content_and_private_file(self):
        self.operator()
        url=reverse("vehicle_action",args=[self.car.pk,"file"])
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            bad=SimpleUploadedFile("picture.jpg",b"not an image",content_type="image/jpeg")
            self.assertContains(self.client.post(url,{"label":"Photo","kind":"photo","file":bad}),"Choose a valid")
            valid=io.BytesIO()
            Image.new("RGB",(60,40),"orange").save(valid,"PNG")
            response=self.client.post(url,{"label":"Photo","kind":"photo","file":SimpleUploadedFile("original.png",valid.getvalue())})
            self.assertEqual(response.status_code,302)
            image=Attachment.objects.get()
            self.assertNotIn("original",image.file.name)
            private=reverse("attachment",args=[image.pk])
            self.assertEqual(Client().get(private).url,"/login/")
            response=self.client.get(private)
            self.assertTrue(b"".join(response.streaming_content).startswith(b"\xff\xd8"))
            response.close()
            self.client.post(reverse("archive",args=[self.car.pk]))
            self.assertEqual(self.client.get(private).status_code,404)

    def test_preview_and_commit_are_transactional(self):
        self.operator()
        def send(rows,mode):
            raw=io.StringIO()
            writer=csv.writer(raw)
            writer.writerow(HEADERS["Offices"])
            writer.writerows(rows)
            return self.client.post(reverse("import_data"),{"dataset":"Offices","file":SimpleUploadedFile("offices.csv",raw.getvalue().encode()),"mode":mode})
        valid=[["CH","Child","P","Store","","","","true"],["P","Parent","","Circle","","","","true"]]
        self.assertContains(send(valid,"preview"),"Validated 2 rows")
        self.assertFalse(Office.objects.filter(code="P").exists())
        self.assertContains(send(valid+[["FAIL","Invalid","missing","Store","","","","true"]],"commit"),"Row 4")
        self.assertFalse(Office.objects.filter(code="P").exists())
        self.assertContains(send(valid,"commit"),"Imported 2 rows")
        self.assertEqual(Office.objects.get(code="CH").parent.code,"P")

    def test_mfa_and_lockout(self):
        profile=SecurityProfile.objects.create(user=self.admin,otp_secret=encrypt("22"*20))
        signin=reverse("signin")
        code=TOTP(bytes.fromhex("22"*20)).token()
        credentials={"username":"operator","password":self.password,"code":f"{code:06d}"}
        self.assertEqual(self.client.post(signin,credentials).url,"/")
        self.client.post(reverse("signout"))
        self.assertContains(self.client.post(signin,credentials),"Sign-in failed")
        for _ in range(4):
            self.client.post(signin,{"username":"operator","password":"wrong"})
        self.assertIsNotNone(LoginAttempt.objects.get(identity="user:operator").locked_until)
        profile.refresh_from_db()
        self.assertGreater(profile.otp_step,0)
        self.assertTrue(Audit.objects.filter(action="Lockout").exists())

    def test_csrf_and_audit_append_only(self):
        csrf=Client(enforce_csrf_checks=True)
        csrfless=csrf.post(reverse("signin"),{"username":"operator","password":self.password})
        self.assertEqual(csrfless.status_code,403)
        row=Audit.objects.create(user="System",action="Test")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Audit.objects.filter(pk=row.pk).update(action="Changed")
        with self.assertRaises(DatabaseError), transaction.atomic():
            Audit.objects.filter(pk=row.pk).delete()


    def test_vehicle_auction_records_disposal_and_lists_vehicle(self):
        from .models import VehicleAuction

        self.operator()
        self.car.status="Off Road"
        self.car.save()
        url = reverse("auction_edit", args=[self.car.pk])
        self.assertContains(self.client.get(reverse("vehicle", args=[self.car.pk])), "Record auction")
        form = {"auction_date": timezone.localdate().isoformat(), "purchaser_name": "Test Purchaser",
                "contact_detail": "03123456789", "note": "Collection arranged"}
        self.assertRedirects(self.client.post(url, form), reverse("vehicle", args=[self.car.pk]))
        auction = VehicleAuction.objects.get(vehicle=self.car)
        self.assertNotEqual(auction.contact_detail, form["contact_detail"])
        self.assertEqual(decrypt(auction.contact_detail), form["contact_detail"])
        self.car.refresh_from_db()
        self.assertEqual(self.car.status, "Disposed")
        self.assertContains(self.client.get(reverse("auction_list")), "Test Purchaser")
        self.assertContains(self.client.get(reverse("auction_list")), "03123456789")
        self.assertContains(self.client.get(reverse("vehicle", args=[self.car.pk])), "Collection arranged")
        self.assertEqual(Client().get(reverse("auction_list")).url, "/login/")
        self.client.post(url, {**form, "note": "Collected"})
        self.assertEqual(VehicleAuction.objects.filter(vehicle=self.car).count(), 1)
        auction.refresh_from_db()
        self.assertEqual(auction.note, "Collected")

    def test_purpose_of_use_settings_and_vehicle_search(self):
        self.operator()
        purpose = "Emergency Response Vehicle"
        for route in ("vehicle_list", "vehicle_bulk_edit", "reports"):
            self.assertContains(self.client.get(reverse(route)), "Community Welfare Vehicle")
        self.client.post(reverse("setup"), {
            "action": "vehicle_option", "option_field": "purpose_of_use", "option_value": purpose,
        })
        self.client.post(reverse("setup"), {"action": "model_purpose", "model": self.car.model, "purpose": purpose})
        self.car.refresh_from_db()
        self.assertEqual(self.car.purpose_of_use, purpose)
        self.assertNotContains(self.client.get(reverse("vehicle_edit", args=[self.car.pk])), 'name="purpose_of_use"')
        new_vehicle = Vehicle.objects.create(model=self.car.model, make=self.car.make, category=self.car.category,
            registration_no="XYZ-9000", registration_key="XYZ9000", chassis_no="C9000", engine_no="E9000", office=self.car.office)
        self.assertEqual(new_vehicle.purpose_of_use, purpose)
        new_vehicle.model = "Unassigned model"
        new_vehicle.save(update_fields=["model"])
        self.assertEqual(new_vehicle.purpose_of_use, "")
        self.assertContains(self.client.get(reverse("vehicle", args=[self.car.pk])), purpose)
        self.assertContains(self.client.get(reverse("vehicle_list"), {"purpose_of_use": purpose}), self.car.registration_no)
        self.assertNotContains(self.client.get(reverse("vehicle_list"), {"purpose_of_use": ""}), self.car.registration_no)
        results = self.client.get(reverse("search"), {"q": "Emergency Response"}).json()["results"]
        self.assertEqual([row["purpose"] for row in results], [purpose])

    def test_summary_age_bands_totals_and_downloads(self):
        from unittest.mock import patch
        from datetime import date

        self.operator()
        self.car.model_year = 2025
        self.car.purpose_of_use = "Operational Vehicle"
        self.car.save(update_fields=["model_year", "purpose_of_use"])
        Vehicle.objects.create(registration_no="NEW-26", registration_key="NEW26", chassis_no="CH26",
            engine_no="EN26", make="Toyota", model=self.car.model, category="Pickup", office=self.off, model_year=2026)
        url = reverse("reports")
        with patch("fleet.summary.timezone.localdate", return_value=date(2026, 11, 17)):
            response = self.client.get(url, {"kind": "summary"})
            self.assertContains(response, "SUMMARY OF VEHICLES OF IESCO (AGE ANALYSIS)")
            self.assertEqual(response.context["columns"], [("2026-30", "(0 Y)"), ("2021-25", "(1-5 Y)")])
            self.assertEqual(response.context["total"], [1, 1, 2])
            self.assertEqual(response.context["sections"][0][2], [0, 1, 1])
            for output, magic in (("csv", b"SUMMARY"), ("xlsx", b"PK"), ("pdf", b"%PDF")):
                download = self.client.get(url, {"kind": "summary", "format": output})
                content = b"".join(download.streaming_content) if download.streaming else download.content
                self.assertTrue(content.startswith(magic))

    def test_summary_accepts_multiple_statuses_and_preserves_export_filter(self):
        self.operator()
        Vehicle.objects.create(registration_no="OFF-1", registration_key="OFF1", chassis_no="OFF1",
            engine_no="OFF1", make="Toyota", model="Other", category="Van", office=self.off, status="Off Road")
        Vehicle.objects.create(registration_no="DIS-1", registration_key="DIS1", chassis_no="DIS1",
            engine_no="DIS1", make="Toyota", model="Disposed model", category="Van", office=self.off, status="Disposed")
        query = {"kind": "summary", "status": ["On Road", "Off Road"]}
        response = self.client.get(reverse("reports"), query)
        self.assertContains(response, 'value="On Road" checked')
        self.assertContains(response, 'value="Off Road" checked')
        self.assertContains(response, 'status=On+Road&amp;status=Off+Road')
        self.assertEqual(response.context["total"][-1], 2)
        csv_response = self.client.get(reverse("reports"), {**query, "format": "csv"})
        self.assertContains(csv_response, "Other")
        self.assertNotContains(csv_response, "Disposed model")


class StatusSettingsTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator
    def test_custom_status_rename_delete_and_counts(self):
        from .forms import StatusForm, vehicle_option_values, vehicle_option_rows
        from .models import StatusEvent, status_value
        self.operator()
        payload = {"action": "vehicle_option", "option_field": "status", "option_value": "Standby"}
        self.assertEqual(self.client.post(reverse("setup"), payload).status_code, 302)
        form = StatusForm({"status": "Standby", "changed_on": "2026-11-17", "reason": "Available"})
        self.assertTrue(form.is_valid(), form.errors)
        self.car.status = "Standby"
        self.car.save()
        event = StatusEvent.objects.create(vehicle=self.car, status="Standby", changed_on="2026-11-17", reason="Available")
        payload.update(option_original="Standby", option_value="Ready")
        self.client.post(reverse("setup"), payload)
        self.car.refresh_from_db(); event.refresh_from_db()
        self.assertEqual(self.car.status, "Ready")
        self.assertEqual(event.status, "Ready")
        self.assertIn(("Ready", 1), vehicle_option_rows("status"))
        self.client.post(reverse("setup"), {"action": "delete_vehicle_option", "option_field": "status", "option_value": "Ready"})
        self.assertNotIn("Ready", vehicle_option_values("status"))
        self.car.refresh_from_db()
        self.assertEqual(self.car.status, "Ready")
        self.assertNotContains(self.client.get(reverse("reports")), 'value="Ready"')
        payload.update(option_original="In Transit", option_value="Moving")
        self.client.post(reverse("setup"), payload)
        self.assertEqual(status_value("In Transit"), "Moving")
        form = StatusForm({"status": "Moving", "changed_on": "2026-11-17", "reason": "Transfer"})
        self.assertFalse(form.is_valid())

    def test_delete_option_preserves_vehicle_and_can_restore(self):
        from .forms import vehicle_option_values
        self.operator()
        self.client.post(reverse("setup"), {"action": "delete_vehicle_option", "option_field": "model", "option_value": "Hilux"})
        self.assertNotIn("Hilux", vehicle_option_values("model"))
        self.car.refresh_from_db()
        self.assertEqual(self.car.model, "Hilux")
        self.client.post(reverse("setup"), {"action": "vehicle_option", "option_field": "model", "option_value": "Hilux"})
        self.assertIn("Hilux", vehicle_option_values("model"))


class AuctionPDFTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_auction_pdf_exports_filtered_rows_before_pagination(self):
        from .models import VehicleAuction
        from unittest.mock import patch
        from django.http import HttpResponse
        self.operator()
        VehicleAuction.objects.create(vehicle=self.car, auction_date=timezone.localdate(), purchaser_name="Buyer", contact_detail=encrypt("03001234567"))
        with patch("fleet.data_tools.export_table", return_value=HttpResponse("PDF")) as export:
            self.client.get(reverse("auction_list"), {"format": "pdf", "page": "99"})
            args = export.call_args.args
            self.assertEqual(args[6][0][0], self.car.registration_no)
            self.assertIn(self.car.chassis_no, args[6][0][5])
            self.assertEqual(args[6][0][7], "Buyer")
            self.assertEqual(args[6][0][8], "03001234567")
            self.assertEqual(args[5][-1], "Purchaser contact number")
            self.client.get(reverse("auction_list"), {"format": "pdf", "q": "NO_MATCH"})
            self.assertEqual(export.call_args.args[6], [])
        response = self.client.get(reverse("auction_list"), {"format": "pdf"})
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))


class AuctionReminderTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_auction_removes_manual_and_automatic_reminders(self):
        from .models import Reminder
        from .views import reminder_rows
        self.operator()
        today = timezone.localdate()
        self.car.status="Off Road"
        self.car.warranty_end = today
        self.car.save()
        Reminder.objects.create(vehicle=self.car, title="Renewal", due_date=today)
        Attachment.objects.create(vehicle=self.car, label="Insurance", kind="insurance", file="test.pdf", expiry=today)
        self.assertEqual(len(reminder_rows()), 3)
        self.client.post(reverse("auction_edit", args=[self.car.pk]), {"auction_date": today.isoformat(), "purchaser_name": "Buyer"})
        self.assertFalse(Reminder.objects.filter(vehicle=self.car).exists())
        self.assertEqual(reminder_rows(), [])
        self.assertTrue(Attachment.objects.filter(vehicle=self.car).exists())
        response = self.client.get(reverse("vehicle", args=[self.car.pk]))
        html = response.content.decode()
        self.assertGreater(html.index('id="auction"'), html.index('Assignment history'))
        self.assertNotContains(response, "Vehicle reminders")
        self.assertTrue(Audit.objects.filter(action="Remove auctioned vehicle reminder").exists())


class AuctionDateTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_inclusive_date_range_and_invalid_dates(self):
        from .models import VehicleAuction
        self.operator()
        VehicleAuction.objects.create(vehicle=self.car, auction_date="2026-11-16", purchaser_name="Range Buyer")
        url = reverse("auction_list")
        for query in ({"date_from": "2026-11-16", "date_to": "2026-11-16"}, {"date_from": "2026-11-16"}, {"date_to": "2026-11-16"}):
            self.assertContains(self.client.get(url, query), "Range Buyer")
        self.assertNotContains(self.client.get(url, {"date_from": "2026-11-17"}), "Range Buyer")
        self.assertNotContains(self.client.get(url, {"date_to": "2026-11-15"}), "Range Buyer")
        self.assertContains(self.client.get(url, {"date_from": "2026-11-17", "date_to": "2026-11-16", "format": "pdf"}), "From date must")
        self.assertContains(self.client.get(url, {"date_from": "bad"}), "Enter a valid date")
        self.assertNotContains(self.client.get(url), "Purpose of use")
        from unittest.mock import patch
        from django.http import HttpResponse
        with patch("fleet.data_tools.export_table", return_value=HttpResponse("PDF")) as export:
            self.client.get(url, {"date_from": "2026-11-17", "format": "pdf"})
            self.assertEqual(export.call_args.args[6], [])
            self.assertIn("From: 17/Nov/2026", export.call_args.args[4])


class OfficeHierarchyTests(TestCase):
    def test_dropdown_groups_children_under_parent(self):
        from .templatetags.office_tree import hierarchical_offices
        parent = Office.objects.create(code="Z", name="Z Circle", office_type="Circle")
        child = Office.objects.create(code="A", name="A Division", office_type="Division", parent=parent)
        grandchild = Office.objects.create(code="B", name="B Subdivision", office_type="Sub-Division", parent=child)
        rows = hierarchical_offices(Office.objects.all())
        self.assertEqual([row["office"] for row in rows], [parent, child, grandchild])
        self.assertEqual(len(rows[2]["indent"]), 8)
        self.assertEqual(rows[2]["trail"], "Z Circle > A Division > B Subdivision")
        self.assertEqual(len(hierarchical_offices([child, grandchild])), 2)
        Office.objects.filter(pk=parent.pk).update(parent=grandchild)
        self.assertEqual(len(hierarchical_offices(Office.objects.all())), 3)


class OfficeSelectorTests(TestCase):
    def test_office_selectors_keep_hierarchy_and_eligibility(self):
        from .forms import OfficeForm, VehicleForm, TransferForm, add_office_hierarchy
        parent = Office.objects.create(code="Z", name="Z Circle", office_type="Circle")
        child = Office.objects.create(code="A", name="A Division", office_type="Division", parent=parent)
        inactive = Office.objects.create(code="I", name="Inactive", office_type="Division", parent=parent, is_active=False)
        for form, key in ((OfficeForm(), "parent"), (VehicleForm(), "office"), (TransferForm(source=parent.pk), "destination")):
            allowed = set(form.fields[key].queryset.values_list("pk", flat=True))
            add_office_hierarchy(form)
            choices = [(value, label) for value, label in form.fields[key].widget.choices if value]
            self.assertEqual({value for value, _ in choices}, allowed)
            child_label = next(label for value, label in choices if value == child.pk)
            self.assertTrue(child_label.startswith("\u00a0" * 4 + "\u21b3"))
            if parent.pk in allowed:
                self.assertLess([value for value, _ in choices].index(parent.pk), [value for value, _ in choices].index(child.pk))


class BulkTransferTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_bulk_request_dispatch_receive(self):
        self.operator()
        payload = {"vehicle": [str(self.car.pk)], "confirm": "1", "destination": str(self.dest.pk), "reason": "Department allocation"}
        self.assertEqual(self.client.post(reverse("bulk_transfer"), payload).status_code, 302)
        move = Transfer.objects.get(vehicle=self.car)
        for step in ("dispatch", "receive"):
            response = self.client.post(reverse("bulk_transfer_step"), {"transfer": [str(move.pk)], "step": step})
            self.assertEqual(response.status_code, 302)
        self.car.refresh_from_db(); move.refresh_from_db()
        self.assertEqual(self.car.office, self.dest)
        self.assertEqual(move.status, "received")
        self.client.post(reverse("bulk_transfer_step"), {"transfer": [str(move.pk)], "step": "dispatch"})
        move.refresh_from_db()
        self.assertEqual(move.status, "received")


class InspectionOdometerTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_inspection_updates_odometer_and_rejects_lower_readings(self):
        self.operator()
        url = reverse("vehicle_action", args=[self.car.pk, "inspection"])
        data = {"inspected_on": timezone.localdate().isoformat(), "inspector": "Inspector", "location": "HQ", "odometer_km": 12000, "outcome": "satisfactory", "notes": "Checked"}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.car.refresh_from_db()
        self.assertEqual(self.car.odometer_km, 12000)
        self.client.post(url, {**data, "odometer_km": 12500})
        self.car.refresh_from_db()
        self.assertEqual(self.car.odometer_km, 12500)
        response = self.client.post(url, {**data, "odometer_km": 11000})
        self.assertContains(response, "at least 12,500 km")
        self.assertEqual(self.car.vehicleinspection_set.count(), 2)
        self.assertRedirects(self.client.get(reverse("vehicle_action", args=[self.car.pk, "fuel"])), url)


class DepreciationCalculationTests(TestCase):
    def test_next_year_start_and_salvage_floor(self):
        from datetime import date
        from fleet.depreciation import vehicle_depreciation
        office = Office.objects.create(code="VAL", name="Valuation", office_type="Division")
        DepreciationPolicy.objects.create(category="Car", method="slm", useful_life_months=60, salvage_rule="percent", salvage_value=10, effective_from=date(2020,1,1))
        vehicle = Vehicle.objects.create(registration_no="VAL1", registration_key="VAL1", chassis_no="VAL1", engine_no="VAL1", make="Test", model="Car", category="Car", office=office, purchase_price=1000000, purchase_date=date(2020,5,20))
        result = vehicle_depreciation(vehicle, date(2022,1,1))
        self.assertTrue(result["ready"])
        self.assertEqual(result["book"], "820,000")
        self.assertEqual(result["monthly"], "15,000")
        self.assertEqual(vehicle_depreciation(vehicle, date(2026,1,1))["book"], "100,000")


class AISearchTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def plan(self, **updates):
        plan = {"mode":"search","message":"Matching fleet records", "filters":[],"operation":"list","group_by":"","sum_field":"","sort_by":"registration_no","descending":False}
        plan.update(updates)
        return plan

    def enable(self):
        for key in ("ai_enabled", "ai_consent"):
            Setting.objects.update_or_create(key=key, defaults={"value":True})

    def test_connected_search_uses_validated_database_results(self):
        from .ai_search import execute_plan
        self.operator(); self.enable()
        self.car.purchase_price = 1000000
        self.car.save()
        plan = self.plan(filters=[{"field":"purchase_price","operator":"gte","value":"900000"}])
        with patch("fleet.ai_search.create_plan", return_value=plan):
            response = self.client.post(reverse("ai_search"), {"question":"Show vehicles above 900000"})
        self.assertContains(response, self.car.registration_no)
        self.assertContains(response, "1 matching vehicle")
        total = execute_plan(self.plan(operation="sum",sum_field="purchase_price"))
        self.assertEqual(total["sum_value"], "1,000,000")
        count = execute_plan(self.plan(operation="count", filters=[{"field":"office","operator":"equals","value":str(self.off.pk)}]))
        self.assertEqual(count["total"], 1)
        self.assertEqual(execute_plan(self.plan(operation="group",group_by="status"))["groups"], [("On Road",1)])

    def test_invalid_plans_and_disabled_connection_do_not_execute(self):
        from .ai_search import execute_plan
        self.operator()
        with patch("fleet.ai_search.create_plan") as provider:
            self.client.post(reverse("ai_search"), {"question":"all vehicles"})
            provider.assert_not_called()
        for field, op, value in [("password","equals","x"),("office","equals","bad"),("purchase_price","gt","NaN"),("model_year","gt","2000.5"),("purchase_date","equals","bad"),("auctioned","contains","yes")]:
            with self.assertRaises(ValueError):
                execute_plan(self.plan(filters=[{"field":field,"operator":op,"value":value}]))
        message = execute_plan(self.plan(mode="help",message="Use Request transfer on the vehicle page."))
        self.assertNotIn("rows",message)
        self.assertEqual(Vehicle.objects.count(),1)

    def test_connection_key_is_encrypted_and_not_rendered(self):
        self.operator()
        key = "test-secret-placeholder-only"
        with patch.dict(os.environ, {"OPENAI_API_KEY":""}):
            response = self.client.post(reverse("ai_connection"), {"enabled":"on","consent":"on","model":"gpt-5-mini","api_key":key})
            self.assertEqual(response.status_code,302)
            saved = Setting.objects.get(key="ai_api_key").value
            self.assertNotEqual(saved,key)
            self.assertEqual(decrypt(saved),key)
            self.assertNotContains(self.client.get(reverse("ai_connection")),key)
            self.assertFalse(Audit.objects.filter(new_value__icontains=key).exists())

    def test_provider_transport_is_structured_and_does_not_upload_results(self):
        import json
        from .ai_search import create_plan
        plan = self.plan(operation="count")
        payload = {"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(plan)}]}]}
        from unittest.mock import MagicMock
        response = MagicMock(); response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
        with patch.dict(os.environ,{"OPENAI_API_KEY":"mock-only"}), patch("fleet.ai_search.urlopen",return_value=response) as transport:
            self.assertEqual(create_plan("count vehicles",[]),plan)
            request = transport.call_args.args[0]
            body = json.loads(request.data)
            self.assertFalse(body["store"])
            self.assertEqual(body["text"]["format"]["type"],"json_schema")
            self.assertNotIn(self.car.registration_no, body["input"])

    def test_viewers_can_search_but_cannot_configure_connection(self):
        self.operator(); self.enable()
        member = get_user_model().objects.create_user("ai_viewer",password="Example!12345")
        SecurityProfile.objects.update_or_create(user=member,defaults={"fleet_role":"viewer"})
        self.client.force_login(member)
        self.assertEqual(self.client.get(reverse("ai_connection")).status_code,403)
        with patch("fleet.ai_search.create_plan", return_value=self.plan(operation="count")):
            self.assertContains(self.client.post(reverse("ai_search"),{"question":"How many vehicles?"}),"1 matching vehicle")


class AIBillingErrorTests(TestCase):
    def test_exhausted_credits_show_billing_guidance_without_leaking_key(self):
        import io,json
        from urllib.error import HTTPError
        from fleet.ai_search import create_plan
        error = HTTPError("https://api.openai.com/v1/responses",429,"quota",{},io.BytesIO(json.dumps({"error":{"code":"credit_balance_exhausted","type":"insufficient_quota"}}).encode()))
        with patch.dict(os.environ,{"OPENAI_API_KEY":"mock-secret"}), patch("fleet.ai_search.urlopen",side_effect=error):
            with self.assertRaisesRegex(ValueError,"API credits are exhausted"):
                create_plan("How many vehicles?",[])


class AIVisibilityTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_menu_only_visible_when_enabled_and_disabled_search_does_not_call_api(self):
        self.operator()
        Setting.objects.update_or_create(key="ai_enabled",defaults={"value":False})
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, 'href="/ai-search/"')
        self.assertContains(response, 'href="/settings/ai-connection/"')
        with patch("fleet.ai_search.create_plan") as provider:
            self.client.post(reverse("ai_search"),{"question":"count vehicles"})
            provider.assert_not_called()
        for key in ("ai_enabled","ai_consent"):
            Setting.objects.update_or_create(key=key,defaults={"value":True})
        self.assertContains(self.client.get(reverse("dashboard")), 'href="/ai-search/"')


class FleetValuationAndReminderTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_global_policy_overrides_category_and_vehicle_settings(self):
        from datetime import date
        from .depreciation import vehicle_depreciation
        DepreciationPolicy.objects.create(category="Pickup", method="slm", useful_life_months=120, salvage_rule="zero", effective_from=date(2020,1,1))
        DepreciationPolicy.objects.create(category="*", method="slm", useful_life_months=60, salvage_rule="percent", salvage_value=10, effective_from=date(2020,1,1))
        self.car.purchase_price=1000000
        self.car.purchase_date=date(2020,5,20)
        self.car.useful_life_months=120
        self.car.salvage_value=0
        result=vehicle_depreciation(self.car,date(2022,1,1))
        self.assertEqual(result["scope"],"All vehicles")
        self.assertEqual(result["book"],"820,000")
        self.car.category="Unmatched category"
        self.assertEqual(vehicle_depreciation(self.car,date(2022,1,1))["book"],"820,000")
        self.assertFalse(vehicle_depreciation(self.car,date(2019,1,1))["ready"])

    def test_global_form_and_calculation_page_exports(self):
        from .forms import DepreciationForm
        from datetime import date
        from openpyxl import load_workbook
        self.operator()
        self.assertTrue(DepreciationForm().fields["apply_to_all"].initial)
        form=DepreciationForm({"apply_to_all":"on","method":"slm","useful_life_months":60,"salvage_rule":"percent","salvage_value":10,"effective_from":"2020-01-01"})
        self.assertTrue(form.is_valid(),form.errors)
        self.assertEqual(form.save().category,"*")
        url=reverse("depreciation_calculations")
        self.assertContains(self.client.get(url),"Enter a purchase price")
        self.car.purchase_price=1000000
        self.car.purchase_date=date(2020,5,20)
        self.car.save()
        response=self.client.get(url,{"as_of":"2022-01-01"})
        self.assertContains(response,"820,000")
        self.assertContains(response,reverse("vehicle",args=[self.car.pk]))
        for output in ("csv","xlsx","pdf"):
            response=self.client.get(url,{"as_of":"2022-01-01","format":output})
            self.assertEqual(response.status_code,200)
            content=b"".join(response.streaming_content) if response.streaming else response.content
            if output=="pdf": self.assertTrue(content.startswith(b"%PDF"))
            elif output=="csv": self.assertIn(b"820,000",content)
            else:
                workbook=load_workbook(io.BytesIO(content))
                self.assertTrue(any(820000 in row for row in workbook.active.values))

    def test_reminder_vehicle_search_links_to_correct_form(self):
        self.operator()
        url=reverse("reminders")
        self.assertContains(self.client.get(url),"Find vehicle")
        response=self.client.get(url,{"q":self.car.registration_no})
        target=reverse("vehicle_action",args=[self.car.pk,"reminder"])
        self.assertContains(response,target)
        self.assertContains(self.client.get(target),"Add reminder")
        self.assertContains(self.client.get(url,{"q":"no-such-vehicle"}),"No matching vehicles")


class ReportNavigationTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_vehicle_links_and_auction_selection(self):
        self.operator()
        target=reverse("vehicle",args=[self.car.pk])
        for kind in ("register","status","departments"):
            self.assertContains(self.client.get(reverse("reports"),{"kind":kind}),target)
        self.assertContains(self.client.get(reverse("auction_list")),reverse("auction_select"))
        self.car.status="Off Road"
        self.car.save()
        response=self.client.get(reverse("auction_select"),{"q":self.car.registration_no})
        self.assertContains(response,reverse("auction_edit",args=[self.car.pk]))
        self.assertEqual(self.car.auction if hasattr(self.car,"auction") else None,None)

    def test_model_year_in_valuation(self):
        self.operator()
        self.car.model_year=2004
        self.car.save()
        self.assertContains(self.client.get(reverse("depreciation_calculations")),"2004")
        response=self.client.get(reverse("depreciation_calculations"),{"format":"csv"})
        self.assertIn(b"Model year",response.content)
        self.assertIn(b"2004",response.content)

    def test_on_road_auction_rejected_and_summary_drilldown(self):
        self.operator()
        response=self.client.post(reverse("auction_edit",args=[self.car.pk]),{"auction_date":timezone.localdate().isoformat(),"purchaser_name":"Buyer"})
        self.assertRedirects(response,reverse("auction_select"))
        from .models import VehicleAuction
        self.assertFalse(VehicleAuction.objects.filter(vehicle=self.car).exists())
        from .templatetags.report_links import summary_model_url
        from django.test import RequestFactory
        request=RequestFactory().get("/reports/",{"kind":"summary","q":"Toyota"})
        url=summary_model_url(request,"Hilux","")
        self.assertContains(self.client.get(url),self.car.registration_no)
        self.assertNotContains(self.client.get(reverse("reports"),{"model":"No match"}),self.car.registration_no)


class LoginReturnTests(TestCase):
    setUpTestData = classmethod(FleetTests.setUpTestData.__func__)
    setUp = FleetTests.setUp
    operator = FleetTests.operator

    def test_logout_returns_to_current_tab_filters_and_section(self):
        self.operator()
        self.client.get("/vehicles/?q=ABC")
        self.client.get("/reports/")
        destination="/vehicles/?q=ABC#details"
        self.client.post(reverse("signout"),{"return_to":destination})
        response=self.client.post(reverse("signin"),{"username":"operator","password":self.password})
        self.assertEqual(response.url,destination)

    def test_failed_login_preserves_return_and_external_url_rejected(self):
        self.operator()
        destination="/reminders/?q=ABC"
        self.client.get(destination)
        self.client.post(reverse("signout"),{"return_to":"//evil.example/"})
        self.client.post(reverse("signin"),{"username":"operator","password":"wrong"})
        response=self.client.post(reverse("signin"),{"username":"operator","password":self.password})
        self.assertEqual(response.url,destination)

    def test_expiry_preserves_previous_page(self):
        self.operator()
        destination="/depreciation/?result_status=ready"
        self.client.get(destination)
        session=self.client.session
        session["activity"]=0
        session.save()
        self.client.get("/reports/")
        response=self.client.post(reverse("signin"),{"username":"operator","password":self.password})
        self.assertEqual(response.url,destination)

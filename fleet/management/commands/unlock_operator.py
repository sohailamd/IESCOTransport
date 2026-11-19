from django.core.management.base import BaseCommand
from fleet.models import Audit, LoginAttempt

class Command(BaseCommand):
    help="Clear the local administrator's account and loopback sign-in lockouts."

    def add_arguments(self,parser):
        parser.add_argument("username")

    def handle(self,*args,**options):
        username=options["username"]
        count=LoginAttempt.objects.filter(identity__in=["user:"+username.casefold(),"ip:127.0.0.1","ip:::1"]).update(failures=0,locked_until=None)
        Audit.objects.create(user="System",action="Unlock account",new_value={"username":username,"counters":count},request_path="unlock_operator")
        self.stdout.write("Sign-in lockouts cleared.")

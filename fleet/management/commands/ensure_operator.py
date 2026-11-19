from getpass import getpass
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

class Command(BaseCommand):
    help="Create the initial local administrator if none exists."

    def handle(self,*args,**options):
        model=get_user_model()
        if model.objects.filter(is_superuser=True).exists():
            return
        try:
            user=model(username=input("Administrator username: ").strip())
            model._meta.get_field("username").run_validators(user.username)
            if not user.username:
                raise ValidationError("Enter a username.")
            password=getpass("Administrator password: ")
            validate_password(password,user)
            if password!=getpass("Confirm administrator password: "):
                raise ValidationError("Passwords do not match.")
            model.objects.create_superuser(username=user.username,password=password)
        except (ValidationError,EOFError,KeyboardInterrupt) as error:
            raise CommandError(str(error) or "Administrator setup was cancelled.") from error

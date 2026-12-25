import os
from getpass import getpass

from garminconnect import Garmin

os.umask(0o077)
account = Garmin(
    email=input("Garmin email: ").strip(),
    password=getpass("Password: "),
    prompt_mfa=lambda: getpass("Garmin code: ").strip(),
)
account.login()
account.client.dump("/tokens")
print("Garmin session saved.")

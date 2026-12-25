"""Keep experiments in OneDrive (rclone remote of type ``onedrive``)."""

from ..rclone_storage import RcloneStorage

id = "onedrive"
storage = RcloneStorage("OneDrive", "onedrive", "GRAPHIMO_ONEDRIVE_REMOTE")

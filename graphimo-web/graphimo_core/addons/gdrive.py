"""Keep experiments in Google Drive (rclone remote of type ``drive``)."""

from ..rclone_storage import RcloneStorage

id = "gdrive"
storage = RcloneStorage("Google Drive", "drive", "GRAPHIMO_GDRIVE_REMOTE")

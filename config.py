import os

# ---------------- Security ----------------
SECRET_KEY = "change-this-secret-key"

# ---------------- Storage Paths ----------------
# Main storage (where uploaded bills are saved)
MAIN_STORAGE = r"storage\main"

# Local replica folder
REPLICA_STORAGE = r"storage\replica"

# USB path (optional — leave as None if not using)
# Example if you plug flash disk and it appears as E:
# USB_STORAGE = r"E:\BILLS_USB"
USB_STORAGE = None

# ---------------- Upload Settings ----------------
ALLOWED_EXTENSIONS = {"pdf", "jpg", "jpeg", "png", "doc", "docx", "xlsx"}
MAX_CONTENT_LENGTH = 25 * 1024 * 1024  # 25MB


# ==================================================
#              GOOGLE DRIVE BACKUP
# ==================================================

# FULL path to rclone.exe (VERY IMPORTANT)
RCLONE_EXE = r"C:\rclonee\rclone.exe"

# Name of the remote you created with rclone config
RCLONE_REMOTE = "gdrive"

# Folder inside Google Drive where backups go
GDRIVE_FOLDER = "VPS_Backup/Bills"

# Auto backup every 5 minutes (300 seconds)
AUTO_BACKUP_SECONDS = 300

# Use "copy" (safer) or "sync"
# copy = adds files, does NOT delete from Drive
# sync = makes Drive mirror exactly (can delete)
BACKUP_MODE = "copy"
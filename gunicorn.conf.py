"""Use the same single webhook receiver on Render and in Docker."""
import os

bind = "0.0.0.0:" + os.environ.get("PORT", "10000")
workers = 1
timeout = 120

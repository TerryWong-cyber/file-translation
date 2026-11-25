from . import config  # noqa: F401  # Load the checkout environment before creating the tracker.
from .task_tracking import Tracker

tracking = Tracker("file-translation")

"""Timestamped console output."""
from datetime import datetime


def log(message):
    # One string including the newline, so lines from two threads don't mix.
    print(f"[{datetime.now():%H:%M:%S}] {message}\n", end="", flush=True)

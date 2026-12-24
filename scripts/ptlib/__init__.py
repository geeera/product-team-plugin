"""Shared helpers for the product-team plugin scripts (stdlib only, Python 3.9+)."""
from . import jobroot

jobroot.pin_process()  # before any other module of the package reads the environment

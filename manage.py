#!/usr/bin/env python
import os
import sys

from config.environment import load_environment

if __name__ == "__main__":
    load_environment()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)

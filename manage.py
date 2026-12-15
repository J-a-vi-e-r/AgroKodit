#!/usr/bin/env python
"""Comandos administrativos de AgroKODIT."""
import os
import sys


def main():
    from django.core.management import execute_from_command_line

    if sys.argv[1:2] == ['test']:
        if any(arg.startswith('--settings') for arg in sys.argv[2:]):
            raise SystemExit('Las pruebas usan exclusivamente pruebas.settings.')
        os.environ['DJANGO_SETTINGS_MODULE'] = 'pruebas.settings'
    else:
        os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'agrokodit.settings_local')
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()

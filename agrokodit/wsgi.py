"""Entrada WSGI de AgroKODIT."""
import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'agrokodit.settings_produccion')

application = get_wsgi_application()

"""Entrada ASGI de AgroKODIT."""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'agrokodit.settings_produccion')

application = get_asgi_application()

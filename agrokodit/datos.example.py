"""Copiar a datos.py solo en un clon nuevo. Nunca guardar credenciales aqui."""
import os

# Variables del proceso: sin valores predeterminados ni carga automatica de .env.
# Usar exclusivamente un entorno propio autorizado. No son las credenciales del autor.
MONGO_USER = os.environ['MONGO_USER']
MONGO_PASS = os.environ['MONGO_PASS']
MONGO_CLUSTER = os.environ['MONGO_CLUSTER']

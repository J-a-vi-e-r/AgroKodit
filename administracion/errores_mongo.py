"""Clasificar unicidad sin imprimir valores ni convertir cualquier fallo en éxito."""
from pymongo.errors import BulkWriteError, DuplicateKeyError


def es_duplicado(error):
    vistos = set()
    while error is not None and id(error) not in vistos:
        vistos.add(id(error))
        if isinstance(error, DuplicateKeyError):
            return True
        if isinstance(error, BulkWriteError):
            fallos = error.details.get('writeErrors', [])
            return bool(fallos) and all(f.get('code') == 11000 for f in fallos) and not error.details.get('writeConcernErrors')
        error = error.__cause__ or error.__context__
    return False

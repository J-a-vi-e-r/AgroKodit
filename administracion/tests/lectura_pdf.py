"""Extraer texto renderizado, sin confundir los bytes comprimidos con contenido."""

import re


def texto_pdf(contenido):
    import pymupdf

    with pymupdf.open(stream=contenido, filetype="pdf") as pdf:
        texto = " ".join(p.get_text() for p in pdf)
        if not texto.strip() or pdf.embfile_count():
            raise AssertionError("Documento vacío o con adjuntos inesperados")
        return texto + " " + str(pdf.metadata) + " " + pdf.get_xml_metadata()


def comprobar_operativo(caso, contenido, datos):
    texto = texto_pdf(contenido)
    caso.assertIn("capacho", texto.lower())
    caso.assertIn("bin", texto.lower())
    for fuente in (texto, str(datos)):
        caso.assertNotRegex(fuente.casefold(), r"tarifa|ganancia|importe|reparto|monto|[$]|clp")
        caso.assertNotIn("876543", re.sub(r"[., ]", "", fuente))

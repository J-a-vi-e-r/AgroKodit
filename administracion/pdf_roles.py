"""Composición A4 en memoria. Recibe únicamente texto y series ya autorizados."""
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from functools import lru_cache

import reportlab
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, LongTable, Table, TableStyle, Spacer, Flowable

from .templatetags.presentacion import cantidad_cl

TINTA = HexColor('#103e36')
VERDE = HexColor('#16765d')
CLARO = HexColor('#e7f1eb')
LINEA = HexColor('#cfddd6')
ANCHO = A4[0] - 84


@lru_cache(maxsize=1)
def _fuentes():
    for nombre, archivo in [('Vera', 'Vera.ttf'), ('VeraF', 'VeraBd.ttf')]:
        pdfmetrics.registerFont(TTFont(nombre, str(Path(reportlab.__file__).parent / 'fonts' / archivo)))


def _p(texto, tam=10, fuerte=False, color=TINTA, derecha=False, **kwargs):
    estilo = ParagraphStyle('agro', fontName='VeraF' if fuerte else 'Vera', fontSize=tam,
                            leading=tam * 1.34, textColor=color, alignment=2 if derecha else 0,
                            **kwargs)
    return Paragraph(escape(str(texto)).replace('\n', '<br/>'), estilo)


class Barras(Flowable):
    def __init__(self, serie):
        super().__init__()
        self.serie = serie
        self.width, self.height = ANCHO, 106

    def draw(self):
        c = self.canv
        ancho = ANCHO / len(self.serie)
        maximo = max(v for _, v in self.serie)
        c.setStrokeColor(LINEA)
        c.line(0, 18, ANCHO, 18)
        c.setFont('Vera', 9)
        for i, (dia, valor) in enumerate(self.serie):
            x = (i + .5) * ancho
            alto = 66 * float(valor / maximo)
            barra = min(ancho * .62, 48)
            c.setFillColor(TINTA if valor == maximo else VERDE)
            c.roundRect(x - barra / 2, 18, barra, alto, min(2, alto / 2), fill=1, stroke=0)
            c.setFillColor(TINTA)
            for etiqueta, y in [(dia, 4), (cantidad_cl(valor), 23 + alto)]:
                if pdfmetrics.stringWidth(etiqueta, 'Vera', 9) < ancho - 2:
                    c.drawCentredString(x, y, etiqueta)
                elif y == 4 and i % 3 == 1 and ancho < 31 and i < len(self.serie)-1:
                    c.drawCentredString(x, y, etiqueta)


class Paginas(Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.hojas = []

    def showPage(self):
        self.hojas.append(self.__dict__.copy())
        self._startPage()

    def save(self):
        for n, estado in enumerate(self.hojas, 1):
            self.__dict__.update(estado)
            self.setFillColor(TINTA)
            self.setFont('Vera', 9)
            self.drawRightString(42 + ANCHO, 34, f'Página {n} de {len(self.hojas)}')
            super().showPage()
        super().save()


def componer(doc):
    _fuentes()
    salida = BytesIO()
    pdf = SimpleDocTemplate(salida, pagesize=A4, leftMargin=36, rightMargin=36,
                            topMargin=78, bottomMargin=58, title='AgroKODIT', author='AgroKODIT')

    def pagina(c, plantilla):
        c.setFillColor(VERDE)
        c.rect(42, 807, ANCHO, 3, fill=1, stroke=0)
        for y, radio in [(782, 9), (787, 7), (792, 5)]:
            path = c.beginPath()
            path.moveTo(52 - radio, y)
            path.lineTo(52, y + 10)
            path.lineTo(52 + radio, y)
            c.drawPath(path, fill=1, stroke=0)
        c.rect(51, 778, 2, 5, fill=1, stroke=0)
        c.setFillColor(TINTA)
        c.setFont('VeraF', 15)
        c.drawString(68, 784, 'AgroKODIT')
        c.setFont('VeraF', 10)
        c.drawRightString(42 + ANCHO, 784, doc['rol'] + '   /   ' + doc['modalidad'].capitalize())
        c.setStrokeColor(LINEA)
        c.line(42, 774, 42 + ANCHO, 774)
        c.line(42, 49, 42 + ANCHO, 49)
        c.setFont('Vera', 9)
        c.drawString(42, 34, 'Emisión  ' + doc['emision'] + '   /   America/Santiago')
        if plantilla.page > 1:
            alcance = doc['contexto'][0].replace('\n', ' ')
            texto = doc['titulo'] + '   /   ' + doc['periodo'] + '   /   ' + alcance
            while pdfmetrics.stringWidth(texto, 'Vera', 9) > ANCHO - 12:
                texto = texto[:-2] + '…'
            c.drawString(42, 763, texto)

    historia = [_p(doc['titulo'], 20, True), Spacer(1, 5), _p(doc['periodo'], 11, True)]
    for linea in doc['contexto']:
        historia.append(_p(linea, spaceBefore=3))
    banda = Table([[_p(k, 9, color=white) for k, v in doc['indicadores']],
                   [_p(v, 14, True, white) for k, v in doc['indicadores']]],
                  colWidths=[ANCHO / len(doc['indicadores'])] * len(doc['indicadores']),
                  cornerRadii=[6] * 4)
    banda.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), TINTA),
                               ('LEFTPADDING', (0, 0), (-1, -1), 12),
                               ('TOPPADDING', (0, 0), (-1, 0), 9),
                               ('BOTTOMPADDING', (0, 1), (-1, 1), 9)]))
    historia.extend([Spacer(1, 12), banda])
    for titulo, serie in doc['graficos']:
        if len(serie) == 1 and doc['modalidad'] == 'resumido' and doc['rol'] != 'Planillera/o':
            dia, valor = serie[0]
            historia.append(_p(f'{titulo} · {dia}   /   {cantidad_cl(valor)}', 11, True, spaceBefore=12))
        if len(serie) > 1 and max(v for _, v in serie) > 0:
            if len(serie) > 13:
                dia, valor = max(serie, key=lambda par: par[1])
                titulo += f'    /    Máximo {cantidad_cl(valor)} el {dia}'
            historia.extend([_p(titulo, 12, True, spaceBefore=13, keepWithNext=True), Barras(serie)])
            valores = sorted(v for _, v in serie)
            if valores[-1] > 8 * valores[-2] and len(serie) > 2:
                resto = f'{cantidad_cl(valores[0])} a {cantidad_cl(valores[-2])}'
                historia.append(_p('Escala desde cero. Los demás valores van de ' + resto + '.', 10))
    for titulo, cabecera, anchos, filas, numeros in doc['tablas']:
        if not filas:
            continue
        rotulo = [_p(titulo, 12, True)] + [''] * (len(cabecera) - 1)
        celdas = [[_p(v, 9, n == 0, derecha=i in numeros) for i, v in enumerate(fila)]
                  for n, fila in enumerate([cabecera, *filas])]
        tabla = LongTable([rotulo, *celdas], colWidths=[ANCHO * x / sum(anchos) for x in anchos], repeatRows=2)
        tabla.setStyle(TableStyle([('SPAN', (0, 0), (-1, 0)),
                                   ('BACKGROUND', (0, 1), (-1, 1), CLARO),
                                   ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                                   ('TOPPADDING', (0, 0), (-1, -1), 4),
                                   ('TOPPADDING', (0, 0), (-1, 0), 12),
                                   ('LEFTPADDING', (0, 0), (-1, 0), 0),
                                   ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
                                   ('LINEBELOW', (0, 1), (-1, -1), .4, LINEA)]))
        historia.append(tabla)
    for titulo, texto in doc['notas']:
        historia.extend([_p(titulo, 11, True, spaceBefore=14, spaceAfter=5, keepWithNext=True),
                         _p(texto, 10)])
    pdf.build(historia, onFirstPage=pagina, onLaterPages=pagina, canvasmaker=Paginas)
    return salida.getvalue()

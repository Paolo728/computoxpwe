# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Safe helpers: arithmetic formulas without eval, XML escaping and an XML reader based on
Qt's QXmlStreamReader (no external entities, no DTD processing)."""
import ast
import operator

from qgis.PyQt.QtCore import QXmlStreamReader

# ---------------------------------------------------------------- formulas ("3+2", "(462/3)+1")
_OPERATORI = {ast.Add: operator.add, ast.Sub: operator.sub,
              ast.Mult: operator.mul, ast.Div: operator.truediv}
_UNARI = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def formula(testo):
    """Evaluate a simple arithmetic formula (numbers, + - * /, parentheses).
    Anything else (names, calls, attributes, powers...) is rejected. Returns float or None."""
    s = str(testo).strip().replace(' ', '').replace(',', '.')
    if not s or len(s) > 200:
        return None
    try:
        albero = ast.parse(s, mode='eval')
    except SyntaxError:
        return None

    def valuta(n):
        if isinstance(n, ast.Expression):
            return valuta(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) \
                and not isinstance(n.value, bool):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPERATORI:
            return _OPERATORI[type(n.op)](valuta(n.left), valuta(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNARI:
            return _UNARI[type(n.op)](valuta(n.operand))
        raise ValueError('not allowed')
    try:
        return float(valuta(albero))
    except (ValueError, ZeroDivisionError, OverflowError, RecursionError):
        return None


# ---------------------------------------------------------------- XML escaping
def escape(testo):
    """Escape &, < and > for XML text."""
    return str(testo).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


# ---------------------------------------------------------------- XML reading
class Nodo:
    """Minimal element: tag, attributes, text and children (the subset of ElementTree used here)."""
    __slots__ = ('tag', 'attrib', 'text', 'figli')

    def __init__(self, tag, attrib):
        self.tag = tag
        self.attrib = attrib
        self.text = None
        self.figli = []

    def get(self, nome, predefinito=None):
        return self.attrib.get(nome, predefinito)

    def iter(self, tag=None):
        pila = [self]
        while pila:
            n = pila.pop()
            if tag is None or n.tag == tag:
                yield n
            pila.extend(reversed(n.figli))

    def find(self, percorso):
        """Supports 'Tag' (direct child) and './/Tag' (any descendant)."""
        if percorso.startswith('.//'):
            tag = percorso[3:]
            return next((n for n in self.iter(tag) if n is not self), None)
        return next((c for c in self.figli if c.tag == percorso), None)

    def findtext(self, tag, predefinito=None):
        n = self.find(tag)
        if n is None:
            return predefinito
        return n.text or ''


def leggi_xml(percorso):
    """Read an XML file into Nodo objects. Entity references other than the standard ones are
    not resolved and DTDs are ignored, so the file cannot pull in external content."""
    with open(percorso, 'rb') as fh:
        dati = fh.read()
    r = QXmlStreamReader(dati)
    radice = None
    pila = []
    testo = []
    while not r.atEnd():
        t = r.readNext()
        if t == QXmlStreamReader.TokenType.StartElement:
            attr = {a.name(): a.value() for a in r.attributes()}
            n = Nodo(r.name(), attr)
            if pila:
                pila[-1].figli.append(n)
            else:
                radice = n
            pila.append(n)
            testo = []
        elif t in (QXmlStreamReader.TokenType.Characters,):
            testo.append(r.text())
        elif t == QXmlStreamReader.TokenType.EndElement:
            n = pila.pop()
            if not n.figli:
                n.text = ''.join(testo)
            testo = []
        elif t == QXmlStreamReader.TokenType.EntityReference:
            raise ValueError('Il file contiene riferimenti a entita\' non ammessi.')
    if r.hasError():
        raise ValueError('File XML non valido: %s (riga %d)' % (r.errorString(), r.lineNumber()))
    if radice is None:
        raise ValueError('File XML vuoto.')
    return radice

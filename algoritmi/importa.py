# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""
ComputoXPWE - Importa un computo XPWE in QGIS.

Crea tre tabelle collegate dal campo "n_voce" / "codice":
  - Elenco prezzi : una riga per ogni voce di tariffa
  - Voci          : una riga per ogni voce di computo, con quantita e importo
  - Righe misura  : una riga per ogni riga di misura (testo, dimensioni, quantita)

Parte del plugin ComputoXPWE.

Versione 0.4
"""
import re
import datetime
import xml.etree.ElementTree as ET

from qgis.PyQt.QtCore import QVariant, QDate
from qgis.core import (
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFile,
    QgsWkbTypes,
    QgsCoordinateReferenceSystem,
)

# ---------------------------------------------------------------------
#  LETTURA XPWE (indipendente da QGIS)
# ---------------------------------------------------------------------
_ARIT = re.compile(r'^[\d\s\.\,\+\-\*/\(\)]+$')


def _num(t):
    """Numero da testo XPWE: '2 315.00' -> 2315.0 ; '3+2' -> 5.0 ; '' -> None."""
    if t is None:
        return None
    s = t.strip().replace('\u00a0', '').replace(' ', '')
    if s == '':
        return None
    try:
        return float(s)
    except ValueError:
        pass
    if _ARIT.match(s):
        try:
            return float(eval(s.replace(',', '.'), {'__builtins__': {}}, {}))
        except Exception:
            return None
    return None


def _testo(el, tag):
    v = el.findtext(tag)
    return None if v is None else v.strip()


def _data(t):
    if not t:
        return None
    try:
        d = datetime.datetime.strptime(t.strip(), '%d/%m/%Y').date()
    except ValueError:
        return None
    return None if d.year < 1900 else d


def leggi_xpwe(percorso):
    root = ET.parse(percorso).getroot()
    if root.tag != 'PweDocumento':
        raise ValueError('Il file non sembra un computo XPWE.')

    def tabella(tag):
        return {e.get('ID'): (_testo(e, 'DesSintetica') or '') for e in root.iter(tag)}

    spcat, cat, sbcat = (tabella('DGSuperCategorieItem'), tabella('DGCategorieItem'),
                         tabella('DGSubCategorieItem'))
    spcap, cap, sbcap = (tabella('DGSuperCapitoliItem'), tabella('DGCapitoliItem'),
                         tabella('DGSubCapitoliItem'))

    dg = root.find('.//PweDGDatiGenerali')
    info = {k: (_testo(dg, k) if dg is not None else None)
            for k in ['Oggetto', 'Committente', 'Impresa', 'Comune', 'Provincia']}

    elenco, ep_by_id = [], {}
    for e in root.iter('EPItem'):
        r = {'id_ep': int(e.get('ID')),
             'codice': _testo(e, 'Tariffa'),
             'articolo': _testo(e, 'Articolo'),
             'des_breve': _testo(e, 'DesRidotta') or _testo(e, 'DesBreve'),
             'descrizione': _testo(e, 'DesEstesa'),
             'um': _testo(e, 'UnMisura'),
             'prezzo': _num(_testo(e, 'Prezzo1')) or 0.0,
             'super_cap': spcap.get(_testo(e, 'IDSpCap')),
             'capitolo': cap.get(_testo(e, 'IDCap')),
             'sub_cap': sbcap.get(_testo(e, 'IDSbCap'))}
        elenco.append(r)
        ep_by_id[e.get('ID')] = r

    voci, righe = [], []
    for n, v in enumerate(root.iter('VCItem'), 1):
        ep = ep_by_id.get(_testo(v, 'IDEP'), {})
        q = _num(_testo(v, 'Quantita')) or 0.0
        voce = {'n_voce': n, 'codice': ep.get('codice'), 'des_breve': ep.get('des_breve'),
                'um': ep.get('um'), 'prezzo': ep.get('prezzo', 0.0), 'quantita': q,
                'importo': round(q * (ep.get('prezzo') or 0.0), 2),
                'data_mis': _data(_testo(v, 'DataMis')),
                'super_cat': spcat.get(_testo(v, 'IDSpCat')),
                'categoria': cat.get(_testo(v, 'IDCat')),
                'sub_cat': sbcat.get(_testo(v, 'IDSbCat'))}
        voci.append(voce)
        for k, r in enumerate(v.iter('RGItem'), 1):
            flags = int(_testo(r, 'Flags') or 0)
            idvv = int(_testo(r, 'IDVV') or -2)
            dims = [_testo(r, t) for t in ('PartiUguali', 'Lunghezza', 'Larghezza', 'HPeso')]
            qr = _num(_testo(r, 'Quantita'))
            if flags & 2:
                tipo = 'parziale'
            elif idvv > 0:
                tipo = 'vedi voce'
            elif not any(dims) and not qr:
                tipo = 'titolo' if _testo(r, 'Descrizione') else 'vuota'
            else:
                tipo = 'misura'
            descr = _testo(r, 'Descrizione')
            if tipo == 'vedi voce':
                # Vedi voce: quantita = quantita della voce richiamata x dimensioni.
                # Le dimensioni vanno nel testo, la quantita resta quella calcolata dal programma.
                det = ' x '.join(x for x in dims if x)
                descr = ((descr + ' - ') if descr else '') + 'vedi voce n. %d' % idvv + \
                    ((' x ' + det) if det else '')
                dims = [None, None, None, None]
            elif tipo == 'misura' and qr is not None and qr < 0:
                # riga in detrazione: il segno va sulle parti uguali
                prod = 1.0
                for x in dims:
                    if x and _num(x) is not None:
                        prod *= _num(x)
                if prod > 0:
                    dims[0] = ('-(%s)' % dims[0]) if dims[0] else '-1'
            righe.append({'n_voce': n, 'n_riga': k, 'codice': voce['codice'],
                          'super_cat': voce['super_cat'], 'categoria': voce['categoria'],
                          'descrizione': descr,
                          'parti_ug': dims[0], 'lunghezza': dims[1],
                          'larghezza': dims[2], 'hpeso': dims[3],
                          'quantita': qr if tipo in ('misura', 'vedi voce') else None,
                          'tipo': tipo, 'data_mis': voce['data_mis']})
    return info, elenco, voci, righe


# ---------------------------------------------------------------------
#  ALGORITMO QGIS
# ---------------------------------------------------------------------
S, D, I, DT = QVariant.String, QVariant.Double, QVariant.Int, QVariant.Date
CAMPI = {
    'ELENCO': [('codice', S), ('articolo', S), ('des_breve', S), ('descrizione', S),
               ('um', S), ('prezzo', D), ('super_cap', S), ('capitolo', S), ('sub_cap', S)],
    'VOCI': [('n_voce', I), ('codice', S), ('des_breve', S), ('um', S), ('prezzo', D),
             ('quantita', D), ('importo', D), ('data_mis', DT), ('super_cat', S),
             ('categoria', S), ('sub_cat', S)],
    'RIGHE': [('n_voce', I), ('n_riga', I), ('codice', S), ('super_cat', S), ('categoria', S),
              ('descrizione', S), ('parti_ug', S), ('lunghezza', S), ('larghezza', S),
              ('hpeso', S), ('quantita', D), ('tipo', S), ('data_mis', DT)],
}


class ComputoXPWEImporta(QgsProcessingAlgorithm):

    def name(self):
        return 'computoxpwe_importa'

    def displayName(self):
        return 'Importa computo (XPWE) in tabelle'

    def group(self):
        return 'ComputoXPWE'

    def groupId(self):
        return 'computoxpwe'

    def icon(self):
        import os as _os
        from qgis.PyQt.QtGui import QIcon
        return QIcon(_os.path.join(_os.path.dirname(_os.path.dirname(__file__)), 'icon_importa.svg'))

    def helpUrl(self):
        import os as _os
        from qgis.PyQt.QtCore import QUrl
        g = _os.path.join(_os.path.dirname(_os.path.dirname(__file__)), 'guida.html')
        return QUrl.fromLocalFile(g).toString() + '#importare'

    def createInstance(self):
        return ComputoXPWEImporta()

    def shortHelpString(self):
        return ('<p>Legge un computo XPWE (salvato da un programma di computo) e crea in QGIS tre tabelle: '
                '<b>Elenco prezzi</b>, <b>Voci</b> (con quantita e importo) e '
                '<b>Righe misura</b> (con testo e dimensioni).</p>'
                '<p>Le tabelle si collegano tra loro con i campi n_voce e codice, e ai tuoi '
                'layer con un join (per esempio sul testo delle righe di misura).</p>'
                '<p>Nelle righe, il campo <b>tipo</b> distingue: misura, titolo, parziale '
                '(subtotale del computo, da non sommare), vedi voce.</p>')

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(
            'XPWE', 'Computo XPWE', extension='xpwe'))
        self.addParameter(QgsProcessingParameterFeatureSink(
            'ELENCO', 'Elenco prezzi', optional=True, createByDefault=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            'VOCI', 'Voci di computo', optional=True, createByDefault=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            'RIGHE', 'Righe di misura', optional=True, createByDefault=True))

    def processAlgorithm(self, parameters, context, feedback):
        percorso = self.parameterAsFile(parameters, 'XPWE', context)
        try:
            info, elenco, voci, righe = leggi_xpwe(percorso)
        except Exception as err:
            raise QgsProcessingException('Impossibile leggere il file: %s' % err)

        risultati = {}
        for chiave, dati in (('ELENCO', elenco), ('VOCI', voci), ('RIGHE', righe)):
            fields = QgsFields()
            for nome, tipo in CAMPI[chiave]:
                fields.append(QgsField(nome, tipo))
            sink, dest = self.parameterAsSink(parameters, chiave, context, fields,
                                              QgsWkbTypes.NoGeometry,
                                              QgsCoordinateReferenceSystem())
            if sink is None:
                continue
            for r in dati:
                f = QgsFeature(fields)
                attr = []
                for nome, tipo in CAMPI[chiave]:
                    v = r.get(nome)
                    if tipo == DT and v is not None:
                        v = QDate(v.year, v.month, v.day)
                    attr.append(v)
                f.setAttributes(attr)
                sink.addFeature(f, QgsFeatureSink.FastInsert)
            risultati[chiave] = dest

        totale = sum(v['importo'] for v in voci)
        feedback.pushInfo('Oggetto: %s' % (info.get('Oggetto') or '').replace('\n', ' ')[:200])
        feedback.pushInfo('Voci di elenco prezzi: %d   Voci di computo: %d   Righe di misura: %d'
                          % (len(elenco), len(voci), len(righe)))
        feedback.pushInfo('Totale computo: %s euro' % ('{:,.2f}'.format(totale)
                          .replace(',', 'X').replace('.', ',').replace('X', '.')))
        return risultati

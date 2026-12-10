# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""
ComputoXPWE - Esporta una tabella o un layer QGIS in un computo XPWE.

Ogni elemento (riga della tabella) diventa una riga di misura.
Le righe con lo stesso codice tariffa, nello stesso gruppo, vengono riunite
in un'unica voce di computo.

  Gruppo 1 -> Super Categoria  (es. azienda, lotto, comune)
  Gruppo 2 -> Categoria        (es. stato lavori, via, tipologia)
  Gruppo 3 -> Sub Categoria

Tutti i campi accettano un nome di colonna o un'espressione QGIS
(es. $length, $area, "Comune" || ' - ' || "Via").

Parte del plugin ComputoXPWE.

Versione 0.5 - tabella regole (piu' voci per elemento), formule nelle dimensioni
"""
import os
import re
import datetime
from .sicuro import escape as _esc, formula as _formula_sicura
from .compat import TIPO_VETTORE

from qgis.core import (
    QgsDistanceArea,
    QgsExpression,
    QgsFeatureRequest,
    QgsProject,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDateTime,
    QgsProcessingParameterExpression,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterString,
)


# =====================================================================
#  SCRITTURA XPWE (indipendente da QGIS)
# =====================================================================
def _e(v):
    return _esc('' if v is None else str(v))


def _nat(v):
    """Chiave di ordinamento 'naturale': Idrante 2 prima di Idrante 10."""
    return [(0, int(t), '') if t.isdigit() else (1, 0, t.lower())
            for t in re.split(r'(\d+)', '' if v is None else str(v))]


def _num(x):
    if x is None or x == '':
        return ''
    if isinstance(x, str):          # formula, es. 3+2
        return _esc(x)
    return ('%.6f' % float(x)).rstrip('0').rstrip('.')


def _float(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if s == '' or s.upper() == 'NULL':
        return None
    s = s.replace(' ', '')
    if ',' in s and '.' in s:      # 1.234,56
        s = s.replace('.', '').replace(',', '.')
    else:
        s = s.replace(',', '.')
    return float(s)


_ARIT = re.compile(r'^[\d\s\.\,\+\-\*/\(\)]+$')


def _formula(t):
    """Valuta una formula aritmetica semplice come quelle dei programmi di computo ('3+2', '(462/3)+1')."""
    s = str(t).strip().replace(' ', '')
    if not s or not _ARIT.match(s):
        return None
    return _formula_sicura(s)


def _r(x, n=2):
    """Arrotondamento commerciale (0,005 -> 0,01) come nei programmi di computo, non quello 'bancario' di Python."""
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP))


# decimali delle dimensioni (configurazione standard dei programmi di computo)
DECIMALI = {'pu': 2, 'lung': 2, 'larg': 3, 'hpeso': 3}


def _data(v):
    """Converte QDate/QDateTime/stringa in datetime.date (o None)."""
    if v is None:
        return None
    if hasattr(v, 'toPyDate'):
        return v.toPyDate() if v.isValid() else None
    if hasattr(v, 'date') and hasattr(v, 'isValid'):       # QDateTime
        return v.date().toPyDate() if v.isValid() else None
    if isinstance(v, datetime.datetime):
        return v.date()
    if isinstance(v, datetime.date):
        return v
    t = str(v).strip()[:10]
    if not t or t.upper() == 'NULL':
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y', '%Y/%m/%d'):
        try:
            return datetime.datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    raise ValueError(t)


def _versione_plugin():
    """Versione del plugin, letta da metadata.txt (scritta nel file come programma di origine)."""
    import configparser
    try:
        c = configparser.ConfigParser(interpolation=None)
        c.read(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'metadata.txt'),
               encoding='utf-8')
        return _e(c.get('general', 'version', fallback='1.0'))
    except (configparser.Error, OSError):
        return '1.0'


def crea_xpwe(misure, prezzi=None, oggetto='', unisci=True, scrivi_data=True):
    """
    misure: lista di dict con chiavi
        codice, gruppo1, gruppo2, gruppo3, testo, ordine,
        pu, lung, larg, hpeso, quantita,
        descrizione, um, prezzo        (usati se il codice non e' in 'prezzi')
    prezzi: dict codice -> {descrizione, um, prezzo, capitolo}
    Ritorna (xml, statistiche).
    """
    prezzi = dict(prezzi or {})
    for m in misure:
        if m['codice'] not in prezzi:
            prezzi[m['codice']] = {'descrizione': m.get('descrizione'),
                                   'um': m.get('um'),
                                   'prezzo': m.get('prezzo'),
                                   'capitolo': None}
    usati = sorted({m['codice'] for m in misure}, key=_nat)
    ep_id = {c: i + 1 for i, c in enumerate(usati)}

    def tabella(chiave):
        valori = sorted({m[chiave] for m in misure if m.get(chiave) not in (None, '')}, key=_nat)
        return {v: i + 1 for i, v in enumerate(valori)}

    sc, ca, sb = tabella('gruppo1'), tabella('gruppo2'), tabella('gruppo3')
    capitoli = sorted({prezzi[c].get('capitolo') for c in usati
                       if prezzi[c].get('capitolo') not in (None, '')}, key=_nat)
    cap_id = {v: i + 1 for i, v in enumerate(capitoli)}

    o = []
    w = o.append
    # Intestazione richiesta dal formato XPWE: e' la stessa in ogni file .xpwe e serve ai
    # programmi (e a Windows) per riconoscerlo. Non e' testo visibile nel computo.
    w('<?mso-application progid="PriMus.Document.XPWE"?><PweDocumento>')
    w('<CopyRight>Copyright ACCA software S.p.A.</CopyRight>')
    w('<TipoDocumento>1</TipoDocumento><TipoFormato>XMLPwe</TipoFormato><Versione>5.04</Versione>'
      '<SourceVersione>%s</SourceVersione><SourceNome>ComputoXPWE</SourceNome><FileNameDocumento/>'
      % _versione_plugin())
    w('<PweDatiGenerali>')
    w('<PweDGProgetto><PweDGDatiGenerali><PercPrezzi>0</PercPrezzi><Comune/><Provincia/>'
      '<Oggetto>%s</Oggetto><Committente/><Impresa/><ParteOpera/>'
      '</PweDGDatiGenerali></PweDGProgetto>' % _e(oggetto))
    w('<PweDGCapitoliCategorie><PweDGSuperCapitoli/>')

    def elenco(tag_lista, tag_item, diz):
        if not diz:
            w('<%s/>' % tag_lista)
            return
        w('<%s>' % tag_lista)
        for v, i in diz.items():
            w('<%s ID="%d"><DesSintetica>%s</DesSintetica><DesEstesa/>'
              '<DataInit>30/12/1899</DataInit><Durata>0</Durata><CodFase/>'
              '<Percentuale>0</Percentuale><Codice/></%s>' % (tag_item, i, _e(v), tag_item))
        w('</%s>' % tag_lista)

    elenco('PweDGCapitoli', 'DGCapitoliItem', cap_id)
    w('<PweDGSubCapitoli/>')
    elenco('PweDGSuperCategorie', 'DGSuperCategorieItem', sc)
    elenco('PweDGCategorie', 'DGCategorieItem', ca)
    elenco('PweDGSubCategorie', 'DGSubCategorieItem', sb)
    w('</PweDGCapitoliCategorie>')
    w('<PweDGConfigurazione><PweDGConfigNumeri><Divisa>euro</Divisa>'
      '<ConversioniIN>lire</ConversioniIN><FattoreConversione>1936.27</FattoreConversione>'
      '<Cambio>1</Cambio><PartiUguali>8.2|0</PartiUguali><Lunghezza>8.2|0</Lunghezza>'
      '<Larghezza>9.3|0</Larghezza><HPeso>9.3|0</HPeso><Quantita>10.2|1</Quantita>'
      '<Prezzi>10.2|1</Prezzi><PrezziTotale>14.2|1</PrezziTotale>'
      '<ConvPrezzi>11.0|0</ConvPrezzi><ConvPrezziTotale>15.0|0</ConvPrezziTotale>'
      '<IncidenzaPercentuale>7.3|0</IncidenzaPercentuale><Aliquote>7.3|0</Aliquote>'
      '</PweDGConfigNumeri></PweDGConfigurazione>')
    w('</PweDatiGenerali>')

    # ---- elenco prezzi
    w('<PweMisurazioni><PweElencoPrezzi>')
    for c in usati:
        p = prezzi[c]
        d = '' if p.get('descrizione') is None else str(p['descrizione'])
        w('<EPItem ID="%d"><TipoEP>0</TipoEP><Tariffa>%s</Tariffa><Articolo/>'
          '<DesRidotta>%s</DesRidotta><DesEstesa>%s</DesEstesa><DesBreve>%s</DesBreve>'
          '<UnMisura>%s</UnMisura><Prezzo1>%s</Prezzo1><Prezzo2>0</Prezzo2>'
          '<Prezzo3>0</Prezzo3><Prezzo4>0</Prezzo4><Prezzo5>0</Prezzo5>'
          '<IDSpCap>0</IDSpCap><IDCap>%d</IDCap><IDSbCap>0</IDSbCap><Flags>0</Flags>'
          '<Data/><AdrInternet/><PweEPAnalisi/></EPItem>'
          % (ep_id[c], _e(c), _e(d[:120]), _e(d), _e(d[:60]), _e(p.get('um')),
             _num(_float(p.get('prezzo')) or 0), cap_id.get(p.get('capitolo'), 0)))
    w('</PweElencoPrezzi><PweVociComputo>')

    # ---- voci e righe di misura
    def k_gruppo(m):
        return (sc.get(m.get('gruppo1'), 0), ca.get(m.get('gruppo2'), 0),
                sb.get(m.get('gruppo3'), 0))

    misure = sorted(misure, key=lambda m: (k_gruppo(m), _nat(m['codice']),
                                          _nat(m.get('ordine')), _nat(m.get('testo'))))
    voci = []
    for m in misure:
        chiave = k_gruppo(m) + (m['codice'],)
        if unisci and voci and voci[-1][0] == chiave:
            voci[-1][1].append(m)
        else:
            voci.append((chiave, [m]))

    rg = 0
    totale = 0.0
    for vc, (chiave, righe) in enumerate(voci, 1):
        # come nei programmi di computo: ogni riga arrotondata a 2 decimali, la voce e' la somma delle righe
        q_voce = _r(sum(_r(r['quantita'], 2) for r in righe), 2)
        p = _float(prezzi[chiave[3]].get('prezzo')) or 0
        totale += _r(q_voce * p, 2)
        date = [r['data'] for r in righe if r.get('data')] if scrivi_data else []
        data_mis = ('<DataMis>%s</DataMis>' % max(date).strftime('%d/%m/%Y')) if date else '<DataMis/>'
        w('<VCItem ID="%d"><IDEP>%d</IDEP><Quantita>%s</Quantita>%s<Flags>0</Flags>'
          '<IDSpCat>%d</IDSpCat><IDCat>%d</IDCat><IDSbCat>%d</IDSbCat><CodiceWBS/><PweVCMisure>'
          % (vc, ep_id[chiave[3]], _num(q_voce), data_mis, chiave[0], chiave[1], chiave[2]))
        for r in righe:
            rg += 1
            w('<RGItem ID="%d"><IDVV>-2</IDVV><Descrizione>%s</Descrizione>'
              '<PartiUguali>%s</PartiUguali><Lunghezza>%s</Lunghezza><Larghezza>%s</Larghezza>'
              '<HPeso>%s</HPeso><Quantita>%s</Quantita><Flags>0</Flags></RGItem>'
              % (rg, _e(r.get('testo')), _num(r.get('pu')), _num(r.get('lung')),
                 _num(r.get('larg')), _num(r.get('hpeso')), _num(_r(r['quantita'], 2))))
        w('</PweVCMisure></VCItem>')
    w('</PweVociComputo></PweMisurazioni></PweDocumento>')

    stat = {'voci_ep': len(usati), 'gruppi1': len(sc), 'gruppi2': len(ca), 'gruppi3': len(sb),
            'voci': len(voci), 'righe': rg, 'totale': totale}
    return '\n'.join(o), stat


# =====================================================================
#  ALGORITMO QGIS
# =====================================================================
class ComputoXPWEEsporta(QgsProcessingAlgorithm):

    def name(self):
        return 'computoxpwe_esporta'

    def displayName(self):
        return 'Esporta tabella in computo (XPWE)'

    def group(self):
        return 'ComputoXPWE'

    def groupId(self):
        return 'computoxpwe'

    def icon(self):
        import os as _os
        from qgis.PyQt.QtGui import QIcon
        return QIcon(_os.path.join(_os.path.dirname(_os.path.dirname(__file__)), 'icon_esporta.svg'))

    def helpUrl(self):
        import os as _os
        from qgis.PyQt.QtCore import QUrl
        g = _os.path.join(_os.path.dirname(_os.path.dirname(__file__)), 'guida.html')
        return QUrl.fromLocalFile(g).toString() + '#esportare'

    def createInstance(self):
        return ComputoXPWEEsporta()

    def shortHelpString(self):
        return (
            '<p>Trasforma un layer o una tabella di QGIS in un computo metrico per '
            'i programmi di computo che leggono il formato XPWE.</p>'
            '<p>Ogni elemento diventa una <b>riga di misura</b>. Le righe con lo stesso '
            '<b>codice tariffa</b> nello stesso gruppo sono riunite in un\'unica voce.</p>'
            '<p><b>Gruppo 1/2/3</b> diventano Super Categorie, Categorie e Sub Categorie '
            '(es. azienda, stato lavori, via): nel programma di computo si vedono come titoli.</p>'
            '<p><b>Quantita</b>: indica un campo o un\'espressione (es. 1, "N_pezzi", '
            '$length, $area). Se invece compili le <b>dimensioni</b> (parti uguali, '
            'lunghezza, larghezza, H/peso), la quantita e\' il loro prodotto.</p>'
            '<p><b>Prezzario</b> (facoltativo): una tabella con codice, descrizione, '
            'unita di misura e prezzo. Se manca, questi dati si leggono dalla tabella '
            'delle misure.</p>'
            '<p><b>SAL e periodi</b>: indica il campo con la data della misura e scegli '
            'DAL / AL. Esempi: solo il 2 SAL = dal giorno dopo il 1 SAL alla data del 2 SAL; '
            'situazione cumulativa = DAL vuoto e AL alla data del SAL.</p>'
            '<p><b>Tabella regole</b> (facoltativa): per generare piu\' voci dallo stesso '
            'elemento (es. tubo + scavo + rinterro + ripristino). Colonne: <i>codice</i> '
            '(il codice, oppure =espressione), <i>filtro</i>, <i>quantita</i>, <i>parti_ug</i>, '
            '<i>lunghezza</i>, <i>larghezza</i>, <i>hpeso</i>, <i>testo</i>. Ogni cella e\' '
            'un\'espressione QGIS (es. $length, "larg_scavo" + 0.5). Se usi le regole, '
            'codice, quantita e dimensioni qui sotto non servono.</p>'
            '<p>Tutti i campi accettano espressioni QGIS.</p>'
            '<p><b>Guida completa</b>: pulsante Aiuto in basso, oppure menu Plugin &rarr; ComputoXPWE &rarr; Guida.</p>')

    def initAlgorithm(self, config=None):
        E = QgsProcessingParameterExpression
        self.addParameter(QgsProcessingParameterFeatureSource(
            'INPUT', 'Tabella / layer delle misure', [TIPO_VETTORE]))
        self.addParameter(E('FILTRO', 'Filtro (es. "Stato" NOT LIKE \'Stralciato%\')',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('CODICE', 'Codice tariffa (se non usi una tabella regole)',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(QgsProcessingParameterFeatureSource(
            'REGOLE', 'Tabella regole: piu\' voci per ogni elemento (facoltativa)',
            [TIPO_VETTORE], optional=True))
        self.addParameter(E('QUANTITA', 'Quantita (se non usi le dimensioni)',
                            defaultValue='1', parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('DATA', 'Data della misura (per SAL / periodi)',
                            parentLayerParameterName='INPUT', optional=True))
        D = QgsProcessingParameterDateTime
        self.addParameter(D('DAL', 'Esporta misure DAL (compreso, vuoto = dall\'inizio)',
                            type=D.Date, optional=True))
        self.addParameter(D('AL', 'Esporta misure AL (compreso, vuoto = fino a oggi)',
                            type=D.Date, optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            'DATA_IN_MISURA', 'Scrivi la data nel campo data della misura', True))
        self.addParameter(QgsProcessingParameterBoolean(
            'DATA_NEL_TESTO', 'Scrivi la data in fondo al testo di ogni riga', True))
        self.addParameter(E('GRUPPO1', 'Gruppo 1 -> Super Categoria',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('GRUPPO2', 'Gruppo 2 -> Categoria',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('GRUPPO3', 'Gruppo 3 -> Sub Categoria',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('TESTO', 'Testo della riga di misura',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('ORDINE', 'Ordina le righe per (se vuoto: per testo)',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('PU', 'Dimensioni - Parti uguali',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('LUNG', 'Dimensioni - Lunghezza (es. $length)',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('LARG', 'Dimensioni - Larghezza',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('HPESO', 'Dimensioni - H/peso',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('DESCR', 'Descrizione voce (se non usi un prezzario)',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('UM', 'Unita di misura (se non usi un prezzario)',
                            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(E('PREZZO', 'Prezzo unitario (se non usi un prezzario)',
                            parentLayerParameterName='INPUT', optional=True))

        self.addParameter(QgsProcessingParameterFeatureSource(
            'PREZZARIO', 'Prezzario (facoltativo)', [TIPO_VETTORE], optional=True))
        F = QgsProcessingParameterField
        self.addParameter(F('P_CODICE', 'Prezzario - campo codice',
                            parentLayerParameterName='PREZZARIO', optional=True))
        self.addParameter(F('P_DESCR', 'Prezzario - campo descrizione',
                            parentLayerParameterName='PREZZARIO', optional=True))
        self.addParameter(F('P_UM', 'Prezzario - campo unita di misura',
                            parentLayerParameterName='PREZZARIO', optional=True))
        self.addParameter(F('P_PREZZO', 'Prezzario - campo prezzo',
                            parentLayerParameterName='PREZZARIO', optional=True))
        self.addParameter(F('P_CAPITOLO', 'Prezzario - campo capitolo (facoltativo)',
                            parentLayerParameterName='PREZZARIO', optional=True))

        self.addParameter(QgsProcessingParameterBoolean(
            'UNISCI', 'Riunisci le righe con lo stesso codice in un\'unica voce', True))
        self.addParameter(QgsProcessingParameterString(
            'OGGETTO', 'Oggetto del lavoro', optional=True, defaultValue=''))
        cartella = QgsProject.instance().homePath() or os.path.expanduser('~')
        self.addParameter(QgsProcessingParameterFileDestination(
            'OUTPUT', 'Salva il computo in (clicca ... per scegliere cartella e nome)',
            'Computo XPWE (*.xpwe)',
            defaultValue=os.path.join(cartella, 'Computo.xpwe')))
        self.addParameter(QgsProcessingParameterBoolean(
            'APRI', 'Al termine apri il file nel programma di computo', True))

    # -----------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):
        src = self.parameterAsSource(parameters, 'INPUT', context)
        if src is None:
            raise QgsProcessingException('Tabella delle misure non valida.')
        out = self.parameterAsFileOutput(parameters, 'OUTPUT', context)
        if not out.lower().endswith('.xpwe'):
            out += '.xpwe'
        os.makedirs(os.path.dirname(out) or '.', exist_ok=True)
        self._apri = self.parameterAsBoolean(parameters, 'APRI', context)
        self._out = out
        ctx = self.createExpressionContext(parameters, context, src)
        da = QgsDistanceArea()
        da.setSourceCrs(src.sourceCrs(), context.transformContext())
        da.setEllipsoid(context.ellipsoid())

        # QGIS accetta nelle espressioni sia il nome vero del campo sia il suo alias
        nomi_campi = {f.name().lower() for f in src.fields()} | \
            {f.alias().lower() for f in src.fields() if f.alias()}
        nomi_leggibili = {'FILTRO': 'Filtro', 'CODICE': 'Codice tariffa', 'DATA': 'Data della misura',
                          'QUANTITA': 'Quantita', 'GRUPPO1': 'Gruppo 1', 'GRUPPO2': 'Gruppo 2',
                          'GRUPPO3': 'Gruppo 3', 'TESTO': 'Testo della riga', 'ORDINE': 'Ordina per',
                          'PU': 'Parti uguali', 'LUNG': 'Lunghezza', 'LARG': 'Larghezza',
                          'HPESO': 'H/peso', 'DESCR': 'Descrizione', 'UM': 'Unita di misura',
                          'PREZZO': 'Prezzo'}

        def controlla_campi(testo, nome):
            e_ = QgsExpression(testo)
            mancano = sorted(c for c in e_.referencedColumns()
                             if c and not c.startswith('#!') and c.lower() not in nomi_campi)
            if mancano:
                raise QgsProcessingException(
                    'Nel campo "%s" c\'e\' la colonna "%s", che non esiste nella tabella "%s". '
                    'Colonne disponibili: %s.'
                    % (nomi_leggibili.get(nome, nome), mancano[0], src.sourceName(),
                       ', '.join(f.name() for f in src.fields())))

        def espr(nome):
            testo = self.parameterAsExpression(parameters, nome, context)
            if not testo or not testo.strip():
                return None
            ex = QgsExpression(testo)
            if ex.hasParserError():
                raise QgsProcessingException('Espressione non valida in "%s": %s'
                                             % (nomi_leggibili.get(nome, nome), ex.parserErrorString()))
            controlla_campi(testo, nome)
            ex.setGeomCalculator(da)
            ex.setDistanceUnits(context.distanceUnit())
            ex.setAreaUnits(context.areaUnit())
            ex.prepare(ctx)
            return ex

        ex = {n: espr(n) for n in ['CODICE', 'DATA', 'QUANTITA', 'GRUPPO1', 'GRUPPO2', 'GRUPPO3',
                                   'TESTO', 'ORDINE', 'PU', 'LUNG', 'LARG', 'HPESO',
                                   'DESCR', 'UM', 'PREZZO']}

        def compila(testo, dove):
            if testo is None or str(testo).strip() in ('', 'NULL'):
                return None
            e_ = QgsExpression(str(testo))
            if e_.hasParserError():
                raise QgsProcessingException('Espressione non valida in %s: %s'
                                             % (dove, e_.parserErrorString()))
            e_.setGeomCalculator(da)
            e_.setDistanceUnits(context.distanceUnit())
            e_.setAreaUnits(context.areaUnit())
            e_.prepare(ctx)
            return e_

        # ---- regole: una o piu' voci per ogni elemento
        regole = []
        r_src = self.parameterAsSource(parameters, 'REGOLE', context)
        if r_src is not None:
            nomi = {f.name().lower(): f.name() for f in r_src.fields()}
            if 'codice' not in nomi:
                raise QgsProcessingException('La tabella regole deve avere almeno la colonna "codice".')
            for n, rf in enumerate(r_src.getFeatures(), 1):
                def cella(c):
                    if c not in nomi:
                        return None
                    v = rf[nomi[c]]
                    return None if v is None or str(v) in ('', 'NULL') else str(v)
                cod = cella('codice')
                if not cod:
                    continue
                dove = 'regola %d (%s)' % (n, cod)
                regole.append({
                    'nome': dove,
                    'codice': None if cod.startswith('=') else cod.strip(),
                    'ex_codice': compila(cod[1:], dove) if cod.startswith('=') else None,
                    'filtro': compila(cella('filtro'), dove + ' filtro'),
                    'q': compila(cella('quantita'), dove + ' quantita'),
                    'dim': {k: compila(cella(c), '%s %s' % (dove, c)) for k, c in
                            [('pu', 'parti_ug'), ('lung', 'lunghezza'),
                             ('larg', 'larghezza'), ('hpeso', 'hpeso')]},
                    'testo': compila(cella('testo'), dove + ' testo')})
            if not regole:
                raise QgsProcessingException('La tabella regole non contiene righe con un codice.')
            feedback.pushInfo('Regole lette: %d' % len(regole))
        else:
            if ex['CODICE'] is None:
                raise QgsProcessingException('Indica il campo del codice tariffa (oppure una tabella regole).')
            regole.append({'nome': 'parametri', 'codice': None, 'ex_codice': ex['CODICE'],
                           'filtro': None, 'q': ex['QUANTITA'],
                           'dim': {'pu': ex['PU'], 'lung': ex['LUNG'],
                                   'larg': ex['LARG'], 'hpeso': ex['HPESO']},
                           'testo': None})
        for rg_ in regole:
            if not any(rg_['dim'].values()) and rg_['q'] is None:
                raise QgsProcessingException('%s: indica la quantita oppure almeno una dimensione.'
                                             % rg_['nome'])

        def data_param(nome):
            if parameters.get(nome) in (None, ''):
                return None
            return _data(self.parameterAsDateTime(parameters, nome, context))
        dal, al = data_param('DAL'), data_param('AL')
        if (dal or al) and ex['DATA'] is None:
            raise QgsProcessingException('Per esportare un periodo indica il campo "Data della misura".')
        if dal and al and dal > al:
            raise QgsProcessingException('La data DAL e\' successiva alla data AL.')
        data_nel_testo = self.parameterAsBoolean(parameters, 'DATA_NEL_TESTO', context)
        fuori_periodo = senza_data = 0

        req = QgsFeatureRequest()
        filtro = self.parameterAsExpression(parameters, 'FILTRO', context)
        if filtro and filtro.strip():
            fe = QgsExpression(filtro)
            if fe.hasParserError():
                raise QgsProcessingException('Filtro non valido: ' + fe.parserErrorString())
            controlla_campi(filtro, 'FILTRO')
            req.setFilterExpression(filtro)
            req.setExpressionContext(ctx)

        def calcola(e_, dove, feat):
            if e_ is None:
                return None
            v = e_.evaluate(ctx)
            if e_.hasEvalError():
                raise QgsProcessingException('Errore in %s (elemento %s): %s'
                                             % (dove, feat.id(), e_.evalErrorString()))
            return None if v is None or str(v) == 'NULL' else v

        def val(nome, feat):
            return calcola(ex[nome], '"%s"' % nome, feat)

        def numero_da(v, dove, feat):
            try:
                return _float(v)
            except ValueError:
                raise QgsProcessingException('Valore non numerico in %s (elemento %s): %s'
                                             % (dove, feat.id(), v))

        def dimensione(e_, dove, feat):
            """Ritorna (valore da scrivere, valore numerico). Accetta formule tipo '3+2'."""
            v = calcola(e_, dove, feat)
            if v is None:
                return None, None
            try:
                x = _float(v)
                return x, x
            except ValueError:
                x = _formula(str(v))
                if x is None:
                    raise QgsProcessingException('Valore non numerico in %s (elemento %s): %s'
                                                 % (dove, feat.id(), v))
                return str(v).strip(), x

        misure, avvisi = [], []
        n_tot = src.featureCount() or 1
        lette = 0
        for i, f in enumerate(src.getFeatures(req)):
            lette += 1
            if feedback.isCanceled():
                return {}
            ctx.setFeature(f)
            base = {}
            if ex['DATA'] is not None:
                try:
                    d = _data(val('DATA', f))
                except ValueError as err:
                    raise QgsProcessingException('Data non valida (elemento %s): %s' % (f.id(), err))
                if d is None:
                    senza_data += 1
                    if dal or al:
                        continue
                elif (dal and d < dal) or (al and d > al):
                    fuori_periodo += 1
                    continue
                base['data'] = d
            for g in ['GRUPPO1', 'GRUPPO2', 'GRUPPO3', 'TESTO', 'ORDINE', 'DESCR', 'UM']:
                v = val(g, f)
                base[g.lower()] = None if v is None else str(v)
            base['descrizione'] = base.pop('descr')
            base['prezzo'] = numero_da(val('PREZZO', f), '"PREZZO"', f)

            for rg_ in regole:
                if rg_['filtro'] is not None and not calcola(rg_['filtro'], rg_['nome'], f):
                    continue
                codice = rg_['codice'] or calcola(rg_['ex_codice'], rg_['nome'] + ' codice', f)
                if codice in (None, ''):
                    avvisi.append('Elemento con ID %s (filtro: $id = %s) senza codice tariffa (%s): escluso.' % (f.id(), f.id(), rg_['nome']))
                    continue
                m = dict(base)
                m['codice'] = str(codice).strip()
                if rg_['testo'] is not None:
                    t = calcola(rg_['testo'], rg_['nome'] + ' testo', f)
                    m['testo'] = None if t is None else str(t)
                if data_nel_testo and m.get('data'):
                    m['testo'] = ((m['testo'] + ' - ') if m.get('testo') else '') + \
                        'del ' + m['data'].strftime('%d/%m/%Y')
                if any(rg_['dim'].values()):
                    q, usati = 1.0, 0
                    for k, e_ in rg_['dim'].items():
                        scritto, numerico = dimensione(e_, '%s %s' % (rg_['nome'], k), f)
                        m[k] = scritto
                        if numerico is not None:
                            # come nei programmi di computo: ogni dimensione arrotondata ai suoi decimali
                            q *= _r(numerico, DECIMALI[k])
                            usati += 1
                    if usati:
                        m['quantita'] = q
                    elif rg_['q'] is not None:      # nessuna dimensione: uso la quantita
                        q = numero_da(calcola(rg_['q'], rg_['nome'] + ' quantita', f),
                                      rg_['nome'] + ' quantita', f) or 0.0
                        m['quantita'] = q
                        m['pu'] = q
                    else:
                        m['quantita'] = 0.0
                else:
                    q = numero_da(calcola(rg_['q'], rg_['nome'] + ' quantita', f),
                                  rg_['nome'] + ' quantita', f)
                    if q is None:
                        avvisi.append('Quantita vuota (messa a 0): elemento con ID %s (per trovarlo, filtra la '
                                      'tabella con $id = %s), codice %s, %s'
                                      % (f.id(), f.id(), m['codice'], m.get('testo') or ''))
                        q = 0.0
                    m['quantita'] = q
                    m['pu'], m['lung'], m['larg'], m['hpeso'] = q, None, None, None
                misure.append(m)
            feedback.setProgress(int(80 * (i + 1) / n_tot))

        if ex['DATA'] is not None:
            feedback.pushInfo('Periodo: %s %s' % (
                ('dal ' + dal.strftime('%d/%m/%Y')) if dal else "dall'inizio",
                ('al ' + al.strftime('%d/%m/%Y')) if al else 'a oggi'))
            if fuori_periodo:
                feedback.pushInfo('Misure escluse perche\' fuori dal periodo: %d' % fuori_periodo)
            if senza_data:
                msg = 'Misure senza data: %d' % senza_data
                avvisi.append(msg + (' (escluse, perche\' hai scelto un periodo).' if (dal or al)
                                     else ' (esportate comunque).'))
        if not misure:
            totale_righe = src.featureCount()
            perche = ['righe nella tabella: %d' % totale_righe]
            if filtro and filtro.strip():
                perche.append('escluse dal filtro: %d' % max(0, totale_righe - lette))
            if fuori_periodo:
                perche.append('fuori dal periodo: %d' % fuori_periodo)
            if senza_data and (dal or al):
                perche.append('senza data (escluse perche\' hai scelto un periodo): %d' % senza_data)
            n_cod = sum(1 for a in avvisi if 'senza codice tariffa' in a)
            if n_cod:
                perche.append('senza codice tariffa: %d' % n_cod)
            raise QgsProcessingException('Nessuna riga da esportare. ' + '; '.join(perche) + '.')

        # ---- prezzario
        prezzi = {}
        p_src = self.parameterAsSource(parameters, 'PREZZARIO', context)
        if p_src is not None:
            def campo(nome):
                if hasattr(self, 'parameterAsStrings'):
                    v = self.parameterAsStrings(parameters, nome, context)
                else:
                    v = self.parameterAsFields(parameters, nome, context)
                return v[0] if v else None
            pc, pd, pu, pp, pk = (campo(n) for n in
                                  ['P_CODICE', 'P_DESCR', 'P_UM', 'P_PREZZO', 'P_CAPITOLO'])
            if not pc:
                raise QgsProcessingException('Hai scelto un prezzario: indica il campo codice.')
            for f in p_src.getFeatures():
                c = f[pc]
                if c is None or str(c) == 'NULL':
                    continue

                def g(n):
                    if not n:
                        return None
                    v = f[n]
                    return None if v is None or str(v) == 'NULL' else v
                prezzi[str(c).strip()] = {'descrizione': g(pd), 'um': g(pu),
                                          'prezzo': g(pp), 'capitolo': g(pk)}
            mancanti = sorted({m['codice'] for m in misure} - set(prezzi), key=_nat)
            for c in mancanti:
                avvisi.append('Codice %s non trovato nel prezzario: uso i dati della tabella misure.' % c)

        xml, s = crea_xpwe(misure, prezzi,
                           self.parameterAsString(parameters, 'OGGETTO', context),
                           self.parameterAsBoolean(parameters, 'UNISCI', context),
                           self.parameterAsBoolean(parameters, 'DATA_IN_MISURA', context))
        with open(out, 'w', encoding='utf-8', newline='\r\n') as fh:
            fh.write(xml)
        feedback.setProgress(100)

        for a in avvisi:
            feedback.reportError('ATTENZIONE: ' + a, fatalError=False)
        feedback.pushInfo('')
        feedback.pushInfo('File creato: %s' % out)
        feedback.pushInfo('Righe di misura: %d   Voci di computo: %d   Voci di elenco prezzi: %d'
                          % (s['righe'], s['voci'], s['voci_ep']))
        feedback.pushInfo('Super Categorie: %d   Categorie: %d   Sub Categorie: %d'
                          % (s['gruppi1'], s['gruppi2'], s['gruppi3']))
        feedback.pushInfo('Totale stimato: %s euro' % ('{:,.2f}'.format(s['totale'])
                          .replace(',', 'X').replace('.', ',').replace('X', '.')))
        return {'OUTPUT': out}

    def postProcessAlgorithm(self, context, feedback):
        # eseguito nel thread principale: qui si puo' aprire il file
        if getattr(self, '_apri', False) and getattr(self, '_out', None):
            try:
                from qgis.PyQt.QtCore import QUrl
                from qgis.PyQt.QtGui import QDesktopServices
                if not QDesktopServices.openUrl(QUrl.fromLocalFile(self._out)):
                    feedback.pushInfo('Non riesco ad aprire il file automaticamente: '
                                      'aprilo dal programma di computo (File > Apri).')
            except Exception as err:   # aprire il file e' solo una comodita'
                feedback.pushInfo('Apertura automatica non riuscita (%s): apri il file dal '
                                  'programma di computo.' % err)
        return {'OUTPUT': getattr(self, '_out', None)}

# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Prepara la contabilita': PREZZIARIO snello + tabella CONTABILITA collegata agli elementi con un UUID.

Modello (lo stesso usato in campo per la contabilita' dei contatori):
  PREZZIARIO   fid, Tariffa, Descrizione, Um, Prezzo
  CONTABILITA  fid, uuid_esec, id_tariffa, Quantita, Parti_uguali, Lunghezza, Larghezza, H_peso,
               Data_misura, Note, Descrizione, Um, Prezzo  (+ eventuali colonne in piu')
               + join di pochi campi dell'elemento (es. Comune, Comizio, Idrante, Azienda)
"""
import json
import uuid

from qgis.PyQt.QtCore import QVariant
from qgis.core import (Qgis, QgsProject, QgsVectorLayer, QgsField, QgsFields, QgsFeature, QgsWkbTypes,
                       QgsVectorFileWriter, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransformContext, QgsEditorWidgetSetup, QgsDefaultValue,
                       QgsRelation, QgsVectorLayerJoinInfo, QgsVectorDataProvider,
                       QgsFieldConstraints)

from .comune import leggi_impostazione

CHIAVE = 'ComputoXPWE'
S, D, I, DT = QVariant.String, QVariant.Double, QVariant.Int, QVariant.Date

# Ordine delle colonne: QGIS calcola i valori automatici nell'ordine delle colonne, quindi la
# Quantita' (calcolata dalle dimensioni) viene DOPO le dimensioni.
CAMPI_BASE = [('uuid_esec', S), ('id_tariffa', I),
              ('Parti_uguali', D), ('Lunghezza', D), ('Larghezza', D), ('H_peso', D), ('Quantita', D),
              ('Data_misura', DT), ('Note', S), ('Descrizione', S), ('Um', S), ('Prezzo', D)]

ESPR_QUANTITA = (
    'CASE WHEN "Parti_uguali" IS NULL AND "Lunghezza" IS NULL AND "Larghezza" IS NULL '
    'AND "H_peso" IS NULL THEN "Quantita" '
    'ELSE round(coalesce(round("Parti_uguali", 2), 1) * coalesce(round("Lunghezza", 2), 1) '
    '* coalesce(round("Larghezza", 3), 1) * coalesce(round("H_peso", 3), 1), 2) END')

DESCRIZIONE_MENU = ("concat(\"Tariffa\", ' | ', left(\"Descrizione\", 120), ' | UM:', \"Um\", "
                    "' | €', round(\"Prezzo\", 2))")


def _scrivi_tabella(gpkg, nome, campi, righe):
    fl = QgsFields()
    for n, t in campi:
        fl.append(QgsField(n, t))
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = 'GPKG'
    o.layerName = nome
    o.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteLayer
    w = QgsVectorFileWriter.create(gpkg, fl, QgsWkbTypes.NoGeometry, QgsCoordinateReferenceSystem(),
                                   QgsCoordinateTransformContext(), o)
    if w.hasError() != QgsVectorFileWriter.NoError:
        raise RuntimeError('Impossibile creare la tabella %s: %s' % (nome, w.errorMessage()))
    for r in righe:
        f = QgsFeature(fl)
        f.setAttributes(list(r))
        w.addFeature(f)
    del w


def campi_proposti(elementi):
    """Campi dell'elemento da mostrare in CONTABILITA: pochi e utili."""
    out = []
    for f in elementi.fields():
        b = f.name().lower()
        if any(b == p or b.startswith(p) for p in ('comune', 'comizio', 'idrante', 'via', 'tratto',
                                                   'aziend', 'lotto', 'ditta')):
            out.append(f.name())
    return out


def _etichetta(campi, prefisso=''):
    nomi = {c.lower(): c for c in campi}
    pezzi = []
    for c, pre in (('comune', ''), ('comizio', 'Comizio '), ('idrante', 'Idrante '),
                   ('via', ''), ('tratto', 'Tratto ')):
        if c in nomi:
            pezzi.append(("'%s' || " % pre if pre else '') + '"%s%s"' % (prefisso, nomi[c]))
    return " || ' - ' || ".join(pezzi) if pezzi else None


def aggiungi_uuid(lay, campo='UUID'):
    """Aggiunge al layer il campo UUID se manca, lo compila e lo rende automatico per i nuovi."""
    if lay.isEditable():
        raise RuntimeError('Il layer "%s" è in modifica: salva o annulla le modifiche e riprova.'
                           % lay.name())
    dp = lay.dataProvider()
    cap = dp.capabilities()
    idx = lay.fields().indexOf(campo)
    if idx < 0:
        if not cap & QgsVectorDataProvider.AddAttributes:
            raise RuntimeError('Al layer "%s" non si possono aggiungere campi.' % lay.name())
        dp.addAttributes([QgsField(campo, S, len=40)])
        lay.updateFields()
        idx = lay.fields().indexOf(campo)
    if not cap & QgsVectorDataProvider.ChangeAttributeValues:
        raise RuntimeError('Nel layer "%s" non si possono modificare i valori.' % lay.name())
    modifiche = {}
    for f in lay.getFeatures():
        v = f[campo]
        if v is None or str(v) in ('', 'NULL'):
            modifiche[f.id()] = {idx: '{%s}' % uuid.uuid4()}
    if modifiche:
        dp.changeAttributeValues(modifiche)
        lay.reload()
    lay.setDefaultValueDefinition(idx, QgsDefaultValue('uuid()', False))
    return len(modifiche)


def _misura_geometrica(strati):
    """Espressione che restituisce la lunghezza (linee) o la superficie (poligoni) dell'elemento
    collegato alla riga, cercandolo in tutti i layer."""
    pezzi = []
    for st in strati:
        lay, chiave = st['layer'], st['chiave']
        tipo = QgsWkbTypes.geometryType(lay.wkbType())
        g = "geometry(get_feature('%s', '%s', \"uuid_esec\"))" % (lay.id(), chiave)
        if tipo == QgsWkbTypes.LineGeometry:
            pezzi.append('round(length(%s), 2)' % g)
        elif tipo == QgsWkbTypes.PolygonGeometry:
            pezzi.append('round(area(%s), 2)' % g)
    if not pezzi:
        return None
    return pezzi[0] if len(pezzi) == 1 else 'coalesce(%s)' % ', '.join(pezzi)


def _etichetta_strato(st, con_prefisso=True):
    """Nome dell'elemento: campi riconosciuti (comune, comizio, idrante, via, tratto...),
    altrimenti i campi scelti, uno dopo l'altro."""
    pre = st['prefisso'] if con_prefisso else ''
    campi = [c for c in st['campi'] if c != st.get('raggruppa')] or st['campi']
    progr = [c for c in campi if 'progr' in c.lower()]
    base = [c for c in campi if c not in progr]
    e = _etichetta(base, pre)
    if not e and base:
        # campi qualsiasi: "Palo P01", "Area A1"...
        e = " || ' - ' || ".join("'%s ' || \"%s%s\"" % (c.replace('_', ' '), pre, c) for c in base)
    if len(progr) >= 2:
        # progressive: "Tratto T01 (prog. 300-325)"
        pr = "' (prog. ' || to_string(\"%s%s\") || '-' || to_string(\"%s%s\") || ')'" % (
            pre, progr[0], pre, progr[1])
        e = '%s || %s' % (e, pr) if e else pr
    elif len(progr) == 1:
        pr = "' (prog. ' || to_string(\"%s%s\") || ')'" % (pre, progr[0])
        e = '%s || %s' % (e, pr) if e else pr
    if e:
        return e
    if campi:
        return " || ' - ' || ".join('"%s%s"' % (pre, c) for c in campi)
    return None


ALIAS = {'id_tariffa': 'Voce di tariffa', 'Descrizione': 'Descrizione', 'Um': 'Unità di misura',
         'Prezzo': 'Prezzo unitario (€)', 'Parti_uguali': 'Parti uguali', 'Lunghezza': 'Lunghezza',
         'Larghezza': 'Larghezza', 'H_peso': 'H / peso',
         'Quantita': 'Quantità (calcolata dalle dimensioni, oppure da scrivere)',
         'Data_misura': 'Data della misura', 'Note': 'Note', 'Super_categoria': 'Super Categoria',
         'Importo': 'Importo (€)'}

# importo di una riga, arrotondato al centesimo
ESPR_IMPORTO = 'round(coalesce("Quantita", 0) * coalesce("Prezzo", 0), 2)'
CAMPO_TOTALE = 'Totale_contabilita'
NOME_TOTALE = 'Totale lavorazioni'
ALIAS_TOTALE = 'Totale lavorazioni (€)'


def _config_modulo(lay):
    """Copia modificabile del modulo del layer.
    Attenzione: quando si cambia un'impostazione del modulo, QGIS ricopia l'albero del modulo e la
    copia perde alcune impostazioni (es. "mostra etichetta"). Qui la copia si fa subito e le
    impostazioni si rimettono come erano, cosi' il modulo dell'utente non cambia."""
    orig = lay.editFormConfig()
    cfg = lay.editFormConfig()
    cfg.setInitFunction(cfg.initFunction())          # QGIS ricopia l'albero adesso
    _proprieta(orig.invisibleRootContainer(), cfg.invisibleRootContainer())
    return cfg


def _campo_virtuale(lay, nome, espr, alias):
    """Campo calcolato (virtuale): sta solo nel progetto, non tocca i dati del layer."""
    from qgis.core import QgsField
    from qgis.PyQt.QtCore import QVariant
    i = lay.fields().indexOf(nome)
    if i >= 0:
        espressione = (getattr(QgsFields, 'OriginExpression', None),
                       getattr(getattr(Qgis, 'FieldOrigin', None), 'Expression', None))
        if lay.fields().fieldOrigin(i) not in espressione:
            return -1          # esiste gia' un campo vero con questo nome: non lo tocchiamo
        lay.updateExpressionField(i, espr)
    else:
        lay.addExpressionField(espr, QgsField(nome, QVariant.Double, 'double', 20, 2))
        i = lay.fields().indexOf(nome)
    lay.setFieldAlias(i, alias)
    cfg = _config_modulo(lay)
    cfg.setReadOnly(i, True)
    lay.setEditFormConfig(cfg)
    return i


def totale_elemento(lay, rel):
    """Sul layer degli elementi: somma degli importi delle lavorazioni di ogni elemento."""
    espr = "round(coalesce(relation_aggregate('%s', 'sum', %s), 0), 2)" % (rel.id(), ESPR_IMPORTO)
    return _campo_virtuale(lay, CAMPO_TOTALE, espr, ALIAS_TOTALE)


def _tipo_contenitore(c, riquadro):
    """Riquadro (group box) o scheda, con l'API della versione di QGIS in uso."""
    try:
        c.setType(Qgis.AttributeEditorContainerType.GroupBox if riquadro
                  else Qgis.AttributeEditorContainerType.Tab)
    except AttributeError:
        c.setIsGroupBox(riquadro)


def _modulo_contabilita(con, colonne_extra, con_super):
    from qgis.core import (QgsEditFormConfig, QgsAttributeEditorContainer, QgsAttributeEditorField)
    f_ = con.fields()
    for n_, a in ALIAS.items():
        if f_.indexOf(n_) >= 0:
            con.setFieldAlias(f_.indexOf(n_), a)
    cfg = con.editFormConfig()
    for n_ in ('Descrizione', 'Um', 'Prezzo', 'Importo'):
        if f_.indexOf(n_) >= 0:
            cfg.setReadOnly(f_.indexOf(n_), True)       # dal prezziario, o calcolato
    try:
        cfg.setLayout(Qgis.AttributeFormLayout.DragAndDrop)
    except (AttributeError, NameError):
        cfg.setLayout(QgsEditFormConfig.TabLayout)
    radice = cfg.invisibleRootContainer()
    radice.clear()

    def riquadro(titolo, campi):
        c = QgsAttributeEditorContainer(titolo, radice)
        _tipo_contenitore(c, True)
        c.setColumnCount(1)
        for n_ in campi:
            i = f_.indexOf(n_)
            if i >= 0:
                c.addChildElement(QgsAttributeEditorField(n_, i, c))
        radice.addChildElement(c)

    riquadro('Voce', ['id_tariffa', 'Descrizione', 'Um', 'Prezzo'])
    riquadro('Misure', ['Parti_uguali', 'Lunghezza', 'Larghezza', 'H_peso', 'Quantita', 'Importo'])
    altri = ['Data_misura', 'Note'] + (['Super_categoria'] if con_super else []) + list(colonne_extra)
    riquadro('Data e note', altri)
    con.setEditFormConfig(cfg)


def _nostro(el):
    """Elementi del modulo messi da ComputoXPWE (anche da versioni precedenti)."""
    from qgis.core import (QgsAttributeEditorRelation, QgsAttributeEditorContainer,
                           QgsAttributeEditorField)
    if isinstance(el, QgsAttributeEditorRelation):
        rid = el.relation().id() if el.relation() is not None else ''
        return rid.startswith('xpwe_contabilita_') or el.name().startswith('xpwe_contabilita_')
    if isinstance(el, QgsAttributeEditorField):
        return el.name() == CAMPO_TOTALE
    if isinstance(el, QgsAttributeEditorContainer):
        # una scheda 'Contabilita'' e' del plugin solo se contiene SOLO elementi del plugin:
        # se ci hai messo dei tuoi campi (es. una foto) resta, e si tolgono solo i nostri
        if el.name() in ('Contabilità', 'Contabilita'):
            return all(_nostro(c) for c in el.children())
        return False
    return el.name() == NOME_TOTALE


def _proprieta(a, b):
    """Copia sulla copia b le impostazioni che clone() di QGIS non porta con se'."""
    from qgis.core import QgsAttributeEditorContainer
    for leggi, scrivi in (('showLabel', 'setShowLabel'), ('labelStyle', 'setLabelStyle'),
                          ('horizontalStretch', 'setHorizontalStretch'),
                          ('verticalStretch', 'setVerticalStretch')):
        if hasattr(a, leggi) and hasattr(b, scrivi):
            try:
                getattr(b, scrivi)(getattr(a, leggi)())
            except (TypeError, AttributeError, ValueError):
                pass   # impostazione non disponibile in questa versione di QGIS
    if isinstance(a, QgsAttributeEditorContainer) and isinstance(b, QgsAttributeEditorContainer):
        for ca, cb in zip(a.children(), b.children()):
            _proprieta(ca, cb)


def _contiene_nostri(cont):
    from qgis.core import QgsAttributeEditorContainer
    return any(_nostro(c) or (isinstance(c, QgsAttributeEditorContainer) and _contiene_nostri(c))
               for c in cont.children())


def _ripulisci(cont):
    """Toglie dal modulo le sezioni di contabilita' gia' presenti, per non averne due.
    Tocca solo i contenitori dove ci sono elementi del plugin; il resto del modulo resta com'e'."""
    from qgis.core import QgsAttributeEditorContainer
    if not _contiene_nostri(cont):
        return
    for ch in cont.children():
        if isinstance(ch, QgsAttributeEditorContainer) and not _nostro(ch):
            _ripulisci(ch)
    tenuti = []
    for ch in cont.children():
        if not _nostro(ch):
            copia = ch.clone(cont)
            _proprieta(ch, copia)
            tenuti.append(copia)
    if len(tenuti) == len(cont.children()):
        return
    cont.clear()
    for ch in tenuti:
        cont.addChildElement(ch)


def _espr_totale(rel):
    return ("format_number(coalesce(relation_aggregate('" + rel.id() + "', 'sum', "
            + ESPR_IMPORTO + "), 0), 2)")


def _elemento_totale(rel, radice):
    """Riga di testo, non modificabile, in basso a destra nel modulo dell'elemento."""
    try:        # QGIS 3.30 e successivi: elemento "Testo", con espressioni [% %]
        from qgis.core import QgsAttributeEditorTextElement
        el = QgsAttributeEditorTextElement(NOME_TOTALE, radice)
        el.setText('<p align="right">Totale lavorazioni di questo elemento:&nbsp; '
                   '<b>[% ' + _espr_totale(rel) + ' %] &euro;</b></p>')
    except ImportError:   # versioni precedenti: elemento HTML
        from qgis.core import QgsAttributeEditorHtmlElement
        el = QgsAttributeEditorHtmlElement(NOME_TOTALE, radice)
        el.setHtmlCode('<div style="text-align:right;font-family:sans-serif;font-size:10pt">'
                       'Totale lavorazioni di questo elemento:&nbsp; <b><script>document.write('
                       'expression.evaluate("' + _espr_totale(rel).replace('"', '\\"')
                       + '"));</script> &euro;</b></div>')
    el.setShowLabel(False)
    return el


def _sezione_contabilita(lay, rel):
    """Nel modulo dell'elemento: una sola scheda 'Contabilita'' con le lavorazioni e, in basso a
    destra, il totale in euro di tutte le lavorazioni dell'elemento (testo non modificabile).
    Se il modulo e' quello automatico di QGIS, diventa un modulo a schede con gli stessi campi."""
    from qgis.core import (QgsEditFormConfig, QgsAttributeEditorRelation,
                           QgsAttributeEditorContainer, QgsAttributeEditorField)
    cfg = _config_modulo(lay)
    try:
        dd_val = Qgis.AttributeFormLayout.DragAndDrop
    except (AttributeError, NameError):
        dd_val = QgsEditFormConfig.TabLayout
    radice = cfg.invisibleRootContainer()
    if cfg.layout() != dd_val or not radice.children():
        radice.clear()
        dati = QgsAttributeEditorContainer('Dati', radice)
        _tipo_contenitore(dati, False)
        for i, f in enumerate(lay.fields()):
            if f.name() != CAMPO_TOTALE:
                dati.addChildElement(QgsAttributeEditorField(f.name(), i, dati))
        radice.addChildElement(dati)
        cfg.setLayout(dd_val)
    _ripulisci(radice)
    c = QgsAttributeEditorContainer('Contabilità', radice)
    _tipo_contenitore(c, False)
    r = QgsAttributeEditorRelation(rel, c)
    r.setLabel('Lavorazioni eseguite')
    c.addChildElement(r)
    c.addChildElement(_elemento_totale(rel, c))      # sotto l'elenco, in basso a destra
    radice.addChildElement(c)
    _funzione_modulo(cfg)
    lay.setEditFormConfig(cfg)


FUNZIONE_MODULO = 'computoxpwe_modulo.inizializza'      # registrata dal plugin all'avvio
FUNZIONI_VECCHIE = ('computoxpwe.ui.modulo.inizializza',)


def _funzione_modulo(cfg):
    """In QGIS il totale si aggiorna subito quando salvi o cambi una lavorazione (funzione Python
    del plugin). Si imposta solo se il modulo non ha gia' una sua funzione: quella resta.
    QField e Mergin Maps non usano Python: li' il totale si aggiorna riaprendo l'elemento."""
    try:
        env = Qgis.AttributeFormPythonInitCodeSource.Environment
        nessuna = Qgis.AttributeFormPythonInitCodeSource.NoSource
    except AttributeError:
        from qgis.core import QgsEditFormConfig
        env, nessuna = QgsEditFormConfig.CodeSourceEnvironment, QgsEditFormConfig.CodeSourceNone
    if cfg.initCodeSource() == nessuna or cfg.initFunction() in (FUNZIONE_MODULO,) + FUNZIONI_VECCHIE:
        cfg.setInitFunction(FUNZIONE_MODULO)
        cfg.setInitCodeSource(env)


def prepara_contabilita(gpkg, elenco, strati, colonne_extra=None, super_categorie=None,
                        gruppo=None, misura_da_mappa=True, log=print):
    """
    gpkg            GeoPackage in cui creare PREZZIARIO e CONTABILITA
    elenco          layer 'Elenco prezzi' importato dal computo
    strati          uno o piu' layer da contabilizzare, ognuno come dizionario:
                      {'layer': QgsVectorLayer, 'chiave': 'UUID',
                       'campi': [campi da vedere in CONTABILITA],
                       'raggruppa': campo usato come Super Categoria nel computo, oppure None}
                    Tutti i layer finiscono nella STESSA tabella CONTABILITA: l'UUID e' unico,
                    quindi ogni riga sa sempre a quale elemento (e a quale layer) appartiene.
    colonne_extra   colonne di testo in piu' (es. ['Matricola', 'N_Modulo'])
    super_categorie Super Categorie del computo (usate se nessun layer indica 'raggruppa')
    misura_da_mappa propone la lunghezza (linee) o la superficie (poligoni) per le voci a misura
    """
    prog = QgsProject.instance()
    colonne_extra = [c.strip() for c in (colonne_extra or []) if c.strip()]
    if not strati:
        raise RuntimeError('Scegli almeno un layer da contabilizzare.')
    nomi_visti = set()
    for st in strati:
        lay = st['layer']
        if lay is None:
            raise RuntimeError('Uno dei layer da contabilizzare non è valido.')
        if lay.id() in nomi_visti:
            raise RuntimeError('Il layer "%s" è indicato due volte.' % lay.name())
        nomi_visti.add(lay.id())
        st['chiave'] = st.get('chiave') or 'UUID'
        st['prefisso'] = '%s_' % lay.name().replace(' ', '_')
        if not st.get('campi'):
            # almeno un campo per riconoscere l'elemento
            altri = [f.name() for f in lay.fields() if f.name().lower() not in ('fid', st['chiave'].lower())]
            st['campi'] = campi_proposti(lay) or altri[:1]
    usa_super_computo = not any(st.get('raggruppa') for st in strati)

    # 1. UUID in ogni layer
    for st in strati:
        n = aggiungi_uuid(st['layer'], st['chiave'])
        log('Campo %s del layer "%s": %s.' % (st['chiave'], st['layer'].name(),
            ('compilato su %d elementi, automatico per i nuovi' % n) if n else 'già presente'))

    # 2. PREZZIARIO snello, dal computo
    righe_p = []
    for f in elenco.getFeatures():
        righe_p.append([f['codice'], f['descrizione'], f['um'], f['prezzo']])
    righe_p.sort(key=lambda r: str(r[0]))
    _scrivi_tabella(gpkg, 'prezziario', [('Tariffa', S), ('Descrizione', S), ('Um', S), ('Prezzo', D)],
                    righe_p)

    # 3. CONTABILITA vuota
    campi = list(CAMPI_BASE)
    if usa_super_computo:
        campi.append(('Super_categoria', S))
    campi += [(c, S) for c in colonne_extra]
    _scrivi_tabella(gpkg, 'contabilita', campi, [])

    def carica(tab, nome):
        lay = QgsVectorLayer('%s|layername=%s' % (gpkg, tab), nome, 'ogr')
        if not lay.isValid():
            raise RuntimeError('Impossibile aprire la tabella %s' % tab)
        prog.addMapLayer(lay, False)
        (gruppo or prog.layerTreeRoot()).insertLayer(0, lay)
        return lay

    prez = carica('prezziario', 'PREZZIARIO')
    con = carica('contabilita', 'CONTABILITA')
    f_ = con.fields()

    # 4. Modulo: voce di tariffa dal menu, descrizione / u.m. / prezzo automatici, data di oggi
    i_tar = f_.indexOf('id_tariffa')
    con.setEditorWidgetSetup(i_tar, QgsEditorWidgetSetup('ValueRelation', {
        'Layer': prez.id(), 'LayerName': prez.name(), 'Key': 'fid', 'Value': 'Tariffa',
        'Description': DESCRIZIONE_MENU, 'AllowNull': False, 'OrderByValue': True,
        'UseCompleter': False, 'AllowMulti': False}))
    con.setFieldConstraint(i_tar, QgsFieldConstraints.ConstraintNotNull)
    for n_, col in (('Descrizione', 'Descrizione'), ('Um', 'Um'), ('Prezzo', 'Prezzo')):
        con.setDefaultValueDefinition(f_.indexOf(n_), QgsDefaultValue(
            "attribute(get_feature('%s', 'fid', \"id_tariffa\"), '%s')" % (prez.id(), col), True))
    con.setEditorWidgetSetup(f_.indexOf('Descrizione'), QgsEditorWidgetSetup(
        'TextEdit', {'IsMultiline': True, 'UseHtml': False}))      # descrizione estesa, intera
    i_data = f_.indexOf('Data_misura')
    con.setDefaultValueDefinition(i_data, QgsDefaultValue('now()', False))
    con.setEditorWidgetSetup(i_data, QgsEditorWidgetSetup('DateTime', {
        'field_format': 'yyyy-MM-dd', 'display_format': 'dd/MM/yyyy', 'calendar_popup': True,
        'allow_null': True}))
    con.setFieldAlias(f_.indexOf('H_peso'), 'H/peso')
    if misura_da_mappa:
        misura = _misura_geometrica(strati)
        if misura:
            # solo per le voci a misura (m, m², m³): per pezzi e kg la lunghezza resta vuota.
            # Se la lunghezza e' gia' scritta (anche corretta a mano) non viene toccata.
            um = ("lower(replace(coalesce(attribute(get_feature('%s', 'fid', \"id_tariffa\"), 'Um'), ''),"
                  " ' ', ''))" % prez.id())
            espr = ("coalesce(\"Lunghezza\", if(regexp_match(%s, '^(m|ml|mq|m2|m²|mc|m3|m³)\\.?$'), "
                    "%s, NULL))" % (um, misura))
            con.setDefaultValueDefinition(f_.indexOf('Lunghezza'), QgsDefaultValue(espr, True))
            log('Misura dalla mappa attiva: per le voci in m, m² e m³ la lunghezza (linee) o la '
                'superficie (poligoni) dell\'elemento viene proposta da sola.')
    # Quantita': se ci sono dimensioni (anche solo le parti uguali) e' il loro prodotto,
    # arrotondato come nei programmi di computo; se non ci sono, resta quella scritta a mano.
    con.setDefaultValueDefinition(f_.indexOf('Quantita'), QgsDefaultValue(ESPR_QUANTITA, True))
    if usa_super_computo and super_categorie:
        con.setEditorWidgetSetup(f_.indexOf('Super_categoria'), QgsEditorWidgetSetup('ValueMap', {
            'map': [{s: s} for s in super_categorie]}))

    # 5. Una relazione per ogni layer: dal modulo dell'elemento si aggiungono le sue lavorazioni
    for k, st in enumerate(strati):
        lay = st['layer']
        rel = QgsRelation()
        rel.setId('xpwe_contabilita_%s' % lay.id()[:24])
        rel.setName('Contabilità')
        rel.setReferencingLayer(con.id())
        rel.setReferencedLayer(lay.id())
        rel.addFieldPair('uuid_esec', st['chiave'])
        if not rel.isValid():
            raise RuntimeError('Relazione non valida con "%s": %s' % (lay.name(), rel.validationError()))
        prog.relationManager().addRelation(rel)
        st['relazione'] = rel
    if len(strati) == 1:
        con.setEditorWidgetSetup(f_.indexOf('uuid_esec'), QgsEditorWidgetSetup('RelationReference', {
            'Relation': strati[0]['relazione'].id(), 'AllowNULL': False, 'ShowForm': False,
            'MapIdentification': True, 'ReadOnly': False, 'ShowOpenFormButton': True}))
    else:
        con.setFieldAlias(f_.indexOf('uuid_esec'), 'Elemento (UUID)')

    # 5b. Modulo della CONTABILITA: tre riquadri nell'ordine in cui si lavora; nascosti fid,
    #     uuid_esec (il collegamento si fa dal modulo dell'elemento) e i campi del join.
    # importo di ogni riga e, su ogni elemento, il totale delle sue lavorazioni (campi calcolati)
    _campo_virtuale(con, 'Importo', ESPR_IMPORTO, ALIAS['Importo'])
    _modulo_contabilita(con, colonne_extra, usa_super_computo)
    # e nel modulo di ogni elemento la sezione "Contabilita'", anche se il modulo e' personalizzato
    for st in strati:
        if totale_elemento(st['layer'], st['relazione']) >= 0:
            log('Layer "%s": aggiunto il campo calcolato "%s" con il totale delle lavorazioni '
                'di ogni elemento.' % (st['layer'].name(), ALIAS_TOTALE))
        _sezione_contabilita(st['layer'], st['relazione'])

    # 6. Join con POCHI campi di ogni layer. Attenzione: QGIS vuole i campi nello stesso ordine
    #    del layer, altrimenti mette i valori nelle colonne sbagliate.
    for st in strati:
        lay = st['layer']
        scelti = set(st['campi'])
        if st.get('raggruppa'):
            scelti.add(st['raggruppa'])
        ordinati = [f.name() for f in lay.fields() if f.name() in scelti]
        st['ordinati'] = ordinati
        if not ordinati:
            continue
        j = QgsVectorLayerJoinInfo()
        j.setJoinLayer(lay)
        j.setJoinFieldName(st['chiave'])
        j.setTargetFieldName('uuid_esec')
        j.setUsingMemoryCache(True)
        j.setPrefix(st['prefisso'])
        j.setJoinFieldNamesSubset(ordinati)
        con.addJoin(j)

    # 7. Profili pronti: esportazione e visualizzatore
    etichette = [e for e in (_etichetta_strato(st) for st in strati) if e]
    nome_el = etichette[0] if len(etichette) == 1 else (
        'coalesce(%s)' % ', '.join(etichette) if etichette else None)
    testo = (nome_el + " || coalesce(' - ' || \"Note\", '')") if nome_el else "coalesce(\"Note\", '')"
    gruppi = ['"%s%s"' % (st['prefisso'], st['raggruppa']) for st in strati if st.get('raggruppa')]
    if usa_super_computo:
        g1 = '"Super_categoria"'
    else:
        g1 = gruppi[0] if len(gruppi) == 1 else 'coalesce(%s)' % ', '.join(gruppi)
    nomi = ', '.join(st['layer'].name() for st in strati)
    esporta = {
        'layer': con.name(), 'selezionati': False, 'modo_voci': 'semplice', 'regole': '',
        'usa_dim': True, 'unisci': True, 'modo_prezzi': 'campi', 'prezzario': '',
        'campi_prezzario': {}, 'usa_dal': False, 'usa_al': False, 'data_nel_testo': False,
        'data_in_misura': True, 'oggetto': 'Contabilità – %s' % nomi, 'apri': True,
        'filtro': '', 'codice': 'represent_value("id_tariffa")', 'quantita': '"Quantita"',
        'pu': '"Parti_uguali"', 'lung': '"Lunghezza"', 'larg': '"Larghezza"', 'hpeso': '"H_peso"',
        'g1': g1, 'g2': '', 'g3': '', 'testo': testo, 'ordine': '',
        'descr': '"Descrizione"', 'um': '"Um"', 'prezzo': '"Prezzo"', 'data': '"Data_misura"'}
    testo_prof, _ = (leggi_impostazione('profili', '{}'), True)
    try:
        profili = json.loads(testo_prof) if testo_prof else {}
    except ValueError:
        profili = {}
    nome_prof = 'Contabilità – %s' % nomi
    profili[nome_prof] = esporta
    prog.writeEntry(CHIAVE, 'profili', json.dumps(profili, ensure_ascii=False))
    prog.writeEntry(CHIAVE, 'ultimo', json.dumps(esporta, ensure_ascii=False))
    qta = ('CASE WHEN "Parti_uguali" IS NULL AND "Lunghezza" IS NULL AND "Larghezza" IS NULL AND '
           '"H_peso" IS NULL THEN "Quantita" ELSE coalesce("Parti_uguali", 1) * coalesce("Lunghezza", 1)'
           ' * coalesce("Larghezza", 1) * coalesce("H_peso", 1) END')
    primo = strati[0]
    if usa_super_computo:
        liv = ['M|Super_categoria', 'layer' if len(strati) > 1 else '', '']
    elif len(strati) > 1:
        liv = ['E|' + (primo.get('raggruppa') or gruppi_nome(strati)), 'layer', '']
    else:
        liv = ['E|' + primo['raggruppa'], '', '']
    vis = {'misure': con.name(), 'elementi': primo['layer'].name(), 'collegato': True,
           'chiave_m': 'uuid_esec', 'chiave_e': primo['chiave'],
           'altri_elementi': [st['layer'].name() for st in strati[1:]],
           'livelli': liv, 'singole': True, 'usa_dal': False, 'usa_al': False,
           'codice': 'represent_value("id_tariffa")', 'quantita': qta, 'prezzo': '"Prezzo"',
           'descr': '"Descrizione"', 'um': '"Um"', 'data': '"Data_misura"',
           'etichetta': _etichetta_strato(primo, False) or primo['layer'].displayExpression() or '$id',
           'filtro_m': '', 'filtro_e': ''}
    prog.writeEntry(CHIAVE, 'visualizzatore', json.dumps(vis, ensure_ascii=False))
    log('Creati PREZZIARIO (%d voci) e una sola CONTABILITA, collegata a: %s.' % (len(righe_p), nomi))
    for st in strati:
        if st['ordinati']:
            log('  %s: in CONTABILITA vedi %s.' % (st['layer'].name(), ', '.join(st['ordinati'])))
    log('Profilo di esportazione pronto: "%s". Visualizzatore già impostato.' % nome_prof)
    return con, prez


def gruppi_nome(strati):
    for st in strati:
        if st.get('raggruppa'):
            return st['raggruppa']
    return ''

# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Funzione del modulo dell'elemento: aggiorna subito la scritta 'Totale lavorazioni di questo
elemento' quando una lavorazione viene aggiunta, cambiata, tolta o salvata.
QGIS la chiama da solo all'apertura del modulo (impostata dal plugin in 'Prepara la contabilita'')."""
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer, QObject
from qgis.PyQt.QtWidgets import QLabel, QApplication
from qgis.gui import QgsAttributeForm
from qgis.core import QgsProject, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils

TESTO = 'Totale lavorazioni di questo elemento'
SEGNALI = ('afterCommitChanges', 'featureAdded', 'featureDeleted', 'attributeValueChanged',
           'afterRollBack')


def _relazioni(layer):
    return [r for r in QgsProject.instance().relationManager().referencedRelations(layer)
            if r.id().startswith('xpwe_contabilita_')]


def _importo_totale(layer, feature, rel):
    from .prepara import _espr_totale
    ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    ctx.setFeature(feature)
    return QgsExpression(_espr_totale(rel)).evaluate(ctx)


def inizializza(dialog, layer, feature):
    try:
        rels = _relazioni(layer)
        if not rels:
            return
        rel = rels[0]
        figlio = rel.referencingLayer()
        if figlio is None:
            return
        timer = QTimer(dialog)
        timer.setSingleShot(True)
        timer.setInterval(150)

        def aggiorna():
            try:
                etichette = [l_ for l_ in dialog.findChildren(QLabel) if TESTO in l_.text()]
                if not etichette:
                    return
                f = dialog.feature() if hasattr(dialog, 'feature') else feature
                valore = _importo_totale(layer, f, rel)
                for et in etichette:
                    t = et.text()
                    i = t.find('<b>')
                    j = t.find('</b>', i)
                    if i >= 0 and j > i and valore is not None:
                        et.setText(t[:i + 3] + '%s &euro;' % valore + t[j:])
            except RuntimeError:      # finestra gia' chiusa
                pass

        timer.timeout.connect(aggiorna)

        def avvia(*_):         # i segnali passano argomenti (id, ecc.): non vanno al timer
            try:
                timer.start()
            except RuntimeError:
                pass
        collegati = []
        for nome in SEGNALI:
            sig = getattr(figlio, nome, None)
            if sig is not None:
                sig.connect(avvia)
                collegati.append(sig)

        def scollega(*_):
            for sig in collegati:
                try:
                    sig.disconnect(avvia)
                except (TypeError, RuntimeError):
                    pass
        dialog.destroyed.connect(scollega)
        timer.start()
    except Exception as err:      # il modulo deve aprirsi comunque
        from qgis.core import QgsMessageLog
        from ..algoritmi.compat import AVVISO
        QgsMessageLog.logMessage('Totale lavorazioni non aggiornabile: %s' % err,
                                 'ComputoXPWE', AVVISO)


# ---------------------------------------------------------------------------------------------
# Senza codice nel progetto: il plugin ascolta le tabelle di contabilita' e, quando una lavorazione
# viene salvata, aggiunta, cambiata o tolta, aggiorna le scritte del totale nelle finestre aperte.
# Cosi' QGIS non chiede di abilitare le macro.
NOMI_FUNZIONE = ('computoxpwe_modulo.inizializza', 'computoxpwe.ui.modulo.inizializza')


def _figli_sicuri(w):
    try:
        return w.findChildren(QLabel)
    except (TypeError, RuntimeError):
        return []


def _form_di(etichetta):
    """Il modulo (QgsAttributeForm) che contiene la scritta, o None."""
    w = etichetta
    for _ in range(60):
        try:
            w = w.parentWidget()
            if w is None:
                return None
            if w.metaObject().className() == 'QgsAttributeForm':
                return sip.cast(w, QgsAttributeForm)
        except (TypeError, RuntimeError):
            return None
    return None


class AggiornaTotali(QObject):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._collegati = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.aggiorna)

    def _avvia(self, *_):
        self._timer.start()

    def collega(self, *_):
        """Ascolta tutte le tabelle di contabilita' preparate dal plugin nel progetto aperto."""
        self.scollega()
        for rel in QgsProject.instance().relationManager().relations().values():
            if not rel.id().startswith('xpwe_contabilita_'):
                continue
            figlio = rel.referencingLayer()
            if figlio is None or figlio.id() in self._collegati:
                continue
            segnali = []
            for nome in SEGNALI:
                sig = getattr(figlio, nome, None)
                if sig is not None:
                    sig.connect(self._avvia)
                    segnali.append(sig)
            self._collegati[figlio.id()] = segnali

    def scollega(self):
        for segnali in self._collegati.values():
            for sig in segnali:
                try:
                    sig.disconnect(self._avvia)
                except (TypeError, RuntimeError):
                    pass
        self._collegati = {}

    def aggiorna(self):
        try:
            finestre = QApplication.topLevelWidgets()
        except (TypeError, RuntimeError):
            return
        for fin in finestre:
            for et in _figli_sicuri(fin):
                try:
                    testo = et.text()
                except (TypeError, RuntimeError):
                    continue
                if TESTO not in testo:
                    continue
                form = _form_di(et)
                if form is None:
                    continue
                try:
                    lay = form.layer()
                    rels = _relazioni(lay) if lay is not None else []
                    if not rels:
                        continue
                    valore = _importo_totale(lay, form.feature(), rels[0])
                    i = testo.find('<b>')
                    j = testo.find('</b>', i)
                    if i >= 0 and j > i and valore is not None:
                        et.setText(testo[:i + 3] + '%s &euro;' % valore + testo[j:])
                except (TypeError, RuntimeError):
                    continue


def _e_nostra(cfg):
    """Funzione messa dalle versioni 0.16 - 1.0.3. Dopo un salvataggio QGIS la riscrive come
    codice 'from computoxpwe_modulo import inizializza' + funzione 'inizializza'."""
    f = cfg.initFunction() or ''
    codice = cfg.initCode() or ''
    return f in NOMI_FUNZIONE or (f == 'inizializza' and 'computoxpwe' in codice)


def togli_funzione_dai_progetti(progetto=None):
    """Toglie dai moduli dei layer la funzione Python messa dalle versioni precedenti (era quella
    che faceva comparire la domanda sulle macro). Il resto del modulo non cambia."""
    from .prepara import _config_modulo
    from ..algoritmi import compat as C
    from qgis.core import QgsVectorLayer
    progetto = progetto or QgsProject.instance()
    tolti = 0
    for lay in progetto.mapLayers().values():
        if not isinstance(lay, QgsVectorLayer) or not _e_nostra(lay.editFormConfig()):
            continue
        cfg = _config_modulo(lay)
        cfg.setInitFunction('')
        cfg.setInitCode('')
        cfg.setInitCodeSource(C.CODICE_NESSUNO)
        lay.setEditFormConfig(cfg)
        tolti += 1
    return tolti

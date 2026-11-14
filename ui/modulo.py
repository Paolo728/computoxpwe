# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Funzione del modulo dell'elemento: aggiorna subito la scritta 'Totale lavorazioni di questo
elemento' quando una lavorazione viene aggiunta, cambiata, tolta o salvata.
QGIS la chiama da solo all'apertura del modulo (impostata dal plugin in 'Prepara la contabilita'')."""
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QLabel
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
        from qgis.core import QgsMessageLog, Qgis
        QgsMessageLog.logMessage('Totale lavorazioni non aggiornabile: %s' % err,
                                 'ComputoXPWE', Qgis.Warning)

# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
import os

from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QIcon, QDesktopServices
try:                                  # Qt6 (QGIS 4): QAction sta in QtGui
    from qgis.PyQt.QtGui import QAction
except ImportError:                   # Qt5 (QGIS 3)
    from qgis.PyQt.QtWidgets import QAction
from qgis.core import QgsApplication

from .provider import ComputoXPWEProvider

CARTELLA = os.path.dirname(__file__)
MENU = '&ComputoXPWE'


def registra_funzione_modulo():
    """QGIS cerca la funzione del modulo (che aggiorna il totale delle lavorazioni) tra i nomi
    della console Python, senza importarla: qui la si rende disponibile, all'avvio del plugin."""
    try:
        import __main__
        from .ui import modulo
        __main__.computoxpwe_modulo = modulo
        import sys
        sys.modules['computoxpwe_modulo'] = modulo   # 'from computoxpwe_modulo import ...'
        # contabilita' preparate con la 0.16, che usavano il nome lungo
        if not hasattr(__main__, 'computoxpwe'):
            import importlib
            __main__.computoxpwe = importlib.import_module(__name__.split('.')[0])
    except Exception as err:
        from qgis.core import QgsMessageLog
        from .algoritmi.compat import AVVISO
        QgsMessageLog.logMessage('Funzione del modulo non registrata: %s' % err,
                                 'ComputoXPWE', AVVISO)


class ComputoXPWEPlugin:

    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.azioni = []
        self.toolbar = None

    # -------------------------------------------------------------
    def initProcessing(self):
        self.provider = ComputoXPWEProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        self.initProcessing()
        registra_funzione_modulo()
        # totale delle lavorazioni aggiornato subito nei moduli, senza codice nel progetto
        from .ui.modulo import AggiornaTotali, togli_funzione_dai_progetti
        from qgis.core import QgsProject
        self.totali = AggiornaTotali()
        self._pulisci = togli_funzione_dai_progetti
        QgsProject.instance().readProject.connect(self._progetto_aperto)
        QgsProject.instance().removeAll.connect(self._chiudi_finestre)
        QgsProject.instance().relationManager().changed.connect(self.totali.collega)
        self._progetto_aperto()
        icona = QIcon(os.path.join(CARTELLA, 'icon.svg'))
        self.toolbar = self.iface.addToolBar('ComputoXPWE')
        self.toolbar.setObjectName('ComputoXPWEToolbar')

        def azione(testo, funzione, in_toolbar=True, icon=icona):
            a = QAction(icon, testo, self.iface.mainWindow())
            a.triggered.connect(funzione)
            self.iface.addPluginToMenu(MENU, a)
            if in_toolbar:
                self.toolbar.addAction(a)
            self.azioni.append(a)
            return a

        azione('Esporta computo (XPWE)...', self.esporta,
               icon=QIcon(os.path.join(CARTELLA, 'icon_esporta.svg')))
        azione('Importa computo (XPWE)...', self.importa,
               icon=QIcon(os.path.join(CARTELLA, 'icon_importa.svg')))
        azione('Visualizzatore contabilità...', self.visualizza,
               icon=QIcon(os.path.join(CARTELLA, 'icon_visualizza.svg')))
        azione('Confronto progetto / contabilità...', self.confronta,
               icon=QIcon(os.path.join(CARTELLA, 'icon_confronto.svg')))
        azione('Apri la cartella degli esempi', self.esempi, in_toolbar=False,
               icon=QgsApplication.getThemeIcon('/mActionFileOpen.svg'))
        azione('Guida', self.guida, in_toolbar=False,
               icon=QgsApplication.getThemeIcon('/mActionHelpContents.svg'))

    def unload(self):
        self._chiudi_finestre()
        for a in self.azioni:
            self.iface.removePluginMenu(MENU, a)
        self.azioni = []
        if self.toolbar is not None:
            self.toolbar.deleteLater()
            self.toolbar = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        from qgis.core import QgsProject
        for sig, slot in ((QgsProject.instance().readProject, self._progetto_aperto),
                          (QgsProject.instance().removeAll, self._chiudi_finestre),
                          (QgsProject.instance().relationManager().changed,
                           getattr(getattr(self, 'totali', None), 'collega', None))):
            try:
                if slot is not None:
                    sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        if getattr(self, 'totali', None) is not None:
            self.totali.scollega()
            self.totali = None

    def _progetto_aperto(self, *_):
        """Progetti preparati con le versioni 0.16 - 1.0.2: toglie la funzione Python dai moduli,
        cosi' QGIS non chiede piu' di abilitare le macro."""
        try:
            self._pulisci()
            self.totali.collega()
        except Exception as err:
            from qgis.core import QgsMessageLog
            from .algoritmi.compat import AVVISO
            QgsMessageLog.logMessage('Pulizia dei moduli non riuscita: %s' % err, 'ComputoXPWE', AVVISO)

    # ------------------------------------------------------------- finestre
    FINESTRE = ('dlg_esporta', 'dlg_importa', 'dlg_visualizza', 'dlg_confronto')

    def _viva(self, nome):
        """La finestra se esiste ancora, altrimenti None."""
        from qgis.PyQt import sip
        d = getattr(self, nome, None)
        if d is not None and sip.isdeleted(d):
            d = None
            setattr(self, nome, None)
        return d

    def _porta_avanti(self, nome):
        """Se la finestra e' gia' aperta la porta davanti invece di aprirne un'altra."""
        d = self._viva(nome)
        if d is not None and d.isVisible():
            d.raise_()
            d.activateWindow()
            return True
        if d is not None:                  # chiusa ma non ancora distrutta
            self._distruggi(d)
            setattr(self, nome, None)
        return False

    @staticmethod
    def _prepara(d):
        """Alla chiusura la finestra viene distrutta davvero: una finestra nascosta continuerebbe
        ad ascoltare i layer del progetto e potrebbe far chiudere QGIS di colpo all'uscita."""
        from qgis.PyQt.QtCore import Qt
        d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        d.finished.connect(d.deleteLater)
        return d

    @staticmethod
    def _distruggi(d):
        from qgis.PyQt.QtWidgets import QWidget
        try:
            for w in d.findChildren(QWidget):
                w.blockSignals(True)       # le caselle dei layer non avvisano piu' nessuno
            d.blockSignals(True)
            d.hide()
            d.deleteLater()
        except RuntimeError:
            pass

    def _chiudi_finestre(self, *_):
        """QGIS sta togliendo tutti i layer (chiusura o apertura di un altro progetto): le finestre
        del plugin si staccano e si chiudono prima, cosi' non reagiscono a layer che spariscono."""
        for nome in self.FINESTRE:
            d = self._viva(nome)
            if d is not None:
                self._distruggi(d)
            setattr(self, nome, None)

    # -------------------------------------------------------------
    def _apri_algoritmo(self, nome):
        import processing
        processing.execAlgorithmDialog('computoxpwe:%s' % nome, {})

    def esporta(self):
        from .ui.dialogo_esporta import DialogoEsporta
        if self._porta_avanti('dlg_esporta'):
            return
        self.dlg_esporta = self._prepara(DialogoEsporta(self.iface, self.iface.mainWindow()))
        self.dlg_esporta.show()

    def importa(self):
        from .ui.dialogo_importa import DialogoImporta
        if self._porta_avanti('dlg_importa'):
            return
        self.dlg_importa = self._prepara(DialogoImporta(self.iface, self.iface.mainWindow()))
        self.dlg_importa.show()

    def visualizza(self):
        from .ui.dialogo_visualizza import DialogoVisualizza
        if self._porta_avanti('dlg_visualizza'):
            return
        self.dlg_visualizza = self._prepara(DialogoVisualizza(self.iface, self.iface.mainWindow()))
        self.dlg_visualizza.show()

    def confronta(self):
        from .ui.dialogo_visualizza import DialogoVisualizza
        if self._porta_avanti('dlg_confronto'):
            return
        self.dlg_confronto = self._prepara(DialogoVisualizza(self.iface, self.iface.mainWindow(),
                                                             modo='confronto'))
        self.dlg_confronto.show()

    def esempi(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.join(CARTELLA, 'esempi')))

    def guida(self):
        from .ui.comune import apri_guida
        apri_guida()

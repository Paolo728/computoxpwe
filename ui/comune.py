# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Componenti grafici comuni: intestazione, stile, barra di avanzamento e registro."""
import os

from qgis.PyQt.QtCore import Qt, QCoreApplication, QUrl
from qgis.PyQt.QtGui import QIcon, QPixmap, QDesktopServices
from qgis.PyQt.QtWidgets import (QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
                                 QTextBrowser, QProgressBar)
from qgis.core import Qgis, QgsMapLayerProxyModel, QgsProcessingFeedback
from qgis.gui import QgsFileWidget

CARTELLA = os.path.dirname(os.path.dirname(__file__))
VERDE = '#5f7f1f'
VERDE_SCURO = '#3b5212'


CHIAVE_PROGETTO = 'ComputoXPWE'
CHIAVE_VECCHIA = 'XPWEforQGIS'      # nome precedente del plugin: le impostazioni restano valide


def leggi_impostazione(nome, predefinito=''):
    """Legge un'impostazione salvata nel progetto (anche se salvata con il vecchio nome)."""
    from qgis.core import QgsProject
    prog = QgsProject.instance()
    testo, _ = prog.readEntry(CHIAVE_PROGETTO, nome, '')
    if not testo:
        testo, _ = prog.readEntry(CHIAVE_VECCHIA, nome, '')
    return testo or predefinito


def icona(nome):
    return QIcon(os.path.join(CARTELLA, nome))


def apri_guida(ancora=''):
    url = QUrl.fromLocalFile(os.path.join(CARTELLA, 'guida.html'))
    if ancora:
        url.setFragment(ancora)
    QDesktopServices.openUrl(url)


def filtro_vettori():
    try:
        return Qgis.LayerFilter.VectorLayer
    except AttributeError:
        return QgsMapLayerProxyModel.VectorLayer


def modo_file(salva=True):
    try:
        m = QgsFileWidget.StorageMode
        return m.SaveFile if salva else m.GetFile
    except AttributeError:
        return QgsFileWidget.SaveFile if salva else QgsFileWidget.GetFile


STILE = """
QDialog#xpwe { background: palette(window); }
QFrame#testata { background: %(v)s; border: none; }
QLabel#titolo { color: white; font-size: 17pt; font-weight: 600; }
QLabel#sottotitolo { color: #e3edcf; font-size: 10pt; }
QLabel#firma { color: #d4e3b8; font-size: 8.5pt; font-style: italic; }
QListWidget#passi { border: none; background: palette(base); font-size: 10.5pt;
                    outline: 0; padding-top: 6px; }
QListWidget#passi::item { padding: 9px 12px; border-left: 4px solid transparent; }
QListWidget#passi::item:selected { background: rgba(95,127,31,0.16); color: palette(text);
                                   border-left: 4px solid %(v)s; font-weight: 600; }
QLabel.titolo_pagina, QLabel#titolo_pagina { font-size: 14pt; font-weight: 600; color: %(vs)s; }
QLabel#spiega { color: palette(mid); }
QLabel.spiega { color: gray; }
QGroupBox { font-weight: 600; border: 1px solid rgba(95,127,31,0.35); border-radius: 6px;
            margin-top: 14px; padding: 12px 10px 8px 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; color: %(vs)s; }
QPushButton#esegui { background: %(v)s; color: white; font-weight: 600; padding: 7px 22px;
                     border-radius: 5px; border: none; }
QPushButton#esegui:hover { background: %(vs)s; }
QPushButton#esegui:disabled { background: #9aa58a; }
QProgressBar { border: 1px solid rgba(95,127,31,0.5); border-radius: 4px; text-align: center;
               height: 16px; }
QProgressBar::chunk { background: %(v)s; border-radius: 3px; }
""" % {'v': VERDE, 'vs': VERDE_SCURO}


PROFILO_AUTORE = 'https://www.linkedin.com/in/paolo-murru/'


def testata(nome_icona, titolo, sottotitolo):
    f = QFrame()
    f.setObjectName('testata')
    f.setFixedHeight(78)
    h = QHBoxLayout(f)
    h.setContentsMargins(18, 10, 18, 10)
    ico = QLabel()
    ico.setPixmap(icona(nome_icona).pixmap(52, 52))
    h.addWidget(ico)
    v = QVBoxLayout()
    v.setSpacing(0)
    t = QLabel(titolo)
    t.setObjectName('titolo')
    s = QLabel(sottotitolo)
    s.setObjectName('sottotitolo')
    v.addWidget(t)
    v.addWidget(s)
    h.addLayout(v, 1)
    firma = QLabel('<a href="%s" style="color:#d4e3b8; text-decoration:none;">by Paolo Murru</a>'
                   % PROFILO_AUTORE)
    firma.setObjectName('firma')
    firma.setOpenExternalLinks(True)
    firma.setTextInteractionFlags(Qt.TextBrowserInteraction)
    firma.setCursor(Qt.PointingHandCursor)
    firma.setToolTip('Paolo Murru su LinkedIn')
    firma.setAlignment(Qt.AlignRight | Qt.AlignTop)
    firma.setMinimumWidth(110)
    t.setMinimumWidth(10)
    s.setMinimumWidth(10)
    h.addWidget(firma, 0, Qt.AlignRight | Qt.AlignTop)
    return f


def spiegazione(testo):
    lab = QLabel(testo)
    lab.setWordWrap(True)
    lab.setProperty('class', 'spiega')
    lab.setStyleSheet('color: palette(dark);')
    lab.setTextFormat(Qt.RichText)
    lab.setOpenExternalLinks(False)
    return lab


def titolo_pagina(testo):
    lab = QLabel(testo)
    lab.setObjectName('titolo_pagina')
    return lab


class Registro(QWidget):
    """Barra di avanzamento + registro dei messaggi."""

    def __init__(self, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.barra = QProgressBar()
        self.barra.setRange(0, 100)
        self.barra.setValue(0)
        self.testo = QTextBrowser()
        self.testo.setOpenExternalLinks(True)
        v.addWidget(self.barra)
        v.addWidget(self.testo, 1)

    def pulisci(self):
        self.testo.clear()
        self.barra.setValue(0)

    def info(self, t):
        self.testo.append(t)

    def errore(self, t):
        self.testo.append('<span style="color:#c0392b">%s</span>' % t)

    def ok(self, t):
        self.testo.append('<b style="color:%s">%s</b>' % (VERDE, t))


class Feedback(QgsProcessingFeedback):
    """Collega Processing al registro della finestra, mantenendo viva l'interfaccia."""

    def __init__(self, registro):
        super().__init__()
        self.r = registro
        self.progressChanged.connect(lambda p: self.r.barra.setValue(int(p)))

    def pushInfo(self, t):
        if t and not t.startswith('Results:'):
            self.r.info(t)
        QCoreApplication.processEvents()

    def pushWarning(self, t):
        self.r.errore(t)
        QCoreApplication.processEvents()

    def reportError(self, t, fatalError=False):
        self.r.errore(t)
        QCoreApplication.processEvents()

    def pushDebugInfo(self, t):
        pass

    def pushCommandInfo(self, t):
        pass

    def pushConsoleInfo(self, t):
        pass

    def setProgressText(self, t):
        pass

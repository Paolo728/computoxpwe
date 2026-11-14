# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
import os
from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider

from .algoritmi.esporta import ComputoXPWEEsporta
from .algoritmi.importa import ComputoXPWEImporta


class ComputoXPWEProvider(QgsProcessingProvider):

    def id(self):
        return 'computoxpwe'

    def name(self):
        return 'ComputoXPWE'

    def longName(self):
        return 'ComputoXPWE - computi metrici e contabilità lavori (XPWE)'

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), 'icon.svg'))

    def loadAlgorithms(self):
        self.addAlgorithm(ComputoXPWEEsporta())
        self.addAlgorithm(ComputoXPWEImporta())

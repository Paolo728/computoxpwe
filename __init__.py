# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""ComputoXPWE - computi metrici e contabilita' lavori tra QGIS e i programmi di computo (formato XPWE)."""


def classFactory(iface):
    from .plugin import ComputoXPWEPlugin
    return ComputoXPWEPlugin(iface)

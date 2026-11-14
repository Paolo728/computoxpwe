# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Compatibility between QGIS 3 (Qt5) and QGIS 4 (Qt6): field types and enums that changed name.
Each value is looked up in its new form first and in the old form if the new one is missing."""
import qgis.core as _core


def enum(*percorsi):
    """First of the given paths that exists, e.g. enum('Qgis.GeometryType.Line',
    'QgsWkbTypes.GeometryType.LineGeometry', 'QgsWkbTypes.LineGeometry')."""
    for p in percorsi:
        obj = _core
        try:
            for parte in p.split('.'):
                obj = getattr(obj, parte)
        except AttributeError:
            continue
        return obj
    raise AttributeError('Nessuno di questi valori esiste in questa versione di QGIS: %s'
                         % ', '.join(percorsi))


def _tipi_campo():
    """Field types. With Qt5 (QGIS 3) the classic QVariant types, the ones always used and tested;
    with Qt6 (QGIS 4) QVariant has no types any more and QMetaType is used."""
    from qgis.PyQt.QtCore import QVariant
    if hasattr(QVariant, 'String'):
        return QVariant.String, QVariant.Double, QVariant.Int, QVariant.Date
    from qgis.PyQt.QtCore import QMetaType
    t = QMetaType.Type
    return t.QString, t.Double, t.Int, t.QDate


TESTO, DECIMALE, INTERO, DATA = _tipi_campo()

# Enums used by the plugin. On QGIS 3 the form used by previous versions comes first (same
# behaviour as always); the new form is used where the old one no longer exists (QGIS 4).
TIPO_VETTORE = enum('QgsProcessing.TypeVector', 'Qgis.ProcessingSourceType.Vector',
                    'QgsProcessing.SourceType.TypeVector')
WKB_NESSUNA = enum('QgsWkbTypes.NoGeometry', 'Qgis.WkbType.NoGeometry',
                   'QgsWkbTypes.Type.NoGeometry')
GEOM_LINEA = enum('QgsWkbTypes.LineGeometry', 'Qgis.GeometryType.Line',
                  'QgsWkbTypes.GeometryType.LineGeometry')
GEOM_POLIGONO = enum('QgsWkbTypes.PolygonGeometry', 'Qgis.GeometryType.Polygon',
                     'QgsWkbTypes.GeometryType.PolygonGeometry')
SOVRASCRIVI_LAYER = enum('QgsVectorFileWriter.CreateOrOverwriteLayer',
                         'QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer')
SCRITTURA_OK = enum('QgsVectorFileWriter.NoError', 'QgsVectorFileWriter.WriterError.NoError')
PUO_AGGIUNGERE_CAMPI = enum('QgsVectorDataProvider.AddAttributes',
                            'Qgis.VectorProviderCapability.AddAttributes',
                            'QgsVectorDataProvider.Capability.AddAttributes')
PUO_CAMBIARE_VALORI = enum('QgsVectorDataProvider.ChangeAttributeValues',
                           'Qgis.VectorProviderCapability.ChangeAttributeValues',
                           'QgsVectorDataProvider.Capability.ChangeAttributeValues')
NON_NULLO = enum('QgsFieldConstraints.ConstraintNotNull',
                 'QgsFieldConstraints.Constraint.ConstraintNotNull')
INSERIMENTO_VELOCE = enum('QgsFeatureSink.FastInsert', 'QgsFeatureSink.Flag.FastInsert')
AVVISO = enum('Qgis.Warning', 'Qgis.MessageLevel.Warning')
# these three were already used in the new form first by previous versions
MODULO_TRASCINA = enum('Qgis.AttributeFormLayout.DragAndDrop',
                       'QgsEditFormConfig.TabLayout', 'QgsEditFormConfig.EditorLayout.TabLayout')
CODICE_AMBIENTE = enum('Qgis.AttributeFormPythonInitCodeSource.Environment',
                       'QgsEditFormConfig.CodeSourceEnvironment',
                       'QgsEditFormConfig.PythonInitCodeSource.CodeSourceEnvironment')
CODICE_NESSUNO = enum('Qgis.AttributeFormPythonInitCodeSource.NoSource',
                      'QgsEditFormConfig.CodeSourceNone',
                      'QgsEditFormConfig.PythonInitCodeSource.CodeSourceNone')
FILTRO_VETTORI = enum('Qgis.LayerFilter.VectorLayer', 'QgsMapLayerProxyModel.VectorLayer',
                      'QgsMapLayerProxyModel.Filter.VectorLayer')

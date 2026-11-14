# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Finestra 'Importa computo XPWE'."""
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
                                 QPushButton, QRadioButton, QButtonGroup, QCheckBox, QWidget,
                                 QMessageBox, QFrame, QGroupBox, QComboBox, QScrollArea, QLineEdit,
                                 QTableWidget, QHeaderView)
from qgis.core import QgsProject, QgsProcessingContext, QgsVectorLayer
from qgis.gui import QgsFileWidget, QgsMapLayerComboBox, QgsFieldComboBox, QgsCheckableComboBox

from .comune import (STILE, testata, spiegazione, titolo_pagina, Registro, Feedback, icona,
                     apri_guida, modo_file, VERDE, filtro_vettori)

def tabelle_gpkg(gpkg):
    """Nomi delle tabelle contenute in un GeoPackage."""
    try:
        from osgeo import ogr
        ds = ogr.Open(gpkg)
        if ds is None:
            return []
        return [ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())]
    except Exception:
        return []


TABELLE = [('ELENCO', 'Elenco prezzi', 'il listino: ogni voce di tariffa una volta, con il prezzo'),
           ('VOCI', 'Voci di computo', 'ogni voce usata, con quantità totale, importo e categorie'),
           ('RIGHE', 'Righe di misura', 'il dettaglio: una riga per ogni misura, con testo e dimensioni')]


class DialogoImporta(QDialog):

    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setObjectName('xpwe')
        self.setWindowTitle('ComputoXPWE – Importa computo (XPWE)')
        self.setWindowIcon(icona('icon_importa.svg'))
        self.setStyleSheet(STILE)
        self.resize(900, 900)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(testata('icon_importa.svg', 'Importa computo (XPWE)',
                               'Da un computo XPWE a tabelle di QGIS'))
        corpo = QWidget()
        v = QVBoxLayout(corpo)
        v.setSpacing(6)
        v.setContentsMargins(24, 16, 24, 12)

        v.addWidget(titolo_pagina('Quale computo vuoi leggere?'))
        v.addWidget(spiegazione('Nel programma di computo salva in formato <b>XPWE</b> (di solito File → Salva con nome). '
                                'I formati propri dei programmi non si possono leggere.'))
        g = QGridLayout()
        self.fw = QgsFileWidget()
        self.fw.setStorageMode(modo_file(False))
        self.fw.setFilter('Computo XPWE (*.xpwe)')
        g.addWidget(QLabel('File XPWE'), 0, 0)
        g.addWidget(self.fw, 0, 1)
        v.addLayout(g)

        v.addSpacing(8)
        v.addWidget(titolo_pagina('Cosa ottieni'))
        riquadro = QHBoxLayout()
        for _, nome, desc in TABELLE:
            f = QFrame()
            f.setStyleSheet('QFrame { border: 2px solid %s; border-radius: 6px; }'
                            'QLabel { border: none; }' % VERDE)
            fv = QVBoxLayout(f)
            t = QLabel('<b style="color:%s">%s</b>' % (VERDE, nome))
            d = QLabel(desc)
            d.setWordWrap(True)
            d.setStyleSheet('color: gray;')
            d.setMinimumHeight(40)
            fv.addWidget(t)
            fv.addWidget(d)
            riquadro.addWidget(f, 1)
        v.addLayout(riquadro)
        v.addWidget(spiegazione('Sono tre livelli dello stesso computo, collegati dai campi '
                                '<i>codice</i> e <i>n_voce</i>. Perché tre? Vedi la Guida, capitolo 9.'))

        v.addSpacing(6)
        v.addWidget(titolo_pagina('Dove metterle?'))
        self.rb_temp = QRadioButton('Tabelle temporanee (spariscono alla chiusura di QGIS)')
        self.rb_gpkg = QRadioButton('Salvale in un GeoPackage')
        gr = QButtonGroup(self)
        gr.addButton(self.rb_temp)
        gr.addButton(self.rb_gpkg)
        self.rb_gpkg.setChecked(True)
        v.addWidget(self.rb_gpkg)
        self.fw_gpkg = QgsFileWidget()
        self.fw_gpkg.setStorageMode(modo_file(True))
        self.fw_gpkg.setFilter('GeoPackage (*.gpkg)')
        h = QHBoxLayout()
        h.addSpacing(24)
        h.addWidget(self.fw_gpkg)
        v.addLayout(h)
        v.addWidget(self.rb_temp)
        self.rb_gpkg.toggled.connect(lambda c: self.fw_gpkg.setEnabled(c))
        self.fw.fileChanged.connect(self._proponi_gpkg)

        # ---- prepara la contabilita'
        self.box_cont = QGroupBox('Prepara anche la contabilità')
        self.box_cont.setCheckable(True)
        self.box_cont.setChecked(False)
        g = QVBoxLayout(self.box_cont)
        sp = QLabel('Crea una tabella CONTABILITA, con il menu delle voci di questo computo, collegata '
                    'con un UUID agli elementi che contabilizzi in campo. Puoi collegare <b>più layer</b> '
                    '(es. tratti, pali, aree): finiscono tutti nella stessa contabilità e nello stesso SAL.')
        sp.setWordWrap(True)
        sp.setStyleSheet('color: gray; font-weight: normal;')
        g.addWidget(sp)
        self.tab_layer = QTableWidget(0, 4)
        self.tab_layer.setHorizontalHeaderLabels(['Layer da contabilizzare', 'Campo UUID',
                                                  'Campi da vedere',
                                                  'Super Categoria nel computo'])
        hd = self.tab_layer.horizontalHeader()
        for c, modo in enumerate((QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.ResizeToContents,
                                  QHeaderView.ResizeMode.Stretch, QHeaderView.ResizeMode.Stretch)):
            hd.setSectionResizeMode(c, modo)
        self.tab_layer.verticalHeader().setVisible(False)
        self.tab_layer.setMinimumHeight(110)
        g.addWidget(self.tab_layer)
        h = QHBoxLayout()
        b_add = QPushButton('+ Aggiungi layer')
        b_add.clicked.connect(lambda: self.aggiungi_riga())
        b_del = QPushButton('– Togli')
        b_del.clicked.connect(self.togli_riga)
        h.addWidget(b_add)
        h.addWidget(b_del)
        h.addStretch(1)
        g.addLayout(h)
        nota = QLabel('Campo UUID vuoto = il plugin lo aggiunge al layer e lo compila. Super Categoria '
                      'vuota in tutti i layer = si usano le Super Categorie del computo.')
        nota.setWordWrap(True)
        nota.setStyleSheet('color: gray; font-size: 8.5pt; font-weight: normal;')
        g.addWidget(nota)
        g2 = QGridLayout()
        self.le_extra = QLineEdit()
        self.le_extra.setPlaceholderText('es. Matricola, N_Modulo (facoltativo)')
        g2.addWidget(QLabel('Colonne in più'), 0, 0)
        g2.addWidget(self.le_extra, 0, 1)
        self.ck_misura = QCheckBox('Proponi lunghezza (linee) o superficie (poligoni) dalla mappa '
                                   'per le voci in m, m², m³')
        self.ck_misura.setChecked(True)
        g2.addWidget(self.ck_misura, 1, 0, 1, 2)
        g.addLayout(g2)
        self.box_cont.toggled.connect(self._cont_attiva)
        v.addWidget(self.box_cont)
        self.righe_layer = []
        self.aggiungi_riga()

        self.registro = Registro()
        self.registro.testo.setMinimumHeight(90)
        v.addWidget(self.registro, 1)
        scorre = QScrollArea()
        scorre.setWidgetResizable(True)
        scorre.setFrameShape(QScrollArea.Shape.NoFrame)
        scorre.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scorre.setWidget(corpo)
        root.addWidget(scorre, 1)

        barra = QHBoxLayout()
        barra.setContentsMargins(14, 8, 14, 10)
        b = QPushButton('Guida')
        b.clicked.connect(lambda: apri_guida('importare'))
        barra.addWidget(b)
        barra.addStretch(1)
        self.bt = QPushButton('Anteprima e importa…')
        self.bt.setObjectName('esegui')
        self.bt.clicked.connect(self.esegui)
        barra.addWidget(self.bt)
        b = QPushButton('Chiudi')
        b.clicked.connect(self.reject)
        barra.addWidget(b)
        root.addLayout(barra)

    def aggiungi_riga(self, layer=None):
        r = self.tab_layer.rowCount()
        self.tab_layer.insertRow(r)
        riga = {'layer': QgsMapLayerComboBox(), 'chiave': QgsFieldComboBox(),
                'campi': QgsCheckableComboBox(), 'ragg': QComboBox()}
        riga['layer'].setFilters(filtro_vettori())
        riga['chiave'].setAllowEmptyFieldName(True)
        riga['campi'].setDefaultText('(nessuno)')
        for c, k in enumerate(('layer', 'chiave', 'campi', 'ragg')):
            self.tab_layer.setCellWidget(r, c, riga[k])
        self.righe_layer.append(riga)
        riga['layer'].layerChanged.connect(lambda lay, rg=riga: self._layer_riga(rg, lay))
        if layer is not None:
            riga['layer'].setLayer(layer)
        elif len(self.righe_layer) > 1:
            usati = {x['layer'].currentLayer() for x in self.righe_layer[:-1]}
            for lay in QgsProject.instance().mapLayers().values():
                if isinstance(lay, QgsVectorLayer) and lay.isSpatial() and lay not in usati:
                    riga['layer'].setLayer(lay)
                    break
        self._layer_riga(riga, riga['layer'].currentLayer())
        self.tab_layer.setMinimumHeight(min(260, 60 + 34 * self.tab_layer.rowCount()))
        return riga

    def togli_riga(self):
        if self.tab_layer.rowCount() <= 1:
            return
        r = self.tab_layer.currentRow()
        if r < 0:
            r = self.tab_layer.rowCount() - 1
        self.tab_layer.removeRow(r)
        self.righe_layer.pop(r)

    def _layer_riga(self, riga, lay):
        riga['chiave'].setLayer(lay)
        riga['campi'].clear()
        riga['ragg'].clear()
        riga['ragg'].addItem('(nessuna)', '')
        if lay is None:
            return
        from .prepara import campi_proposti
        prop = campi_proposti(lay)
        nomi = [f.name() for f in lay.fields()]
        for n in nomi:
            if n.lower() in ('fid', 'uuid'):
                continue
            riga['campi'].addItemWithCheckState(n, Qt.CheckState.Checked if n in prop else Qt.CheckState.Unchecked)
        riga['chiave'].setField(next((n for n in nomi if n.lower() == 'uuid'), ''))
        for n in nomi:
            if n.lower() not in ('fid', 'uuid'):
                riga['ragg'].addItem(n, n)
        for n in nomi:
            if any(p in n.lower() for p in ('aziend', 'lotto', 'ditta')):
                riga['ragg'].setCurrentIndex(riga['ragg'].findData(n))
                break

    def strati(self):
        out = []
        for riga in self.righe_layer:
            lay = riga['layer'].currentLayer()
            if lay is None:
                continue
            out.append({'layer': lay, 'chiave': riga['chiave'].currentField() or 'UUID',
                        'chiave_esiste': bool(riga['chiave'].currentField()),
                        'campi': riga['campi'].checkedItems(),
                        'raggruppa': riga['ragg'].currentData() or None})
        return out

    def _cont_attiva(self, on):
        if on:
            self.rb_gpkg.setChecked(True)
        self.rb_temp.setEnabled(not on)

    def _proponi_gpkg(self, percorso):
        if percorso and not self.fw_gpkg.filePath():
            self.fw_gpkg.setFilePath(os.path.splitext(percorso)[0] + '_computo.gpkg')

    def esegui(self):
        xpwe = self.fw.filePath()
        if not xpwe or not os.path.exists(xpwe):
            QMessageBox.warning(self, 'Manca il file', 'Scegli il file XPWE da importare.')
            return
        from .anteprima import AnteprimaComputo
        try:
            dlg = AnteprimaComputo(xpwe, 'Anteprima del computo da importare',
                                   os.path.basename(xpwe), 'Importa in QGIS', 'icon_importa.svg', self)
        except Exception as err:
            QMessageBox.warning(self, 'File non leggibile', 'Il file non sembra un computo XPWE valido: %s' % err)
            return
        self.anteprima = dlg
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if self.box_cont.isChecked():
            strati = self.strati()
            if not strati:
                QMessageBox.warning(self, 'Manca il layer', 'Scegli almeno un layer da contabilizzare.')
                return
            if len({st['layer'].id() for st in strati}) < len(strati):
                QMessageBox.warning(self, 'Layer ripetuto', 'Lo stesso layer è indicato due volte.')
                return
            senza = [st['layer'].name() for st in strati if not st['chiave_esiste']]
            if senza:
                if QMessageBox.question(
                        self, 'Aggiungere il campo UUID?',
                        'Ai layer seguenti verrà aggiunto il campo "UUID", compilato su tutti gli '
                        'elementi e automatico per quelli nuovi:\n\n  ' + '\n  '.join(senza) +
                        '\n\nProcedere?') != QMessageBox.StandardButton.Yes:
                    return
        gpkg = self.fw_gpkg.filePath() if self.rb_gpkg.isChecked() else ''
        if self.rb_gpkg.isChecked():
            if not gpkg:
                QMessageBox.warning(self, 'Manca il file', 'Scegli dove salvare il GeoPackage.')
                return
            if not gpkg.lower().endswith('.gpkg'):
                gpkg += '.gpkg'
            if os.path.exists(gpkg):
                # MAI cancellare il file: le tabelle vengono aggiunte; si avvisa solo per quelle
                # che hanno lo stesso nome e verrebbero sostituite
                mie = ['elenco_prezzi', 'voci_computo', 'righe_misura']
                if self.box_cont.isChecked():
                    mie += ['prezziario', 'contabilita']
                presenti = [t for t in tabelle_gpkg(gpkg) if t.lower() in mie]
                if presenti:
                    protette = [t for t in presenti if t.lower() in ('contabilita', 'prezziario')]
                    if protette:
                        QMessageBox.warning(
                            self, 'Tabelle da non toccare',
                            'Il GeoPackage contiene già: %s.\n\nIl plugin non le sostituisce, per '
                            'non perdere la contabilità esistente.\n\nScegli un altro GeoPackage '
                            '(o un nome nuovo).' % ', '.join(protette))
                        return
                    if QMessageBox.question(
                            self, 'Tabelle già presenti',
                            'Nel GeoPackage ci sono già queste tabelle, che verranno sostituite:\n\n  '
                            + '\n  '.join(presenti) + '\n\nLe altre tabelle restano come sono. '
                            'Continuare?') != QMessageBox.StandardButton.Yes:
                        return
        nomi = {'ELENCO': 'elenco_prezzi', 'VOCI': 'voci_computo', 'RIGHE': 'righe_misura'}
        p = {'XPWE': xpwe}
        for k, n in nomi.items():
            p[k] = ("ogr:dbname='%s' table=\"%s\"" % (gpkg, n)) if gpkg else 'TEMPORARY_OUTPUT'

        import processing
        self.registro.pulisci()
        self.bt.setEnabled(False)
        ctx = QgsProcessingContext()
        ctx.setProject(QgsProject.instance())
        try:
            ris = processing.run('computoxpwe:computoxpwe_importa', p,
                                 feedback=Feedback(self.registro), context=ctx)
        except Exception as err:
            self.registro.errore('Importazione non riuscita: %s' % err)
            self.bt.setEnabled(True)
            return
        self.bt.setEnabled(True)

        prog = QgsProject.instance()
        radice = prog.layerTreeRoot()
        nome_xpwe = os.path.splitext(os.path.basename(xpwe))[0]
        if self.box_cont.isChecked():
            principale = radice.insertGroup(0, 'Contabilità – %s' % ', '.join(
                st['layer'].name() for st in self.strati()))
            gruppo = principale.addGroup('Computo di progetto – %s' % nome_xpwe)
            gruppo.setExpanded(False)
        else:
            principale = None
            gruppo = radice.insertGroup(0, 'Computo – %s' % nome_xpwe)
        caricati = {}
        for k, nome, _ in TABELLE:
            if gpkg:
                lay = QgsVectorLayer('%s|layername=%s' % (gpkg, nomi[k]), nome, 'ogr')
            else:
                r = ris[k]
                lay = r if isinstance(r, QgsVectorLayer) else ctx.takeResultLayer(r)
                if lay is not None:
                    lay.setName(nome)
            if lay is not None and lay.isValid():
                prog.addMapLayer(lay, False)
                gruppo.addLayer(lay)
                caricati[k] = lay
        self.ultimo_gruppo = gruppo
        if self.box_cont.isChecked():
            from .prepara import prepara_contabilita
            try:
                voci_l = caricati['VOCI']
                sc = sorted({f['super_cat'] for f in voci_l.getFeatures()
                             if f['super_cat'] not in (None, '') and str(f['super_cat']) != 'NULL'})
                self.contabilita, self.prezziario = prepara_contabilita(
                    gpkg, caricati['ELENCO'], self.strati(),
                    colonne_extra=self.le_extra.text().split(','), super_categorie=sc,
                    gruppo=principale, misura_da_mappa=self.ck_misura.isChecked(),
                    log=self.registro.info)
            except Exception as err:
                self.registro.errore('Contabilità non preparata: %s' % err)
                return
            # il visualizzatore confronta la contabilita' con questo computo di progetto
            try:
                import json
                testo = prog.readEntry('ComputoXPWE', 'visualizzatore', '')[0]
                vis = json.loads(testo) if testo else {}
                vis['progetto'] = caricati['VOCI'].name()
                vis['progetto_id'] = caricati['VOCI'].id()
                prog.writeEntry('ComputoXPWE', 'visualizzatore', json.dumps(vis, ensure_ascii=False))
            except (ValueError, KeyError):
                pass
            self.registro.barra.setValue(100)
            self.registro.ok('Fatto: computo importato e contabilità pronta. Salva il progetto (Ctrl+S).')
            if self.iface is not None:
                self.iface.setActiveLayer(self.contabilita)
            return
        self.registro.barra.setValue(100)
        self.registro.ok('Fatto: le tre tabelle sono nel gruppo "%s" del pannello Layer.' % gruppo.name())

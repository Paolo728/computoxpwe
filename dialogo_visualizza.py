# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Visualizzatore contabilita': quantita' e importi per periodo e per gruppo, collegati alla mappa."""
import csv
import datetime
import json
import os
from collections import OrderedDict

from qgis.PyQt.QtCore import Qt, QDate, QTimer
from qgis.PyQt.QtGui import QFont, QBrush, QColor
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
                                 QPushButton, QCheckBox, QDateEdit, QComboBox, QLineEdit,
                                 QTreeWidget, QTreeWidgetItem, QHeaderView, QTabWidget,
                                 QWidget, QSplitter, QScrollArea, QGroupBox, QRadioButton,
                                 QButtonGroup, QMessageBox, QFileDialog, QAbstractItemView,
                                 QSizePolicy, QApplication)
from qgis.core import (QgsProject, QgsCsException, QgsExpression, QgsExpressionContext,
                       QgsExpressionContextUtils, QgsFeatureRequest, QgsApplication,
                       QgsVectorLayer)
from qgis.gui import QgsMapLayerComboBox, QgsFieldExpressionWidget, QgsFieldComboBox, QgsCheckableComboBox

from .confronto import PannelloConfronto, campi_progetto
from .comune import leggi_impostazione, STILE, testata, icona, apri_guida, filtro_vettori, VERDE, VERDE_SCURO
from ..algoritmi.esporta import _nat, _r, _data, _float

CHIAVE = 'ComputoXPWE'
COLONNE = ['Gruppo / voce / misura', 'Data', 'U.m.', 'Quantità', 'Prezzo', 'Importo',
           'Misure', 'Elementi']
C_NOME, C_DATA, C_UM, C_Q, C_P, C_IMP, C_N, C_EL = range(8)
RUOLO = Qt.ItemDataRole.UserRole + 1


def euro(x):
    return '{:,.2f}'.format(x or 0).replace(',', 'X').replace('.', ',').replace('X', '.')


def numero(x):
    if x is None:
        return ''
    t = '{:,.3f}'.format(x).replace(',', 'X').replace('.', ',').replace('X', '.')
    return t[:-1] if t.endswith('0') else t


def _riga(g, r, etichetta, w):
    lab = QLabel(etichetta)
    g.addWidget(lab, r, 0)
    g.addWidget(w, r, 1)


class DialogoVisualizza(QDialog):

    def __init__(self, iface=None, parent=None, modo='contabilita'):
        super().__init__(parent)
        self.iface = iface
        self.modo = modo          # 'contabilita' (visualizzatore) o 'confronto' (progetto / contabilita')
        confronto = modo == 'confronto'
        self.setObjectName('xpwe')
        self.setWindowTitle('ComputoXPWE – ' + ('Confronto progetto / contabilità' if confronto
                                                else 'Visualizzatore contabilità'))
        self.setWindowIcon(icona('icon_confronto.svg' if confronto else 'icon_visualizza.svg'))
        self.setStyleSheet(STILE)
        self.resize(1260, 780)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self._espr_m = []
        self._espr_e = []
        self._cache_fmt = {}
        self._seleziono = False
        self._layer_sel = None
        self.dati = []
        self.chiave_fid = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        if confronto:
            root.addWidget(testata('icon_confronto.svg', 'Confronto progetto / contabilità',
                                   'Quanto prevedeva il computo di progetto e quanto è già stato '
                                   'contabilizzato, voce per voce'))
        else:
            root.addWidget(testata('icon_visualizza.svg', 'Visualizzatore contabilità',
                                   'Quantità e importi per periodo e per gruppo, collegati alla mappa'))

        sp = QSplitter(Qt.Orientation.Horizontal)
        sp.addWidget(self._pannello_sinistro())
        self.pannello_contabilita = self._pannello_risultati()
        self.confronto = PannelloConfronto(self)
        if confronto:
            self.pannello_contabilita.setParent(self)   # nascosto, ma muore con la finestra
            self.pannello_contabilita.hide()      # serve solo per i calcoli
            sp.addWidget(self.confronto)
        else:
            self.confronto.setParent(self)        # nascosto, ma muore con la finestra
            self.confronto.hide()
            sp.addWidget(self.pannello_contabilita)
        sp.setStretchFactor(1, 1)
        sp.setSizes([380, 840])
        root.addWidget(sp, 1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self.aggiorna)

        self._scegli_misure_predefinita()
        self._layer_misure_cambiato()
        self._scegli_progetto_predefinito()
        self._carica_impostazioni()
        if confronto:
            QTimer.singleShot(0, self._aggiorna_se_pronto)

    def _aggiorna_se_pronto(self):
        """Nel confronto i numeri si vedono subito, se l'origine dei dati e' gia' impostata."""
        if (self.cb_misure.currentLayer() is not None and self.ex_codice.expression().strip()
                and self.ex_q.expression().strip() and self.cb_progetto.currentLayer() is not None):
            try:
                self.leggi()
            except Exception:
                return
            self.aggiorna()

    # ================================================================ pannello sinistro
    def _pannello_sinistro(self):
        tab = QTabWidget()
        tab.setMinimumWidth(370)
        tab.addTab(self._scheda_vista(), 'Vista')
        tab.addTab(self._scheda_origine(), 'Origine dei dati')
        self.schede = tab
        return tab

    def _scorre(self, w):
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setFrameShape(QScrollArea.Shape.NoFrame)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        s.setWidget(w)
        return s

    def _scheda_vista(self):
        w = QWidget()
        v = QVBoxLayout(w)

        # periodo
        box = QGroupBox('Periodo')
        g = QGridLayout(box)
        self.ck_dal = QCheckBox('Dal')
        self.de_dal = QDateEdit(QDate.currentDate().addMonths(-1))
        self.ck_al = QCheckBox('Al')
        self.de_al = QDateEdit(QDate.currentDate())
        for d in (self.de_dal, self.de_al):
            d.setCalendarPopup(True)
            d.setDisplayFormat('dd/MM/yyyy')
        g.addWidget(self.ck_dal, 0, 0)
        g.addWidget(self.de_dal, 0, 1)
        g.addWidget(self.ck_al, 1, 0)
        g.addWidget(self.de_al, 1, 1)
        rapidi = QGridLayout()
        for i, (testo, f) in enumerate((('Tutto', self._p_tutto), ('Questo mese', self._p_mese),
                                        ('Mese scorso', self._p_mese_scorso),
                                        ('Quest\'anno', self._p_anno))):
            b = QPushButton(testo)
            b.clicked.connect(f)
            rapidi.addWidget(b, i // 2, i % 2)
        g.addLayout(rapidi, 2, 0, 1, 2)
        for c in (self.ck_dal, self.ck_al):
            c.toggled.connect(self._stato_date)
        v.addWidget(box)

        # raggruppamenti
        box = QGroupBox('Raggruppa per')
        g = QGridLayout(box)
        self.cb_liv = []
        for i in range(3):
            c = QComboBox()
            c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(10)
            self.cb_liv.append(c)
            _riga(g, i, 'Livello %d' % (i + 1), c)
        nota = QLabel('Sotto l\'ultimo livello ci sono sempre le voci di tariffa.')
        nota.setWordWrap(True)
        nota.setStyleSheet('color: gray; font-size: 8.5pt;')
        g.addWidget(nota, 3, 0, 1, 2)
        self.ck_misure = QCheckBox('Mostra le singole misure')
        self.ck_misure.setToolTip('Sotto ogni voce, una riga per ogni elemento, con data e quantità')
        self.ck_misure.setChecked(True)
        g.addWidget(self.ck_misure, 4, 0, 1, 2)
        v.addWidget(box)
        if self.modo == 'confronto':
            # nel confronto conta solo il gruppo (azienda, lotto…), da abbinare alle Super Categorie
            box.setTitle('Gruppo')
            g.itemAtPosition(0, 0).widget().setText('Gruppo')
            for r_ in (1, 2):
                for c_ in (0, 1):
                    g.itemAtPosition(r_, c_).widget().hide()
            nota.setText('Serve per "Confronta per: Gruppo, poi voce". Si abbina per nome alle '
                         'Super Categorie del computo di progetto (es. azienda, lotto).')
            self.ck_misure.hide()

        # filtri
        box = QGroupBox('Filtri')
        g = QGridLayout(box)
        self.ex_filtro_m = self._espr(self._espr_m)
        _riga(g, 0, 'Sulle misure', self.ex_filtro_m)
        self.ex_filtro_e = self._espr(self._espr_e)
        _riga(g, 1, 'Sugli elementi', self.ex_filtro_e)
        es = QLabel('Es.: "Stato_contatore" NOT LIKE \'Stralciato%\'')
        es.setWordWrap(True)
        es.setStyleSheet('color: gray; font-size: 8.5pt;')
        g.addWidget(es, 2, 0, 1, 2)
        self.ck_sel = QCheckBox('Solo elementi selezionati in mappa')
        self.ck_sel.setToolTip('Mostra solo le misure degli elementi selezionati sulla mappa; '
                               'si aggiorna da solo quando cambi la selezione')
        self.ck_sel.toggled.connect(lambda _: self.aggiorna())
        g.addWidget(self.ck_sel, 3, 0, 1, 2)
        v.addWidget(box)

        b = QPushButton('Aggiorna')
        b.setObjectName('esegui')
        b.clicked.connect(self.aggiorna)
        v.addWidget(b)
        v.addStretch(1)
        return self._scorre(w)

    def _scheda_origine(self):
        w = QWidget()
        v = QVBoxLayout(w)
        sp = QLabel('Si imposta una volta sola: il visualizzatore la ricorda nel progetto.')
        sp.setWordWrap(True)
        sp.setStyleSheet('color: gray;')
        v.addWidget(sp)

        box = QGroupBox('Tabella delle misure')
        g = QGridLayout(box)
        self.cb_misure = QgsMapLayerComboBox()
        self.cb_misure.setFilters(filtro_vettori())
        self.cb_misure.layerChanged.connect(self._layer_misure_cambiato)
        _riga(g, 0, 'Tabella', self.cb_misure)
        self.ex_codice = self._espr(self._espr_m)
        _riga(g, 1, 'Codice tariffa', self.ex_codice)
        self.ex_q = self._espr(self._espr_m)
        _riga(g, 2, 'Quantità', self.ex_q)
        self.ex_prezzo = self._espr(self._espr_m)
        _riga(g, 3, 'Prezzo unitario', self.ex_prezzo)
        self.ex_descr = self._espr(self._espr_m)
        _riga(g, 4, 'Descrizione', self.ex_descr)
        self.ex_um = self._espr(self._espr_m)
        _riga(g, 5, 'Unità di misura', self.ex_um)
        self.ex_data = self._espr(self._espr_m)
        _riga(g, 6, 'Data della misura', self.ex_data)
        v.addWidget(box)

        box = QGroupBox('Collegamento alla mappa')
        g = QGridLayout(box)
        self.rb_link = QRadioButton('Le misure sono collegate a un layer (es. con UUID)')
        self.rb_geom = QRadioButton('La tabella delle misure ha già la geometria')
        gr = QButtonGroup(self)
        gr.addButton(self.rb_link)
        gr.addButton(self.rb_geom)
        self.rb_link.setChecked(True)
        g.addWidget(self.rb_link, 0, 0, 1, 2)
        self.cb_elem = QgsMapLayerComboBox()
        self.cb_elem.setFilters(filtro_vettori())
        self.cb_elem.layerChanged.connect(self._layer_elem_cambiato)
        _riga(g, 1, 'Layer degli elementi', self.cb_elem)
        self.cc_altri = QgsCheckableComboBox()
        self.cc_altri.setDefaultText('(nessuno)')
        self.cc_altri.setToolTip('Altri layer collegati alla stessa contabilità (es. tratti + pali). '
                                 'Devono avere lo stesso campo chiave (es. UUID).')
        self.cc_altri.checkedItemsChanged.connect(lambda *_: (self._riempi_livelli(), self._collega_selezione()))
        g.addWidget(QLabel('Altri layer collegati'), 5, 0)
        g.addWidget(self.cc_altri, 5, 1)
        self.cf_chiave_m = QgsFieldComboBox()
        _riga(g, 2, 'Chiave nelle misure', self.cf_chiave_m)
        self.cf_chiave_e = QgsFieldComboBox()
        _riga(g, 3, 'Chiave nel layer', self.cf_chiave_e)
        self.ex_etich = self._espr(self._espr_e)
        _riga(g, 4, 'Nome dell\'elemento', self.ex_etich)
        g.addWidget(self.rb_geom, 6, 0, 1, 2)
        for rb in (self.rb_link, self.rb_geom):
            rb.toggled.connect(self._stato_link)
        v.addWidget(box)

        box = QGroupBox('Computo di progetto (per il confronto)')
        g = QGridLayout(box)
        self.cb_progetto = QgsMapLayerComboBox()
        self.cb_progetto.setFilters(filtro_vettori())
        self.cb_progetto.setAllowEmptyLayer(True)
        self.cb_progetto.setToolTip('La tabella "Voci di computo" creata importando il computo di '
                                    'progetto: quantità e importi da confrontare con il contabilizzato')
        self.cb_progetto.layerChanged.connect(
            lambda *_: self.confronto.ricostruisci()
            if hasattr(self, 'confronto') and self.modo == 'confronto' else None)
        _riga(g, 0, 'Voci di computo', self.cb_progetto)
        sp2 = QLabel('Di solito è "Voci di computo", nel gruppo "Computo di progetto".')
        sp2.setWordWrap(True)
        sp2.setStyleSheet('color: gray;')
        g.addWidget(sp2, 1, 0, 1, 2)
        v.addWidget(box)
        box.setVisible(self.modo == 'confronto')

        b = QPushButton('Riconosci di nuovo i campi')
        b.setToolTip('Prova a compilare da solo i campi in base ai nomi delle colonne')
        b.clicked.connect(lambda: self._indovina(forza=True))
        v.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        return self._scorre(w)

    def _espr(self, lista):
        e = QgsFieldExpressionWidget()
        e.setAllowEmptyFieldName(True)
        e.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        lista.append(e)
        return e

    # ================================================================ pannello risultati
    def _pannello_risultati(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 14, 6)

        cifre = QHBoxLayout()
        self.lab_cifre = {}
        for k, et in (('tot', 'importo'), ('mis', 'misure'), ('el', 'elementi'),
                      ('voci', 'voci di tariffa')):
            box = QVBoxLayout()
            n = QLabel('–')
            n.setStyleSheet('font-size: 16pt; font-weight: 600; color: %s;' % VERDE)
            e = QLabel(et)
            e.setStyleSheet('color: gray;')
            box.addWidget(n)
            box.addWidget(e)
            self.lab_cifre[k] = n
            cifre.addLayout(box)
            cifre.addSpacing(20)
        cifre.addStretch(1)
        v.addLayout(cifre)
        self.lab_info = QLabel('')
        self.lab_info.setWordWrap(True)
        self.lab_info.setStyleSheet('color: gray;')
        v.addWidget(self.lab_info)

        h = QHBoxLayout()
        self.cerca = QLineEdit()
        self.cerca.setPlaceholderText('Cerca: azienda, codice, comizio, idrante, via…')
        self.cerca.setClearButtonEnabled(True)
        self.cerca.textChanged.connect(self._filtra)
        h.addWidget(self.cerca, 1)
        self.lab_filtrato = QLabel('')
        self.lab_filtrato.setStyleSheet('color: %s; font-weight: 600;' % VERDE_SCURO)
        h.addWidget(self.lab_filtrato)
        v.addLayout(h)

        t = QTreeWidget()
        t.setColumnCount(len(COLONNE))
        t.setHeaderLabels(COLONNE)
        t.setAlternatingRowColors(True)
        t.setUniformRowHeights(True)
        t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        hd = t.header()
        hd.setStretchLastSection(False)
        hd.setSectionResizeMode(C_NOME, QHeaderView.ResizeMode.Stretch)
        for c in range(1, len(COLONNE)):
            hd.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        t.itemDoubleClicked.connect(lambda *_: self.trova())
        t.itemSelectionChanged.connect(self._selezione_albero)
        self.albero = t
        v.addWidget(t, 1)

        b = QHBoxLayout()
        self.bt_trova = QPushButton('Trova sulla mappa')
        self.bt_trova.setObjectName('esegui')
        self.bt_trova.setToolTip('Seleziona e mostra sulla mappa gli elementi delle righe scelte '
                                 '(anche con doppio clic)')
        self.bt_trova.clicked.connect(lambda *_: self.trova())
        self.bt_trova.setEnabled(False)
        b.addWidget(self.bt_trova)
        x = QPushButton('Espandi tutto')
        x.clicked.connect(self.albero.expandAll)
        b.addWidget(x)
        x = QPushButton('Comprimi')
        x.clicked.connect(self.albero.collapseAll)
        b.addWidget(x)
        b.addStretch(1)
        x = QPushButton('Esporta riepilogo…')
        x.setToolTip('Salva quello che vedi in un file CSV da aprire con Excel')
        x.clicked.connect(self.esporta_csv)
        b.addWidget(x)
        x = QPushButton('Guida')
        x.clicked.connect(lambda: apri_guida('visualizzatore'))
        b.addWidget(x)
        x = QPushButton('Chiudi')
        x.clicked.connect(self.close)
        b.addWidget(x)
        v.addLayout(b)
        return w

    # ================================================================ comportamento impostazioni
    def _stato_date(self):
        self.de_dal.setEnabled(self.ck_dal.isChecked())
        self.de_al.setEnabled(self.ck_al.isChecked())

    def _stato_link(self):
        on = self.rb_link.isChecked()
        for w_ in (self.cb_elem, self.cf_chiave_m, self.cf_chiave_e, self.ex_filtro_e):
            w_.setEnabled(on)
        self.ex_etich.setLayer(self.cb_elem.currentLayer() if on else self.cb_misure.currentLayer())
        self._riempi_livelli()

    def _p_tutto(self):
        self.ck_dal.setChecked(False)
        self.ck_al.setChecked(False)
        self.aggiorna()

    def _p_mese(self):
        oggi = QDate.currentDate()
        self._imposta_periodo(QDate(oggi.year(), oggi.month(), 1), oggi)

    def _p_mese_scorso(self):
        primo = QDate(QDate.currentDate().year(), QDate.currentDate().month(), 1)
        inizio = primo.addMonths(-1)
        self._imposta_periodo(inizio, primo.addDays(-1))

    def _p_anno(self):
        oggi = QDate.currentDate()
        self._imposta_periodo(QDate(oggi.year(), 1, 1), oggi)

    def _imposta_periodo(self, dal, al):
        self.ck_dal.setChecked(True)
        self.ck_al.setChecked(True)
        self.de_dal.setDate(dal)
        self.de_al.setDate(al)
        self.aggiorna()

    def _layer_misure_cambiato(self, *_):
        m = self.cb_misure.currentLayer()
        for e in self._espr_m:
            e.setLayer(m)
        self.cf_chiave_m.setLayer(m)
        self.rb_geom.setEnabled(m is not None and m.isSpatial())
        self._indovina()
        self._riempi_livelli()
        self._stato_link()
        self._stato_date()

    def _layer_elem_cambiato(self, *_):
        e = self.cb_elem.currentLayer()
        for w_ in self._espr_e:
            w_.setLayer(e)
        self.cf_chiave_e.setLayer(e)
        if e is not None:
            nomi = {f.name().lower(): f.name() for f in e.fields()}
            for c in ('uuid', 'id_univoco', 'key', 'fid'):
                if c in nomi:
                    self.cf_chiave_e.setField(nomi[c])
                    break
            if not self.ex_etich.expression():
                self.ex_etich.setExpression(self._etichetta_predefinita(e))
        self._riempi_altri()
        self._riempi_livelli()
        self._collega_selezione()

    def _scegli_misure_predefinita(self):
        """All'apertura propone la tabella di contabilita': quella collegata con una relazione,
        oppure quella che si chiama 'contabilita'."""
        prog = QgsProject.instance()
        for r in prog.relationManager().relations().values():
            lay = r.referencingLayer()
            if lay is not None and not lay.isSpatial():
                self.cb_misure.setLayer(lay)
                return
        for lay in prog.mapLayers().values():
            if isinstance(lay, QgsVectorLayer) and 'contabil' in lay.name().lower():
                self.cb_misure.setLayer(lay)
                return

    def _scegli_progetto_predefinito(self):
        """Propone come computo di progetto una tabella 'Voci di computo', meglio se sta nello
        stesso GeoPackage della contabilita'."""
        m = self.cb_misure.currentLayer()
        file_m = m.source().split('|')[0] if m is not None else None
        candidati = [l_ for l_ in QgsProject.instance().mapLayers().values()
                     if isinstance(l_, QgsVectorLayer) and l_ is not m and campi_progetto(l_)]
        if not candidati:
            return
        candidati.sort(key=lambda l_: (l_.source().split('|')[0] != file_m,
                                       'voci' not in l_.name().lower()))
        self.cb_progetto.setLayer(candidati[0])

    def _strati(self):
        """Layer degli elementi collegati: il principale e gli altri spuntati."""
        if not self.rb_link.isChecked():
            return []
        e = self.cb_elem.currentLayer()
        out = [e] if e is not None else []
        nomi = set(self.cc_altri.checkedItems())
        for lay in QgsProject.instance().mapLayers().values():
            if isinstance(lay, QgsVectorLayer) and lay.name() in nomi and lay not in out:
                out.append(lay)
        return out

    def _riempi_altri(self):
        prima = set(self.cc_altri.checkedItems())
        e = self.cb_elem.currentLayer()
        m = self.cb_misure.currentLayer()
        self.cc_altri.blockSignals(True)
        self.cc_altri.clear()
        for lay in sorted(QgsProject.instance().mapLayers().values(), key=lambda l_: l_.name().lower()):
            if isinstance(lay, QgsVectorLayer) and lay.isSpatial() and lay not in (e, m):
                self.cc_altri.addItemWithCheckState(lay.name(), Qt.CheckState.Checked if lay.name() in prima else Qt.CheckState.Unchecked)
        self.cc_altri.blockSignals(False)

    def _collega_selezione(self):
        for lay in getattr(self, '_layers_sel', []):
            try:
                lay.selectionChanged.disconnect(self._selezione_mappa)
            except (TypeError, RuntimeError):
                pass
        self._layers_sel = self._strati()
        for lay in self._layers_sel:
            lay.selectionChanged.connect(self._selezione_mappa)

    @staticmethod
    def _etichetta_predefinita(lay):
        nomi = {f.name().lower(): f.name() for f in lay.fields()}
        pezzi = []
        for c, pre in (('comune', ''), ('comizio', 'Comizio '), ('idrante', 'Idrante '),
                       ('via', ''), ('tratto', 'Tratto ')):
            if c in nomi:
                pezzi.append(("'%s' || " % pre if pre else '') + '"%s"' % nomi[c])
        if pezzi:
            return " || ' - ' || ".join(pezzi)
        d = (lay.displayExpression() or '').strip()
        if d.startswith('"') and d.endswith('"') and d.count('"') == 2:
            return "'%s ' || %s" % (d[1:-1].replace('_', ' '), d)      # es. "Palo P01"
        return d or '$id'

    def _indovina(self, forza=False):
        m = self.cb_misure.currentLayer()
        if m is None:
            return
        nomi = {f.name().lower(): f.name() for f in m.fields()}

        def campo(*parti, escludi=()):
            for n_low, n in nomi.items():
                if any(p in n_low for p in parti) and not any(x in n_low for x in escludi):
                    return n
            return None

        def metti(w_, testo):
            if testo and (forza or not w_.expression()):
                w_.setExpression(testo)

        # codice: preferisce un campo con menu a tendina (Relazione valore) verso il prezzario
        cod = None
        for i, f in enumerate(m.fields()):
            tipo = m.editorWidgetSetup(i).type()
            if tipo in ('ValueRelation', 'ValueMap') and any(p in f.name().lower() for p in ('tarif', 'cod')):
                cod = 'represent_value("%s")' % f.name()
                break
        if cod is None:
            c = campo('codice', 'tariffa', 'cod_')
            cod = '"%s"' % c if c else None
        metti(self.ex_codice, cod)
        dims = [campo(*p_) for p_ in (('parti_uguali', 'par_ug'), ('lunghezza',), ('larghezza',),
                                      ('h_peso', 'hpeso', 'altezza'))]
        cq = campo('quant')
        if any(dims) and cq:
            fatt = ' * '.join('coalesce("%s", 1)' % d for d in dims if d)
            cond = ' AND '.join('"%s" IS NULL' % d for d in dims if d)
            metti(self.ex_q, 'CASE WHEN %s THEN "%s" ELSE %s END' % (cond, cq, fatt))
        for w_, parti, escl in ((self.ex_q, ('quant',), ()), (self.ex_prezzo, ('prezzo',), ()),
                                (self.ex_descr, ('descr',), ()), (self.ex_um, ('um', 'unita'), ('num', 'uuid'))):
            c = campo(*parti, escludi=escl)
            if w_ is self.ex_um and c is None:
                continue
            metti(w_, '"%s"' % c if c else None)
        d = None
        for f in m.fields():
            tipo_f = getattr(f.type(), 'value', f.type())     # Qt6: enum, Qt5: numero
            if tipo_f in (14, 16) or f.typeName().lower() in ('date', 'datetime'):
                d = f.name()
                break
        d = d or campo('data')
        metti(self.ex_data, '"%s"' % d if d else None)

        # collegamento: relazione di progetto o campo uuid
        if forza or self.cb_elem.currentLayer() in (None, m):
            rel = [r for r in QgsProject.instance().relationManager().relations().values()
                   if r.referencingLayerId() == m.id()]
            if rel:
                r = rel[0]
                coppia = r.fieldPairs()
                (fm, fe), = list(coppia.items())[:1]
                self.cb_elem.setLayer(r.referencedLayer())
                self._layer_elem_cambiato()
                self.cf_chiave_m.setField(fm)
                self.cf_chiave_e.setField(fe)
            else:
                c = campo('uuid', 'esec', 'id_elem')
                if c:
                    self.cf_chiave_m.setField(c)
                    for lay in QgsProject.instance().mapLayers().values():
                        if isinstance(lay, QgsVectorLayer) and lay.isSpatial() and lay is not m:
                            if any(f.name().lower() in ('uuid',) for f in lay.fields()):
                                self.cb_elem.setLayer(lay)
                                self._layer_elem_cambiato()
                                break
                elif m.isSpatial():
                    self.rb_geom.setChecked(True)

    def _riempi_livelli(self):
        voci = [('(nessuno)', ''), ('Codice tariffa', 'codice'), ('Mese', 'mese'), ('Anno', 'anno')]
        m = self.cb_misure.currentLayer()
        strati = self._strati()
        e = strati[0] if strati else None
        if len(strati) > 1:
            voci.append(('Layer dell\'elemento', 'layer'))
        visti = set()
        for lay in strati:
            for f in lay.fields():
                if f.name() not in visti:
                    visti.add(f.name())
                    voci.append(('Elemento: %s' % f.name(), 'E|' + f.name()))
        if m is not None:
            voci += [('Misura: %s' % f.name(), 'M|' + f.name()) for f in m.fields()]
        for c in self.cb_liv:
            prima = c.currentData()
            c.blockSignals(True)
            c.clear()
            for t, d in voci:
                c.addItem(t, d)
            i = c.findData(prima) if prima is not None else -1
            c.setCurrentIndex(max(0, i))
            c.blockSignals(False)
        if not any(c.currentData() for c in self.cb_liv) and e is not None:
            for f in e.fields():
                n = f.name().lower()
                if any(p in n for p in ('aziend', 'lotto', 'ditta', 'committ')):
                    self.cb_liv[0].setCurrentIndex(self.cb_liv[0].findData('E|' + f.name()))
                    break

    # ================================================================ impostazioni
    def impostazioni(self):
        def nome(cb):
            l_ = cb.currentLayer()
            return l_.name() if l_ else ''
        d = {'misure': nome(self.cb_misure), 'elementi': nome(self.cb_elem),
             'collegato': self.rb_link.isChecked(),
             'altri_elementi': self.cc_altri.checkedItems(),
             'chiave_m': self.cf_chiave_m.currentField(), 'chiave_e': self.cf_chiave_e.currentField(),
             'livelli': [c.currentData() or '' for c in self.cb_liv],
             'progetto': nome(self.cb_progetto),
             'progetto_id': self.cb_progetto.currentLayer().id() if self.cb_progetto.currentLayer() else '',
             'singole': self.ck_misure.isChecked(),
             'usa_dal': self.ck_dal.isChecked(), 'dal': self.de_dal.date().toString(Qt.DateFormat.ISODate),
             'usa_al': self.ck_al.isChecked(), 'al': self.de_al.date().toString(Qt.DateFormat.ISODate)}
        for k, w_ in self._mappa_espr().items():
            d[k] = w_.expression()
        return d

    def _mappa_espr(self):
        return {'codice': self.ex_codice, 'quantita': self.ex_q, 'prezzo': self.ex_prezzo,
                'descr': self.ex_descr, 'um': self.ex_um, 'data': self.ex_data,
                'etichetta': self.ex_etich, 'filtro_m': self.ex_filtro_m, 'filtro_e': self.ex_filtro_e}

    def applica(self, d):
        def trova(nome):
            ls = QgsProject.instance().mapLayersByName(nome) if nome else []
            return ls[0] if ls else None
        m = trova(d.get('misure'))
        if m is None:
            return
        self.cb_misure.setLayer(m)
        self._layer_misure_cambiato()
        (self.rb_link if d.get('collegato', True) else self.rb_geom).setChecked(True)
        e = trova(d.get('elementi'))
        if e is not None:
            self.cb_elem.setLayer(e)
            self._layer_elem_cambiato()
        self._riempi_altri()
        self.cc_altri.setCheckedItems(d.get('altri_elementi', []))
        self._collega_selezione()
        if d.get('chiave_m'):
            self.cf_chiave_m.setField(d['chiave_m'])
        if d.get('chiave_e'):
            self.cf_chiave_e.setField(d['chiave_e'])
        for k, w_ in self._mappa_espr().items():
            if k in d:
                w_.setExpression(d[k] or '')
        self._riempi_livelli()
        for c, val in zip(self.cb_liv, d.get('livelli', [])):
            i = c.findData(val)
            c.setCurrentIndex(max(0, i))
        pr = QgsProject.instance().mapLayer(d.get('progetto_id') or '') or trova(d.get('progetto'))
        if pr is not None:
            self.cb_progetto.setLayer(pr)
        self.ck_misure.setChecked(d.get('singole', True))
        self.ck_dal.setChecked(d.get('usa_dal', False))
        self.ck_al.setChecked(d.get('usa_al', False))
        if d.get('dal'):
            self.de_dal.setDate(QDate.fromString(d['dal'], Qt.DateFormat.ISODate))
        if d.get('al'):
            self.de_al.setDate(QDate.fromString(d['al'], Qt.DateFormat.ISODate))
        self._stato_date()
        self._stato_link()

    def _carica_impostazioni(self):
        testo, _ = (leggi_impostazione('visualizzatore', ''), True)
        if testo:
            try:
                self.applica(json.loads(testo))
            except ValueError:
                pass

    def _salva_impostazioni(self):
        QgsProject.instance().writeEntry(CHIAVE, 'visualizzatore',
                                         json.dumps(self.impostazioni(), ensure_ascii=False))

    # ================================================================ lettura dati
    def _rappresenta(self, lay, nome, valore):
        idx = lay.fields().indexOf(nome)
        if idx < 0:
            return valore
        setup = lay.editorWidgetSetup(idx)
        if setup.type() in ('', 'TextEdit', 'Range', 'DateTime', 'CheckBox', 'Hidden'):
            return valore
        reg = QgsApplication.fieldFormatterRegistry()
        fmt = reg.fieldFormatter(setup.type())
        chiave = (lay.id(), idx)
        if chiave not in self._cache_fmt:
            self._cache_fmt[chiave] = fmt.createCache(lay, idx, setup.config())
        return fmt.representValue(lay, idx, setup.config(), self._cache_fmt[chiave], valore)

    @staticmethod
    def _vuoto(v):
        return v is None or str(v) in ('', 'NULL')

    def _compila(self, w_, lay):
        t = w_.expression().strip()
        if not t:
            return None
        e = QgsExpression(t)
        if e.hasParserError():
            raise ValueError('Espressione non valida "%s": %s' % (t, e.parserErrorString()))
        ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(lay))
        e.prepare(ctx)
        return e, ctx

    def leggi(self):
        """Legge misure ed elementi. Ritorna la lista delle misure valide e le statistiche."""
        m = self.cb_misure.currentLayer()
        if m is None:
            raise ValueError('Scegli la tabella delle misure (scheda "Origine dei dati").')
        if not self.ex_codice.expression().strip() or not self.ex_q.expression().strip():
            raise ValueError('Indica almeno codice tariffa e quantità (scheda "Origine dei dati").')
        self._cache_fmt = {}
        collegato = self.rb_link.isChecked()
        e = self.cb_elem.currentLayer() if collegato else None
        km, ke = self.cf_chiave_m.currentField(), self.cf_chiave_e.currentField()
        if collegato and (e is None or not km or not ke):
            raise ValueError('Indica il layer degli elementi e i due campi chiave '
                             '(scheda "Origine dei dati").')
        livelli = [c.currentData() for c in self.cb_liv if c.currentData()]

        # ---- elementi
        elementi = {}
        selezionati = None
        if collegato:
            campi_e = [x[2:] for x in livelli if x.startswith('E|')]
            for n_lay, lay in enumerate(self._strati()):
                chiave_l = ke if n_lay == 0 else (ke if lay.fields().indexOf(ke) >= 0 else
                                                  next((f.name() for f in lay.fields()
                                                        if f.name().lower() == 'uuid'), None))
                if not chiave_l:
                    continue
                nomi_l = {f.name().lower() for f in lay.fields()}
                if n_lay == 0:
                    et = self._compila(self.ex_etich, lay)
                else:
                    t_ = self._etichetta_predefinita(lay)
                    et = None
                    if t_:
                        e_ = QgsExpression(t_)
                        c_ = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(lay))
                        e_.prepare(c_)
                        et = (e_, c_)
                fe = self._compila(self.ex_filtro_e, lay)
                if fe and any(c.lower() not in nomi_l for c in fe[0].referencedColumns()
                              if c and not c.startswith('#!')):
                    fe = None      # il filtro usa campi che questo layer non ha
                sel_l = set(lay.selectedFeatureIds()) if self.ck_sel.isChecked() else None
                if sel_l is not None:
                    selezionati = (selezionati or set()) | {(lay.id(), x) for x in sel_l}
                for f in lay.getFeatures():
                    k = f[chiave_l]
                    if self._vuoto(k):
                        continue
                    passa = True
                    if fe:
                        fe[1].setFeature(f)
                        passa = bool(fe[0].evaluate(fe[1]))
                    nome = None
                    if et:
                        et[1].setFeature(f)
                        nome = et[0].evaluate(et[1])
                    elementi[str(k)] = {
                        'fid': f.id(), 'layer': lay, 'passa': passa,
                        'sel': sel_l is None or f.id() in sel_l,
                        'nome': '' if self._vuoto(nome) else str(nome),
                        'campi': dict({c: self._rappresenta(lay, c, f[c]) for c in campi_e
                                       if lay.fields().indexOf(c) >= 0}, layer=lay.name())}
        elif self.ck_sel.isChecked():
            selezionati = set(m.selectedFeatureIds())

        # ---- misure
        ex = {k: self._compila(w_, m) for k, w_ in (
            ('codice', self.ex_codice), ('q', self.ex_q), ('prezzo', self.ex_prezzo),
            ('descr', self.ex_descr), ('um', self.ex_um), ('data', self.ex_data),
            ('filtro', self.ex_filtro_m))}
        campi_m = [x[2:] for x in livelli if x.startswith('M|')]
        et_m = None if collegato else self._compila(self.ex_etich, m)
        dal = self.de_dal.date().toPyDate() if self.ck_dal.isChecked() else None
        al = self.de_al.date().toPyDate() if self.ck_al.isChecked() else None
        if (dal or al) and ex['data'] is None:
            raise ValueError('Per scegliere un periodo indica il campo data (scheda "Origine dei dati").')
        st = {'lette': 0, 'fuori': 0, 'senza_data': 0, 'orfane': 0, 'filtrate': 0, 'senza_cod': 0,
              'non_sel': 0}
        dati = []

        def val(nome, f):
            if ex[nome] is None:
                return None
            e_, c_ = ex[nome]
            c_.setFeature(f)
            v_ = e_.evaluate(c_)
            return None if self._vuoto(v_) else v_

        for f in m.getFeatures():
            st['lette'] += 1
            if ex['filtro'] is not None and not val('filtro', f):
                st['filtrate'] += 1
                continue
            el = None
            if collegato:
                k = f[km]
                el = elementi.get('' if self._vuoto(k) else str(k))
                if el is None:
                    st['orfane'] += 1
                if el is not None and not el['passa']:
                    st['filtrate'] += 1
                    continue
                if el is not None and not el['sel']:
                    st['non_sel'] += 1
                    continue
                if el is None and selezionati is not None:
                    continue
            elif selezionati is not None and f.id() not in selezionati:
                st['non_sel'] += 1
                continue
            d = None
            if ex['data'] is not None:
                try:
                    d = _data(val('data', f))
                except ValueError:
                    d = None
                if d is None:
                    st['senza_data'] += 1
                    if dal or al:
                        st['fuori'] += 1
                        continue
                elif (dal and d < dal) or (al and d > al):
                    st['fuori'] += 1
                    continue
            cod = val('codice', f)
            if cod is None:
                st['senza_cod'] += 1
                continue
            try:
                q = _float(val('q', f)) or 0.0
            except ValueError:
                q = 0.0
            try:
                p = _float(val('prezzo', f))
            except ValueError:
                p = None
            r = {'codice': str(cod), 'q': q, 'prezzo': p, 'descr': val('descr', f),
                 'um': val('um', f), 'data': d, 'mfid': f.id(),
                 'chiave': None if el is None else str(f[km]),
                 'nome': (el['nome'] if el else ('(elemento non trovato)' if collegato else ''))
                 if collegato else '', 'campi': {}}
            if not collegato and et_m is not None:
                et_m[1].setFeature(f)
                n_ = et_m[0].evaluate(et_m[1])
                r['nome'] = '' if self._vuoto(n_) else str(n_)
            for c in campi_m:
                r['campi']['M|' + c] = self._rappresenta(m, c, f[c])
            if el:
                for c, v_ in el['campi'].items():
                    r['campi']['E|' + c] = v_
            dati.append(r)
        self.chiave_fid = {k: (v_['layer'], v_['fid']) for k, v_ in elementi.items()}
        return dati, st, livelli

    # ================================================================ albero
    def aggiorna(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dati, st, livelli = self.leggi()
        except ValueError as err:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, 'Manca qualcosa', str(err))
            return
        except Exception as err:  # errori di espressione in valutazione, ecc.
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, 'Errore', str(err))
            return
        try:
            self.dati = dati
            self._costruisci(dati, livelli)
            self._riassunto(dati, st)
            if self.modo == 'confronto':
                self.confronto.ricostruisci()
            self._salva_impostazioni()
            self._filtra(self.cerca.text())
        finally:
            QApplication.restoreOverrideCursor()

    def _valore_livello(self, r, liv):
        if liv == 'codice':
            return r['codice']
        if liv == 'mese':
            return r['data'].strftime('%Y-%m') if r['data'] else '(senza data)'
        if liv == 'anno':
            return str(r['data'].year) if r['data'] else '(senza data)'
        if liv == 'layer':
            v_ = r['campi'].get('E|layer')
        else:
            v_ = r['campi'].get(liv)
        return '(vuoto)' if self._vuoto(v_) else str(v_)

    def _costruisci(self, dati, livelli):
        t = self.albero
        t.setUpdatesEnabled(False)
        t.clear()
        livelli = [x for x in livelli if x != 'codice'] + ['codice']
        nomi_mese = ['gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio',
                     'agosto', 'settembre', 'ottobre', 'novembre', 'dicembre']
        grassetto = QFont()
        grassetto.setBold(True)
        verde = QBrush(QColor(VERDE))
        destra = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        singole = self.ck_misure.isChecked()

        def etichetta(liv, val):
            if liv == 'mese' and len(val) == 7 and val[4] == '-':
                return '%s %s' % (nomi_mese[int(val[5:]) - 1].capitalize(), val[:4])
            if liv == 'codice':
                return val
            return val

        def nodo(padre, righe, prof):
            liv = livelli[prof]
            gruppi = OrderedDict()
            tot_livello = 0.0
            for r in righe:
                gruppi.setdefault(self._valore_livello(r, liv), []).append(r)
            for chiave in sorted(gruppi, key=_nat):
                rr = gruppi[chiave]
                chiavi = sorted({r['chiave'] for r in rr if r['chiave']})
                mfid = [r['mfid'] for r in rr]
                if liv == 'codice':
                    prezzi = {r['prezzo'] for r in rr}
                    # come nei programmi di computo: ogni misura arrotondata a 2 decimali, poi quantita' x prezzo
                    q = _r(sum(_r(r['q'], 2) for r in rr), 2)
                    if len(prezzi) == 1 and None not in prezzi:
                        p = prezzi.pop()
                        imp = _r(q * p, 2)
                        p_txt = euro(p)
                    else:
                        imp = _r(sum(_r(r['q'] * (r['prezzo'] or 0), 2) for r in rr), 2)
                        p_txt = 'vari'
                    descr = next((r['descr'] for r in rr if r['descr']), '') or ''
                    um = next((r['um'] for r in rr if r['um']), '') or ''
                    it = QTreeWidgetItem(padre if padre else t,
                                         ['%s  %s' % (chiave, str(descr)[:110]), '', str(um),
                                          numero(q), p_txt, euro(imp), str(len(rr)), str(len(chiavi))])
                    it.setToolTip(C_NOME, '%s  %s' % (chiave, descr))
                    it.setFont(C_NOME, grassetto)
                    for c in (C_Q, C_P, C_IMP, C_N, C_EL):
                        it.setTextAlignment(c, destra)
                    it.setData(C_NOME, RUOLO, (chiavi, mfid))
                    it.setData(C_IMP, RUOLO, imp)
                    it.setData(C_Q, RUOLO, 'voce')
                    if singole:
                        for r in sorted(rr, key=lambda r: (_nat(r['nome']), r['data'] or datetime.date.min)):
                            q_r = _r(r['q'], 2)
                            imp_r = _r(q_r * (r['prezzo'] or 0), 2)
                            figlio = QTreeWidgetItem(it, [
                                r['nome'] or 'misura %s' % r['mfid'],
                                r['data'].strftime('%d/%m/%Y') if r['data'] else '', '',
                                numero(q_r), '', euro(imp_r), '', ''])
                            figlio.setToolTip(C_NOME, figlio.text(C_NOME))
                            for c in (C_Q, C_IMP):
                                figlio.setTextAlignment(c, destra)
                            figlio.setData(C_NOME, RUOLO, ([r['chiave']] if r['chiave'] else [], [r['mfid']]))
                            figlio.setData(C_IMP, RUOLO, imp_r)
                            figlio.setData(C_Q, RUOLO, 'misura')
                    tot = imp
                else:
                    it = QTreeWidgetItem(padre if padre else t, [etichetta(liv, chiave)] + [''] * 7)
                    it.setFont(C_NOME, grassetto)
                    it.setForeground(C_NOME, verde)
                    tot = nodo(it, rr, prof + 1)
                    it.setText(C_IMP, euro(tot))
                    it.setFont(C_IMP, grassetto)
                    it.setText(C_N, str(len(rr)))
                    it.setText(C_EL, str(len(chiavi)))
                    for c in (C_IMP, C_N, C_EL):
                        it.setTextAlignment(c, destra)
                    it.setData(C_NOME, RUOLO, (chiavi, mfid))
                    it.setData(C_IMP, RUOLO, tot)
                    it.setData(C_Q, RUOLO, 'gruppo')
                    it.setToolTip(C_NOME, etichetta(liv, chiave))
                tot_livello += tot
            return _r(tot_livello, 2)

        self.totale = nodo(None, dati, 0)
        if t.topLevelItemCount() <= 3:
            for i in range(t.topLevelItemCount()):
                t.topLevelItem(i).setExpanded(True)
        t.setUpdatesEnabled(True)

    def _riassunto(self, dati, st):
        self.lab_cifre['tot'].setText(euro(self.totale) + ' €')
        self.lab_cifre['mis'].setText(str(len(dati)))
        self.lab_cifre['el'].setText(str(len({r['chiave'] for r in dati if r['chiave']}) or
                                         (len(dati) if self.rb_geom.isChecked() else 0)))
        self.lab_cifre['voci'].setText(str(len({r['codice'] for r in dati})))
        p = []
        if self.ck_dal.isChecked() or self.ck_al.isChecked():
            p.append('Periodo: %s %s.' % (
                'dal ' + self.de_dal.date().toString('dd/MM/yyyy') if self.ck_dal.isChecked() else "dall'inizio",
                'al ' + self.de_al.date().toString('dd/MM/yyyy') if self.ck_al.isChecked() else 'a oggi'))
        else:
            p.append('Periodo: tutto.')
        if st['fuori']:
            p.append('%d misure fuori periodo.' % st['fuori'])
        if st['filtrate']:
            p.append('%d escluse dai filtri.' % st['filtrate'])
        if st['non_sel']:
            p.append('%d misure di elementi non selezionati.' % st['non_sel'])
        if st['senza_data'] and not (self.ck_dal.isChecked() or self.ck_al.isChecked()):
            p.append('<span style="color:#c0392b">%d senza data.</span>' % st['senza_data'])
        if st['orfane']:
            p.append('<span style="color:#c0392b">%d non collegate a nessun elemento '
                     '(cerca "elemento non trovato").</span>' % st['orfane'])
        if st['senza_cod']:
            p.append('<span style="color:#c0392b">%d senza codice tariffa.</span>' % st['senza_cod'])
        self.lab_info.setText(' '.join(p))

    def _filtra(self, testo):
        t = self.albero
        testo = (testo or '').strip().lower()

        def visita(item, antenato_ok):
            ok = antenato_ok or not testo or any(testo in item.text(c).lower() for c in (C_NOME, C_DATA))
            figli = False
            for k in range(item.childCount()):
                figli = visita(item.child(k), ok) or figli
            vis = ok or figli
            item.setHidden(not vis)
            if testo and figli and not antenato_ok:
                item.setExpanded(True)
            return vis
        for k in range(t.topLevelItemCount()):
            visita(t.topLevelItem(k), False)
        if testo:
            self.lab_filtrato.setText('Totale filtrato: %s €' % euro(self._totale_visibile()))
        else:
            self.lab_filtrato.setText('')

    def _totale_visibile(self):
        """Somma gli importi delle misure (o delle voci) visibili."""
        tot = 0.0
        t = self.albero

        def visita(item):
            nonlocal tot
            if item.isHidden():
                return
            if item.data(C_Q, RUOLO) == 'voce':
                misure = [item.child(i) for i in range(item.childCount())]
                if misure and any(c.isHidden() for c in misure):
                    tot += sum(c.data(C_IMP, RUOLO) or 0 for c in misure if not c.isHidden())
                else:
                    tot += item.data(C_IMP, RUOLO) or 0
                return
            for i in range(item.childCount()):
                visita(item.child(i))
        for i in range(t.topLevelItemCount()):
            visita(t.topLevelItem(i))
        return _r(tot, 2)

    # ================================================================ mappa
    def _selezione_albero(self):
        self.bt_trova.setEnabled(bool(self.albero.selectedItems()))

    def _elementi_righe(self):
        chiavi, mfid = set(), set()
        for it in self.albero.selectedItems():
            d = it.data(C_NOME, RUOLO)
            if d:
                chiavi.update(d[0])
                mfid.update(d[1])
        return chiavi, mfid

    def trova(self, righe=None):
        chiavi, mfid = righe if isinstance(righe, tuple) else self._elementi_righe()
        per_layer = {}
        if self.rb_link.isChecked():
            for k in chiavi:
                if k in self.chiave_fid:
                    lay, fid = self.chiave_fid[k]
                    per_layer.setdefault(lay, []).append(fid)
        else:
            lay = self.cb_misure.currentLayer()
            if lay is not None and mfid:
                per_layer[lay] = list(mfid)
        per_layer = {l_: f_ for l_, f_ in per_layer.items() if l_.isSpatial()}
        if not per_layer:
            QMessageBox.information(self, 'Trova sulla mappa',
                                    'Le righe scelte non sono collegate a elementi sulla mappa.')
            return
        self._seleziono = True
        try:
            for lay in self._strati() or list(per_layer):
                lay.selectByIds(per_layer.get(lay, []))
        finally:
            self._seleziono = False
        self.ultimi_trovati = per_layer
        if self.iface is None:
            return
        from qgis.core import QgsRectangle, QgsCoordinateTransform
        tela = self.iface.mapCanvas()
        dest = tela.mapSettings().destinationCrs()
        ext = None
        for lay, fids in per_layer.items():
            if self.iface.layerTreeView() is not None:
                nodo = QgsProject.instance().layerTreeRoot().findLayer(lay.id())
                if nodo is not None and not nodo.isVisible():
                    nodo.setItemVisibilityCheckedParentRecursive(True)
            tr = QgsCoordinateTransform(lay.crs(), dest, QgsProject.instance())
            for f in lay.getFeatures(QgsFeatureRequest().setFilterFids(fids)):
                if f.hasGeometry():
                    try:
                        bb = tr.transformBoundingBox(f.geometry().boundingBox())
                    except QgsCsException:
                        continue
                    if ext is None:
                        ext = QgsRectangle(bb)
                    else:
                        ext.combineExtentWith(bb)
        if ext is not None and not ext.isEmpty():
            ext.scale(1.3)
            tela.setExtent(ext)
        elif len(per_layer) == 1:
            (lay, fids), = per_layer.items()
            tela.zoomToFeatureIds(lay, fids)
        elif ext is not None:   # un solo punto: centro senza zoom eccessivo
            tela.setCenter(ext.center())
        tela.refresh()
        for lay, fids in per_layer.items():
            tela.flashFeatureIds(lay, fids)
        tot = sum(len(f_) for f_ in per_layer.values())
        self.iface.messageBar().pushInfo('ComputoXPWE', '%d elementi selezionati (%s)' % (
            tot, ', '.join('%s: %d' % (l_.name(), len(f_)) for l_, f_ in per_layer.items())))

    def _selezione_mappa(self, *_):
        if self._seleziono or not self.ck_sel.isChecked():
            return
        self._timer.start()

    # ================================================================ esportazione riepilogo
    def esporta_csv(self):
        if self.albero.topLevelItemCount() == 0:
            QMessageBox.information(self, 'Esporta riepilogo', 'Premi prima "Aggiorna".')
            return
        casa = QgsProject.instance().homePath() or os.path.expanduser('~')
        nome, _ = QFileDialog.getSaveFileName(self, 'Salva il riepilogo',
                                              os.path.join(casa, 'Riepilogo_contabilita.csv'),
                                              'CSV per Excel (*.csv)')
        if not nome:
            return
        if not nome.lower().endswith('.csv'):
            nome += '.csv'
        self.scrivi_csv(nome)
        if self.iface is not None:
            self.iface.messageBar().pushSuccess('ComputoXPWE', 'Riepilogo salvato: %s' % nome)

    def scrivi_csv(self, nome):
        t = self.albero
        with open(nome, 'w', newline='', encoding='utf-8-sig') as fh:
            w_ = csv.writer(fh, delimiter=';')
            w_.writerow(['Livello'] + COLONNE)
            w_.writerow(['', self.lab_info.text().split('<')[0].strip()] + [''] * 7)

            def visita(item, liv):
                if item.isHidden():
                    return
                w_.writerow([liv] + ['  ' * (liv - 1) + item.text(0)] +
                            [item.text(c) for c in range(1, len(COLONNE))])
                for i in range(item.childCount()):
                    visita(item.child(i), liv + 1)
            for i in range(t.topLevelItemCount()):
                visita(t.topLevelItem(i), 1)
            w_.writerow(['', 'TOTALE', '', '', '', '', euro(self.totale), self.lab_cifre['mis'].text(), ''])

    def closeEvent(self, ev):
        for lay in getattr(self, '_layers_sel', []):
            try:
                lay.selectionChanged.disconnect(self._selezione_mappa)
            except (TypeError, RuntimeError):
                pass
        super().closeEvent(ev)

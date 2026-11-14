# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Finestra 'Esporta computo XPWE' a passi, con profili di lavoro."""
import json
import os

from qgis.PyQt.QtCore import Qt, QDate
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QListWidget,
                                 QListWidgetItem, QStackedWidget, QWidget, QLabel, QPushButton,
                                 QRadioButton, QButtonGroup, QGroupBox, QCheckBox, QLineEdit,
                                 QDateEdit, QComboBox, QInputDialog, QMessageBox, QScrollArea,
                                 QSizePolicy)
from qgis.core import (QgsProject, QgsProcessingContext, QgsProcessingFeatureSourceDefinition,
                       QgsExpression, QgsExpressionContext, QgsExpressionContextUtils,
                       QgsFeatureRequest)
from qgis.gui import QgsMapLayerComboBox, QgsFieldExpressionWidget, QgsFieldComboBox, QgsFileWidget

from .comune import (leggi_impostazione, STILE, testata, spiegazione, titolo_pagina, Registro, Feedback, icona,
                     apri_guida, filtro_vettori, modo_file)

CHIAVE = 'ComputoXPWE'

PASSI = ['Dati', 'Voci e quantità', 'Raggruppamenti e testo', 'Prezzi', 'SAL e periodo',
         'Salva ed esegui']


def _valore_mostrato(testo, lay):
    """Se l'espressione e' solo un campo con menu a tendina (Relazione valore / Mappa valori),
    esporta il valore mostrato (es. CBSC.01) e non quello salvato (es. 1)."""
    t = (testo or '').strip()
    nome = None
    if t.startswith('"') and t.endswith('"') and t.count('"') == 2:
        nome = t[1:-1]
    elif t and t.replace('_', '').isalnum():
        nome = t
    if nome and lay is not None:
        i = lay.fields().indexOf(nome)
        if i >= 0 and lay.editorWidgetSetup(i).type() in ('ValueRelation', 'ValueMap', 'RelationReference'):
            return 'represent_value("%s")' % nome
    return testo


def _pagina(titolo, spiega):
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(22, 16, 22, 12)
    v.addWidget(titolo_pagina(titolo))
    if spiega:
        v.addWidget(spiegazione(spiega))
    return w, v


def _riga(griglia, r, etichetta, widget, aiuto=None):
    lab = QLabel(etichetta)
    lab.setMinimumWidth(170)
    griglia.addWidget(lab, r, 0, Qt.AlignmentFlag.AlignTop if aiuto else Qt.AlignmentFlag.AlignVCenter)
    if aiuto:
        box = QVBoxLayout()
        box.setSpacing(1)
        box.addWidget(widget)
        a = QLabel(aiuto)
        a.setWordWrap(True)
        a.setStyleSheet('color: gray; font-size: 8.5pt;')
        box.addWidget(a)
        griglia.addLayout(box, r, 1)
    else:
        griglia.addWidget(widget, r, 1)


class DialogoEsporta(QDialog):

    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setObjectName('xpwe')
        self.setWindowTitle('ComputoXPWE – Esporta computo (XPWE)')
        self.setWindowIcon(icona('icon_esporta.svg'))
        self.setStyleSheet(STILE)
        self.resize(980, 680)
        self._espr = []          # widget espressione legati al layer delle misure

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(testata('icon_esporta.svg', 'Esporta computo (XPWE)',
                               'Dai dati di QGIS a un computo XPWE per i programmi di computo'))

        corpo = QHBoxLayout()
        corpo.setSpacing(0)
        self.passi = QListWidget()
        self.passi.setObjectName('passi')
        self.passi.setFixedWidth(235)
        for i, p in enumerate(PASSI, 1):
            self.passi.addItem(QListWidgetItem('%d   %s' % (i, p)))
        self.pile = QStackedWidget()
        corpo.addWidget(self.passi)
        corpo.addWidget(self.pile, 1)
        root.addLayout(corpo, 1)

        self._costruisci_pagine()
        root.addWidget(self._barra_bassa())
        self.passi.currentRowChanged.connect(self._vai)
        self.passi.setCurrentRow(0)
        self._carica_profili()
        self._layer_cambiato()

    # ================================================================== pagine
    def _costruisci_pagine(self):
        # ---- 1 Dati
        w, v = _pagina('Quali dati vuoi esportare?',
                       'Scegli la tabella o il layer in cui <b>ogni riga è una misura</b>. '
                       'Per lavorazioni registrate in una tabella separata (es. CONTABILITA) '
                       'usa un layer virtuale che le unisca agli elementi: vedi la Guida, cap. 11.')
        g = QGridLayout()
        self.cb_layer = QgsMapLayerComboBox()
        self.cb_layer.setFilters(filtro_vettori())
        self.cb_layer.layerChanged.connect(self._layer_cambiato)
        _riga(g, 0, 'Tabella / layer delle misure', self.cb_layer)
        self.ck_selez = QCheckBox('Solo gli elementi selezionati')
        g.addWidget(self.ck_selez, 1, 1)
        self.ex_filtro = self._espressione()
        _riga(g, 2, 'Filtro (facoltativo)', self.ex_filtro,
              'Esempio: "stato" <> \'Stralciato\'. Vuoto = tutte le righe.')
        self.lb_conta = QLabel('')
        self.lb_conta.setStyleSheet('color: gray;')
        g.addWidget(self.lb_conta, 3, 1)
        v.addLayout(g)
        v.addStretch(1)
        self.pile.addWidget(w)

        # ---- 2 Voci e quantita
        w, v = _pagina('Quali voci e quante?',
                       'Ogni riga diventa una riga di misura del computo. Scegli se la voce di tariffa '
                       'è scritta in un campo, oppure se ogni elemento genera più voci '
                       '(es. tubo + scavo + ripristino) con una tabella di regole.')
        self.rb_semplice = QRadioButton('Un codice tariffa per ogni riga')
        self.rb_regole = QRadioButton('Più voci per ogni elemento (tabella regole)')
        self.rb_semplice.setChecked(True)
        gr = QButtonGroup(self)
        gr.addButton(self.rb_semplice)
        gr.addButton(self.rb_regole)
        v.addWidget(self.rb_semplice)

        self.box_semplice = QGroupBox('Codice e quantità')
        g = QGridLayout(self.box_semplice)
        self.ex_codice = self._espressione()
        _riga(g, 0, 'Codice tariffa', self.ex_codice,
              'Il campo con il codice della voce, es. "codice".')
        self.ex_quant = self._espressione()
        _riga(g, 1, 'Quantità', self.ex_quant,
              'Un campo o un\'espressione: "quantita", 1, round($area,2)…')
        self.ck_dim = QCheckBox('Usa le dimensioni (parti uguali, lunghezza, larghezza, H/peso: se compilate, la quantità è il loro prodotto;\n'
                                 'se vuote, vale la quantità qui sopra)')
        g.addWidget(self.ck_dim, 2, 1)
        self.ex_pu, self.ex_lung, self.ex_larg, self.ex_h = (self._espressione() for _ in range(4))
        self.box_dim = QWidget()
        gd = QGridLayout(self.box_dim)
        gd.setContentsMargins(0, 0, 0, 0)
        _riga(gd, 0, 'Parti uguali', self.ex_pu)
        _riga(gd, 1, 'Lunghezza', self.ex_lung, 'Es. round($length,2) per prenderla dalla mappa.')
        _riga(gd, 2, 'Larghezza', self.ex_larg)
        _riga(gd, 3, 'H / peso', self.ex_h)
        g.addWidget(self.box_dim, 3, 0, 1, 2)
        self.ck_dim.toggled.connect(self._aggiorna_visibili)
        v.addWidget(self.box_semplice)

        v.addWidget(self.rb_regole)
        self.box_regole = QGroupBox('Tabella regole')
        g = QGridLayout(self.box_regole)
        self.cb_regole = QgsMapLayerComboBox()
        self.cb_regole.setFilters(filtro_vettori())
        _riga(g, 0, 'Tabella regole', self.cb_regole,
              'Una riga per ogni voce da generare. Colonne: codice, filtro, quantita, parti_ug, '
              'lunghezza, larghezza, hpeso, testo.')
        b = QPushButton('Apri la cartella degli esempi')
        b.clicked.connect(lambda: __import__('qgis.PyQt.QtGui', fromlist=['QDesktopServices'])
                          .QDesktopServices.openUrl(__import__('qgis.PyQt.QtCore', fromlist=['QUrl'])
                          .QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'esempi'))))
        g.addWidget(b, 1, 1, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.box_regole)
        self.rb_semplice.toggled.connect(self._aggiorna_visibili)
        v.addStretch(1)
        self.pile.addWidget(self._scorre(w))

        # ---- 3 Raggruppamenti e testo
        w, v = _pagina('Come organizzarlo nel computo?',
                       'I gruppi diventano Super Categorie, Categorie e Sub Categorie. '
                       'Nel programma di computo li vedi come titoli.')
        g = QGridLayout()
        self.ex_g1, self.ex_g2, self.ex_g3 = (self._espressione() for _ in range(3))
        _riga(g, 0, 'Gruppo 1 → Super Categoria', self.ex_g1, 'Es. azienda, lotto, comune.')
        _riga(g, 1, 'Gruppo 2 → Categoria', self.ex_g2, 'Es. stato dei lavori, via.')
        _riga(g, 2, 'Gruppo 3 → Sub Categoria', self.ex_g3)
        self.ex_testo = self._espressione()
        _riga(g, 3, 'Testo della riga di misura', self.ex_testo,
              'Cosa leggere accanto a ogni misura, es. "Comune" || \' - Idrante \' || "Idrante".')
        self.ex_ordine = self._espressione()
        _riga(g, 4, 'Ordina le righe per', self.ex_ordine, 'Vuoto = in ordine di testo.')
        self.ck_unisci = QCheckBox('Riunisci le righe con lo stesso codice in un\'unica voce')
        self.ck_unisci.setChecked(True)
        g.addWidget(self.ck_unisci, 5, 1)
        v.addLayout(g)
        self.box_anteprima = QGroupBox('Anteprima sul primo elemento')
        av = QVBoxLayout(self.box_anteprima)
        self.lb_anteprima = QLabel('')
        self.lb_anteprima.setWordWrap(True)
        self.lb_anteprima.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        av.addWidget(self.lb_anteprima)
        bt = QPushButton('Aggiorna anteprima')
        bt.clicked.connect(self._anteprima)
        av.addWidget(bt, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.box_anteprima)
        v.addStretch(1)
        self.pile.addWidget(self._scorre(w))

        # ---- 4 Prezzi
        w, v = _pagina('Da dove prendere descrizioni e prezzi?',
                       'Puoi usare un prezzario separato (consigliato, si riusa) oppure i campi '
                       'della tabella delle misure.')
        self.rb_prezzario = QRadioButton('Da una tabella prezzario')
        self.rb_campi = QRadioButton('Dalla tabella delle misure')
        self.rb_nessuno = QRadioButton('Nessun prezzo: solo codici e quantità')
        gp = QButtonGroup(self)
        for rb in (self.rb_prezzario, self.rb_campi, self.rb_nessuno):
            gp.addButton(rb)
        self.rb_prezzario.setChecked(True)
        v.addWidget(self.rb_prezzario)
        self.box_prezzario = QGroupBox('Prezzario')
        g = QGridLayout(self.box_prezzario)
        self.cb_prezzario = QgsMapLayerComboBox()
        self.cb_prezzario.setFilters(filtro_vettori())
        self.cb_prezzario.setAllowEmptyLayer(True)
        self.cb_prezzario.setLayer(None)
        _riga(g, 0, 'Tabella prezzario', self.cb_prezzario)
        self.pf = {}
        for r, (k, nome) in enumerate([('P_CODICE', 'Campo codice'), ('P_DESCR', 'Campo descrizione'),
                                       ('P_UM', 'Campo unità di misura'), ('P_PREZZO', 'Campo prezzo'),
                                       ('P_CAPITOLO', 'Campo capitolo (facoltativo)')], 1):
            c = QgsFieldComboBox()
            c.setAllowEmptyFieldName(True)
            self.pf[k] = c
            _riga(g, r, nome, c)
        self.cb_prezzario.layerChanged.connect(self._prezzario_cambiato)
        v.addWidget(self.box_prezzario)
        v.addWidget(self.rb_campi)
        self.box_campi = QGroupBox('Campi della tabella delle misure')
        g = QGridLayout(self.box_campi)
        self.ex_descr, self.ex_um, self.ex_prezzo = (self._espressione() for _ in range(3))
        _riga(g, 0, 'Descrizione', self.ex_descr)
        _riga(g, 1, 'Unità di misura', self.ex_um)
        _riga(g, 2, 'Prezzo unitario', self.ex_prezzo)
        v.addWidget(self.box_campi)
        v.addWidget(self.rb_nessuno)
        for rb in (self.rb_prezzario, self.rb_campi, self.rb_nessuno):
            rb.toggled.connect(self._aggiorna_visibili)
        v.addStretch(1)
        self.pile.addWidget(self._scorre(w))

        # ---- 5 SAL
        w, v = _pagina('Vuoi esportare solo un periodo (SAL)?',
                       'Serve un campo con la data della misura. Lascia vuoto per esportare tutto.')
        g = QGridLayout()
        self.ex_data = self._espressione()
        _riga(g, 0, 'Data della misura', self.ex_data, 'Es. "Data_misura". Facoltativo.')
        self.ck_dal = QCheckBox('Dal')
        self.de_dal = QDateEdit(QDate.currentDate().addMonths(-3))
        self.ck_al = QCheckBox('Al')
        self.de_al = QDateEdit(QDate.currentDate())
        for d in (self.de_dal, self.de_al):
            d.setCalendarPopup(True)
            d.setDisplayFormat('dd/MM/yyyy')
        h = QHBoxLayout()
        h.addWidget(self.ck_dal)
        h.addWidget(self.de_dal)
        h.addSpacing(24)
        h.addWidget(self.ck_al)
        h.addWidget(self.de_al)
        h.addStretch(1)
        g.addWidget(QLabel('Periodo (date comprese)'), 1, 0)
        g.addLayout(h, 1, 1)
        self.ck_data_misura = QCheckBox('Scrivi la data nel campo data della misura')
        self.ck_data_misura.setChecked(True)
        g.addWidget(self.ck_data_misura, 2, 1)
        self.ck_data_testo = QCheckBox('Scrivi la data in fondo al testo di ogni riga')
        self.ck_data_testo.setChecked(True)
        g.addWidget(self.ck_data_testo, 3, 1)
        nota = QLabel('Togli entrambe le spunte per usare la data solo per scegliere il periodo, '
                      'senza riportarla nel computo. Lascia vuoto il campo data per non usarla affatto.')
        nota.setWordWrap(True)
        nota.setStyleSheet('color: gray; font-size: 8.5pt;')
        g.addWidget(nota, 4, 1)
        v.addLayout(g)
        tab = QLabel('<table cellpadding="4" style="margin-top:10px">'
                     '<tr><td><b>Solo il 2° SAL</b></td><td>Dal: giorno dopo il 1° SAL — Al: data del 2° SAL</td></tr>'
                     '<tr><td><b>Cumulativo al 2° SAL</b></td><td>Dal: non spuntato — Al: data del 2° SAL</td></tr>'
                     '<tr><td><b>Tutto</b></td><td>né Dal né Al</td></tr></table>')
        v.addWidget(tab)
        for c in (self.ck_dal, self.ck_al):
            c.toggled.connect(self._aggiorna_visibili)
        v.addStretch(1)
        self.pile.addWidget(w)

        # ---- 6 Salva ed esegui
        w, v = _pagina('Dove salvare il computo?', None)
        g = QGridLayout()
        self.fw = QgsFileWidget()
        self.fw.setStorageMode(modo_file(True))
        self.fw.setFilter('Computo XPWE (*.xpwe)')
        casa = QgsProject.instance().homePath() or os.path.expanduser('~')
        self.fw.setFilePath(os.path.join(casa, 'Computo.xpwe'))
        _riga(g, 0, 'File da creare', self.fw)
        self.le_oggetto = QLineEdit()
        self.le_oggetto.setPlaceholderText('Es. Contabilità idranti – 2° SAL')
        _riga(g, 1, 'Oggetto del lavoro', self.le_oggetto)
        self.ck_apri = QCheckBox('Al termine apri il file nel programma di computo')
        self.ck_apri.setChecked(True)
        g.addWidget(self.ck_apri, 2, 1)
        v.addLayout(g)
        self.registro = Registro()
        v.addWidget(self.registro, 1)
        self.pile.addWidget(w)

    def _scorre(self, w):
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setFrameShape(QScrollArea.Shape.NoFrame)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        s.setWidget(w)
        return s

    def _espressione(self):
        e = QgsFieldExpressionWidget()
        e.setAllowEmptyFieldName(True)
        e.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._espr.append(e)
        return e

    # ================================================================== barra bassa
    def _barra_bassa(self):
        f = QWidget()
        f.setObjectName('barra')
        f.setStyleSheet('QWidget#barra { border-top: 1px solid rgba(95,127,31,0.35); }')
        h = QHBoxLayout(f)
        h.setContentsMargins(14, 8, 14, 10)
        h.addWidget(QLabel('Profilo:'))
        self.cb_profili = QComboBox()
        self.cb_profili.setMinimumWidth(190)
        self.cb_profili.activated.connect(self._usa_profilo)
        h.addWidget(self.cb_profili)
        b = QPushButton('Salva profilo')
        b.setToolTip('Salva tutte le impostazioni con un nome, dentro il progetto QGIS')
        b.clicked.connect(self._salva_profilo)
        h.addWidget(b)
        b = QPushButton('Elimina')
        b.clicked.connect(self._elimina_profilo)
        h.addWidget(b)
        h.addStretch(1)
        b = QPushButton('Guida')
        b.clicked.connect(lambda: apri_guida('esportare'))
        h.addWidget(b)
        self.bt_indietro = QPushButton('‹ Indietro')
        self.bt_indietro.clicked.connect(lambda: self.passi.setCurrentRow(max(0, self.passi.currentRow() - 1)))
        self.bt_avanti = QPushButton('Avanti ›')
        self.bt_avanti.clicked.connect(lambda: self.passi.setCurrentRow(min(len(PASSI) - 1, self.passi.currentRow() + 1)))
        h.addWidget(self.bt_indietro)
        h.addWidget(self.bt_avanti)
        self.bt_esegui = QPushButton('Anteprima e salva…')
        self.bt_esegui.setObjectName('esegui')
        self.bt_esegui.clicked.connect(self.esegui)
        h.addWidget(self.bt_esegui)
        b = QPushButton('Chiudi')
        b.clicked.connect(self.reject)
        h.addWidget(b)
        return f

    # ================================================================== comportamento
    def _vai(self, i):
        self.pile.setCurrentIndex(i)
        self.bt_indietro.setEnabled(i > 0)
        self.bt_avanti.setEnabled(i < len(PASSI) - 1)
        if i == 2:
            self._anteprima()

    def _aggiorna_visibili(self):
        self.box_semplice.setEnabled(self.rb_semplice.isChecked())
        self.box_regole.setEnabled(self.rb_regole.isChecked())
        self.box_dim.setVisible(self.ck_dim.isChecked())
        self.ex_quant.setEnabled(True)
        self.box_prezzario.setEnabled(self.rb_prezzario.isChecked())
        self.box_campi.setEnabled(self.rb_campi.isChecked())
        self.de_dal.setEnabled(self.ck_dal.isChecked())
        self.de_al.setEnabled(self.ck_al.isChecked())

    def _layer_cambiato(self, *_):
        lay = self.cb_layer.currentLayer()
        for e in self._espr:
            e.setLayer(lay)
        if lay is not None:
            n = lay.featureCount()
            s = lay.selectedFeatureCount()
            self.lb_conta.setText('%d righe nella tabella%s' % (n, (', %d selezionate' % s) if s else ''))
            self._indovina(lay)
            pz = self.cb_prezzario.currentLayer()
            if pz is None or pz.id() == lay.id():
                for l_ in QgsProject.instance().mapLayers().values():
                    if l_.id() != lay.id() and 'prezz' in l_.name().lower():
                        self.cb_prezzario.setLayer(l_)
                        self._prezzario_cambiato(l_)
                        break
        else:
            self.lb_conta.setText('')
        self._aggiorna_visibili()

    def _indovina(self, lay):
        """Compila i campi vuoti in base ai nomi delle colonne (anche quelle prese da un join)."""
        campi = [f.name() for f in lay.fields()]

        def trova(*parti, escludi=()):
            for n in campi:
                b = n.lower()
                if any(b == p or b.endswith('_' + p) for p in parti) and not any(x in b for x in escludi):
                    return n
            for n in campi:
                b = n.lower()
                if any(p in b for p in parti) and not any(x in b for x in escludi):
                    return n
            return None

        def metti(w_, testo):
            if testo and not w_.expression().strip():
                w_.setExpression(testo)

        cod = None
        for i, n in enumerate(campi):
            if lay.editorWidgetSetup(i).type() in ('ValueRelation', 'ValueMap') and \
                    any(p in n.lower() for p in ('tarif', 'cod')):
                cod = 'represent_value("%s")' % n
                break
        if cod is None:
            c = trova('codice', 'tariffa')
            cod = '"%s"' % c if c else None
        metti(self.ex_codice, cod)
        c = trova('quantita', "quantita'", 'quant')
        metti(self.ex_quant, '"%s"' % c if c else None)
        for w_, parti in ((self.ex_descr, ('descrizione', 'descr')), (self.ex_um, ('um',)),
                          (self.ex_prezzo, ('prezzo',))):
            c = trova(*parti, escludi=('num', 'uuid'))
            metti(w_, '"%s"' % c if c else None)
        c = trova('data_misura', 'data')
        metti(self.ex_data, '"%s"' % c if c else None)
        pezzi = []
        for p, pre in (('comune', ''), ('comizio', 'Comizio '), ('idrante', 'Idrante '),
                       ('via', ''), ('tratto', 'Tratto ')):
            c = trova(p)
            if c:
                pezzi.append(("'%s' || " % pre if pre else '') + '"%s"' % c)
        if pezzi:
            nota = trova('note', 'nota')
            testo = " || ' - ' || ".join(pezzi)
            if nota:
                testo += " || coalesce(' - ' || \"%s\", '')" % nota
            metti(self.ex_testo, testo)
        dims = [(self.ex_pu, trova('parti_uguali', 'pu', 'par_ug')),
                (self.ex_lung, trova('lunghezza', 'lung')),
                (self.ex_larg, trova('larghezza', 'larg')),
                (self.ex_h, trova('h_peso', 'hpeso', 'altezza', 'peso'))]
        if any(c for _, c in dims):
            for w_, c in dims:
                metti(w_, '"%s"' % c if c else None)
            if not self.ck_dim.isChecked():
                self.ck_dim.setChecked(True)
        c = trova('aziende_in_domanda', 'azienda', 'lotto')
        metti(self.ex_g1, '"%s"' % c if c else None)

    def _prezzario_cambiato(self, lay):
        for c in self.pf.values():
            c.setLayer(lay)
        if lay is None:
            return
        nomi = {f.name().lower(): f.name() for f in lay.fields()}
        indovina = {'P_CODICE': ['codice', 'tariffa', 'cod'], 'P_DESCR': ['descrizione', 'des', 'descr'],
                    'P_UM': ['um', 'unita', 'u_m', 'unita_misura'], 'P_PREZZO': ['prezzo', 'prezzo1', 'importo'],
                    'P_CAPITOLO': ['capitolo', 'cap']}
        for k, cand in indovina.items():
            for c in cand:
                if c in nomi:
                    self.pf[k].setField(nomi[c])
                    break

    def _anteprima(self):
        lay = self.cb_layer.currentLayer()
        if lay is None:
            self.lb_anteprima.setText('Scegli prima la tabella delle misure.')
            return
        f = next(lay.getFeatures(QgsFeatureRequest().setLimit(1)), None)
        if f is None:
            self.lb_anteprima.setText('La tabella è vuota.')
            return
        ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(lay))
        ctx.setFeature(f)

        def val(w):
            t = w.expression()
            if not t.strip():
                return '<i>(vuoto)</i>'
            e = QgsExpression(t)
            v = e.evaluate(ctx)
            if e.hasParserError() or e.hasEvalError():
                return '<span style="color:#c0392b">errore: %s</span>' % (
                    e.parserErrorString() or e.evalErrorString())
            return '<b>%s</b>' % v
        self.lb_anteprima.setText(
            'Super Categoria: %s<br>Categoria: %s<br>Sub Categoria: %s<br>Testo: %s'
            % (val(self.ex_g1), val(self.ex_g2), val(self.ex_g3), val(self.ex_testo)))

    # ================================================================== impostazioni / profili
    def impostazioni(self):
        def lay(cb):
            l_ = cb.currentLayer()
            return l_.name() if l_ else ''
        d = {'layer': lay(self.cb_layer), 'selezionati': self.ck_selez.isChecked(),
             'modo_voci': 'regole' if self.rb_regole.isChecked() else 'semplice',
             'regole': lay(self.cb_regole), 'usa_dim': self.ck_dim.isChecked(),
             'unisci': self.ck_unisci.isChecked(),
             'modo_prezzi': 'prezzario' if self.rb_prezzario.isChecked() else
                            ('campi' if self.rb_campi.isChecked() else 'nessuno'),
             'prezzario': lay(self.cb_prezzario),
             'campi_prezzario': {k: c.currentField() for k, c in self.pf.items()},
             'usa_dal': self.ck_dal.isChecked(), 'dal': self.de_dal.date().toString(Qt.DateFormat.ISODate),
             'usa_al': self.ck_al.isChecked(), 'al': self.de_al.date().toString(Qt.DateFormat.ISODate),
             'data_nel_testo': self.ck_data_testo.isChecked(),
             'data_in_misura': self.ck_data_misura.isChecked(),
             'file': self.fw.filePath(), 'oggetto': self.le_oggetto.text(),
             'apri': self.ck_apri.isChecked()}
        for nome, w in self._mappa_espr().items():
            d[nome] = w.expression()
        return d

    def _mappa_espr(self):
        return {'filtro': self.ex_filtro, 'codice': self.ex_codice, 'quantita': self.ex_quant,
                'pu': self.ex_pu, 'lung': self.ex_lung, 'larg': self.ex_larg, 'hpeso': self.ex_h,
                'g1': self.ex_g1, 'g2': self.ex_g2, 'g3': self.ex_g3, 'testo': self.ex_testo,
                'ordine': self.ex_ordine, 'descr': self.ex_descr, 'um': self.ex_um,
                'prezzo': self.ex_prezzo, 'data': self.ex_data}

    def applica(self, d):
        def trova(nome):
            ls = QgsProject.instance().mapLayersByName(nome) if nome else []
            return ls[0] if ls else None
        lay = trova(d.get('layer'))
        if lay:
            self.cb_layer.setLayer(lay)
        self._layer_cambiato()
        self.ck_selez.setChecked(d.get('selezionati', False))
        (self.rb_regole if d.get('modo_voci') == 'regole' else self.rb_semplice).setChecked(True)
        r = trova(d.get('regole'))
        if r:
            self.cb_regole.setLayer(r)
        self.ck_dim.setChecked(d.get('usa_dim', False))
        self.ck_unisci.setChecked(d.get('unisci', True))
        {'prezzario': self.rb_prezzario, 'campi': self.rb_campi}.get(
            d.get('modo_prezzi'), self.rb_nessuno).setChecked(True)
        p = trova(d.get('prezzario'))
        self.cb_prezzario.setLayer(p)
        self._prezzario_cambiato(p)
        for k, v in (d.get('campi_prezzario') or {}).items():
            if k in self.pf and v:
                self.pf[k].setField(v)
        for nome, w in self._mappa_espr().items():
            w.setExpression(d.get(nome, '') or '')
        self.ck_dal.setChecked(d.get('usa_dal', False))
        self.ck_al.setChecked(d.get('usa_al', False))
        if d.get('dal'):
            self.de_dal.setDate(QDate.fromString(d['dal'], Qt.DateFormat.ISODate))
        if d.get('al'):
            self.de_al.setDate(QDate.fromString(d['al'], Qt.DateFormat.ISODate))
        self.ck_data_testo.setChecked(d.get('data_nel_testo', True))
        self.ck_data_misura.setChecked(d.get('data_in_misura', d.get('data_in_' + 'primus', True)))
        if d.get('file'):
            self.fw.setFilePath(d['file'])
        self.le_oggetto.setText(d.get('oggetto', ''))
        self.ck_apri.setChecked(d.get('apri', True))
        self._aggiorna_visibili()

    def _profili(self):
        testo, ok = (leggi_impostazione('profili', '{}'), True)
        try:
            return json.loads(testo) if ok or testo else {}
        except ValueError:
            return {}

    def _scrivi_profili(self, p):
        QgsProject.instance().writeEntry(CHIAVE, 'profili', json.dumps(p, ensure_ascii=False))

    def _carica_profili(self, seleziona=None):
        p = self._profili()
        self.cb_profili.blockSignals(True)
        self.cb_profili.clear()
        self.cb_profili.addItem('— nessuno —')
        for nome in sorted(p):
            self.cb_profili.addItem(nome)
        if seleziona:
            self.cb_profili.setCurrentText(seleziona)
        self.cb_profili.blockSignals(False)
        ultimo, _ = (leggi_impostazione('ultimo', ''), True)
        if not seleziona and ultimo:
            try:
                self.applica(json.loads(ultimo))
            except ValueError:
                pass

    def _usa_profilo(self, i):
        if i <= 0:
            return
        d = self._profili().get(self.cb_profili.currentText())
        if d:
            self.applica(d)

    def _salva_profilo(self):
        attuale = self.cb_profili.currentText() if self.cb_profili.currentIndex() > 0 else ''
        nome, ok = QInputDialog.getText(self, 'Salva profilo',
                                        'Nome del profilo (es. "Idranti per azienda"):', text=attuale)
        if not ok or not nome.strip():
            return
        p = self._profili()
        p[nome.strip()] = self.impostazioni()
        self._scrivi_profili(p)
        self._carica_profili(nome.strip())
        QMessageBox.information(self, 'Profilo salvato',
                                'Il profilo "%s" è salvato nel progetto.\n'
                                'Ricordati di salvare il progetto QGIS (Ctrl+S).' % nome.strip())

    def _elimina_profilo(self):
        if self.cb_profili.currentIndex() <= 0:
            return
        nome = self.cb_profili.currentText()
        if QMessageBox.question(self, 'Elimina profilo', 'Eliminare il profilo "%s"?' % nome) \
                != QMessageBox.StandardButton.Yes:
            return
        p = self._profili()
        p.pop(nome, None)
        self._scrivi_profili(p)
        self._carica_profili()

    # ================================================================== esecuzione
    def parametri(self):
        lay = self.cb_layer.currentLayer()
        if lay is None:
            raise ValueError('Scegli la tabella delle misure (passo 1).')
        if not self.fw.filePath().strip():
            raise ValueError('Scegli dove salvare il file (passo 6).')
        src = QgsProcessingFeatureSourceDefinition(lay.id(), True) if self.ck_selez.isChecked() else lay
        def rv(w_):
            return _valore_mostrato(w_.expression(), lay)
        p = {'INPUT': src, 'FILTRO': self.ex_filtro.expression(),
             'GRUPPO1': rv(self.ex_g1), 'GRUPPO2': rv(self.ex_g2),
             'GRUPPO3': rv(self.ex_g3), 'TESTO': self.ex_testo.expression(),
             'ORDINE': self.ex_ordine.expression(), 'DATA': self.ex_data.expression(),
             'DATA_NEL_TESTO': self.ck_data_testo.isChecked(),
             'DATA_IN_MISURA': self.ck_data_misura.isChecked(),
             'UNISCI': self.ck_unisci.isChecked(), 'OGGETTO': self.le_oggetto.text(),
             'APRI': False, 'OUTPUT': self.fw.filePath()}
        if self.rb_regole.isChecked():
            if self.cb_regole.currentLayer() is None:
                raise ValueError('Scegli la tabella regole (passo 2).')
            p['REGOLE'] = self.cb_regole.currentLayer()
        else:
            if not self.ex_codice.expression().strip():
                raise ValueError('Indica il campo del codice tariffa (passo 2).')
            p['CODICE'] = rv(self.ex_codice)
            if self.ck_dim.isChecked():
                p.update({'PU': self.ex_pu.expression(), 'LUNG': self.ex_lung.expression(),
                          'LARG': self.ex_larg.expression(), 'HPESO': self.ex_h.expression()})
                if not any(p[k].strip() for k in ('PU', 'LUNG', 'LARG', 'HPESO')):
                    raise ValueError('Hai scelto le dimensioni: compilane almeno una (passo 2).')
                if self.ex_quant.expression().strip():
                    # righe senza dimensioni (es. flange, contatori): vale la quantita' scritta
                    p['QUANTITA'] = self.ex_quant.expression()
            else:
                if not self.ex_quant.expression().strip():
                    raise ValueError('Indica la quantità (passo 2).')
                p['QUANTITA'] = self.ex_quant.expression()
        if self.rb_prezzario.isChecked():
            pz = self.cb_prezzario.currentLayer()
            if pz is None:
                raise ValueError('Scegli la tabella prezzario, oppure un\'altra opzione (passo 4).')
            if not self.pf['P_CODICE'].currentField():
                raise ValueError('Indica il campo codice del prezzario (passo 4).')
            if pz.id() == lay.id():
                # il "prezzario" e' la tabella stessa delle misure: uso i prezzi di ogni riga
                for k, par in (('P_DESCR', 'DESCR'), ('P_UM', 'UM'), ('P_PREZZO', 'PREZZO')):
                    if self.pf[k].currentField():
                        p[par] = '"%s"' % self.pf[k].currentField()
            else:
                p['PREZZARIO'] = pz
                for k, c in self.pf.items():
                    if c.currentField():
                        p[k] = c.currentField()
                # se un codice manca nel prezzario, si usano i dati della riga
                for w_, par in ((self.ex_descr, 'DESCR'), (self.ex_um, 'UM'), (self.ex_prezzo, 'PREZZO')):
                    if w_.expression().strip():
                        p[par] = w_.expression()
        elif self.rb_campi.isChecked():
            p.update({'DESCR': self.ex_descr.expression(), 'UM': self.ex_um.expression(),
                      'PREZZO': self.ex_prezzo.expression()})
        if self.ck_dal.isChecked() or self.ck_al.isChecked():
            if not self.ex_data.expression().strip():
                raise ValueError('Per esportare un periodo indica il campo data (passo 5).')
        if self.ck_dal.isChecked():
            p['DAL'] = self.de_dal.date()
        if self.ck_al.isChecked():
            p['AL'] = self.de_al.date()
        return p

    def esegui(self):
        try:
            p = self.parametri()
        except ValueError as err:
            QMessageBox.warning(self, 'Manca qualcosa', str(err))
            return
        if not self.ex_testo.expression().strip():
            r = QMessageBox.question(
                self, 'Testo delle righe vuoto',
                'Non hai indicato il "Testo della riga di misura" (passo 3).\n\n'
                'Nel computo le misure non diranno a quale elemento si riferiscono '
                '(comune, comizio, idrante…).\n\nVuoi tornare al passo 3 per compilarlo?')
            if r == QMessageBox.StandardButton.Yes:
                self.passi.setCurrentRow(2)
                return
        import processing
        import shutil
        from qgis.core import QgsProcessingUtils
        from qgis.PyQt.QtCore import QUrl
        from qgis.PyQt.QtGui import QDesktopServices
        from .anteprima import AnteprimaComputo

        destinazione = p['OUTPUT']
        if not destinazione.lower().endswith('.xpwe'):
            destinazione += '.xpwe'
        prova = os.path.join(QgsProcessingUtils.tempFolder(), 'anteprima_computoxpwe.xpwe')
        p['OUTPUT'] = prova
        self.passi.setCurrentRow(len(PASSI) - 1)
        self.registro.pulisci()
        self.bt_esegui.setEnabled(False)
        QgsProject.instance().writeEntry(CHIAVE, 'ultimo', json.dumps(self.impostazioni(), ensure_ascii=False))
        ctx = QgsProcessingContext()
        ctx.setProject(QgsProject.instance())
        try:
            processing.run('computoxpwe:computoxpwe_esporta', p, feedback=Feedback(self.registro), context=ctx)
        except Exception as err:
            self.registro.errore('Esportazione non riuscita: %s' % err)
            self.bt_esegui.setEnabled(True)
            return
        self.bt_esegui.setEnabled(True)

        dlg = AnteprimaComputo(prova, 'Anteprima del computo',
                               'Ecco cosa troverai nel programma di computo: controlla prima di salvare',
                               'Salva il computo', 'icon_esporta.svg', self)
        self.anteprima = dlg
        if dlg.exec() != QDialog.DialogCode.Accepted:
            self.registro.info('Anteprima chiusa: nessun file salvato. Correggi le impostazioni '
                               'e premi di nuovo "Anteprima e salva".')
            return
        os.makedirs(os.path.dirname(destinazione) or '.', exist_ok=True)
        shutil.copyfile(prova, destinazione)
        self.registro.barra.setValue(100)
        self.registro.ok('Computo salvato: <a href="%s">%s</a>'
                         % (QUrl.fromLocalFile(destinazione).toString(), destinazione))
        self.ultimo_file = destinazione
        if self.ck_apri.isChecked():
            QDesktopServices.openUrl(QUrl.fromLocalFile(destinazione))

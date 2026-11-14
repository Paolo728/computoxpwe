# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Confronto tra computo di progetto e lavori contabilizzati: quantita', importi e avanzamento."""
import csv
import os
import re
from collections import OrderedDict

from qgis.PyQt.QtCore import Qt, QRectF
from qgis.PyQt.QtGui import QFont, QBrush, QColor, QPainter, QPen
from qgis.PyQt.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QLineEdit,
                                 QTreeWidget, QTreeWidgetItem, QHeaderView, QPushButton,
                                 QStyledItemDelegate, QAbstractItemView, QMessageBox, QFileDialog,
                                 QStyle)
from qgis.core import QgsProject

from .comune import VERDE
from ..algoritmi.esporta import _nat, _r, _float

ARANCIO = '#d9822b'
ROSSO = '#c0392b'
COLONNE = ['Voce / gruppo', 'Avanzamento', 'Progetto €', 'Contabilizzato €', 'Residuo €', 'U.m.',
           'Q. progetto', 'Q. contabilizzata']
K_NOME, K_AV, K_IP, K_IC, K_RES, K_UM, K_QP, K_QC = range(8)
RUOLO = Qt.ItemDataRole.UserRole + 1
RUOLO_TIPO = Qt.ItemDataRole.UserRole + 2

SENZA_GRUPPO = '(senza gruppo)'


def euro(x):
    return '{:,.2f}'.format(x or 0).replace(',', 'X').replace('.', ',').replace('X', '.')


def numero(x):
    if x is None:
        return ''
    t = '{:,.3f}'.format(x).replace(',', 'X').replace('.', ',').replace('X', '.')
    return t[:-1] if t.endswith('0') else t


def _vuoto(v):
    return v is None or str(v).strip() in ('', 'NULL')


def _norm(v):
    return '' if _vuoto(v) else ' '.join(str(v).split()).casefold()


# ===================================================================== calcolo (senza interfaccia)
def campi_progetto(lay):
    """Riconosce una tabella 'Voci di computo' (importata da ComputoXPWE o simile)."""
    if lay is None:
        return None
    nomi = {f.name().lower(): f.name() for f in lay.fields()}

    def c(*cand):
        return next((nomi[x] for x in cand if x in nomi), None)
    d = {'codice': c('codice', 'tariffa', 'cod'), 'q': c('quantita', 'quantità', 'qta'),
         'imp': c('importo', 'importo_progetto'), 'descr': c('des_breve', 'descrizione', 'desc'),
         'um': c('um', 'unita', 'unita_misura'), 'prezzo': c('prezzo', 'prezzo1'),
         'gruppo': c('super_cat', 'supercategoria', 'super_categoria')}
    if not d['codice'] or not d['q'] or not (d['imp'] or d['prezzo']):
        return None
    return d


def leggi_progetto(lay):
    """Righe del computo di progetto: codice, gruppo (Super Categoria), quantita', importo."""
    c = campi_progetto(lay)
    if c is None:
        raise ValueError('La tabella "%s" non sembra un computo di progetto: servono almeno i '
                         'campi codice, quantita e importo (come in "Voci di computo").'
                         % lay.name())
    righe = []
    for f in lay.getFeatures():
        cod = f[c['codice']]
        if _vuoto(cod):
            continue
        try:
            q = _float(f[c['q']]) or 0.0
        except ValueError:
            q = 0.0
        p = None
        if c['prezzo']:
            try:
                p = _float(f[c['prezzo']])
            except ValueError:
                p = None
        imp = None
        if c['imp']:
            try:
                imp = _float(f[c['imp']])
            except ValueError:
                imp = None
        if imp is None:
            imp = _r(q * (p or 0), 2)
        righe.append({'codice': str(cod).strip(), 'q': q, 'imp': imp, 'prezzo': p,
                      'descr': None if not c['descr'] or _vuoto(f[c['descr']]) else str(f[c['descr']]),
                      'um': None if not c['um'] or _vuoto(f[c['um']]) else str(f[c['um']]),
                      'gruppo': None if not c['gruppo'] or _vuoto(f[c['gruppo']]) else str(f[c['gruppo']])})
    return righe


def confronta(progetto, dati, gruppo_di=None):
    """
    progetto   righe di leggi_progetto
    dati       misure contabilizzate (come le legge il visualizzatore)
    gruppo_di  funzione misura -> nome del gruppo; None = confronto solo per voce
    Ritorna OrderedDict {gruppo: [voci]}; ogni voce e' un dizionario con quantita' e importi
    di progetto e contabilizzati. I gruppi si abbinano per nome (maiuscole e spazi non contano).
    """
    gruppi = OrderedDict()
    nomi_g = {}

    def voce(g_nome, cod):
        kg = _norm(g_nome) if gruppo_di else ''
        if kg not in nomi_g:
            nomi_g[kg] = (g_nome or SENZA_GRUPPO) if gruppo_di else ''
        v = gruppi.setdefault(kg, OrderedDict())
        if cod not in v:
            v[cod] = {'codice': cod, 'descr': None, 'um': None, 'q_p': 0.0, 'imp_p': 0.0,
                      'in_progetto': False, 'misure': [], 'q_c': 0.0, 'imp_c': 0.0,
                      'chiavi': set(), 'mfid': set()}
        return v[cod]

    for r in progetto:
        v = voce(r['gruppo'], r['codice'])
        v['in_progetto'] = True
        v['q_p'] += r['q']
        v['imp_p'] += r['imp'] or 0
        v['descr'] = v['descr'] or r['descr']
        v['um'] = v['um'] or r['um']
    # abbinamento dei gruppi: stesso nome; altrimenti l'unico gruppo di progetto che comincia con
    # il nome (o lo contiene), es. "ROSSI MARIO" -> "ROSSI MARIO - CUAA 0123…"
    gruppi_prog = [k for k in gruppi if k]
    abbinati = {}

    def gruppo_progetto(g):
        k = _norm(g)
        if k in abbinati:
            return abbinati[k]
        trovato = g
        if k and k not in gruppi:
            def parola(a, b):      # a contenuto in b come parole intere ("lotto 1" non e' in "lotto 10")
                return re.search(r'(?<!\w)%s(?!\w)' % re.escape(a), b) is not None
            for prova in (lambda p: p.startswith(k) and parola(k, p) or k.startswith(p) and parola(p, k),
                          lambda p: parola(k, p) or parola(p, k)):
                cand = [p for p in gruppi_prog if prova(p)]
                if len(cand) == 1:
                    trovato = nomi_g[cand[0]]
                    break
        abbinati[k] = trovato
        return trovato

    for r in dati:
        g = gruppo_progetto(gruppo_di(r)) if gruppo_di else None
        v = voce(g, str(r['codice']).strip())
        v['misure'].append(r)
        v['descr'] = v['descr'] or r.get('descr')
        v['um'] = v['um'] or r.get('um')
        if r.get('chiave'):
            v['chiavi'].add(r['chiave'])
        v['mfid'].add(r['mfid'])

    risultato = OrderedDict()
    for kg in sorted(gruppi, key=lambda k: (k == _norm(SENZA_GRUPPO), _nat(nomi_g[k]))):
        voci = []
        for cod in sorted(gruppi[kg], key=_nat):
            v = gruppi[kg][cod]
            rr = v.pop('misure')
            if rr:
                # come il programma di computo: misure a 2 decimali, poi quantita' x prezzo
                v['q_c'] = _r(sum(_r(r['q'], 2) for r in rr), 2)
                prezzi = {r['prezzo'] for r in rr}
                if len(prezzi) == 1 and None not in prezzi:
                    v['imp_c'] = _r(v['q_c'] * prezzi.pop(), 2)
                else:
                    v['imp_c'] = _r(sum(_r(_r(r['q'], 2) * (r['prezzo'] or 0), 2) for r in rr), 2)
            v['n_misure'] = len(rr)
            v['q_p'] = _r(v['q_p'], 3)
            v['imp_p'] = _r(v['imp_p'], 2)
            v['avanz'] = (v['imp_c'] / v['imp_p']) if v['imp_p'] else None
            v['residuo'] = _r(v['imp_p'] - v['imp_c'], 2)
            voci.append(v)
        risultato[nomi_g[kg]] = voci
    return risultato


def stato_voce(v):
    if not v['in_progetto']:
        return 'fuori'
    if v['imp_c'] == 0 and v['q_c'] == 0:
        return 'non_iniziata'
    if v['imp_p'] and v['imp_c'] > v['imp_p'] + 0.005:
        return 'oltre'
    if v['imp_p'] and abs(v['imp_c'] - v['imp_p']) <= 0.005:
        return 'completata'
    return 'in_corso'


# ===================================================================== barra di avanzamento
class BarraDelegate(QStyledItemDelegate):
    """Disegna nella colonna 'Avanzamento' una barra: verde fino al 100 %, arancione oltre."""

    def paint(self, painter, option, index):
        valore = index.data(RUOLO)
        tipo = index.data(RUOLO_TIPO)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        if tipo == 'fuori':
            painter.save()
            painter.setPen(QColor(ARANCIO))
            f = QFont(option.font)
            f.setItalic(True)
            painter.setFont(f)
            painter.drawText(option.rect.adjusted(6, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             'fuori progetto')
            painter.restore()
            return
        if valore is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(option.rect.adjusted(6, 5, -60, -5))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#e3e6dc'))
        painter.drawRoundedRect(r, 3, 3)
        quota = max(0.0, min(valore, 1.0))
        if quota > 0:
            piena = QRectF(r)
            piena.setWidth(max(2.0, r.width() * quota))
            painter.setBrush(QColor(ARANCIO if valore > 1.00005 else VERDE))
            painter.drawRoundedRect(piena, 3, 3)
        painter.setPen(QPen(QColor(ARANCIO if valore > 1.00005 else '#333333')))
        painter.drawText(option.rect.adjusted(0, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                         '%d %%' % round(valore * 100))
        painter.restore()

    def sizeHint(self, option, index):
        s = super().sizeHint(option, index)
        s.setWidth(150)
        return s


class BarraTotale(QWidget):
    """Barra grande dell'avanzamento complessivo."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.valore = None
        self.setMinimumHeight(18)
        self.setMaximumHeight(18)

    def imposta(self, valore):
        self.valore = valore
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect().adjusted(0, 1, -1, -1))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#e3e6dc'))
        p.drawRoundedRect(r, 5, 5)
        if self.valore:
            piena = QRectF(r)
            piena.setWidth(r.width() * max(0.0, min(self.valore, 1.0)))
            p.setBrush(QColor(ARANCIO if self.valore > 1.00005 else VERDE))
            p.drawRoundedRect(piena, 5, 5)
        p.end()


# ===================================================================== pannello
class PannelloConfronto(QWidget):
    """Scheda 'Confronto con il progetto' del visualizzatore."""

    MOSTRA = [('Tutte le voci', ''), ('Voci iniziate', 'iniziate'),
              ('Voci non ancora iniziate', 'non_iniziata'), ('Voci oltre il progetto', 'oltre'),
              ('Voci fuori progetto', 'fuori')]

    def __init__(self, visualizzatore):
        super().__init__()
        self.vis = visualizzatore
        self.risultato = None
        self.totali = None
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 14, 6)

        cifre = QHBoxLayout()
        self.lab = {}
        for k, et in (('prog', 'importo di progetto'), ('cont', 'contabilizzato'),
                      ('perc', 'avanzamento'), ('res', 'residuo')):
            box = QVBoxLayout()
            n = QLabel('–')
            n.setStyleSheet('font-size: 16pt; font-weight: 600; color: %s;' % VERDE)
            e = QLabel(et)
            e.setStyleSheet('color: gray;')
            box.addWidget(n)
            box.addWidget(e)
            self.lab[k] = n
            cifre.addLayout(box)
            cifre.addSpacing(20)
        cifre.addStretch(1)
        v.addLayout(cifre)
        self.barra = BarraTotale()
        v.addWidget(self.barra)
        self.lab_info = QLabel('')
        self.lab_info.setWordWrap(True)
        self.lab_info.setStyleSheet('color: gray;')
        v.addWidget(self.lab_info)

        h = QHBoxLayout()
        h.addWidget(QLabel('Confronta per'))
        self.cb_per = QComboBox()
        self.cb_per.addItem('Voce di tariffa', 'voce')
        self.cb_per.addItem('Gruppo, poi voce', 'gruppo')
        self.cb_per.currentIndexChanged.connect(self.ricostruisci)
        h.addWidget(self.cb_per)
        h.addSpacing(10)
        h.addWidget(QLabel('Mostra'))
        self.cb_mostra = QComboBox()
        for t, d in self.MOSTRA:
            self.cb_mostra.addItem(t, d)
        self.cb_mostra.currentIndexChanged.connect(self._filtra)
        h.addWidget(self.cb_mostra)
        self.cerca = QLineEdit()
        self.cerca.setPlaceholderText('Cerca: codice, descrizione, gruppo…')
        self.cerca.setClearButtonEnabled(True)
        self.cerca.textChanged.connect(self._filtra)
        h.addWidget(self.cerca, 1)
        v.addLayout(h)

        t = QTreeWidget()
        t.setColumnCount(len(COLONNE))
        t.setHeaderLabels(COLONNE)
        t.setAlternatingRowColors(True)
        t.setUniformRowHeights(True)
        t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        t.setItemDelegateForColumn(K_AV, BarraDelegate(t))
        hd = t.header()
        hd.setStretchLastSection(True)
        hd.setMinimumSectionSize(40)
        hd.setSectionResizeMode(K_NOME, QHeaderView.ResizeMode.Interactive)
        hd.resizeSection(K_NOME, 250)
        hd.setSectionResizeMode(K_AV, QHeaderView.ResizeMode.Fixed)
        hd.resizeSection(K_AV, 150)
        for c in range(2, len(COLONNE) - 1):
            hd.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        t.itemDoubleClicked.connect(lambda *_: self.trova())
        t.itemSelectionChanged.connect(
            lambda: self.bt_trova.setEnabled(bool(self.albero.selectedItems())))
        self.albero = t
        v.addWidget(t, 1)

        b = QHBoxLayout()
        self.bt_trova = QPushButton('Trova sulla mappa')
        self.bt_trova.setObjectName('esegui')
        self.bt_trova.setToolTip('Seleziona sulla mappa gli elementi dove sono state contabilizzate '
                                 'le voci scelte (anche con doppio clic)')
        self.bt_trova.setEnabled(False)
        self.bt_trova.clicked.connect(lambda *_: self.trova())
        b.addWidget(self.bt_trova)
        x = QPushButton('Espandi tutto')
        x.clicked.connect(self.albero.expandAll)
        b.addWidget(x)
        x = QPushButton('Comprimi')
        x.clicked.connect(self.albero.collapseAll)
        b.addWidget(x)
        b.addStretch(1)
        x = QPushButton('Esporta confronto…')
        x.setToolTip('Salva il confronto in un file CSV da aprire con Excel')
        x.clicked.connect(self.esporta_csv)
        b.addWidget(x)
        v.addLayout(b)

    # ---------------------------------------------------------------- dati
    def _livello_gruppo(self):
        """Il primo livello della scheda Vista, se e' un campo (azienda, lotto, layer…)."""
        c = self.vis.cb_liv[0]
        d = c.currentData()
        if d and (d.startswith('E|') or d.startswith('M|') or d == 'layer'):
            return d, c.currentText()
        return None, None

    def ricostruisci(self, *_):
        lay = self.vis.cb_progetto.currentLayer()
        self.albero.clear()
        self.risultato = None
        liv, nome_liv = self._livello_gruppo()
        per_gruppo = self.cb_per.currentData() == 'gruppo'
        self.cb_per.setItemData(1, 'Raggruppa per il Gruppo scelto nella scheda Vista (%s) e per '
                                'Super Categoria del computo di progetto' % (nome_liv or 'nessuno'),
                                Qt.ItemDataRole.ToolTipRole)
        if lay is None:
            self._azzera('Scegli il computo di progetto nella scheda "Origine dei dati" '
                         '(la tabella "Voci di computo" creata dall\'importazione).')
            return
        if per_gruppo and not liv:
            self._azzera('Per confrontare per gruppo scegli, nella scheda Vista, il Gruppo '
                         '(per esempio azienda o lotto). Si abbina per nome alle Super Categorie '
                         'del computo di progetto.')
            return
        try:
            progetto = leggi_progetto(lay)
        except ValueError as err:
            self._azzera(str(err))
            return
        gruppo_di = (lambda r: self.vis._valore_livello(r, liv)) if per_gruppo else None
        self.risultato = confronta(progetto, self.vis.dati or [], gruppo_di)
        self._disegna(per_gruppo)
        self._filtra()

    def _azzera(self, messaggio):
        for k in self.lab:
            self.lab[k].setText('–')
        self.barra.imposta(None)
        self.lab_info.setText('<span style="color:%s">%s</span>' % (ROSSO, messaggio))

    # ---------------------------------------------------------------- albero
    def _riga(self, padre, testo, um, v, grassetto):
        destra = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        testi = [''] * len(COLONNE)
        testi[K_NOME] = testo
        testi[K_UM] = um or ''
        testi[K_QP] = numero(v['q_p']) if v.get('q_p') is not None and v.get('in_progetto', True) else ''
        testi[K_QC] = numero(v['q_c']) if v.get('q_c') is not None else ''
        testi[K_IP] = euro(v['imp_p']) if v.get('in_progetto', True) else ''
        testi[K_IC] = euro(v['imp_c'])
        testi[K_RES] = euro(v['residuo']) if v.get('in_progetto', True) else ''
        it = QTreeWidgetItem(padre, testi)
        for c in (K_QP, K_QC, K_IP, K_IC, K_RES):
            it.setTextAlignment(c, destra)
        it.setData(K_AV, RUOLO, v.get('avanz'))
        it.setToolTip(K_NOME, testo)
        if grassetto:
            f = QFont()
            f.setBold(True)
            for c in (K_NOME, K_IP, K_IC, K_RES):
                it.setFont(c, f)
        if v.get('in_progetto', True) and v.get('residuo', 0) < -0.005:
            it.setForeground(K_RES, QBrush(QColor(ARANCIO)))
        return it

    def _disegna(self, per_gruppo):
        t = self.albero
        t.setUpdatesEnabled(False)
        verde = QBrush(QColor(VERDE))
        tot_p = tot_c = 0.0
        n = {'fuori': 0, 'oltre': 0, 'non_iniziata': 0, 'completata': 0, 'in_corso': 0}
        imp_fuori = 0.0
        for g, voci in self.risultato.items():
            padre = t
            if per_gruppo:
                in_p = any(v['in_progetto'] for v in voci)
                gp = _r(sum(v['imp_p'] for v in voci), 2)
                gc = _r(sum(v['imp_c'] for v in voci), 2)
                tg = {'imp_p': gp, 'imp_c': gc, 'residuo': _r(gp - gc, 2),
                      'avanz': (gc / gp) if gp else None, 'q_p': None, 'q_c': None,
                      'in_progetto': in_p}
                padre = self._riga(t, g, '', tg, True)
                padre.setForeground(K_NOME, verde)
                padre.setData(K_NOME, RUOLO_TIPO, 'gruppo')
                padre.setData(K_AV, RUOLO_TIPO, 'gruppo' if in_p else 'fuori')
                if not in_p:
                    padre.setToolTip(K_NOME, '%s: gruppo non presente nel computo di progetto' % g)
                chiavi_g, mfid_g = set(), set()
            for v in voci:
                stato = stato_voce(v)
                n[stato] += 1
                if stato == 'fuori':
                    imp_fuori += v['imp_c']
                testo = '%s  %s' % (v['codice'], (v['descr'] or '')[:110])
                it = self._riga(padre, testo, v['um'], v, not per_gruppo)
                it.setToolTip(K_NOME, '%s  %s\n%d misure, %d elementi' % (
                    v['codice'], v['descr'] or '', v['n_misure'], len(v['chiavi'])))
                it.setData(K_NOME, RUOLO, (sorted(v['chiavi']), sorted(v['mfid'])))
                it.setData(K_NOME, RUOLO_TIPO, stato)
                it.setData(K_AV, RUOLO_TIPO, stato)
                if stato == 'fuori':
                    it.setForeground(K_NOME, QBrush(QColor(ARANCIO)))
                if per_gruppo:
                    chiavi_g.update(v['chiavi'])
                    mfid_g.update(v['mfid'])
                tot_p += v['imp_p']
                tot_c += v['imp_c']
            if per_gruppo:
                padre.setData(K_NOME, RUOLO, (sorted(chiavi_g), sorted(mfid_g)))
        if per_gruppo and t.topLevelItemCount() <= 3:
            for i in range(t.topLevelItemCount()):
                t.topLevelItem(i).setExpanded(True)
        t.setUpdatesEnabled(True)

        tot_p, tot_c = _r(tot_p, 2), _r(tot_c, 2)
        self.totali = (tot_p, tot_c)
        perc = (tot_c / tot_p) if tot_p else None
        self.lab['prog'].setText(euro(tot_p) + ' €')
        self.lab['cont'].setText(euro(tot_c) + ' €')
        self.lab['perc'].setText('%d %%' % round(perc * 100) if perc is not None else '–')
        self.lab['perc'].setStyleSheet('font-size: 16pt; font-weight: 600; color: %s;'
                                       % (ARANCIO if perc and perc > 1.00005 else VERDE))
        self.lab['res'].setText(euro(_r(tot_p - tot_c, 2)) + ' €')
        self.barra.imposta(perc)
        p = []
        p.append('Contabilizzato: misure del periodo e dei filtri scelti a sinistra. '
                 'Progetto: "%s".' % self.vis.cb_progetto.currentLayer().name())
        p.append('Voci: %d completate, %d in corso, %d non iniziate.'
                 % (n['completata'], n['in_corso'], n['non_iniziata']))
        if n['oltre']:
            p.append('<span style="color:%s">%d oltre la quantità di progetto.</span>' % (ARANCIO, n['oltre']))
        if n['fuori']:
            p.append('<span style="color:%s">%d fuori progetto (%s €, compresi nel contabilizzato).</span>'
                     % (ARANCIO, n['fuori'], euro(imp_fuori)))
        self.lab_info.setText(' '.join(p))

    def _filtra(self, *_):
        t = self.albero
        testo = (self.cerca.text() or '').strip().lower()
        mostra = self.cb_mostra.currentData()

        def passa_stato(stato):
            if not mostra:
                return True
            if mostra == 'iniziate':
                return stato in ('in_corso', 'completata', 'oltre', 'fuori')
            return stato == mostra

        for i in range(t.topLevelItemCount()):
            top = t.topLevelItem(i)
            if top.data(K_NOME, RUOLO_TIPO) == 'gruppo':
                gruppo_ok = bool(testo) and testo in top.text(K_NOME).lower()
                visibili = 0
                for k in range(top.childCount()):
                    c = top.child(k)
                    ok = passa_stato(c.data(K_NOME, RUOLO_TIPO)) and (
                        not testo or gruppo_ok or testo in c.text(K_NOME).lower())
                    c.setHidden(not ok)
                    visibili += ok
                top.setHidden(visibili == 0)
                if (testo or mostra) and visibili:
                    top.setExpanded(True)
            else:
                ok = passa_stato(top.data(K_NOME, RUOLO_TIPO)) and (
                    not testo or testo in top.text(K_NOME).lower())
                top.setHidden(not ok)

    # ---------------------------------------------------------------- mappa e file
    def trova(self):
        chiavi, mfid = set(), set()
        for it in self.albero.selectedItems():
            d = it.data(K_NOME, RUOLO)
            if d:
                chiavi.update(d[0])
                mfid.update(d[1])
        if not chiavi and not mfid:
            QMessageBox.information(self, 'Trova sulla mappa',
                                    'Per le voci scelte non c\'è ancora nessuna misura contabilizzata.')
            return
        self.vis.trova((chiavi, mfid))

    def esporta_csv(self):
        if self.risultato is None or self.albero.topLevelItemCount() == 0:
            QMessageBox.information(self, 'Esporta confronto', 'Non c\'è ancora nessun confronto da salvare.')
            return
        casa = QgsProject.instance().homePath() or os.path.expanduser('~')
        nome, _ = QFileDialog.getSaveFileName(self, 'Salva il confronto',
                                              os.path.join(casa, 'Confronto_progetto_contabilita.csv'),
                                              'CSV per Excel (*.csv)')
        if not nome:
            return
        if not nome.lower().endswith('.csv'):
            nome += '.csv'
        self.scrivi_csv(nome)
        if self.vis.iface is not None:
            self.vis.iface.messageBar().pushSuccess('ComputoXPWE', 'Confronto salvato: %s' % nome)

    def scrivi_csv(self, nome):
        t = self.albero
        with open(nome, 'w', newline='', encoding='utf-8-sig') as fh:
            w_ = csv.writer(fh, delimiter=';')
            w_.writerow(['Livello', 'Voce / gruppo', 'U.m.', 'Q. progetto', 'Q. contabilizzata',
                         'Importo progetto', 'Importo contabilizzato', 'Avanzamento %', 'Residuo', 'Stato'])
            nomi_stato = {'fuori': 'fuori progetto', 'oltre': 'oltre il progetto', 'completata': 'completata',
                          'in_corso': 'in corso', 'non_iniziata': 'non iniziata', 'gruppo': ''}

            def visita(item, liv):
                if item.isHidden():
                    return
                av = item.data(K_AV, RUOLO)
                w_.writerow([liv, '  ' * (liv - 1) + item.text(K_NOME)] +
                            [item.text(c) for c in (K_UM, K_QP, K_QC, K_IP, K_IC)] +
                            ['' if av is None else ('%.1f' % (av * 100)).replace('.', ','),
                             item.text(K_RES), nomi_stato.get(item.data(K_NOME, RUOLO_TIPO), '')])
                for i in range(item.childCount()):
                    visita(item.child(i), liv + 1)
            for i in range(t.topLevelItemCount()):
                visita(t.topLevelItem(i), 1)
            tp, tc = self.totali
            w_.writerow(['', 'TOTALE', '', '', '', euro(tp), euro(tc),
                         ('%.1f' % (tc / tp * 100)).replace('.', ',') if tp else '', euro(_r(tp - tc, 2)), ''])

# -*- coding: utf-8 -*-
# ComputoXPWE - Copyright (C) 2026 Paolo Murru <murrupaolo.pm@gmail.com>
# Questo programma e' software libero: puoi ridistribuirlo e/o modificarlo secondo i termini
# della GNU General Public License, versione 2 o (a tua scelta) successiva.
"""Anteprima di un computo XPWE: come apparira' nel programma di computo, prima di confermare."""
from collections import OrderedDict

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QFont, QBrush, QColor
from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                                 QTreeWidget, QTreeWidgetItem, QTabWidget, QLineEdit,
                                 QHeaderView, QWidget)

from .comune import STILE, testata, VERDE
from ..algoritmi.importa import leggi_xpwe


def euro(x):
    return '{:,.2f}'.format(x or 0).replace(',', 'X').replace('.', ',').replace('X', '.')


def qta(x):
    if x is None:
        return ''
    return '{:,.2f}'.format(x).replace(',', 'X').replace('.', ',').replace('X', '.')


class AnteprimaComputo(QDialog):
    """Mostra il contenuto di un file XPWE. Ritorna Accepted se l'utente conferma."""

    def __init__(self, percorso, titolo, sottotitolo, testo_conferma, icona_nome, parent=None):
        super().__init__(parent)
        self.setObjectName('xpwe')
        self.setStyleSheet(STILE)
        self.setWindowTitle('ComputoXPWE – Anteprima')
        self.resize(1040, 720)
        info, elenco, voci, righe = leggi_xpwe(percorso)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(testata(icona_nome, titolo, sottotitolo))

        corpo = QWidget()
        v = QVBoxLayout(corpo)
        v.setContentsMargins(18, 12, 18, 8)

        totale = sum(x['importo'] for x in voci)
        n_sc = len({x['super_cat'] for x in voci if x['super_cat']})
        n_misure = sum(1 for r in righe if r['tipo'] in ('misura', 'vedi voce'))
        cifre = QHBoxLayout()
        for valore, etichetta in ((euro(totale) + ' €', 'totale'), (str(n_sc), 'super categorie'),
                                  (str(len(voci)), 'voci di computo'), (str(n_misure), 'righe di misura'),
                                  (str(len(elenco)), 'voci di elenco prezzi')):
            box = QVBoxLayout()
            n = QLabel(valore)
            n.setStyleSheet('font-size: 16pt; font-weight: 600; color: %s;' % VERDE)
            e = QLabel(etichetta)
            e.setStyleSheet('color: gray;')
            box.addWidget(n)
            box.addWidget(e)
            cifre.addLayout(box)
            cifre.addSpacing(18)
        cifre.addStretch(1)
        v.addLayout(cifre)
        if info.get('Oggetto'):
            o = QLabel('Oggetto: ' + info['Oggetto'].replace('\n', ' ')[:220])
            o.setWordWrap(True)
            o.setStyleSheet('color: gray;')
            v.addWidget(o)

        avvisi = []
        misure = [r for r in righe if r['tipo'] in ('misura', 'vedi voce')]
        import re as _re
        solo_data = _re.compile(r'^(del \d\d/\d\d/\d{4})?$')
        if misure and all(solo_data.match((r['descrizione'] or '').strip()) for r in misure):
            avvisi.append('Le righe di misura non hanno testo: nel computo non si capirà a quale '
                          'elemento si riferiscono. Compila "Testo della riga di misura" (passo 3).')
        codici = [e['codice'] or '' for e in elenco]
        if codici and all(c.strip().isdigit() for c in codici):
            avvisi.append('I codici tariffa sono solo numeri (es. %s): probabilmente il campo è un menu '
                          'a tendina e viene esportato il numero salvato. Usa represent_value("campo") '
                          'oppure il campo con il codice vero (passo 2).' % codici[0])
        if voci and abs(totale) < 0.005:
            avvisi.append('Il totale è 0,00 €: non è stato trovato nessun prezzo. Controlla il passo 4 '
                          '(prezzario o campi della tabella delle misure).')
        if avvisi:
            av = QLabel('<br>'.join('⚠ ' + x for x in avvisi))
            av.setWordWrap(True)
            av.setStyleSheet('background: #fff3e0; color: #8a3b00; border-left: 5px solid #e07b00; '
                             'padding: 8px; font-weight: 600;')
            v.addWidget(av)
        self.avvisi = avvisi

        schede = QTabWidget()
        schede.addTab(self._albero(voci, righe), 'Come apparirà nel computo')
        schede.addTab(self._riepilogo(voci), 'Totali per gruppo')
        schede.addTab(self._elenco(elenco, voci), 'Elenco prezzi')
        v.addWidget(schede, 1)
        root.addWidget(corpo, 1)

        barra = QHBoxLayout()
        barra.setContentsMargins(14, 8, 14, 10)
        nota = QLabel('Controlla gruppi, voci e quantità. Se qualcosa non va, torna indietro e '
                      'correggi le impostazioni.')
        nota.setStyleSheet('color: gray;')
        barra.addWidget(nota, 1)
        b = QPushButton('‹ Torna indietro')
        b.clicked.connect(self.reject)
        barra.addWidget(b)
        ok = QPushButton(testo_conferma)
        ok.setObjectName('esegui')
        ok.clicked.connect(self.accept)
        barra.addWidget(ok)
        root.addLayout(barra)

    # -----------------------------------------------------------------
    def _albero(self, voci, righe):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        cerca = QLineEdit()
        cerca.setPlaceholderText('Cerca (azienda, codice, idrante, via…)')
        cerca.setClearButtonEnabled(True)
        v.addWidget(cerca)
        t = QTreeWidget()
        t.setColumnCount(6)
        t.setHeaderLabels(['Gruppo / voce / riga di misura', 'Dimensioni', 'U.m.',
                           'Quantità', 'Prezzo', 'Importo'])
        t.setAlternatingRowColors(True)
        t.setUniformRowHeights(True)
        h = t.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 6):
            h.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        grassetto = QFont()
        grassetto.setBold(True)
        verde = QBrush(QColor(VERDE))
        destra = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        per_voce = {}
        for r in righe:
            per_voce.setdefault(r['n_voce'], []).append(r)
        albero = OrderedDict()
        for x in voci:
            albero.setdefault(x['super_cat'] or '(senza Super Categoria)', OrderedDict()) \
                  .setdefault(x['categoria'] or '', []).append(x)

        for sc, cats in albero.items():
            tot_sc = sum(x['importo'] for lista in cats.values() for x in lista)
            i_sc = QTreeWidgetItem(t, [sc, '', '', '', '', euro(tot_sc)])
            i_sc.setToolTip(0, sc)
            for c in (0, 5):
                i_sc.setFont(c, grassetto)
                i_sc.setForeground(c, verde)
            i_sc.setTextAlignment(5, destra)
            for cat, lista in cats.items():
                padre = i_sc
                if cat:
                    padre = QTreeWidgetItem(i_sc, [cat, '', '', '', '',
                                                   euro(sum(x['importo'] for x in lista))])
                    padre.setFont(0, grassetto)
                    padre.setTextAlignment(5, destra)
                for x in lista:
                    i_v = QTreeWidgetItem(padre, ['%s  %s' % (x['codice'] or '', (x['des_breve'] or '')[:90]),
                                                  '', x['um'] or '', qta(x['quantita']),
                                                  euro(x['prezzo']), euro(x['importo'])])
                    i_v.setFont(0, grassetto)
                    i_v.setToolTip(0, '%s  %s' % (x['codice'] or '', x['des_breve'] or ''))
                    for c in (3, 4, 5):
                        i_v.setTextAlignment(c, destra)
                    for r in per_voce.get(x['n_voce'], []):
                        if r['tipo'] in ('vuota',):
                            continue
                        dims = ' × '.join(d for d in (r['parti_ug'], r['lunghezza'],
                                                      r['larghezza'], r['hpeso']) if d)
                        i_r = QTreeWidgetItem(i_v, [r['descrizione'] or '', dims, '',
                                                    'subtotale' if r['tipo'] == 'parziale'
                                                    else qta(r['quantita']), '', ''])
                        i_r.setTextAlignment(3, destra)
                        if r['tipo'] in ('titolo', 'parziale'):
                            i_r.setForeground(0, QBrush(QColor('gray')))
            i_sc.setExpanded(len(albero) <= 3)

        def filtra(testo):
            testo = testo.strip().lower()

            def visita(item):
                corrisponde = not testo or any(testo in item.text(c).lower() for c in range(6))
                figli = False
                for k in range(item.childCount()):
                    figli = visita(item.child(k)) or figli
                visibile = corrisponde or figli
                item.setHidden(not visibile)
                if testo and figli:
                    item.setExpanded(True)
                return visibile
            for k in range(t.topLevelItemCount()):
                visita(t.topLevelItem(k))
        cerca.textChanged.connect(filtra)
        v.addWidget(t, 1)
        self.albero = t
        return w

    def _riepilogo(self, voci):
        t = QTreeWidget()
        t.setHeaderLabels(['Super Categoria / Categoria', 'Voci', 'Importo'])
        t.setAlternatingRowColors(True)
        t.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        destra = int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        somme = OrderedDict()
        for x in voci:
            s = somme.setdefault(x['super_cat'] or '(senza Super Categoria)', [0, 0.0, OrderedDict()])
            s[0] += 1
            s[1] += x['importo']
            if x['categoria']:
                c = s[2].setdefault(x['categoria'], [0, 0.0])
                c[0] += 1
                c[1] += x['importo']
        for sc, (n, imp, cats) in somme.items():
            i = QTreeWidgetItem(t, [sc, str(n), euro(imp)])
            i.setTextAlignment(1, destra)
            i.setTextAlignment(2, destra)
            for cat, (nc, ic) in cats.items():
                j = QTreeWidgetItem(i, [cat, str(nc), euro(ic)])
                j.setTextAlignment(1, destra)
                j.setTextAlignment(2, destra)
        tot = QTreeWidgetItem(t, ['TOTALE', str(len(voci)), euro(sum(x['importo'] for x in voci))])
        f = QFont()
        f.setBold(True)
        for c in range(3):
            tot.setFont(c, f)
        tot.setTextAlignment(1, destra)
        tot.setTextAlignment(2, destra)
        return t

    def _elenco(self, elenco, voci):
        usate = {x['codice'] for x in voci}
        t = QTreeWidget()
        t.setHeaderLabels(['Codice', 'Descrizione', 'U.m.', 'Prezzo', 'Capitolo', 'Usata'])
        t.setAlternatingRowColors(True)
        t.setRootIsDecorated(False)
        t.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for e in elenco:
            i = QTreeWidgetItem(t, [e['codice'] or '', (e['des_breve'] or '')[:140], e['um'] or '',
                                    euro(e['prezzo']), e['capitolo'] or '',
                                    'sì' if e['codice'] in usate else ''])
            i.setTextAlignment(3, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
        return t

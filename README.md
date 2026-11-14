# ComputoXPWE

**Computi metrici e contabilità lavori tra QGIS e i programmi di computo, tramite il formato XPWE.**
*Bills of quantities and works accounting between QGIS and estimating software, through the XPWE exchange format.*

Autore: **[Paolo Murru](https://www.linkedin.com/in/paolo-murru/)** · Licenza: GNU GPL v2 o successiva

> **Per il cantiere.** Pensato per la contabilità lavori fatta direttamente in cantiere, su infrastrutture lineari (canali, condotte, strade, reti) e puntuali (idranti, pozzetti, pali). Va abbinato a un progetto GIS di gestione dell'opera, pensato per essere caricato e sincronizzato in campo con QField, Mergin Maps o QGIS su tablet: le misure prese in cantiere, elemento per elemento, arrivano nel computo XPWE senza essere ricopiate.
>
> *Designed for works accounting done directly on site, on linear infrastructure (canals, pipelines, roads, networks) and point assets (hydrants, manholes, poles). It is meant to be paired with a GIS project of the works, loaded and synchronised in the field with QField, Mergin Maps or QGIS on a tablet: the measurements taken on site, feature by feature, reach the XPWE estimate without being copied by hand.*

---

## Italiano

Il formato **XPWE** è un formato di scambio dei computi metrici usato da diversi programmi di computo e contabilità lavori. ComputoXPWE porta questo formato dentro QGIS: i computi e le misure diventano dati geografici, e i dati geografici diventano computi.

### Gli strumenti

| Strumento | Cosa fa |
|---|---|
| **Esporta computo (XPWE)** | Ogni elemento di un layer o di una tabella diventa una riga di misura. Codice e quantità da campi o espressioni (`$length`, `$area`), dimensioni (parti uguali × lunghezza × larghezza × H/peso, anche con formule), Super Categorie / Categorie / Sub Categorie, prezzario, più voci per elemento con una tabella di regole, SAL per periodo, anteprima prima del salvataggio, profili di lavoro. |
| **Importa computo (XPWE)** | Legge un computo e crea in QGIS elenco prezzi, voci e righe di misura. Facoltativo: **prepara la contabilità** da fare in campo, collegata con un UUID a uno o più layer (linee, punti, poligoni), con il menu delle voci, la data automatica, la lunghezza o superficie proposta dalla mappa e il totale in euro di ogni elemento. |
| **Visualizzatore contabilità** | Quantità e importi per periodo e per gruppo (lotto, azienda, layer, mese…), ricerca, totale filtrato, **Trova sulla mappa** e selezione dalla mappa, riepilogo CSV. |
| **Confronto progetto / contabilità** | Voce per voce (o per azienda / lotto), quantità e importi di progetto e contabilizzati, barre di avanzamento, residuo, voci oltre o fuori progetto, Trova sulla mappa, CSV. |

### Il flusso di lavoro

1. **Ufficio** – importi il computo di progetto e prepari la contabilità sui layer dell'opera.
2. **Campo** – con **QField** o **Mergin Maps** tocchi un elemento e aggiungi le lavorazioni eseguite, con le loro misure.
3. **Ufficio** – controlli con il visualizzatore ed esporti il **SAL** in XPWE, da aprire nel programma di computo.

I calcoli seguono gli arrotondamenti dei programmi di computo (dimensioni, righe, arrotondamento commerciale).

### Installazione

QGIS → *Plugin → Gestisci e installa plugin → Installa da ZIP*. La guida completa, in italiano, è in *Plugin → ComputoXPWE → Guida*.

### Cosa fa e cosa non fa

- **Cosa fa.** Porta in QGIS il computo di progetto, prepara la tabella per registrare in campo le lavorazioni eseguite su ogni elemento, e trasforma quelle misure in un computo XPWE organizzato, da aprire nel programma di computo e contabilità.
- **Cosa non fa.** Non sostituisce il programma di contabilità: libretto delle misure, registro di contabilità, stati di avanzamento firmati e responsabilità del direttore dei lavori restano nel programma di contabilità e nelle procedure previste. ComputoXPWE porta le misure, non tiene la contabilità ufficiale.
- **Arrotondamenti.** Segue le regole di arrotondamento dei programmi di computo (dimensioni, righe, arrotondamento commerciale). Nelle prove il totale è risultato uguale a quello del programma di computo; su voci con quantità con molti decimali (es. pesi in kg) si possono avere differenze di pochi centesimi. Fa fede il totale del programma di computo.
- **Compatibilità.** Collaudato con computi XPWE salvati da un programma di computo commerciale. Con un programma diverso fai una prova prima di usarlo in un lavoro.
- **Segnalazioni.** Segnalazioni e suggerimenti sono benvenuti.
- **Prerequisiti.** Serve un progetto GIS dell'opera fatto bene (elementi disegnati e divisi come verranno contabilizzati) e un minimo di pratica con QGIS.

---

## English

**XPWE** is a bill-of-quantities exchange format used by several Italian estimating and works-accounting programs. ComputoXPWE brings it into QGIS:

- **Export** any layer or table as an XPWE estimate: quantities from fields or expressions, dimensions, grouping, price list, several items per feature, progress-payment periods, preview before saving.
- **Import** an XPWE estimate as QGIS tables and, optionally, **prepare field accounting**: an accounting table linked by UUID to one or more layers, ready for QField or Mergin Maps, with lengths and areas proposed from the map.
- **Viewer**: quantities and amounts by period and group, search, *find on map* and selection from the map; **comparison with the design estimate**, item by item, with progress bars and remaining amounts.

**What it does not do.** It brings the measurements into the accounting software; it does not replace it. The official measurement book, accounting register, signed progress payments and the works director's responsibilities stay in the accounting software and procedures. Rounding follows the usual estimating-software rules (in tests totals matched; a few cents may differ on quantities with many decimals). Tested with XPWE files saved by a commercial estimating program; with a different program, run a test first.


# TradingHelper

> **Outil expérimental et éducatif. Ceci n'est pas un conseil en investissement.**

Outil d'aide au trading **100 % GitHub** : GitHub Actions récupère chaque soir de bourse les cours
journaliers (yFinance), entraîne et évalue des stratégies (baselines et modèles d'IA) face au hasard
et au Buy & Hold, fait vivre des portefeuilles fictifs, et publie un dashboard statique sur GitHub Pages.
Aucun ordre réel n'est jamais passé.

Le projet est développé en **Spec-Driven Development** : voir [`specs/`](specs/README.md),
la [constitution](specs/00-constitution.md) et la [roadmap](specs/roadmap.md).

## Installation

Prérequis :
- [uv](https://docs.astral.sh/uv/) : il installe lui-même Python 3.12 (fixé par `.python-version`) ;
- Node.js 22 LTS pour le dashboard (fixé par `dashboard/.nvmrc`). Si une autre version de Node est déjà
  installée, utiliser un gestionnaire de versions comme [fnm](https://github.com/Schniz/fnm) :
  `fnm install 22`, puis `fnm use` dans `dashboard/`.

```bash
uv sync                                   # dépendances Python (verrouillées par uv.lock)
cd dashboard && npm ci                    # dépendances du dashboard (verrouillées par package-lock.json)
```

Vérifier l'installation :

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy --strict src/ && uv run pytest
uv run pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov=tradinghelper.portfolio --cov-fail-under=90  # seuil CI (F04, F07)
cd dashboard && npm run lint && npm run typecheck && npm run build && npm run check:dist
```

## Commandes `th`

La CLI `th` expose une commande par étape du pipeline. Les commandes disponibles aujourd'hui :

| Commande | Effet |
|---|---|
| `uv run th --help` | Liste les commandes. |
| `uv run th version` | Affiche la version du package (`tradinghelper X.Y.Z`). |
| `uv run th ingest` | Télécharge les cours journaliers (yfinance) de l'univers et du benchmark. |
| `uv run th validate` | Vérifie les fichiers de prix (règles bloquantes et avertissements), sans les modifier. |
| `uv run th export` | Produit les fichiers JSON du dashboard dans `dashboard/public/data/`, sans modifier les données. |
| `uv run th schemas` | Régénère les JSON Schemas de `schemas/` depuis `src/tradinghelper/schemas.py`. |
| `uv run th backtest random` | Simule les baselines et N random traders ; écrit `data/backtests/baselines.json`. |
| `uv run th train` | Entraîne les familles ML (walk-forward, métriques OOS, modèle final) ; écrit chaque modèle dans `models/registry/` en statut `candidate`. |
| `uv run th promote` | Compare le dernier candidat de chaque famille au champion ; le promeut s'il remplit les trois conditions. |
| `uv run th paper` | Avance les portefeuilles fictifs jusqu'à la dernière séance et publie les signaux du jour (`data/portfolios/`, `data/signals/`). |
| `uv run th commit-message --kind daily --since T0` | Affiche le message de commit des données d'un run démarré à `T0` (utilisé par les workflows, voir [Mise en service](#mise-en-service)). |

`th export` produit aussi les portefeuilles, les modèles et la santé du pipeline, affichés par les pages
Portefeuilles, Modèles et Santé du [dashboard](#dashboard).

### `th ingest`

Télécharge les barres journalières OHLCV de tous les tickers de `config/universe.yaml` et du benchmark
dans `data/raw/prices/{SYMBOLE}.json` (une barre par ligne, format canonique du
[contrat §2](specs/03-data-contracts.md)).

- **Premier run** : historique complet depuis le `start` de chaque ticker (le benchmark démarre au plus
  ancien `start`).
- **Runs suivants** : seules les séances manquantes sont téléchargées, avec un recouvrement de 5 séances
  pour détecter les révisions. Un split ou un dividende qui modifie l'historique ajusté déclenche une
  réécriture complète du fichier, signalée dans le rapport (`history_rewritten`).
- Seules les séances NYSE clôturées depuis au moins 30 minutes sont écrites (demi-séances comprises).
- Un ticker à jour ne déclenche aucun appel réseau : relancer `th ingest` est sans effet.

```bash
uv run th ingest                                          # run quotidien
uv run th ingest --symbols AAPL,MSFT                      # seulement ces symboles
uv run th ingest --symbols AAPL --full                    # re-télécharge tout l'historique d'AAPL
uv run th ingest --symbols AAPL --full --start 2015-01-01 # backfill depuis une date
```

`--full` **remplace** le fichier depuis `--start` (défaut : `start` de l'univers) ; c'est aussi le moyen
de réparer un fichier corrompu, qu'un run ordinaire refuse d'écraser. Attention : un `--start` postérieur
au début actuel du fichier tronque l'historique.

Codes de sortie :

| Code | Signification |
|---|---|
| `0` | Au moins un ticker mis à jour, ou rien à faire (jour férié, déjà à jour). |
| `1` | Tous les tickers tentés ont échoué. |
| `2` | Configuration ou arguments invalides (aucun appel réseau n'est fait). |

Quand un fichier a été modifié ou qu'un ticker a échoué, `th ingest` ajoute une entrée à la section
`ingest` du rapport `data/runs/{AAAA-MM-JJ}.json`, nommé d'après la dernière séance clôturée
([contrat §6](specs/03-data-contracts.md)). Un run sans rien à signaler n'écrit aucun rapport.

Le dossier de données est `data/` à la racine du dépôt, ou celui indiqué par la variable
d'environnement `TH_DATA_DIR`.

### `th validate`

Vérifie chaque fichier de `data/raw/prices/` **sans le modifier** et sans appel réseau, avant que les
données n'alimentent les modèles.

- **Règles bloquantes** (sur tout l'historique) : fichier illisible ou non conforme au
  [contrat §2](specs/03-data-contracts.md), symbole différent du nom du fichier, fichier vide, dates non
  strictement croissantes, date hors séance NYSE ou postérieure à la dernière séance clôturée, prix `<= 0`
  ou non fini, prix non arrondi à 4 décimales, volume négatif, `low`/`high` incohérents avec `open`/`close`.
  Toutes les violations sont listées sur stderr, une par ligne : `SYMBOLE DATE règle: détail`.
- **Avertissements** (n'arrêtent rien) : séances manquantes (regroupées en plages), variation journalière de
  plus de 40 % (en log-rendement, soit +40 % ou −28,6 %), volume nul, fichier périmé (dernière barre
  antérieure à 3 séances), symbole de l'univers sans fichier. Les trois premiers ne portent que sur les
  10 dernières séances, sauf avec `--all-history`.
- Un fichier dont le symbole n'est plus dans l'univers n'est soumis qu'aux règles bloquantes.

```bash
uv run th validate                       # run quotidien (après th ingest)
uv run th validate --symbols AAPL,MSFT   # seulement ces fichiers (les autres sont ignorés)
uv run th validate --all-history         # avertissements sur tout l'historique (audit)
```

Codes de sortie :

| Code | Signification |
|---|---|
| `0` | Aucune règle bloquante violée (avertissements possibles, ou aucun fichier de prix). |
| `1` | Au moins une règle bloquante violée : le daily ne commite pas (F10). |
| `2` | Configuration ou arguments invalides. |

`th validate` ajoute une entrée à la section `validate` du rapport `data/runs/{AAAA-MM-JJ}.json` si ce rapport
existe déjà (écrit par `th ingest` le même jour) ou s'il y a une violation ; sinon (jour férié, 2e run) il
n'écrit aucun rapport. Un rapport existant illisible n'est jamais écrasé. Pour réparer un fichier en
violation : `uv run th ingest --symbols X --full`.

### `th export`

Transforme les données du dépôt en fichiers JSON compacts pour le dashboard
([contrat §7](specs/03-data-contracts.md)), **sans modifier** `data/` ni le registre de modèles, et sans
appel réseau.

Sources lues : les prix (`data/raw/prices/`), les 10 derniers rapports de run (`data/runs/`), les signaux
(`data/signals/`, dont `data/signals/latest.json`), les portefeuilles fictifs (`data/portfolios/`), le backtest
de référence (`data/backtests/baselines.json`) et le registre de modèles (`models/registry/`, ou le dossier de
`TH_MODELS_DIR`). Une source absente donne une section vide ; une source illisible ou hors contrat fait
échouer l'export (code 1). Seuls les portefeuilles des stratégies de `config/strategies.yaml` (actives ou non)
sont exportés, et seules les model cards des modèles non supprimés.

Fichiers produits :

- `manifest.json` : date des données (`data_as_of`, celle du symbole le plus en retard), SHA git, symboles,
  stratégies exportées (modèle champion et Sharpe hors échantillon) et empreinte de chaque fichier (le
  dashboard s'en sert pour invalider son cache) ;
- `overview.json` : dernier cours, variation du jour et 60 dernières clôtures par symbole ; classement des
  stratégies (baselines comprises), meilleure stratégie sur 30 jours et derniers signaux avec leur modèle ;
- `tickers/{SYMBOLE}.json` : OHLCV, SMA 20/50/200, bandes de Bollinger, RSI 14 et signaux BUY/SELL ;
- `portfolios/{strategy_id}.json` : courbes d'equity et de drawdown, positions, 250 derniers trades,
  événements (dont les changements de modèle) et métriques live calculées par le moteur de backtest ;
- `models.json` : model cards (métriques hors échantillon, calibration), statut et promotion de chaque modèle,
  distribution des random traders ;
- `health.json` : fraîcheur de chaque symbole, résumé des 10 derniers rapports de run (dont `th paper`),
  avertissements qualité.

`models.json` est toujours produit, vide sans registre ni backtest de référence. Le JSON est minifié et les
nombres arrondis (prix à 4 décimales, montants à 2, ratios et métriques à 4, RSI à 2).

```bash
uv run th export                       # vers dashboard/public/data/ (dossier par défaut)
uv run th export --out /tmp/export     # vers un autre dossier
```

Le dossier de sortie est **reconstruit entièrement** à chaque run : il est écrit à côté, puis remplace
l'ancien, si bien qu'aucun fichier obsolète ne subsiste et qu'un échec laisse l'export précédent intact.
Par sécurité, `--out` refuse la racine du dépôt, le dossier de données, un fichier, ou un dossier non vide
qui ne contient pas de `manifest.json` (il ne s'agit pas d'un export précédent).

Codes de sortie :

| Code | Signification |
|---|---|
| `0` | Export écrit ; un résumé (fichiers, taille, date des données) est affiché. |
| `1` | Un fichier source est illisible ou hors contrat : chaque fichier fautif est cité sur stderr et aucun fichier n'est écrit. |
| `2` | Configuration invalide ou dossier de sortie refusé. |

Les types TypeScript du dashboard (`dashboard/src/types/`) sont générés depuis `schemas/` par
`npm run gen:types` (dans `dashboard/`) : à relancer après `uv run th schemas`. La CI échoue s'ils ne
sont pas à jour.

### `th backtest random`

Simule les baselines (F05) et une distribution de random traders sur la période de référence, puis écrit
`data/backtests/baselines.json` ([contrat §8](specs/03-data-contracts.md)), commité chaque semaine
([ADR 0003](specs/adr/0003-backtests-de-reference-commites.md)). Lecture seule sur les prix, sans réseau.

- Baselines simulées : `buy_hold` (toujours, c'est la référence de `excess_vs_buy_hold`) et chaque entrée active
  de `config/strategies.yaml` dont le type est une baseline (`buy_hold`, `buy_hold_spy`, `random_trader`,
  `sma_cross`).
- Random traders : seeds `0` à `N-1`, chacun tirant au sort, à chaque séance et pour chaque ticker, un achat ou une
  vente avec la probabilité `--p-trade`. Le fichier garde la valeur brute de chaque métrique par seed et ses
  percentiles 5/25/50/75/95, qui servent à classer une stratégie face au hasard.
- Période par défaut : de la première séance située `train_years` ans (`config/backtest.yaml`, 5 par défaut) après
  le début des données jusqu'à la dernière date, c'est-à-dire la période out-of-sample du walk-forward de F06.

```bash
uv run th backtest random                                   # 100 seeds, p_trade 0.1, période par défaut
uv run th backtest random --n 20 --p-trade 0.2              # distribution plus petite, plus active
uv run th backtest random --start 2022-01-03 --end 2024-12-31
```

| Option | Défaut | Effet |
|---|---|---|
| `--n` | `100` | Nombre de random traders (seeds `0..N-1`). |
| `--p-trade` | `0.1` | Probabilité de tirage par ticker et par séance, dans `]0, 1]`. |
| `--start` | période de référence | Début (`YYYY-MM-DD`), ramené à la séance suivante si besoin. |
| `--end` | dernière date des données | Fin (`YYYY-MM-DD`), bornée aux données. |

Codes de sortie :

| Code | Signification |
|---|---|
| `0` | Fichier écrit ; un résumé (période, CAGR et Sharpe de chaque baseline, médiane des random traders) est affiché. |
| `1` | Données de prix inutilisables (fichiers cités sur stderr) ou échec d'un run : le fichier existant est inchangé. |
| `2` | Argument invalide (`--n < 1`, `--p-trade` hors `]0, 1]`, date invalide, `--start` après `--end`, aucune séance dans la période) ou configuration invalide (entrée de `config/strategies.yaml` incorrecte, par exemple `id` différent de `random_s{seed}`). |

À données, configuration et options identiques, deux exécutions produisent le même fichier octet pour octet (horodatage
mis à part). Les tirages d'un random trader dépendent de la liste triée des tickers de l'univers : ajouter ou
retirer un ticker décale les tirages des tickers qui le suivent dans l'ordre alphabétique et change les poids
(`1/N` sur les tickers détenus). Les trajectoires de tous les seeds, et donc la distribution, changent même sans
nouvelle donnée de prix.

### `th train` et `th promote`

F06 entraîne chaque semaine les familles de modèles ML déclarées dans `config/strategies.yaml` (entrées de type
`ml_classifier`, famille v1 : `lgbm_dir5`, LightGBM sur les 28 features de F03, label « hausse à 5 séances ») puis
décide quel modèle trade. Aucune commande ne lit le réseau ni n'écrit dans `data/`.

```bash
uv run th train                       # toutes les familles actives
uv run th train --family lgbm_dir5    # une seule famille
uv run th backtest random             # distribution de référence de la même période (requis par th promote)
uv run th promote                     # évalue le dernier candidat de chaque famille active
```

**`th train`** charge les prix, construit les features une fois, puis pour chaque famille :

1. lance un walk-forward (F04) sur la période de référence de `th backtest random` : `train_years` ans
   d'entraînement (`config/backtest.yaml`), segments de test de `test_months` mois (3 par défaut), validation
   temporelle des `val_months` derniers mois de chaque fenêtre avec purge et early stopping ;
2. calcule les métriques out-of-sample : financières (F04), ML (AUC, log-loss, accuracy) et calibration ;
3. entraîne le modèle final sur les `train_years` dernières années ;
4. écrit `models/registry/{model_id}/` (`model.txt`, `model_card.json`, `oos_equity.json`) et l'ajoute à
   `registry.json` en statut `candidate`, dans une même opération atomique.

`model_id` = `{famille}_{AAAAMMJJ}_{6 hex}` (empreinte des données, de la recette et du code) : relancer `th train`
sur les mêmes données ne réécrit rien. À données, configuration, seed et plateforme identiques, deux entraînements
produisent les mêmes octets.

**`th promote`** compare le candidat le plus récent de chaque famille au champion. Il est promu si et seulement si :

1. il bat le champion (Sharpe recalculé sur la période commune des deux courbes OOS ; à recette identique, une
   égalité suffit) ; sans champion, la condition est remplie ;
2. son Sharpe OOS est au moins au percentile 0,75 de la distribution des random traders de
   `data/backtests/baselines.json` (même période, mêmes données et même config, vérifiées avant toute écriture) ;
3. son `excess_vs_buy_hold` est strictement positif.

Cycle de vie dans `registry.json` (seule source du statut ; une model card est immuable) : `candidate` → `champion`
s'il est promu, l'ancien champion passant `retired` (événement ajouté à `history`, lu par F07) ; un candidat non
promu reste `candidate`, puis passe `retired` quand un candidat évalué a plus de 28 jours d'avance sur lui. Seuls les
5 modèles les plus récents d'une famille gardent leur dossier, le champion étant toujours conservé ; les autres
restent dans le registre, marqués `deleted`. Relancer `th promote` sans nouveau candidat ne change rien.

| Option | Défaut | Effet |
|---|---|---|
| `--family` | toutes les familles actives | `id` de l'entrée `ml_classifier` (égal à sa famille). |

Variable d'environnement : `TH_MODELS_DIR` remplace `models/registry/` (essais locaux, tests).

Codes de sortie (les deux commandes) :

| Code | Signification |
|---|---|
| `0` | Succès, **promu ou non** ; un résumé (période OOS, Sharpe, AUC, conditions non remplies) est affiché. |
| `1` | Données de prix inutilisables, échec d'entraînement (segment nommé), `model.txt` de 2 Mo ou plus, `model_id` existant avec un autre contenu, registre ou `baselines.json` absent, illisible ou incohérent, famille sans modèle : rien n'est écrit (les familles déjà entraînées restent écrites). |
| `2` | Famille inconnue ou inactive, aucune entrée `ml_classifier` active, `params` invalides (configuration). |

### `th paper`

F07 fait vivre un portefeuille fictif par stratégie active de `config/strategies.yaml` (baselines et modèles ML) et
publie ses signaux du jour. Aucun ordre réel n'est passé ; la commande ne lit pas le réseau et ne prend pas d'argument.

```bash
uv run th ingest     # cours du jour
uv run th paper      # avance les portefeuilles jusqu'à D, dernière séance des données, et publie les signaux de D
```

Pour chaque stratégie active, `th paper` reprend le portefeuille `data/portfolios/{strategy_id}.json` là où il
s'était arrêté (`as_of`) et simule avec le moteur de backtest chaque séance jusqu'à `D` : les ordres décidés à la
clôture d'une séance sont exécutés à l'ouverture de la suivante, splits et dividendes compris. Les séances déjà
simulées ne sont jamais réécrites. Il écrit ensuite, dans cet ordre :

1. `data/signals/{D}.json` : un signal BUY, HOLD ou SELL par stratégie et par symbole, tiré de la décision prise par le
   moteur à `D` (BUY/SELL ⇔ ordre en attente pour l'ouverture suivante), avec le poids cible ; une stratégie ML y ajoute
   sa confiance, les features qui l'expliquent et le `model_id` du champion. Les signaux des autres stratégies déjà
   présents pour `D` sont conservés ;
2. `data/signals/latest.json` : copie du fichier de signaux le plus récent ;
3. les portefeuilles modifiés, puis une entrée dans le rapport de run `data/runs/{S}.json`.

Un fichier n'est réécrit que si son contenu change : relancer la commande le même soir, ou un jour férié, ne modifie
rien.

- **Création et `inception`.** Une stratégie sans fichier en reçoit un, avec le capital initial de
  `config/backtest.yaml`. Sa première séance est la clé facultative `inception` de son entrée (une séance NYSE, `D` par
  défaut). Une date passée est refusée (code `2`) : pas de backfill rétroactif. Une date future crée un portefeuille en
  attente, qui ne publie rien avant `inception`. Une fois le fichier créé, il fait foi : changer `inception` ou le
  capital dans la config est sans effet sur lui.
- **Rattrapage.** Après un cron manqué ou une stratégie réactivée, la séance suivante rejoue toutes les séances
  manquantes jusqu'à `D` avec les données, la config et le **champion courant**, même si un autre modèle était
  champion à ces dates : c'est la seule forme de rattrapage, et elle ne publie pas de signaux pour les séances manquées.
- **Changement de champion.** Quand `th promote` change le champion d'une famille ML, le portefeuille garde son
  `strategy_id` et reçoit un événement `model_switch` (ancien et nouveau `model_id`) à la première séance simulée avec
  le nouveau modèle.
- **Stratégie désactivée.** Avec `active: false` (ou retirée de la config), le portefeuille n'est plus avancé et reste
  tel quel. Pour repartir de zéro, supprimer `data/portfolios/{strategy_id}.json` (commit humain) : la prochaine
  exécution le recrée à `inception`.
- **Isolation.** Une stratégie en échec (modèle illisible, champion disparu, erreur du moteur, fichier corrompu) garde
  son portefeuille et ses signaux ; les autres avancent normalement.

Une ligne par stratégie est affichée (`statut, N séance(s), as_of`), puis l'état des signaux de `D`.

Codes de sortie :

| Code | Signification |
|---|---|
| `0` | Succès, y compris quand rien n'a changé (jour férié, relance). |
| `1` | Données de prix inutilisables (rien n'est écrit hors du rapport de run) ou au moins une stratégie en échec (les autres sont écrites normalement) ; chaque échec est décrit sur stderr. |
| `2` | Configuration invalide (`params`, `inception` passée ou hors séance) : rien n'est écrit. |

### Configuration

Toute commande (sauf `th schemas`) charge et valide `config/universe.yaml`, `config/backtest.yaml` et `config/strategies.yaml`.
Une configuration invalide arrête `th` avec le code de sortie **2** et un message indiquant
le fichier, le champ et la raison, par exemple :

```
Erreur de configuration : config/universe.yaml: tickers: symbole dupliqué 'AAPL' (positions 0 et 3)
```

Le dossier de configuration est cherché dans cet ordre : variable d'environnement `TH_CONFIG_DIR`,
puis `config/` à la racine du dépôt (trouvée en remontant depuis le dossier courant).

## Moteur de backtest

F04 fournit le moteur sous forme d'**API Python** ; F05 l'utilise pour `th backtest random`.

```python
from tradinghelper.backtest import engine, metrics, walk_forward
from tradinghelper.data.storage import load_market_data

market = load_market_data(root, universe, calendar=calendar, last_session=last_session)
state = engine.run(strategy, market, start, end, config)          # PortfolioState (contrat §3)
state = engine.run(strategy, market, None, later, config, state)  # reprise incrémentale (F07)
scores = metrics.compute(state.equity_curve, state.trades, benchmark_adj_close)
result = walk_forward.run(factory, market, start, end, config, train_years=5, test_months=3, step_months=3)
```

- Une décision prise à la clôture de `t` est exécutée à l'ouverture de la séance suivante, frais et slippage compris
  (`config/backtest.yaml`) ; les dividendes sont versés en cash, les splits ajustés à la reprise (ADR 0002).
- Une stratégie ne voit que les données `<= t` (lire au-delà lève `LookAheadError`) ; toute nouvelle stratégie doit
  passer le harnais `tests/support/look_ahead.py::assert_no_look_ahead`.
- Deux runs identiques donnent le même état (aucun aléa dans le moteur) ; la couverture de `backtest/` et
  `strategies/` doit rester ≥ 90 % (seuil vérifié en CI).

## Dashboard

URL publique : <https://gasthorn.github.io/TradingHelper/>, publiée par GitHub Actions après chaque
run de données (voir [Mise en service](#mise-en-service)).

Site statique (Vite, TypeScript, Preact), routé par hash, lisible sur mobile, en thème clair, sombre ou
système. Le bandeau « Outil expérimental et éducatif » est affiché sur toutes les pages, avec la date des
données et une alerte « Données périmées » au-delà de 3 séances de retard.

| Page | Contenu |
|---|---|
| `#/` | Vue d'ensemble : indicateurs clés, classement des stratégies (baselines signalées), derniers signaux filtrables, dernier cours, variation du jour et courbe des 60 dernières séances de chaque symbole |
| `#/ticker/<SYMBOLE>` | Chandeliers, volume, SMA20/50/200, Bollinger, RSI14, période (1M à Max), signaux BUY/SELL, signal du jour par stratégie et explication du modèle |
| `#/portfolios` | Courbes d'equity en base 100 de tous les portefeuilles fictifs (baselines en pointillés), métriques live |
| `#/portfolio/<id>` | Equity et drawdown, changements de modèle, allocation, positions, derniers trades |
| `#/models` | Classement hors échantillon, distribution des random traders en boîtes à moustaches, model cards et calibration par famille |
| `#/health` | Fraîcheur de chaque ticker, statut des derniers runs par étape (ingestion, validation, paper trading), avertissements qualité |
| autre | « Page introuvable », avec un lien vers l'accueil |

Aucune métrique n'est calculée dans le navigateur : tout vient de `th export`. Les courbes datées utilisent
lightweight-charts (chargé à la demande), les boîtes à moustaches et la calibration du SVG
([ADR 0006](specs/adr/0006-graphiques-m3-sans-uplot.md)).

### En local

```bash
uv run th export                                    # données de dashboard/public/data/ (à la racine)
cd dashboard
npm run dev                                         # serveur de développement
npm run build                                       # build statique dans dashboard/dist/
TH_DASHBOARD_BASE=/TradingHelper/ npm run build     # build avec le chemin de base de GitHub Pages
```

Les données affichées (`dashboard/public/data/`) sont générées par `th export` et ne sont jamais commitées.

### Tests

```bash
cd dashboard
npm test                          # tests unitaires (Vitest) de src/lib/, sous deux fuseaux horaires
npx playwright install chromium   # une fois : navigateur des tests de bout en bout
npm run test:e2e                  # tests de bout en bout (Playwright) : bureau, mobile 375 px, base /TradingHelper/
npm run lighthouse                # mesure de performance de la vue d'ensemble (médiane de 3, seuil 90)
```

Les tests e2e ne lisent jamais `dashboard/public/data/` : ils servent des jeux de données figés,
`dashboard/tests/fixtures/` (`empty`, `m1`, `m1-signals`, `m3` avec portefeuilles, registre et backtest de
référence), produits par l'export à partir de données
synthétiques. Après une évolution de l'export ou des schémas, les régénérer (le test `pytest` correspondant
échoue tant qu'ils sont périmés) :

```bash
uv run python tests/dashboard_fixtures.py           # --check : vérifier sans écrire
```

## Mise en service

Les données sont mises à jour, les modèles entraînés et le dashboard publié par quatre workflows
GitHub Actions :

| Workflow | Déclenchement | Effet |
|---|---|---|
| `daily` | chaque soir de bourse à 22 h 30 UTC, ou à la main | `th ingest` → `th validate` → `th paper` (portefeuilles fictifs et signaux) → commit des données → publication |
| `backfill` | à la main (symboles, `full`, `start`) | `th ingest` avec ces options → `th validate` → commit → publication |
| `weekly-train` | chaque samedi à 12 h UTC, ou à la main (`family`) | `th train` → `th backtest random --n 100` → `th promote` → commit du registre (`models/registry/`, `data/backtests/`) → publication |
| `deploy-pages` | appelé par les trois précédents, ou push sur `main` touchant le site, le code ou les données | `th export` → build du dashboard → GitHub Pages |

Les commits de données sont faits par `github-actions[bot]` (`data: daily update AAAA-MM-JJ`, avec la
liste des historiques réécrits le cas échéant). Une violation détectée par `th validate` arrête tout :
rien n'est commité ni publié, et le rapport de run reste téléchargeable dans l'artefact `run-report-…`
du run.

Si `th paper` échoue pour une stratégie (modèle inchargeable, par exemple), les autres stratégies et le
rapport de run sont commités et publiés, puis le run finit en échec. Le weekly, lui, ne commite rien si
l'entraînement, les baselines ou la promotion échouent : le candidat et les baselines restent dans
l'artefact `weekly-train-…` du run.

**Premier champion.** Un modèle n'est utilisé en paper trading qu'une fois promu : il doit battre le
champion en place, 75 % des random traders et Buy & Hold sur la période hors échantillon. Tant qu'aucun
modèle n'a été promu, le portefeuille `lgbm_dir5` reste en cash ; c'est voulu, pas une panne. Le
registre (`models/registry/registry.json`) garde l'évaluation de chaque candidat, promu ou non.

Un run qui n'ingère rien de nouveau, un jour férié ou lors d'une relance de la même séance, ne crée
aucun commit et (s'il est planifié) ne republie pas le site : l'entrée que `th validate` ajoute alors au
rapport de run reste dans l'artefact du run.

### Réglages à faire une fois

- **Settings → Pages → Build and deployment → Source** : « GitHub Actions ». Sans ce réglage, le
  premier déploiement échoue.
- **Settings → Actions → General → Workflow permissions** : peut rester sur « Read repository
  contents ». Chaque workflow accorde lui-même les droits dont il a besoin par ses clés `permissions`
  (écriture du contenu pour commiter, Pages pour publier).
- Si `main` est protégée, la règle doit laisser `github-actions[bot]` pousser les commits de données.

### Relancer à la main

Onglet **Actions** → choisir le workflow → **Run workflow** (sur `main`) :
- `daily` : rattrape les séances manquantes et republie le site, même sans nouvelle donnée ;
- `weekly-train` : `family` vide pour toutes les familles ML actives, ou le nom d'une famille
  (ex. `lgbm_dir5`) pour n'entraîner et n'évaluer qu'elle ;
- `backfill` : `symbols` vide pour tout l'univers, `full` pour re-télécharger l'historique (et
  réparer un fichier corrompu), `start` avec `full` seulement ;
- `deploy-pages` : republie le site sans toucher aux données.

Lancé sur une autre branche, `daily`, `backfill` ou `weekly-train` s'arrête avant le commit et ne
publie rien.

### Limites de GitHub Actions

- Les workflows qui écrivent des données s'exécutent l'un après l'autre, mais GitHub ne garde qu'un
  seul run en attente par groupe : un troisième lancement annule celui qui attend. Un `daily` annulé
  est rattrapé par le suivant ; un `backfill` ou un `weekly-train` annulé est à relancer.
- Les runs planifiés peuvent être retardés ou sautés par GitHub (retards de plusieurs heures observés :
  le site est souvent mis à jour le lendemain matin) : le run suivant rattrape les séances manquantes, et
  la séance traitée ne dépend pas de l'heure (passage de minuit compris).
- Si un commit de données est poussé mais que le déploiement échoue, le site garde l'export
  précédent jusqu'au prochain déploiement ou à une relance de `deploy-pages`.
- Les notifications d'échec d'un run planifié vont à la dernière personne qui a modifié le cron du
  workflow.

## Licence

[MIT](LICENSE).

# F05 — Stratégies baselines

- **Statut** : 🚧 In progress
- **Milestone** : M2
- **Dépend de** : F04 (moteur, métriques, harnais anti-look-ahead) ; `features/indicators.py` (F08, étendu par F03)
- **Contrats** : `03-data-contracts.md` §8 (création : backtests de référence) ; `config/strategies.yaml` (premières
  entrées) ; `config/backtest.yaml` (clé `train_years`)
- **Principes clés** : P1 (pas de look-ahead), P3 (baselines), P4 (reproductibilité), P6 (budget CI)

## Objectif
Fournir les références contre lesquelles tout modèle d'IA est jugé (P3) : trois stratégies déterministes, un random
trader seedé, et la distribution des métriques de N random traders sur une période donnée, stockée pour la promotion
(F06), l'export (F08) et le dashboard (F09).

## User stories
- En tant que promotion (F06), je veux le percentile d'un modèle dans la distribution des random traders calculée sur la
  même période que son évaluation out-of-sample, afin de ne promouvoir que ce qui bat le hasard (P3).
- En tant que paper trading (F07), je veux des baselines sans état, reprises séance par séance, qui donnent exactement le
  même portefeuille qu'un backtest en une fois (P2).
- En tant qu'export (F08) et dashboard (F09), je veux un fichier unique, versionné, contenant les métriques des baselines
  et la distribution des random traders, avec tout ce qu'il faut pour le reproduire (P4).

## Définitions
- **Candidats** : `ctx.data.universe`, c'est-à-dire les symboles de l'univers chargés, triés, **benchmark exclu**
  (F04 `MarketData.universe`).
- **Coté à `t`** : le symbole a une barre à la date `t` (`ctx.data.bar(s, t) is not None`).
- **Ensemble détenu** `H(t)` : symboles candidats avec `ctx.positions[s] > 0`. Les baselines déduisent leur état
  **uniquement** de `ctx` (aucun état interne, R9).
- **Période de référence** `[start, end]` : par défaut, `start` = première séance `>=` première date des données +
  `train_years` ans (même règle que F04 R20), `end` = `MarketData.last_date`. Avec les mêmes `train_years` et données,
  elle coïncide avec la période out-of-sample du walk-forward de F06.
- **Métriques classables** et leur sens (`HIGHER_IS_BETTER`) : plus haut est meilleur pour `total_return`, `cagr`,
  `sharpe`, `sortino`, `max_drawdown` (≤ 0), `calmar`, `hit_rate`, `alpha`, `excess_vs_buy_hold` ; plus bas est meilleur
  pour `volatility`, `max_drawdown_duration`. `turnover`, `exposure` et `beta` ne sont pas classables.

## Stratégies
| `type` | `id` | Comportement (détail dans les exigences) |
|---|---|---|
| `buy_hold` | `buy_hold` | Portefeuille vide → équipondéré sur les candidats cotés ; ensuite ne fait plus rien (R5). |
| `buy_hold_spy` | `buy_hold_spy` | Portefeuille vide → 100 % benchmark ; ensuite ne fait plus rien (R6). |
| `random_trader` | `random_s{seed}` | Chaque séance, chaque candidat a une probabilité `p_trade` (défaut 0,1) d'être tiré, puis BUY ou SELL à 50/50 ; équipondéré sur l'ensemble détenu (R7, R8). |
| `sma_cross` | `sma_cross` | Long sur les candidats dont SMA50 > SMA200 (sur `close`), sinon cash ; équipondéré (R10). |

## Exigences

### Registre et configuration
- **R1** Chaque baseline DOIT implémenter le protocole `Strategy` (F04 R3), avec `fit` sans effet. Le système DOIT
  fournir `strategies.REGISTRY: Mapping[str, Callable[[StrategyEntry], Strategy]]` indexé par **`type`** (`buy_hold`,
  `buy_hold_spy`, `random_trader`, `sma_cross` ; F06 y ajoutera ses familles) et `strategies.build(entry) -> Strategy`,
  qui renvoie une stratégie d'`id` égal à `entry.id`. Un `type` inconnu DOIT lever `StrategyConfigError`.
- **R2** `build` DOIT valider les `params` par type et lever `StrategyConfigError` nommant l'`id` et le champ fautif :
  - `buy_hold`, `buy_hold_spy`, `sma_cross` : aucun paramètre accepté ; `seed` de la stratégie = `None` ;
  - `random_trader` : `seed` entier `>= 0` obligatoire, `p_trade` réel dans `]0, 1]` (défaut `0.1`) ; `id` DOIT valoir
    `random_s{seed}` ; `seed` de la stratégie = `params.seed` (recopié dans le portefeuille, F04 R16, P4).

  Les commandes `th` qui construisent des stratégies DOIVENT sortir en code 2 sur une telle erreur.
- **R3** `config/strategies.yaml` DOIT contenir par défaut, `active: true`, les entrées `buy_hold`, `buy_hold_spy`,
  `random_s42` (`type: random_trader`, `params: { seed: 42 }`) et `sma_cross` : ce sont les baselines suivies en paper
  trading (F07) et toujours affichées (F08 R16, P3). Seul `random_s42` est suivi en paper trading parmi les random
  traders ; la distribution n'est produite que par `th backtest random` (R13).
- **R4** `BacktestConfig` et `config/backtest.yaml` DOIVENT être complétés de `train_years` (entier `>= 1`, défaut
  `5`), qui fixe la période de référence (Définitions) et que F06 DOIT réutiliser pour son walk-forward.

### Comportement des baselines
- **R5** `buy_hold` : QUAND `H(t)` est vide, `decide` DOIT renvoyer le poids `1/N` pour chacun des `N` candidats cotés à
  `t` (`None` si `N = 0`) ; SINON il DOIT renvoyer `None`. Un candidat non coté à cette séance, ou ajouté ensuite à
  l'univers, n'est jamais acheté ; les dividendes restent en cash (F04 R12) ; aucun rééquilibrage.
- **R6** `buy_hold_spy` : QUAND aucune position n'est détenue, `decide` DOIT renvoyer `{benchmark: 1.0}` si le benchmark
  est coté à `t` (`None` sinon) ; SINON `None`. Le benchmark n'est détenu par **aucune** autre baseline.
- **R7** `random_trader` DOIT, à chaque séance `t`, créer `rng = numpy.random.default_rng([seed, t.toordinal()])` puis,
  pour chaque candidat dans l'ordre trié, tirer **exactement** deux uniformes `(u, v) = rng.random(2)` : le candidat est
  tiré SI `u < p_trade`, avec le côté BUY SI `v < 0.5`, SELL sinon. Deux tirages sont consommés pour chaque candidat,
  coté ou non, afin qu'un trou de données ne décale pas les tirages suivants. Le résultat d'une séance ne dépend donc
  que de `(seed, p_trade, t, candidats, H(t))`, et pas de l'historique des appels (reproductibilité en mode incrémental).
- **R8** `random_trader` DOIT calculer `H' = (H(t) ∪ {BUY cotés à t}) − {SELL cotés à t}` (BUY d'un symbole détenu ou
  SELL d'un symbole non détenu : sans effet). SI `H' == H(t)`, ALORS `decide` DOIT renvoyer `None` ; SINON le poids
  `1/|H'|` pour chaque symbole de `H'` (aucun poids si `H'` est vide : tout en cash).
- **R9** Les baselines NE DOIVENT conserver aucun état entre deux appels à `decide` : la décision est une fonction de
  leurs paramètres et de `ctx` seulement, de sorte qu'une instance neuve à chaque séance donne le même résultat.
- **R10** `sma_cross` DOIT, pour chaque candidat coté à `t` ayant au moins 200 barres `<= t`, calculer SMA50 et SMA200
  sur les `close` stockés (ajustés des splits uniquement, jamais `adj_close`, qui intègre des dividendes postérieurs à
  `t`), avec `features.indicators.sma` appliquée aux 200 dernières barres de la vue. L'ensemble éligible `E` contient
  les candidats où `SMA50 > SMA200` (strictement), plus les symboles de `H(t)` non cotés à `t` (statut inchangé).
  SI `E == H(t)`, ALORS `decide` DOIT renvoyer `None` (pas de rééquilibrage de la dérive) ; SINON le poids `1/|E|` pour
  chaque symbole de `E` (aucun poids si `E` est vide).
- **R11** Chaque baseline DOIT respecter le budget de F04 R21 : un `run` sur 20 tickers + benchmark × 2 520 séances en
  moins de 2 s sur `ubuntu-latest` (d'où le calcul de R10 sur une fenêtre de queue).
- **R12** Chaque `type` de `REGISTRY` DOIT passer `tests/support/look_ahead.py::assert_no_look_ahead` (P1, F04).

### Backtest de référence et distribution
- **R13** `th backtest random [--n N] [--p-trade P] [--start D] [--end D]` (défauts : `N = 100`, `P = 0.1`, période de
  référence) DOIT, avec `config/backtest.yaml` (frais compris) et les données chargées par `storage.load_market_data`,
  simuler sur `[start, end]` avec le moteur F04 :
  - `buy_hold` (toujours : c'est la `reference` de `excess_vs_buy_hold`) et chaque entrée active de
    `config/strategies.yaml` dont le `type` est une baseline, avec ses paramètres ;
  - `random_trader` pour les seeds `0, 1, …, N−1` avec `p_trade = P` ;

  puis calculer les métriques de chaque run avec `metrics.compute` (`benchmark` = série `adj_close` du benchmark,
  `reference` = courbe de `buy_hold`, `rf` = `risk_free_rate`).
- **R14** La commande DOIT écrire atomiquement `data/backtests/baselines.json` (contrat §8), commité par le workflow
  hebdomadaire (F10), contenant : `generated_at`, `git_sha` (même règle que F08 R11), `data_hash`, la période, la
  config de simulation, les métriques de chaque baseline, `p_trade`, la liste des seeds, les **valeurs brutes** de chaque
  métrique par seed (`null` si indéfinie, F04 R19) et, par métrique, les percentiles 5/25/50/75/95 calculés par
  `numpy.percentile` (interpolation linéaire) sur les valeurs non nulles (`null` s'il n'y en a aucune).
- **R15** SI les données violent une règle bloquante (`MarketDataError`) ou si un run échoue, ALORS la commande DOIT
  sortir en code 1 avec le motif sur stderr, sans modifier le fichier existant ; SI un argument ou la config est invalide
  (`N < 1`, `P` hors `]0, 1]`, `start > end`, aucune séance dans la période, R2), ALORS en code 2. Elle NE DOIT écrire ni
  dans `data/portfolios/`, ni dans `data/signals/`, ni dans le rapport de run.
- **R16** À données, config, arguments, horloge et `git_sha` identiques, deux exécutions DOIVENT produire un fichier
  identique octet pour octet (P4).
- **R17** Le système DOIT fournir `random_percentile(value, distribution, *, higher_is_better=True) -> float | None`
  (fonction pure) : avec `X` les valeurs non nulles de `distribution` et `n = |X|`, elle renvoie
  `(#{x ∈ X : x < value} + 0,5 × #{x ∈ X : x == value}) / n` (inégalité inversée si `higher_is_better` est faux), dans
  `[0, 1]`, et `None` si `value` est `None` ou `n = 0`. Le sens de chaque métrique classable est donné par
  `HIGHER_IS_BETTER` (Définitions) ; la métrique de classement par défaut est `sharpe` (F06 R4, F08 R16).

## Critères d'acceptation
- [ ] `REGISTRY` contient les 4 types ; `build` renvoie l'`id` configuré ; type inconnu, paramètre inattendu, `seed`
  absent ou négatif, `p_trade` hors `]0, 1]`, `id ≠ random_s{seed}` → `StrategyConfigError` nommant `id` et champ ;
  `th backtest random` sur une telle config → code 2. (R1, R2)
- [ ] `config/strategies.yaml` livré contient les 4 baselines actives ; `load_config` puis `build` de chaque entrée
  réussit. (R3)
- [ ] `BacktestConfig` accepte `train_years` avec défaut 5 et refuse 0. (R4)
- [ ] Chaque type du registre passe `assert_no_look_ahead` (seeds 0 et 42 pour `random_trader`). (R12)
- [ ] `buy_hold` sur une fixture où un ticker n'a pas de barre à la première séance : poids `1/(N−1)` sur les autres,
  puis `None` à toutes les séances suivantes, même après dérive ; le ticker manquant n'est jamais acheté ; dividende
  conservé en cash. (R5)
- [ ] `buy_hold_spy` : seul le benchmark est détenu ; aucune autre baseline ne le détient sur la fixture. (R6)
- [ ] `random_trader` : `decide` à une date `d` donne le même résultat appelé seul, après d'autres dates, dans un ordre
  quelconque, ou par une instance neuve ; supprimer la barre d'un candidat à `d` ne change pas les tirages des candidats
  suivants ; `H' == H` → `None`. (R7, R8, R9)
- [ ] `random_s42` sur la même période donne deux fois exactement la même courbe ; `run(…, end=T)` puis reprise jusqu'à
  `T+k` == `run` en une fois, pour chaque baseline et plusieurs points de coupure (P2). (R7, R9)
- [ ] `sma_cross` : aucun poids `> 0` pour un ticker avant sa 200ᵉ barre ; sa première position apparaît au plus tôt à
  l'ouverture de la 201ᵉ ; sur une fixture construite, croisements haussier et baissier aux dates attendues ; égalité
  `SMA50 == SMA200` → pas éligible ; ensemble inchangé → `None` ; calcul sur `close` (fixture avec dividende :
  `adj_close ≠ close` ne change pas la décision). (R10)
- [ ] Test de performance en CI (21 symboles × 2 520 séances) : chaque baseline `< 2 s`. (R11)
- [ ] Test de cohérence : fixture synthétique seedée de 5 tickers × 10 ans (marche géométrique, même dérive),
  frais, slippage et `min_rebalance` nuls, seeds `0..99` : `|médiane(CAGR random) − CAGR(buy_hold)| < 3 pts`. (R13)
- [ ] `th backtest random --n 5` sur fixtures : code 0, `data/backtests/baselines.json` valide son modèle pydantic et
  son JSON Schema (`schemas/` régénéré) ; contient période, config, `git_sha`, `data_hash`, seeds `0..4`, 5 valeurs par
  métrique et des percentiles égaux à `numpy.percentile` ; `buy_hold`, les baselines actives et `random_s42` présents ;
  `--start/--end` respectés ; période par défaut conforme aux Définitions. (R13, R14)
- [ ] Fichier de prix corrompu → code 1, fichier existant inchangé ; run qui lève en cours → code 1, pas de fichier
  partiel ; `--n 0`, `start > end` → code 2 ; aucun fichier écrit dans `data/portfolios/`, `data/signals/`,
  `data/runs/`. (R15)
- [ ] Deux exécutions, horloge et `git_sha` figés → fichiers identiques (SHA-256). (R16)
- [ ] `random_percentile` sur des cas construits : valeur au-dessus de tout → 1, en dessous → 0, égalités → demi-poids,
  `higher_is_better=False` inversé, `None` dans la distribution ignorés, `value=None` ou distribution vide → `None`.
  (R17)
- [ ] `pytest --cov=tradinghelper.backtest --cov=tradinghelper.strategies --cov-fail-under=90` en CI (P9).

## Hors périmètre
- Planification hebdomadaire de `th backtest random` et commit de `data/backtests/` : F10 (weekly-train).
- Comparaison d'un candidat à la distribution et vérification que les périodes coïncident : F06 (`th promote`).
- Portefeuilles fictifs et signaux des baselines : F07 (via `config/strategies.yaml`).
- Format de `models.json` et du leaderboard : F08 (lit le contrat §8).
- Section du rapport de run pour `th backtest` (le résumé va sur stdout).
- Réinvestissement des dividendes, rééquilibrage périodique de `buy_hold` (v2+).

## Décisions (revue du 2026-12-05, validées)
- **Q1** Période de la distribution : paramètre `--start/--end`, par défaut la période out-of-sample du walk-forward
  (règle F04 R20 avec `train_years`, clé partagée avec F06). La période est enregistrée dans le fichier (P3, F06 R4).
- **Q2** Stockage : `data/backtests/baselines.json` (contrat §8), commité par le weekly. Il contient les valeurs brutes
  par seed (percentile exact, F06 seuil 0,75) et les percentiles 5/25/50/75/95 (F08 R18, F09 Q3), ainsi que les
  métriques des baselines déterministes et de `random_s42` sur la même période (F08 R16). Comme une model card, c'est
  un résultat d'évaluation versionné (P4), pas une donnée dérivée recalculée à chaque run (P5).
- **Q3** `buy_hold_spy` détient le benchmark : F00 Q3 amendé (le benchmark n'est jamais tradé, sauf par cette
  baseline). Les autres baselines l'excluent.
- **Q4** Registre indexé par `type` ; l'`id` vient de la config ; `random_s{seed}` imposé pour `random_trader`.
- **Q5** `sma_cross` sur `close` stocké (ajusté des splits uniquement) : `adj_close` intègre des dividendes postérieurs
  à `t`, fuite que le harnais `truncated(t)` ne détecte pas.
- **Q6** `random_trader` : BUY/SELL à 50/50, deux tirages par candidat trié et par séance, `None` si l'ensemble détenu
  ne change pas, benchmark exclu, état déduit de `ctx.positions`. Le Generator est dérivé de `(seed, date)` dans la
  stratégie : exception documentée à la règle « Generator reçu en paramètre » (CLAUDE.md), seule façon d'être
  reproductible en mode incrémental.
- **Q7** `buy_hold` : investit quand le portefeuille est vide, sans état. Conséquence acceptée : il réinvestirait après
  une liquidation complète (tous les symboles retirés de l'univers), et ré-essaie le lendemain si tous les ordres du
  premier jour sont annulés. Un ticker non coté au premier jour reste en cash.
- **Q8** Seeds de la distribution `0..N−1` ; `random_s42` est simulé à part, avec ses paramètres de config.
- **Q9** Test de cohérence sur 5 tickers (et non 20) pour tenir le temps de CI ; frais, slippage et `min_rebalance`
  nuls pour que l'écart mesure le seul effet du hasard.

## Questions ouvertes
- Aucune.

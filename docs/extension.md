# Extension : Monitoring ML planifié · niveau 3

## Concept de base

Aujourd'hui, la règle de promotion (S4) et l'alerte de performance (S6) jugent le modèle sur **une seule
moyenne globale** : le ratio MAE modèle / MAE persistance.

> Exemple (S6, scénario « déménagement ») : ratio global 0,87, sous le seuil d'alerte de 0,9. Pourtant, sur les
> stations 17 et 14, le modèle fait pire que la persistance (2,85 et 2,77 contre 2,79 et 2,74).

Deux risques en découlent :

1. **Promouvoir** un modèle au meilleur score global qui s'améliore sur quelques stations mais se dégrade
   fortement sur d'autres.
2. **Ne pas voir** une station qui décroche, parce que les autres masquent le problème dans la moyenne.

Les seuils (0,9, 2 %) sont aujourd'hui posés de façon empirique, selon la variabilité constatée en changeant de seed.
Cette extension les remplace par
des seuils **calibrés par backtest**, avec un taux de fausses alertes mesuré.
Un backtest consiste à rejouer le passé pour un même modèle, alors que l'on dispose déjà des données réelles.
Par exemple, on prend notre modèle fixe et on découpe une période en fenêtres temporelles d'une semaine (sem. 1, sem. 2, sem. 3, etc.). On effectue les prédictions, on mesure l'erreur du modèle VS les données réelles, et on le compare à la persistance (ratio modèle/baseline).

Exemple (valeurs illustratives)

| Fenêtre | Ratio global | Ratio station 17 |
| :--- | :--- | :--- |
| Sem. 1 | 0.71 | 0.80 |
| Sem. 2 | 0.74 | 0.95 |
| Sem. 3 | 0.72 | 0.78 |
| Sem. 4 | 0.78 | 1.02 |

Cela nous permet d'avoir une idée de la variabilité "normale" du ratio quand tout fonctionne.
C'est à partir de cette variabilité que l'on peut fixer des seuils significatifs, et estimer le nombre de fausses alertes générées par un seuil donné.
Pour notre extension, on peut effectuer les backtests sur une large fenêtre afin de mesurer la variation normale.
**Élément majeur** : il ne faut jamais évaluer le modèle sur une période sur laquelle il s'est entraîné (data leakage). Les fenêtres temporelles de backtest doivent donc être choisies dans la période située APRES l'entraînement.

Enfin, un modèle peut être bon dans un contexte (été, semaine normale) et mauvais dans un autre (hiver, grève,
entreprise qui déménage). Nous étudions si un **modèle spécifique à un régime** apporte un gain, et comment
basculer proprement vers lui (phase 2, conditionnelle).

## La question

Peut-on détecter à temps qu'un modèle se dégrade **sur un segment** (une station, un régime) alors que la moyenne
globale reste acceptable, sans déclencher de fausses alertes chaque semaine, et en tirer une règle de promotion
plus sûre ?

## L'implémentation

### Phase 1 : périmètre obligatoire

| # | Livrable | Détail |
|---|---|---|
| 1 | **Backtest** | Historique simulé plus long (environ 180 jours). Un modèle figé est évalué sur des fenêtres glissantes de 7 et 14 jours. On collecte la distribution du ratio global et du ratio par station. |
| 2 | **Seuils calibrés** | Seuil global et seuil par station fixés à un quantile élevé de la distribution du backtest, avec le taux de fausses alertes qu'ils impliquent. Effectif minimum par station, et alerte seulement après 2 fenêtres consécutives (même idée que `for:` dans Prometheus). |
| 3 | **Scénario conçu** | Une station change de profil (résidentielle vers bureaux, comme un déménagement). Mesures : le ratio global reste sous le seuil, l'alerte par station se déclenche, **délai de détection** en jours, taux de détection, taux de fausses alertes. |
| 4 | **Règle de promotion, condition 4** | Aucune station ne doit se dégrader par rapport au champion au-delà d'une tolérance. La tolérance vient du bruit mesuré (variation entre seeds, par station), pas d'une valeur arbitraire. Tests unitaires à côté de `test_promotion_rule`, ADR à l'appui. |
| 5 | **Planification** | `velov.monitor` dans la crontab de la VM, code de sortie 1 si alerte, trace retrouvable, section du runbook « que faire quand l'alerte se déclenche ». |
| 6 | **Documentation** | Section Monitoring de la model card (chiffres des scénarios), runbook, ADR des seuils. |

La règle de promotion devient :

1. Même fenêtre pour challenger et champion.
2. Le challenger bat la persistance.
3. Il bat le champion de 2 %.
4. **Nouveau** : aucune station ne se dégrade au-delà de la tolérance calibrée.

Un modèle qui passe les conditions 1 à 3 mais échoue la condition 4 n'est pas promu, et la sortie de
`velov.promote` liste les stations en cause.

### Phase 2 : modèles par régime (conditionnelle)

Principe : Un modèle peut être bon dans un contexte (semaine normale, été) et mauvais dans un autre (grève, météo extrême, entreprise qui déménage). Nous étudions si un modèle spécifique à un régime apporte un gain, et comment basculer proprement vers lui. **Un seul modèle est servi à la fois** (ADR-0002 inchangé). On garde plusieurs versions dans le registre,
chacune taguée `regime=<nom>` (par exemple `chaud`, `froid-pluie`, `perturbation`).

1. **Signaux de régime** : observables disponibles (température, pluie, saison, jour perturbé déclaré, rupture
   détectée sur un groupe de stations).
2. **Backtest par segment** : Les prédictions sont regroupées par condition : pluie ou non, tranche de température, week-end ou semaine, heures de pointe, profil de station. On calcule le ratio modèle/persistance pour chaque segment. Un segment durablement au-dessus de 0,9 est la preuve qu'un modèle de régime
   pourrait aider. Si aucun segment ne ressort, c'est un signe que le modèle général suffit. Cette analyse s'appuie sur les
   données réelles de collecte (météo comprise) lorsqu'elles existent.
3. **Scénarios simulés** : on conçoit des semaines particulières en étendant le simulateur (grève, vague de
   froid, déménagement d'une entreprise) et on les rejoue avec `velov.replay`. Chaque scénario a une origine
   connue (date de début, stations touchées), ce qui permet de mesurer le délai de détection. Lorsque des
   données réelles existent pour un événement (météo, grève survenue pendant la collecte), on le rejoue aussi,
   sans origine contrôlée, pour valider les résultats. Pour chaque scénario, on vérifie quatre choses :

   | Question | Mesure |
   |---|---|
   | L'alerte détecte-t-elle la dégradation ? | Détectée oui/non, avec les seuils calibrés en phase 1 |
   | À quelle vitesse ? | Délai de détection, en jours après le début du scénario |
   | Un modèle de régime fait-il mieux que le modèle courant ? | Ratio comparé sur la même fenêtre récente |
   | Les règles de promotion et de bascule s'appliquent-elles correctement ? | Le candidat passe ou échoue les 4 conditions de la règle de promotion (dont la condition 4, par station), et la bascule n'est proposée que dans ce cas |

   On rejoue aussi des **semaines normales** comme témoin : le système ne doit détecter aucune dégradation ni
   proposer aucune bascule (pas de fausse alerte, pas de changement inutile).
4. **Candidats** : un modèle entraîné sur les données d'un régime est comparé au champion sur la même fenêtre
   récente, avec la même règle de promotion (4 conditions).
5. **Bascule** : si le monitoring détecte une dégradation durable et qu'un candidat passe la règle, le script
   **propose** la bascule. Un humain valide (`--apply`), l'alias `champion` bouge, puis `release.sh` livre.
   Retour arrière = `previous-champion`.
6. **Hystérésis** : marge et durée minimale avant de rebasculer, pour éviter les va-et-vient.

**Critère go / no-go (décidé après l'analyse par segments)** : on implémente la bascule seulement si au moins
un segment dépasse durablement le seuil et si un modèle de régime le corrige de plus de 2 % en backtest. Sinon,
conclusion documentée dans un ADR.

## La mesure

- **Métrique** : ratio MAE modèle / MAE persistance, global et par station (puis par segment en phase 2).
- **Référence** : la persistance, et le champion courant pour la promotion.
- **Protocole** : historique simulé de 180 jours à seed fixe, fenêtres glissantes de 7 et 14 jours, modèle
  figé. Les scénarios sont simulés pour contrôler leur origine et rejoués avec `velov.replay` ; l'analyse par
  segments (pluie, froid) s'appuie sur les données réelles de collecte lorsqu'elles existent. Les effets d'un
  régime simulé démontrent le mécanisme, pas le comportement réel du réseau.
- **Résultats rapportés** : distribution des ratios du backtest, seuils retenus, taux de fausses alertes,
  taux de détection, délai de détection, comparaison de la règle de promotion avec et sans condition 4.

## Fonctionnement

- **En local** : simulation longue, backtest, calibration des seuils, scénario, tests unitaires de la règle de
  promotion, phase 2 (backtest par segment).
- **Sur la VM, S7 (08/12) et S8 (10/12)** : replay réel sur les prédictions journalisées en base, entrée
  crontab pour `velov.monitor`, vérification du code de sortie et de la trace, démonstration d'une alerte.

## Rôles

| | Tâches |
|---|---|
| **A** | Backtest et calibration des seuils, scénario conçu, extension du simulateur (régimes) |
| **B** | Condition 4 de `promote.py` et ses tests, planification crontab, runbook |
| **A + B** | ADR (seuils, règle de promotion, régimes), model card, relecture croisée |


## Calendrier

| Date | Objectif |
|---|---|
| 07 à 08/12 | Table `predictions` corrigée, stack TP6 en route, replay et premier rapport réel |
| 08/12 (S7) | Backtest local terminé, seuils proposés |
| 10/12 (S8) | Scénario mesuré, condition 4 testée, crontab sur la VM, dernier créneau VM utilisé pour les mesures |
| 11/12 à 05/01 | Go / no-go phase 2, documentation, ADR |
| 10/01 | Tag final sur le fork avant 23h59 |
| 15/01 | Soutenance |

## Si ça ne marche pas

Périmètre réduit livré dans tous les cas : le backtest, les seuils global et par station calibrés avec leur taux
de fausses alertes, le scénario « une station décroche » avec son délai de détection, la condition 4 de
promotion testée, et la planification. La phase 2 est une extension de ce socle : son abandon (manque de
données, complexité) est documenté dans un ADR et ne remet pas en cause le reste.

## Risques

| Risque | Parade |
|---|---|
| Pas de données d'hiver réelles | Régimes simulés, validés sur données réelles quand elles existent |
| Trop de fausses alertes avec 20 stations | 2 fenêtres consécutives, effectif minimum, seuil par quantile |
| Bruit par station trop élevé sur 7 jours | Fenêtres de 14 jours pour les stations, tolérance issue du bruit mesuré |
| Va-et-vient entre modèles | Hystérésis, validation humaine |
| Peu de temps de VM | Tout ce qui peut l'être est fait en local, la VM sert aux mesures finales |

## Livrables vérifiables

La question se tranche par une mesure (délai et taux de détection, fausses alertes). La mesure a une référence
(persistance, champion).

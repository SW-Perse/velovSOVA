# Rapport de surveillance du modèle Vélo'v

- Version du modèle : `0.1.0`
- Période des prédictions (UTC) : `2026-11-28T22:00:00+00:00` à `2026-12-05T21:00:00+00:00`
- Prédictions dans la fenêtre : 3360
- Prédictions comparées à une vérité à t+1 h : 3360
- MAE du modèle : 1.308 vélo(s)
- MAE de la persistance : 1.814 vélo(s)

## Commentaire

Le modèle réduit la MAE de 27.9 % par rapport à la persistance.

La dérive décrit un changement de distribution des features par rapport au jeu d'entraînement; elle n'établit pas à elle seule une baisse de qualité. Examiner le rapport Evidently et comparer la MAE à la baseline avant toute décision de réentraînement.

Rapport détaillé de dérive : [drift-report.html](drift-report.html).

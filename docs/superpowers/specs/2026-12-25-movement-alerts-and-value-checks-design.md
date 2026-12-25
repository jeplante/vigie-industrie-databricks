# Alertes d'ecart et controle bloquant des valeurs vie

Design approuve par le user le 2026-12-25. La mise en production (Jobs, App, donnees) demande un accord distinct.

## Probleme

- Le Job quotidien publiait une valeur vie sans la comparer a l'historique.
- L'ecran de l'historique (seuil de 100 %) ne peut pas voir une chute : iA, actifs sous gestion et administration 2025-Q4,
  publie a 3,8 G$ (renvois aux notes « 3,8 ») au lieu de 341,1 G$.

## Decisions

1. **Alerte d'ecart** : meme trimestre un an plus tot. Se declenche si la variation s'eloigne de plus de 3 ecarts medians de la
   variation mediane de l'assureur (au moins 4 variations connues) et atteint 20 % (montants) ou 5 points (ratios).
   Un profit devenu perte alerte toujours. Dernier trimestre publie de chaque assureur seulement; un message de deux phrases,
   avec deux autres indicateurs nommes au plus. Historique : 31 alertes sur 367 variations (51 a 2 ecarts, 24 a 4).
2. **Controle bloquant** : la regle P&C (facteur 5 ou 25 points contre les deux references) est partagee par `value_checks.py`.
   Sur les 456 valeurs vie, elle ne bloque que l'erreur d'iA; un facteur 3 bloquerait deux vrais resultats nets.
3. **Portee** : seule la valeur suspecte est retenue; l'App garde la derniere valeur fiable, avec son propre trimestre.
4. **Deblocage** : valeur exacte inscrite dans `config/finance_approved_values.yaml`; l'App reste en lecture seule.
5. **Avis** : courriel du monitor (valeur bloquee) et haut de l'App. Un ecart n'est pas une panne : pas de courriel.

## Table a lire : `workspace.vigie.vigie_alerts`

| colonne | contenu |
|---|---|
| `alert_id` | cle stable, p. ex. `ecart-DFY-2026-Q3` |
| `kind` | `ecart` ou `valeur_bloquee` |
| `universe` | `vie` ou `dommages` |
| `company_id`, `period_id` | assureur et trimestre (fiscal pour TD) |
| `message` | deux phrases en francais, pretes a envoyer |
| `details_json` | indicateurs, valeurs, variation et variation habituelle |
| `active` | faux quand l'alerte n'est plus vraie |
| `first_seen_at`, `last_seen_at` | premier et dernier run du monitor (06:45, Toronto) qui l'a vue |

Un lecteur externe envoie les lignes `active` dont `first_seen_at` est posterieur a son dernier passage.

## Limites

- Une petite erreur (arrondi, mauvaise colonne proche) passe le controle.
- Si les deux references sont fausses ou absentes, rien n'est bloque.
- Le cumul annuel et l'onglet Par compagnie montrent N/A pour une valeur retenue.

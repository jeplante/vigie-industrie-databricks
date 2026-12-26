# Cumul annuel en assurance de dommages et faits saillants par assureur (0.10.31)

Statut : en production depuis le 2026-12-26 (Jobs 0.10.31, App f2555df22dca). Accord de l'utilisateur sur la conception le 2026-12-26.

## Cumul annuel (page dommages, `?univers=dommages&base=cumul`)

- Montants : somme des trimestres; N/A s'il en manque un.
- Ratios : jamais additionnes ni moyennes. Valeur cumulee publiee par l'assureur (Intact : ratio combine; Definity : trois
  ratios), annee courante et annee precedente, lue dans le tableau consolide du rapport du trimestre. Au T1, c'est le trimestre.
- TD : ses n derniers trimestres (n = numero du trimestre civil de reference), donc la meme duree que les autres, et non son
  exercice. Libelle « 9 mois a T4 2026 »; l'App dit que TD ne publie pas ce cumul.
- Aviva : N/A (publie par semestre).
- Stockage : `pnc_gold_observations`, `validation_status = validated_year_to_date`, periode `2026-Q3-YTD`. Tout lecteur de
  trimestres les ignore. Controles (`pnc_year_to_date.py`) : colonnes de la bonne periode; valeur du trimestre egale a celle
  deja publiee; cumul compris entre le plus petit et le plus grand de ses trimestres.
- Alimentation : `pnc_acquire --discover`, chaque jour, a partir du rapport deja stocke, tant que le dernier trimestre n'a pas
  ses ratios cumules. Le premier run reel remplit donc T3 2026 sans etape separee.

## Faits saillants (`workspace.vigie.vigie_highlights`)

- Une ligne par assureur sous le tableau, deux phrases au plus, chacune avec sa citation et le lien du rapport.
- Ecrits par le monitor (`highlights.py`, `highlight_storage.py`), une fois par rapport. Les jours sans nouveau rapport, aucun
  appel au modele. Un echec donne une alerte `highlights_failed` et est repris le lendemain.
- Le modele (`databricks-gpt-oss-120b`) ne recoit que des extraits contenant un chiffre deja publie. Une phrase n'est gardee que
  si le code confirme : citation mot pour mot, cause ecrite, trimestre et non cumul, mesure nommee dans le rapport pres de la
  citation, nombres et unites presents, « compense » appuye par « offset », texte en francais. Une seconde lecture par le modele
  compare ensuite la phrase a sa citation. Sinon : « aucune explication verifiee ».
- **Limite** : ces controles ne prouvent pas le sens. Pendant les essais, une erreur a passe la seconde lecture (Sun Life : un
  gain de l'an dernier decrit comme un facteur qui compense); un controle code couvre maintenant ce cas. L'App distingue
  « texte relu » et « texte automatique », et montre la citation.
- Correction : `src/vigie_databricks/highlights_reviewed.yaml` remplace le texte du modele; livrer une version ensuite.
- TD n'ecrit pas de cause pour le resultat net de son assurance : le texte porte sur ses charges d'assurance. Intact n'en ecrit
  pas pour son resultat net : le texte porte sur le ratio combine et le resultat operationnel par action.
- Aviva (0.10.32) : dernier communique d'aviva.ca, semestriel ou annuel, sous son propre libelle (S1 2026, annee 2025). Celui du
  S1 2026 n'explique que la croissance des primes; le texte le dit ainsi.
- Controles ajoutes en 0.10.32 apres deux erreurs vues aux essais : le sujet de la citation (« Growth was driven by » n'explique
  pas le ratio combine) et le sens des taux (« hausse des taux » doit etre ecrit).

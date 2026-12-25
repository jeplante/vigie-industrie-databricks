# Manuvie : valeurs exactes et actifs totaux du T4

## Probleme

- Le texte des rapports de Manuvie arrondit le resultat net et le resultat de base au dixieme de milliard, et les actifs
  totaux (AUMA) au dixieme de billion. Les variations et cumuls calcules sur ces arrondis sont faux : T3 2026 des
  actifs, +5,9 % affiche contre +7,7 % reel.
- Le communique du T4 ne donne pas l'AUMA total. Le solde de decembre figure dans la deuxieme colonne du tableau du
  rapport T1 suivant. La note du 2026-12-21 (« limite de la source ») etait inexacte.

## Decision

- `MFC_TABLE_ROWS` lit le montant exact du tableau. Il ne remplace la valeur du texte que s'il s'arrondit a celle-ci;
  sinon la valeur du texte est conservee.
- `extract_prior_quarter_metrics` lit le solde de decembre dans un rapport T1, seulement si les en-tetes sont
  `1Qn 4Qn-1 1Qn-1`. Aucune valeur sinon.
- La validation accepte une source d'un trimestre plus tard uniquement pour `PRIOR_QUARTER_METRICS`
  (MFC, `total_client_assets`, T4 lu dans le T1 suivant).
- App : deux decimales pour les T$, et lien du point T4 vers le rapport T1.

## Consequences

- Le T4 des actifs de Manuvie apparait apres la publication du rapport T1 (vers mai) et une execution de
  `vigie-finance-history-publish`; `vigie-finance-live` ne l'ajoute pas.
- `vigie-finance-live` et `vigie-finance-history-publish` doivent passer ensemble a 0.10.29, sinon le Job quotidien
  remettrait les arrondis du dernier trimestre.

## Verification hors ligne (76 rapports conserves)

- 452 valeurs avant, 456 apres; 53 valeurs MFC precisees, 4 ajoutees, aucune autre modifiee.
- Les quatre trimestres du resultat net et du resultat de base egalent les totaux annuels publies, 2022 a 2025.
- 456 valeurs validees, aucune periode incomplete; seule anomalie : iA 2024-Q3, deja revue.

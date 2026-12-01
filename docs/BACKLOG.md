# Backlog d'idées

Idées pour améliorer la Vigie, classées par priorité. Une idée n'est pas un engagement : avant de la
réaliser, on confirme le besoin, la portée et les critères d'acceptation, puis elle devient une tranche de
travail normale (branche, tests, PR). Une idée réalisée ou abandonnée sort de la liste avec une ligne dans
« Historique ».

Chaque idée indique **Pourquoi** (le problème observé) et **Comment saurons-nous que c'est fait**.

## Priorité haute

Aucune idée pour le moment (les idées 1 et 2 sont réalisées, voir Historique).

## Priorité moyenne

### 9. Vérifier le Q4 de Sun Life lu sur SEC EDGAR
- **Constat du 2026-11-29 :** depuis 0.10.22, la Finance et l'actualité officielle SLF lisent les 6-K de Sun Life sur
  EDGAR (`sec_edgar.py`), car sunlife.com refuse tout lecteur automatisé (HTTP 403, DataDome). Validé en production sur
  le Q3 2026 : rapport aux actionnaires (EX-99.1), six indicateurs identiques à ceux tirés du PDF de sunlife.com.
- **Pourquoi :** au Q4, Sun Life ne publie pas de rapport trimestriel aux actionnaires. La découverte doit alors prendre
  le communiqué de résultats du 6-K (`...wrap1enr.htm`), un cas testé seulement sur des dépôts reconstitués. Restent
  non vérifiés : la date de rapport du 6-K (attendue au 31 décembre), le nom de la pièce, la présence des six
  indicateurs dans le communiqué, et l'éventuel dépôt du rapport annuel par un 40-F plutôt qu'un 6-K.
- **Fait quand :** après la publication des résultats Q4 2026 de Sun Life (février 2027), le run Finance live publie les
  six indicateurs SLF 2026-Q4 depuis EDGAR, comparés aux chiffres du communiqué, et le monitor est `healthy` pour
  2026-Q4; sinon, la découverte est corrigée avant le run suivant.

## Priorité basse

### 10. Titre des annonces SLF sans leur sous-titre
- **Constat du 2026-12-01 :** le parseur des annonces SLF (`sec_edgar.parse_release`) colle le sous-titre au titre
  quand le communiqué en a un (ex. nomination du 2026-09-29 : « ... Investor Relations Darko Mihelic joins Sun Life
  as ... »). Une tentative fondée sur les blocs HTML (0.10.25) coupait les vrais titres, répartis sur plusieurs
  blocs : retour arrière le même jour (PR #88).
- **Pourquoi :** le titre reste lisible mais trop long; une seule annonce touchée au 2026-12-01. Laissé tel quel
  sur décision du user.
- **Fait quand :** un échantillon réel du HTML de `ex991.htm` (run de diagnostic Databricks, sans écriture) fige la
  structure dans un test, et le titre publié n'a plus de sous-titre sans qu'aucun titre réel soit coupé.

### 8. Pertes catastrophiques P&C à partir des rapports de gestion
- **Constat du 2026-10-08 :** le site investisseurs d'Intact refuse les lecteurs automatisés (HTTP 405, y compris
  sa page de rapports trimestriels); Definity publie ses rapports sur s28.q4cdn.com, liste chargée en JavaScript.
  Sans Intact, l'indicateur resterait incomparable : idée en attente d'une source accessible pour Intact.
- **Pourquoi :** le montant trimestriel des pertes catastrophiques ne figure que dans le rapport de TD; Intact et
  Definity le donnent dans leur rapport de gestion (MD&A), un document que la Vigie ne lit pas encore, et en
  estimation préliminaire dans un communiqué en cours de trimestre.
- **Fait quand :** le rapport de gestion d'Intact et de Definity est acquis, le montant extrait et validé
  automatiquement pour les trois assureurs, et l'indicateur affiché.

## Historique
- 2026-10-07 : création du backlog.
- 2026-10-07 : idées 1 et 2 réalisées au-delà de leur portée. La publication P&C est entièrement automatique
  (`pnc_discovery.py` trouve les rapports, `pnc_auto_review.py` remplace la fiche de preuve manuelle) sur décision du
  user ; la fiche manuelle ne sert plus qu'aux exceptions.
- 2026-10-08 : idée 5 réalisée (alerte `news_stale` du monitor, actualités vie et P&C).
- 2026-10-08 : idée 3 close, absence expliquée dans l'App (pertes catastrophiques publiées par TD seul; ROE opérationnel sur douze mois glissants). Idée 8 ajoutée pour aller plus loin.
- 2026-10-08 : idée 4 réalisée. Trois contrôles de plus sur les chiffres du chat (indicateur, unité, compagnie) et historique de 6 trimestres avec unités pour le chat vie; mesuré sur 64 réponses réelles du modèle.
- 2026-10-08 : idée 6 réalisée (ratios semestriels et annuels d'Aviva Canada, publiés à part, `pnc_aviva.py`).
- 2026-10-21 : idée 7 réalisée (exercice de retour arrière de l'App, noté dans `docs/RUNBOOKS.md` §7 bis).
- 2026-11-29 : idée 9 ajoutée (Q4 de Sun Life sur EDGAR, à vérifier en février 2027).
- 2026-12-01 : idée 10 ajoutée (sous-titre collé au titre des annonces SLF, laissé tel quel).

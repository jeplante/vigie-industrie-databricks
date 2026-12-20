# Redesign de l'App Vigie : comparaison des concurrents d'abord

Date : 2026-12-20. Statut : à approuver par le user.

## Intention

Quand le user rouvre la Vigie, il veut voir **immédiatement, sans défiler, les résultats du dernier trimestre des
concurrents**. Il les compare mentalement à Desjardins, son employeur, qui **n'entre jamais dans la Vigie** : ce n'est
pas une société cotée, et ses données ne doivent pas sortir de l'environnement de travail du user. La Vigie présente
donc les quatre assureurs de chaque univers à égalité, sans compagnie de référence.

Aujourd'hui, le comparatif existe mais il est poussé vers le bas par le choix d'univers, un grand bandeau, les onglets,
un sur-titre, un titre et deux lignes d'avertissement. La barre latérale, toujours ouverte, montre l'état de chaque
source en phrases longues avec des horodatages techniques. C'est de l'information d'exploitation, pas de lecture.

## Objectifs

1. Premier écran (portable 1440×900 et 1280×720) : le comparatif du dernier trimestre est entièrement visible sans
   défiler, dans les deux univers.
2. En-tête réduit à une ligne : univers, trimestre affiché, un voyant d'état unique.
3. Barre latérale fermée par défaut ; l'état détaillé des sources reste accessible en un clic.
4. Le reste du contenu (historique, par compagnie, actualités, chat, état des sources) dans des onglets sous le
   comparatif, au lieu d'une longue page.
5. Comparatif sans débordement horizontal en dommages.
6. Dates lisibles (`2026-12-20 11:16`, heure de Toronto) partout où l'App affiche aujourd'hui un horodatage technique.

## Non-objectifs

- Aucune donnée, aucun indicateur, aucune source ajoutés ou retirés. Desjardins exclu (voir Intention).
- Pas de changement aux règles d'affichage : N/A explicite, variation annuelle seulement si le même trimestre de
  l'année précédente existe, aucun trimestre antérieur substitué, provenance par lien officiel, masquage des points
  historiques suspects.
- Pas de changement au chat (contenu, contrôles, modèle), seulement à son emplacement.
- Pas de réécriture hors de Streamlit (AppKit écarté le 2026-12-20).

## Anti-objectifs (échec même si « ça marche »)

- Le user doit encore défiler pour voir les résultats des concurrents.
- Une alerte d'exploitation réelle (source en échec, publication non `current`) devient invisible : l'allègement ne doit
  pas cacher un problème.
- Une valeur ou une variation affichée diffère de l'App actuelle pour la même donnée.
- Une règle d'isolation P&C ou de lecture seule est touchée.

## Contraintes

- Streamlit (1.68 installé ; `requirements.txt` : `>=1.46,<2`). App en lecture seule via SQL Warehouse.
- Les deux univers gardent le même gabarit (parité vie / dommages, Slice 18).
- Tests existants à garder verts, adaptés là où la structure change : `test_comparison_table.py`,
  `test_pnc_view.py`, `test_slice18_shared_ui.py`, `test_source_status.py`.
- Validation visuelle avec le mode hors ligne (`scripts/run_app_offline.py` sur un instantané) et captures Playwright,
  sans consommer de calcul Databricks ; `run_app_offline.py --check` sans exception dans les deux univers.
- Déploiement par `scripts/deploy_vigie.py app-release` puis `app-deploy`, avec l'accord du user.

## Approches considérées (choix du user le 2026-12-20 : la 2)

1. **Disposition actuelle (une ligne par compagnie) remontée en haut.** Le moins de travail ; mais le tableau dommages
   déborde déjà (9 colonnes) et reste illisible sur téléphone.
2. **Une colonne par compagnie, une ligne par indicateur. Retenue.** Chaque indicateur se lit d'un coup d'œil sur les
   quatre concurrents ; quatre colonnes tiennent dans les deux univers (fin du débordement) ; serré mais lisible sur
   téléphone.
3. **Une carte par compagnie.** Très lisible sur téléphone, mais comparer un indicateur oblige à sauter de carte en carte :
   contraire à l'usage principal.

## Conception

### Premier écran

```
Vigie · [Assurance vie | Dommages]      T3 2026 · ● données à jour                      (une ligne)
────────────────────────────────────────────────────────────────────────────────────────────────
                    MFC              SLF              GWO              IAG
Rés. activités base 1,88 G$ ▲8 %     1,15 G$ ▲9 %     1,32 G$ ▲8 %     0,32 G$ ▲…
BPA activités base  1,09 $  ▲…       2,05 $  ▲…       1,48 $  ▲11 %    …
Résultat net        …                0,79 G$ ▼…       …                …
ROE base            …                19,0 %           …                …
LICAT / solvabilité …                142 %            127 %            …
Actifs gérés/adm.   …                1 676 G$         …                …
────────────────────────────────────────────────────────────────────────────────────────────────
[Historique] [Par compagnie] [Actualités] [Questionner la Vigie] [État des sources]
```

- **En-tête compact** : le grand bandeau dégradé (`vigie_header`) est remplacé par une ligne : nom, sélecteur d'univers,
  trimestre affiché, voyant d'état. Le voyant est vert quand tout est à jour, orange ou rouge sinon, avec un court texte
  (« 1 source en échec ») ; il renvoie à l'onglet « État des sources ». Les avertissements critiques du monitor restent
  affichés en clair sous l'en-tête quand il y en a (anti-objectif 2).
- **Comparatif transposé** : colonnes = compagnies (couleur de marque en bordure haute, nom court + nom complet en
  info-bulle), lignes = indicateurs (libellé + aide en info-bulle, comme aujourd'hui). Chaque case : valeur, puis
  variation annuelle colorée ; N/A explicite. Une seule ligne de mention sous le tableau regroupe les deux avertissements
  actuels (trimestre affiché sans substitut ; N/A et règle de variation).
- **Dommages** : même tableau transposé avec ses propres indicateurs et lignes de méta (périmètre, clôture, calendrier)
  en tête de tableau ; l'avertissement sur les clôtures différentes reste, en une ligne au-dessus du tableau.
- **Univers** : l'App rouvre sur l'univers de la dernière visite (paramètre d'URL `?univers=`), vie par défaut.

### Onglets sous le comparatif

1. **Historique** : le graphique et ses contrôles actuels, inchangés.
2. **Par compagnie** : les sous-onglets par assureur actuels, inchangés sauf l'encadré texte des chiffres clés
   (« Résultat des activités de base : 1.32 (+8.0%)… ») remplacé par une rangée de cartes d'indicateurs.
3. **Actualités** : actualités officielles et médias, avec leurs filtres actuels.
4. **Questionner la Vigie** : le chat actuel, déplacé dans l'onglet (il n'occupe plus le bas de chaque page).
5. **État des sources** : le contenu actuel de la barre latérale, avec dates lisibles.

### Barre latérale

Fermée par défaut (`initial_sidebar_state="collapsed"`), et allégée : elle ne garde qu'un rappel compact de l'état
(un statut par source, sans phrases), le détail étant dans l'onglet « État des sources ».

### Détails

- Dates : format `AAAA-MM-JJ HH:MM`, heure de Toronto, via une seule fonction partagée.
- `use_container_width=True` remplacé par `width="stretch"` (annoncé comme retiré par Streamlit).
- Barre d'outils Streamlit (« Deploy », menu) masquée en production si l'option le permet (`client.toolbarMode`).

## Critères d'acceptation

1. À 1440×900 et 1280×720, en vie et en dommages, le comparatif complet est visible sans défiler (captures hors ligne).
2. Le comparatif dommages n'a plus de barre de défilement horizontal à 1280 px.
3. Pour l'instantané du 2026-12-20, chaque valeur et chaque variation du nouveau comparatif est identique à celle de
   l'ancien (test automatique comparant les deux rendus, cellule par cellule).
4. Une alerte critique du monitor et une source en échec restent visibles sur le premier écran (test avec un instantané
   modifié).
5. Barre latérale fermée à l'ouverture ; onglet « État des sources » complet.
6. Aucun horodatage au format technique dans l'App.
7. Gate local vert ; `run_app_offline.py --check` sans exception dans les deux univers.

## Laissé au constructeur

- Le découpage du code (garder `comparison_table.py` et `pnc_view.py` comme points d'entrée, ou extraire un rendu
  transposé commun dans `shared_ui.py`) ; préférer un seul rendu commun aux deux univers.
- Les détails de CSS (tailles, espacements), dans la palette actuelle.
- Le libellé exact du voyant d'état.

## Décisions prises par Claude (à vérifier par le user)

- Rouvrir sur le dernier univers consulté (vie par défaut).
- Chat déplacé dans un onglet plutôt que gardé en bas de page.
- Avertissements critiques toujours visibles sous l'en-tête, même avec la barre latérale fermée.

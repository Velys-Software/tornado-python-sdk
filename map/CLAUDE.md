# Carte des concepts — tornado-python-sdk

Une ligne par concept du SDK Python de l'API publique TornadoAPI. Tous les SDK partagent ces concepts ; seuls les fichiers changent. Petit dépôt : la carte tient en deux fichiers, sans dossier de
fiches. Le code reste la référence ; chaque ligne cite `chemin:ligne`. L'entrée du
dépôt reste [README.md](../README.md).

## Selon la question

| Question | Aller à |
|---|---|
| Qu'est-ce que X ? | la ligne ci-dessous, puis la source citée |
| Ce nom désigne deux choses ? Quel chemin est encore actif ? | [CONTEXT.md](CONTEXT.md) |
| Que touche un changement de X ? | la source citée et ses appelants ; si la question revient, écrire une fiche (voir Règles) |

## Concepts

Relevés sur `main` le 2026-12-05. Univers : `live` actif, `leftover` résiduel, `ghost` non branché.

| Concept | Ce que c'est | Univers | Source |
|---|---|---|---|
| client | Point d'entrée : clé API, URL de base, délais | live | `tornado_sdk/client.py:166` |
| client-options | Options de construction (URL, délai, nouvelles tentatives) | live | `tornado_sdk/client.py:178` |
| create-job | Création d'un job et ses options (format, résolution, découpe, live, destination) | live | `tornado_sdk/client.py:389`, `:461`, `tornado_sdk/models.py:65` |
| job | Job renvoyé par l'API, avec son statut et ses fichiers | live | `tornado_sdk/models.py:318`, `tornado_sdk/client.py:478` |
| job-status | Statuts d'un job et statuts terminaux | live | `tornado_sdk/models.py:27` |
| wait | Attente d'un job ou d'un lot jusqu'à un statut terminal | live | `tornado_sdk/client.py:561`, `:724` |
| bulk | Création de plusieurs jobs en une requête | live | `tornado_sdk/client.py:600`, `tornado_sdk/models.py:223` |
| batch | Lot : lecture, renommage, démarrage | live | `tornado_sdk/client.py:678`, `:690`, `:710`, `tornado_sdk/models.py:505` |
| metadata | Métadonnées d'une URL | live | `tornado_sdk/client.py:760`, `tornado_sdk/models.py:567` |
| usage | Consommation du compte | live | `tornado_sdk/client.py:779`, `tornado_sdk/models.py:607` |
| storage | Destination de stockage portée par le job ou par le compte | live | `tornado_sdk/models.py:844`, `tornado_sdk/client.py:792` |
| errors | Hiérarchie des erreurs par statut HTTP | live | `tornado_sdk/exceptions.py:21`, `:33` |
| retry | Nouvelles tentatives sur 429 et 5xx | live | `tornado_sdk/client.py:262` |
| sync-api | Variantes synchrones des méthodes | live | `tornado_sdk/client.py:921` |
| webhook | Absent : ce SDK ne vérifie pas les webhooks | ghost | — |

## Règles

- Quand un concept demande plus qu'une ligne, créer `objects/<slug>.md` à partir du
  modèle de TornadoAPI (`internal-docs/map/_templates/object.md`) et lier la ligne.
- Ce fichier est la source ; `AGENTS.md` en est la copie générée par
  `python3 ../TornadoAPI/scripts/sync_map_entry.py --map-dir map`
  (depuis la racine du dépôt). Ne jamais éditer `AGENTS.md` à la main.

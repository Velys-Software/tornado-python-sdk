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
| client | Point d'entrée : clé API, URL de base, délais | live | `tornado_sdk/client.py:147` |
| client-options | Options de construction (URL, délai, nouvelles tentatives) | live | `tornado_sdk/client.py:159` |
| create-job | Création d'un job et ses options (format, résolution, découpe, live, destination) | live | `tornado_sdk/client.py:364`, `:436`, `tornado_sdk/models.py:65` |
| job | Job renvoyé par l'API, avec son statut et ses fichiers | live | `tornado_sdk/models.py:318`, `tornado_sdk/client.py:453` |
| job-status | Statuts d'un job et statuts terminaux | live | `tornado_sdk/models.py:27` |
| wait | Attente d'un job ou d'un lot jusqu'à un statut terminal | live | `tornado_sdk/client.py:536`, `:699` |
| bulk | Création de plusieurs jobs en une requête | live | `tornado_sdk/client.py:575`, `tornado_sdk/models.py:223` |
| batch | Lot : lecture, renommage, démarrage | live | `tornado_sdk/client.py:653`, `:665`, `:685`, `tornado_sdk/models.py:497` |
| metadata | Métadonnées d'une URL | live | `tornado_sdk/client.py:735`, `tornado_sdk/models.py:558` |
| usage | Consommation du compte | live | `tornado_sdk/client.py:754`, `tornado_sdk/models.py:598` |
| storage | Destination de stockage portée par le job ou par le compte | live | `tornado_sdk/models.py:833`, `tornado_sdk/client.py:767` |
| errors | Hiérarchie des erreurs par statut HTTP | live | `tornado_sdk/exceptions.py:21`, `:33` |
| retry | Nouvelles tentatives sur 429 et 5xx | live | `tornado_sdk/client.py:243` |
| sync-api | Variantes synchrones des méthodes | live | `tornado_sdk/client.py:896` |
| webhook | Absent : ce SDK ne vérifie pas les webhooks | ghost | — |

## Règles

- Quand un concept demande plus qu'une ligne, créer `objects/<slug>.md` à partir du
  modèle de TornadoAPI (`internal-docs/map/_templates/object.md`) et lier la ligne.
- Ce fichier est la source ; `AGENTS.md` en est la copie générée par
  `python3 ../TornadoAPI/scripts/sync_map_entry.py --map-dir map`
  (depuis la racine du dépôt). Ne jamais éditer `AGENTS.md` à la main.

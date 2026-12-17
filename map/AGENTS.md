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
| client | Point d'entrée : clé API, URL de base, délais | live | `tornado_sdk/client.py:56` |
| client-options | Options de construction (URL, délai, nouvelles tentatives) | live | `tornado_sdk/client.py:69` |
| create-job | Création d'un job et ses options (format, résolution, découpe, live, destination) | live | `tornado_sdk/client.py:296`, `:368`, `tornado_sdk/models.py:49` |
| job | Job renvoyé par l'API, avec son statut et ses fichiers | live | `tornado_sdk/models.py:302`, `tornado_sdk/client.py:385` |
| job-status | Statuts d'un job et statuts terminaux | live | `tornado_sdk/models.py:27` |
| wait | Attente d'un job ou d'un lot jusqu'à un statut terminal | live | `tornado_sdk/client.py:468`, `:630` |
| bulk | Création de plusieurs jobs en une requête | live | `tornado_sdk/client.py:506`, `tornado_sdk/models.py:207` |
| batch | Lot : lecture, renommage, démarrage | live | `tornado_sdk/client.py:584`, `:596`, `:616`, `tornado_sdk/models.py:477` |
| metadata | Métadonnées d'une URL | live | `tornado_sdk/client.py:669`, `tornado_sdk/models.py:525` |
| usage | Consommation du compte | live | `tornado_sdk/client.py:688`, `tornado_sdk/models.py:565` |
| storage | Destination de stockage portée par le job ou par le compte | live | `tornado_sdk/models.py:800`, `tornado_sdk/client.py:701` |
| errors | Hiérarchie des erreurs par statut HTTP ; `code` (champ `error` du corps), `message`, `field`, `reason`, `retry_after` ; relances selon la politique de l'API (copie `tests/fixtures/error_retry_policy.json`, `_should_retry`) | live | `tornado_sdk/exceptions.py:26`, `:38`, `tornado_sdk/client.py` (`_handle_response`) |
| retry | Nouvelles tentatives selon la politique d'erreurs de l'API | live | `tornado_sdk/client.py` (`_should_retry`, `_retry_delay`) |
| sync-api | Variantes synchrones des méthodes | live | `tornado_sdk/client.py:821` |
| webhook | Absent : ce SDK ne vérifie pas les webhooks | ghost | — |

## Règles

- Quand un concept demande plus qu'une ligne, créer `objects/<slug>.md` à partir du
  modèle de TornadoAPI (`internal-docs/map/_templates/object.md`) et lier la ligne.
- Ce fichier est la source ; `AGENTS.md` en est la copie générée par
  `python3 ../TornadoAPI/scripts/sync_map_entry.py --map-dir map`
  (depuis la racine du dépôt). Ne jamais éditer `AGENTS.md` à la main.

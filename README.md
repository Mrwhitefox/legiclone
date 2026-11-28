# LegiClone

Miroir hors ligne des fonds open data de Légifrance (DILA), conçu pour être déployé en environnement airgappé avec Docker.

- Une interface web pour consulter les textes.
- Une API REST et un serveur MCP pour les outils d'IA.

Projet en démarrage : voir [docs/ROADMAP.md](docs/ROADMAP.md).

## Données

Les données proviennent de l'open data de la DILA (Licence Ouverte 2.0). Elles ne sont pas stockées dans ce dépôt :
chaque déploiement les télécharge depuis la DILA (côté connecté) puis les transfère dans l'environnement airgappé.

# Pokémon Stock Monitor
Railway-ready starter dashboard. All retailer feeds are explicitly marked NOT CONNECTED; this project does not claim live stock availability.

## Deploy
Push these files to a GitHub repository, then attach the repository as the source of the existing `inventory-dashboard` service in Railway. Railway detects the Dockerfile. Check `/health` after deployment.

## Next
Add retailer-approved APIs or compliant data providers, normalized product identifiers, periodic polling, caching, and price/inventory history. Do not treat search-result snippets as verified live stock.

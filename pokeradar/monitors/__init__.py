from .mercadolibre import MercadoLibreMonitor
from .ml_store import MercadoLibreStoreMonitor
from .pokemon_news import PokemonNewsMonitor
from .walmart import WalmartMonitor
from .retailers import CostcoMonitor, LiverpoolMonitor, SorianaMonitor, VtexMonitor
from .stores import GameplanetMonitor, ShopifyMonitor, SitemapJsonLdMonitor

# method (config/sources.yaml) -> clase. Agregar una tienda nueva = agregar una línea aquí.
REGISTRY = {
    "pokemon_news": PokemonNewsMonitor,
    "shopify": ShopifyMonitor,
    "vtex": VtexMonitor,
    "sitemap_jsonld": SitemapJsonLdMonitor,
    "mercadolibre_api": MercadoLibreMonitor,
    "mercadolibre_store": MercadoLibreStoreMonitor,
    "walmart_first_party": WalmartMonitor,
    "costco_occ": CostcoMonitor,
    "liverpool_search": LiverpoolMonitor,
    "soriana_search": SorianaMonitor,
    "gameplanet": GameplanetMonitor,
    # "manual": sin monitor automático (Amazon: usar Keepa) -> solo enlaces rápidos en el dashboard.
}
